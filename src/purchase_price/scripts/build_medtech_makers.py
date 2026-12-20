"""고시 제품의 허가번호로 식약처 공개 자료를 조회해 업체·제품 이름 표 data/medtech/makers.csv 를 만든다.

사람이 이 PC에서 한 달에 한 번 돌린다(docs/operations/MEDTECH_REFRESH.md). 자동으로 돌리지 않는다.
조회처는 의료기기 표준코드 제품정보(MdeqStdCdPrdtInfoService03)이고, 업체명은 MNFT_IPRT_ENTP_NM,
제품명은 PRDT_NM_INFO 만 쓴다(품목명 PRDLST_NM 은 제품명이 아니다). 요청은 허가번호 하나에 한 번씩 순서대로 보낸다.
서버 거르기를 믿지 않고, 돌아온 줄의 PERMIT_NO 가 고시의 허가번호와 공백을 뺀 글자로 같은 줄만 쓴다.
못 채운 허가번호는 빈 칸으로 두고 이유를 출력한다. 서비스키는 출력하지 않는다.
조회가 오류로 실패한 허가번호(없다는 답이 아니라 오류)는 전에 채워 둔 줄을 그대로 둔다. 결과는 임시 파일에 쓴 뒤 바꿔 넣는다.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from purchase_price.clients.data_go_kr import PublicDataClientError
from purchase_price.services.mfds_device_intelligence import unwrap_mfds_page

BASE_URL = "https://apis.data.go.kr/1471000/MdeqStdCdPrdtInfoService03"
OPERATION = "getMdeqStdCdPrdtInfoInq03"
SOURCE = "식약처 의료기기 표준코드 제품정보(MdeqStdCdPrdtInfoService03)"
HEADER = ["permit_number", "company", "product_name", "source", "checked_on"]
PAGE_ROWS = 100  # shortcut: 첫 쪽만 본다. 업체·제품명은 허가번호마다 같아서 100줄이면 충분하고, 모자라면 이 값을 올린다
MAX_CONSECUTIVE_ERRORS = 3  # 연속으로 이만큼 실패하면 봇 차단·서비스 오류로 보고 멈춘다
REQUEST_PAUSE_SECONDS = 0.3
DEFAULT_DATA_DIR = Path(__file__).resolve().parents[3] / "data" / "medtech"

_PERMIT_SHAPE = re.compile(r"^(?P<prefix>.*?)\s*(?P<number>\d+\s*-\s*\d+)\s*호$")


class _JsonClient(Protocol):
    def get_json(self, base_url: str, endpoint: str, **params: Any) -> dict[str, Any]: ...


class LookupStopped(RuntimeError):
    """조회가 연속으로 실패해 멈췄다. makers.csv 는 건드리지 않는다."""


@dataclass(frozen=True)
class MakerRow:
    permit_number: str
    company: str
    product_name: str
    source: str
    checked_on: str
    reason: str = ""  # 못 채웠을 때만. CSV 에는 쓰지 않고 출력에만 쓴다


def permit_key(value: str) -> str:
    """공백을 뺀 허가번호. 서버가 'D 제허 25-9 호' 처럼 호 앞에 공백을 넣어도 같은 글자가 된다."""
    return "".join(str(value or "").split()).casefold()


def request_permit(permit: str) -> str:
    """고시의 '제허 21-709호' 를 식약처 저장 모양 '제허 21-709 호' 로 바꾼다(확인한 모양: 호 앞에 공백)."""
    shaped = _PERMIT_SHAPE.match(" ".join(permit.split()))
    if not shaped:
        return permit.strip()
    number = shaped["number"].replace(" ", "")
    return f"{shaped['prefix']} {number} 호".strip()


def permits_from_notices(notices_path: Path) -> tuple[tuple[str, str], ...]:
    """notices.json 의 (허가번호, 모델명). 허가번호마다 처음 나온 줄만, 나온 순서로. 허가번호가 빈 제품 줄은 뺀다."""
    raw = json.loads(Path(notices_path).read_text(encoding="utf-8"))
    seen: dict[str, str] = {}
    for notice in raw["notices"]:
        for item in notice["items"]:
            for product in item["products"]:
                permit = " ".join(str(product["permit_number"]).split())
                if permit and permit not in seen:
                    seen[permit] = str(product.get("model_name") or "").strip()
    return tuple(seen.items())


def _unique(values: Iterable[object]) -> str:
    out: list[str] = []
    for value in values:
        text = " ".join(str(value or "").split())
        if text and text not in out:
            out.append(text)
    return " / ".join(out)


def _matching_items(items: Iterable[dict[str, Any]], permit: str) -> list[dict[str, Any]]:
    target = permit_key(permit)
    return [item for item in items if permit_key(item.get("PERMIT_NO") or "") == target]


def _fetch(client: _JsonClient, **filters: Any) -> list[dict[str, Any]]:
    payload = client.get_json(BASE_URL, OPERATION, pageNo=1, numOfRows=PAGE_ROWS, **filters)
    return list(unwrap_mfds_page(payload).items)


def lookup_permit(
    client: _JsonClient, permit: str, model_name: str, checked_on: str
) -> MakerRow:
    """허가번호 하나를 조회한다. 허가번호로 못 찾고 모델명이 있으면 모델명(FOML_INFO)으로 한 번 더 본다.

    어느 쪽이든 돌아온 줄의 허가번호가 같은 것만 쓴다. 오류는 호출한 쪽으로 올린다.
    """
    items = _matching_items(_fetch(client, PERMIT_NO=request_permit(permit)), permit)
    if not items and model_name:
        items = _matching_items(_fetch(client, FOML_INFO=model_name), permit)
    if not items:
        why = "식약처 제품정보에 이 허가번호가 없음"
        if permit_key(permit).startswith(("d", "체외")):
            why += " (D 또는 체외 허가번호)"
        return MakerRow(permit, "", "", "", checked_on, why)
    company = _unique(item.get("MNFT_IPRT_ENTP_NM") for item in items)
    product = _unique(item.get("PRDT_NM_INFO") for item in items)
    reason = ""
    if not company:
        reason = "찾았지만 업체명이 비어 있음"
    elif not product:
        reason = "찾았지만 제품명이 비어 있음"
    return MakerRow(permit, company, product, SOURCE, checked_on, reason)


def load_existing_makers(path: Path) -> dict[str, MakerRow]:
    """지금 makers.csv 의 채워진 줄(허가번호 열쇠 → 줄). 없거나 깨졌으면 빈 표: 오류 때 옛 값을 남기는 덤일 뿐이다."""
    try:
        with Path(path).open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, strict=True)
            if reader.fieldnames != HEADER:
                return {}
            return {
                permit_key(r["permit_number"]): MakerRow(
                    r["permit_number"], r["company"], r["product_name"], r["source"], r["checked_on"]
                )
                for r in reader
                if None not in r and None not in r.values()  # 열이 모자라거나 넘치는 줄은 믿지 않는다
                and (r["company"].strip() or r["product_name"].strip()) and r["permit_number"].strip()
            }
    except (OSError, UnicodeDecodeError, csv.Error):
        return {}


def build_rows(
    client: _JsonClient,
    permits: Sequence[tuple[str, str]],
    checked_on: str,
    *,
    sleep: Callable[[float], None] = time.sleep,
    existing: dict[str, MakerRow] | None = None,
) -> list[MakerRow]:
    """허가번호마다 순서대로 한 번씩. 연속 오류가 MAX_CONSECUTIVE_ERRORS 번이면 LookupStopped.

    한 번 오류가 난 허가번호에 existing 의 채워진 줄이 있으면 그 줄을 그대로(업체·제품명·출처·조회일) 쓴다.
    """
    kept = existing or {}
    rows: list[MakerRow] = []
    errors = 0
    for index, (permit, model_name) in enumerate(permits):
        if index:
            sleep(REQUEST_PAUSE_SECONDS)
        try:
            rows.append(lookup_permit(client, permit, model_name, checked_on))
            errors = 0
        except PublicDataClientError as exc:
            errors += 1
            if errors >= MAX_CONSECUTIVE_ERRORS:
                raise LookupStopped(
                    f"{errors}번 연속 조회에 실패해 멈춥니다(마지막: {type(exc).__name__}). makers.csv 는 바꾸지 않았습니다."
                ) from exc
            old = kept.get(permit_key(permit))
            if old:
                reason = f"조회 오류({type(exc).__name__}) — 전에 채운 값을 그대로 둠"
                rows.append(MakerRow(permit, old.company, old.product_name, old.source, old.checked_on, reason))
            else:
                rows.append(MakerRow(permit, "", "", "", checked_on, f"조회 오류({type(exc).__name__})"))
    return rows


def write_makers(path: Path, rows: Iterable[MakerRow]) -> None:
    """같은 폴더의 임시 파일에 다 쓴 뒤 바꿔 넣는다. 쓰다 실패하면 임시 파일을 지우고 옛 파일은 그대로다."""
    path = Path(path)
    temp = path.with_name(path.name + ".tmp")
    try:
        with temp.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(HEADER)
            for row in rows:
                writer.writerow([row.permit_number, row.company, row.product_name, row.source, row.checked_on])
        os.replace(temp, path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def summary_lines(rows: Sequence[MakerRow]) -> list[str]:
    found = [r for r in rows if r.company]
    lines = [f"채운 허가번호 {len(found)} / 전체 {len(rows)}, 못 채운 것 {len(rows) - len(found)}"]
    missing = [r for r in rows if not r.company]
    for reason, count in Counter(r.reason for r in missing).most_common():
        lines.append(f"  못 채운 이유 · {reason}: {count}건")
    lines.extend(f"  - {r.permit_number}: {r.reason}" for r in missing)
    partial = [r for r in found if r.reason]
    lines.extend(f"  - {r.permit_number}: {r.reason}" for r in partial)
    return lines


def _today_kst() -> date:
    return datetime.now(ZoneInfo("Asia/Seoul")).date()


def run(
    data_dir: Path, client: _JsonClient, checked_on: str, *, sleep: Callable[[float], None] = time.sleep
) -> list[MakerRow]:
    permits = permits_from_notices(Path(data_dir) / "notices.json")
    path = Path(data_dir) / "makers.csv"
    rows = build_rows(client, permits, checked_on, sleep=sleep, existing=load_existing_makers(path))
    write_makers(path, rows)
    return rows


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="고시 허가번호로 업체·제품 이름 표(makers.csv)를 만든다.")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--checked-on", default=None, help="조회한 날(YYYY-MM-DD). 기본은 오늘(한국 시간)")
    args = parser.parse_args(argv)
    checked_on = args.checked_on or _today_kst().isoformat()

    from purchase_price.config import Settings
    from purchase_price.services.mfds_api_keys import build_mfds_json_client

    client = build_mfds_json_client(Settings(), max_retries=2)
    if client is None:
        print("식약처 서비스키가 설정되어 있지 않습니다(.env 의 DATA_GO_KR_SERVICE_KEY).", file=sys.stderr)
        return 2
    try:
        with client:
            rows = run(args.data_dir, client, checked_on)
    except LookupStopped as exc:
        print(str(exc), file=sys.stderr)
        return 3
    print("\n".join(summary_lines(rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
