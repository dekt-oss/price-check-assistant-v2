"""심평원 신고 사례 조회: 허가번호의 장비를 다른 요양기관이 어떤 장비 분류로 신고했는지 찾는다.

계획: docs/plans/2026-12-22-hira-report-lookup.md. 자료는 data/hira_report/ 의 작은 표 세 개이고
purchase_price.scripts.build_hira_report 가 심평원 「의료장비 상세 현황」에서 연 1회 만든다.
신고된 사례일 뿐 신고 의무를 판정하지 않으며, 가격 계산에 들어가지 않는다.
"""

from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from dataclasses import dataclass, fields
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[3] / "data" / "hira_report"
PERMITS_NAME = "permits.csv"
CLASSES_NAME = "classes.csv"
META_NAME = "meta.json"
PERMIT_COLUMNS = ["permit_key", "minor_code", "rows", "institutions", "devices", "permit_institutions"]
CLASS_COLUMNS = ["major_code", "major", "minor_code", "minor", "institutions", "devices"]

# 아래 두 값은 고시 기준이 아니라 우리가 정한 값이다.
MIN_INSTITUTIONS = 3  # 신고 기관이 이보다 적으면 잘못 신고된 기록일 수 있어 "사례 적음"으로 둔다
MIN_TOP_SHARE = 0.9  # 첫 분류의 신고 행 비중이 이보다 작으면 기관마다 분류가 갈린 것으로 본다

_PERMIT_SHAPE = re.compile(r"[제수][허인신][0-9]{2}-([0-9]+)")


class HiraReportDataError(RuntimeError):
    """자료 파일이 없거나 깨졌다. "신고 사례 없음"과 다른 상황이므로 섞지 않는다."""


class ReportStatus(StrEnum):
    FOUND = "found"
    MIXED = "mixed"
    FEW = "few"
    NOT_FOUND = "not_found"
    UNSUPPORTED = "unsupported"  # 번호가 없거나 모양이 다름


@dataclass(frozen=True)
class ReportClass:
    major: str
    minor: str
    minor_code: str
    rows: int
    institutions: int


@dataclass(frozen=True)
class ReportLookup:
    permit: str  # 입력한 글자 그대로
    status: ReportStatus
    institutions: int  # 분류와 상관없이 이 허가번호를 신고한 기관 수(중복 없음), 없으면 0
    classes: tuple[ReportClass, ...]  # rows 많은 순, 같으면 minor_code 순
    top_share: float | None  # 첫 분류 rows / 전체 rows


@dataclass(frozen=True)
class ClassRow:
    """장비 분류 하나의 전국 신고 현황. 허가번호를 읽지 못한 신고 행도 포함한 수다."""

    major_code: str
    major: str
    minor_code: str
    minor: str
    institutions: int
    devices: int


@dataclass(frozen=True)
class ReportMeta:
    source: str
    data_as_of: str
    source_rows: int
    used_rows: int
    skipped_rows: int
    permits: int
    permit_class_rows: int
    classes: int


@dataclass(frozen=True)
class _ReportData:
    permits: dict[str, tuple[int, tuple[ReportClass, ...]]]  # 허가번호: (신고 기관 수, 분류들)
    classes: tuple[ClassRow, ...]
    meta: ReportMeta


def permit_key(text: str | None) -> str | None:
    """허가번호를 조회용 모양(제인23-5024)으로 맞춘다. 모양이 다르면 고쳐 맞추지 않고 None 이다."""

    key = "".join((text or "").split()).removesuffix("호")
    match = _PERMIT_SHAPE.fullmatch(key)
    return key if match and match.group(1).strip("0") else None


def lookup_permit(text: str | None) -> ReportLookup:
    permit = text or ""
    key = permit_key(text)
    if key is None:
        return ReportLookup(permit, ReportStatus.UNSUPPORTED, 0, (), None)
    found = _load(DEFAULT_DATA_DIR).permits.get(key)
    if found is None:
        return ReportLookup(permit, ReportStatus.NOT_FOUND, 0, (), None)
    institutions, classes = found
    top_share = classes[0].rows / sum(c.rows for c in classes)
    # 기관 수를 먼저 본다. 1~2곳뿐이면 비중에 의미가 없다.
    if institutions < MIN_INSTITUTIONS:
        status = ReportStatus.FEW
    elif top_share < MIN_TOP_SHARE:
        status = ReportStatus.MIXED
    else:
        status = ReportStatus.FOUND
    return ReportLookup(permit, status, institutions, classes, top_share)


def search_classes(text: str, limit: int = 20) -> tuple[ClassRow, ...]:
    """대분류나 세분류 이름에 입력한 글자가 들어 있는 분류(코드 순). 띄어쓰기와 대소문자는 보지 않는다."""

    needle = _search_key(text)
    if not needle:
        return ()
    rows = _load(DEFAULT_DATA_DIR).classes
    hits = [r for r in rows if needle in _search_key(r.major) or needle in _search_key(r.minor)]
    return tuple(hits[:limit])


def load_meta() -> ReportMeta:
    return _load(DEFAULT_DATA_DIR).meta


def check_data(directory: Path) -> None:
    """세 파일이 서로 맞는지 확인하고, 아니면 HiraReportDataError 를 낸다."""

    _read(directory)


def _search_key(text: str) -> str:
    return "".join(text.split()).casefold()


@lru_cache(maxsize=1)
def _load(directory: Path) -> _ReportData:
    return _read(directory)


def _read(directory: Path) -> _ReportData:
    try:
        meta_raw = json.loads((directory / META_NAME).read_text(encoding="utf-8"))
        meta = ReportMeta(**{
            f.name: str(meta_raw[f.name]) if f.type == "str" else int(meta_raw[f.name])
            for f in fields(ReportMeta)
        })
        classes = tuple(
            ClassRow(r["major_code"], r["major"], r["minor_code"], r["minor"],
                     int(r["institutions"]), int(r["devices"]))
            for r in _read_csv(directory / CLASSES_NAME, CLASS_COLUMNS)
        )
        names = {c.minor_code: c for c in classes}
        institutions: dict[str, int] = {}
        grouped: dict[str, list[ReportClass]] = defaultdict(list)
        permit_rows = _read_csv(directory / PERMITS_NAME, PERMIT_COLUMNS)
        for r in permit_rows:
            name = names[r["minor_code"]]
            grouped[r["permit_key"]].append(ReportClass(
                name.major, name.minor, name.minor_code, int(r["rows"]), int(r["institutions"])
            ))
            institutions[r["permit_key"]] = int(r["permit_institutions"])
    except (OSError, ValueError, KeyError, TypeError, csv.Error) as error:
        raise HiraReportDataError(f"심평원 신고 자료를 읽지 못했습니다: {error!r}") from error
    counts = (len(grouped), len(permit_rows), len(classes))
    expected = (meta.permits, meta.permit_class_rows, meta.classes)
    if counts != expected or not all(counts):  # 중간에 잘린 파일이 "사례 없음"으로 보이지 않게 한다
        raise HiraReportDataError(f"심평원 신고 자료의 건수가 {META_NAME} 과 다릅니다: {counts} != {expected}")
    used_rows = sum(c.rows for rows in grouped.values() for c in rows)
    if used_rows != meta.used_rows or any(permit_key(key) != key for key in grouped):
        raise HiraReportDataError(f"{PERMITS_NAME} 의 신고 행 수나 허가번호 모양이 맞지 않습니다")
    permits = {
        key: (institutions[key], tuple(sorted(rows, key=lambda c: (-c.rows, c.minor_code))))
        for key, rows in grouped.items()
    }
    return _ReportData(permits, classes, meta)


def _read_csv(path: Path, columns: list[str]) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != columns:
            raise ValueError(f"{path.name}: 열 이름이 다릅니다 {reader.fieldnames}")
        return list(reader)
