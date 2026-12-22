"""심평원 「의료장비 상세 현황」 CSV 에서 신고 사례 조회표 data/hira_report/ 를 만든다.

    python -m purchase_price.scripts.build_hira_report <..._YYYYMMDD.csv>

사람이 연 1회 돌린다. 원본(공공데이터포털 15051055, 약 144MB)은 커밋하지 않는다. 기준일은 파일 이름에서 읽는다.
기관명과 요양기호는 결과에 넣지 않는다. 세 파일을 임시 폴더에 모두 만들고 검사한 뒤 폴더째 바꿔 넣으므로,
중간에 실패하면 옛 자료가 그대로 남는다.
"""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from purchase_price.services import hira_report as report
from purchase_price.services.equipment_trends import read_hira_csv

SOURCE = "건강보험심사평가원_의료장비 상세 현황 (data.go.kr 15051055, 공공누리 1유형)"
NO_MINOR = "없음"  # 세분류가 없는 분류. 화면에 "없음"이 나오지 않게 대분류 이름을 넣는다


def data_date(name: str) -> date:
    """파일 이름의 YYYYMMDD. 날짜가 될 수 없는 8자리(자료 번호 15051055 등)는 건너뛴다."""

    found = []
    for digits in re.findall(r"(?<!\d)\d{8}(?!\d)", name):
        try:
            found.append(datetime.strptime(digits, "%Y%m%d").date())
        except ValueError:
            continue
    if len(found) != 1:
        raise ValueError(f"파일 이름에서 기준일(YYYYMMDD) 하나를 찾지 못했습니다: {name}")
    return found[0]


def build(frame: pd.DataFrame, as_of: date) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """(허가번호별 표, 분류별 표, meta). frame 은 read_hira_csv 의 결과다."""

    names = frame[["inst_id", "major_code", "major", "minor_code", "minor"]]
    missing = (names.isna() | (names == "")).any(axis=1)
    if missing.any():  # 집계에서 조용히 빠지지 않게 멈춘다
        raise ValueError(f"요양기호나 장비 분류가 빈 행이 {int(missing.sum())}개 있습니다")
    frame = frame.assign(
        permit_key=frame["permit"].fillna("").map(report.permit_key),
        minor=frame["minor"].where(frame["minor"] != NO_MINOR, frame["major"]),
    )
    totals = {"institutions": ("inst_id", "nunique"), "devices": ("count", "sum")}
    classes = frame.groupby(["major_code", "major", "minor_code", "minor"], as_index=False).agg(**totals)
    if classes["minor_code"].duplicated().any():
        codes = sorted(set(classes.loc[classes["minor_code"].duplicated(), "minor_code"]))
        raise ValueError(f"한 분류 코드에 이름이 여러 개입니다: {codes}")
    used = frame[frame["permit_key"].notna()]
    if used.empty:
        raise ValueError("읽을 수 있는 허가번호가 하나도 없습니다. 원본의 열 순서를 확인하세요")
    permits = used.groupby(["permit_key", "minor_code"], as_index=False).agg(rows=("inst_id", "size"), **totals)
    permits["permit_institutions"] = permits["permit_key"].map(used.groupby("permit_key")["inst_id"].nunique())
    meta = {
        "source": SOURCE,
        "data_as_of": as_of.isoformat(),
        "source_rows": len(frame),
        "used_rows": len(used),
        "skipped_rows": len(frame) - len(used),
        "permits": int(permits["permit_key"].nunique()),
        "permit_class_rows": len(permits),
        "classes": len(classes),
    }
    return (
        permits.sort_values(["permit_key", "minor_code"])[report.PERMIT_COLUMNS],
        classes.sort_values("minor_code")[report.CLASS_COLUMNS],
        meta,
    )


def write(permits: pd.DataFrame, classes: pd.DataFrame, meta: dict[str, Any], directory: Path) -> None:
    """임시 폴더에 세 파일을 만들고 검사한 뒤 directory 와 바꾼다."""

    directory.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory.parent, prefix=".hira_report-") as work:
        new, old = Path(work) / "new", Path(work) / "old"
        new.mkdir()
        permits.to_csv(new / report.PERMITS_NAME, index=False, encoding="utf-8", lineterminator="\n")
        classes.to_csv(new / report.CLASSES_NAME, index=False, encoding="utf-8", lineterminator="\n")
        text = json.dumps(meta, ensure_ascii=False, indent=2)
        (new / report.META_NAME).write_text(text, encoding="utf-8", newline="\n")
        report.check_data(new)
        if directory.exists():
            directory.rename(old)
        try:
            new.rename(directory)
        except BaseException:  # Ctrl+C 로 멈춰도 옛 자료를 되돌린다
            if old.exists():
                old.rename(directory)
            raise


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args(argv)
    try:
        as_of = data_date(args.csv.name)
        permits, classes, meta = build(read_hira_csv(args.csv), as_of)
        write(permits, classes, meta, report.DEFAULT_DATA_DIR)
    except (OSError, ValueError, report.HiraReportDataError) as error:
        raise SystemExit(f"조회표를 만들지 못했습니다. 옛 자료는 그대로입니다: {error}") from error
    print(json.dumps(meta, ensure_ascii=False))


if __name__ == "__main__":
    main()
