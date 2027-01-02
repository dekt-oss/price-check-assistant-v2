"""국세청 사업자 상태(계속·휴업·폐업)를 받는다.

--targets/--out: 업체 연락처 자료를 만들 때 쓸 JSONL 을 남긴다(PC).
--refresh-r2: R2 의 현재 업체 연락처 자료를 받아 상태만 바꿔 올린다(GitHub Actions 월 1회, R2_* 환경변수 필요).

국세청 키는 환경변수 G2B_RESEARCH_SERVICE_KEY 만 쓴다. Actions 로그는 공개이므로 건수만 출력하고,
키·URL·사업자번호·업체명·응답 원문은 출력하지 않는다.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from datetime import date
from pathlib import Path
from urllib.parse import unquote

import httpx

from purchase_price.config import get_settings
from purchase_price.scripts.build_unified_ledger import publish_file
from purchase_price.services import supplier_contact

API_URL = "https://api.odcloud.kr/api/nts-businessman/v1/status"
BATCH = 100
PAUSE_SECONDS = 0.2


class CollectError(Exception):
    """Message is safe to print (no key, URL or business number)."""


def _fetch(client: httpx.Client, key: str, numbers: list[str]) -> list[dict]:
    try:
        response = client.post(API_URL, params={"serviceKey": key}, json={"b_no": numbers})
        if response.status_code != 200:
            raise CollectError(f"HTTP {response.status_code}")
        payload = response.json()
    except httpx.HTTPError as exc:  # 예외 글에는 키가 든 URL 이 섞일 수 있어 종류만 남긴다
        raise CollectError(type(exc).__name__) from None
    except ValueError:
        raise CollectError("응답이 JSON 이 아닙니다") from None
    if not isinstance(payload, dict) or payload.get("status_code") != "OK":
        raise CollectError("status_code 가 OK 가 아닙니다")
    data = payload.get("data")
    if not isinstance(data, list) or {str(row.get("b_no")) for row in data} != set(numbers):
        raise CollectError("응답의 사업자 목록이 요청과 다릅니다")
    return data


def collect(targets: Path, out: Path, key: str, client: httpx.Client) -> dict[str, int]:
    """Write every status to a temp file and replace ``out`` only when all calls succeed."""

    mapping = json.loads(targets.read_text(encoding="utf-8")).get("unique_norm_to_bizno") or {}
    numbers = sorted({v for v in map(str, mapping.values()) if len(v) == 10 and v.isdigit()})
    if not numbers:
        raise CollectError("대상 사업자번호가 없습니다")
    key = unquote(key)  # 인코딩된 키를 한 번 풀면 httpx 가 다시 인코딩한다
    counts = {"영업": 0, "휴업": 0, "폐업": 0, "미등록": 0}
    labels = {"01": "영업", "02": "휴업", "03": "폐업"}
    today = date.today().isoformat()

    out.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=out.name + ".", suffix=".tmp", dir=out.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            for start in range(0, len(numbers), BATCH):
                if start:
                    time.sleep(PAUSE_SECONDS)
                for row in _fetch(client, key, numbers[start : start + BATCH]):
                    code = str(row.get("b_stt_cd") or "")
                    end = str(row.get("end_dt") or "")
                    closed_on = f"{end[:4]}-{end[4:6]}-{end[6:]}" if len(end) == 8 and end.isdigit() else ""
                    counts[labels.get(code, "미등록")] += 1
                    line = {"bizno": str(row["b_no"]), "status_code": code, "closed_on": closed_on, "fetched_at": today}
                    handle.write(json.dumps(line) + "\n")
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)
    return counts


def refresh(path: Path, out: Path, key: str, client: httpx.Client) -> dict[str, int]:
    """Copy the contact snapshot ``path`` to ``out`` and rewrite only the business status there."""

    shutil.copyfile(path, out)
    with closing(sqlite3.connect(out)) as db:
        mapping = dict(db.execute("SELECT norm_name, bizno FROM contacts WHERE status='ok' AND bizno != ''"))
        with tempfile.TemporaryDirectory() as work:
            targets, status = Path(work, "targets.json"), Path(work, "status.jsonl")
            targets.write_text(json.dumps({"unique_norm_to_bizno": mapping}), encoding="utf-8")
            counts = collect(targets, status, key, client)
            states = supplier_contact._load_status(status)
        with db:  # 아래가 모두 되거나 모두 안 된다
            db.execute("UPDATE contacts SET biz_status='', biz_closed_on='', biz_checked_at='' WHERE status='ok'")
            db.executemany(
                "UPDATE contacts SET biz_status=?, biz_closed_on=?, biz_checked_at=? WHERE status='ok' AND bizno=?",
                [(*state, bizno) for bizno, state in states.items()],
            )
            rows = dict(db.execute("SELECT biz_status, COUNT(*) FROM contacts WHERE status='ok' GROUP BY biz_status"))
            closed = rows.get("폐업", 0)
            before = db.execute("SELECT value FROM meta WHERE key='suppliers_closed'").fetchone()
            previous = int(before[0]) if before else 0
            # 국세청 응답이 이상하면 딱지가 통째로 사라지거나 잘못 붙는다
            if previous and not 0.8 * previous <= closed <= 1.5 * previous:
                raise CollectError(f"폐업 건수가 평소와 다릅니다(이전 {previous:,} · 이번 {closed:,})")
            db.executemany(
                "INSERT OR REPLACE INTO meta VALUES (?,?)",
                [("suppliers_closed", str(closed)), ("suppliers_suspended", str(rows.get("휴업", 0)))],
            )
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise CollectError("업체 연락처 자료 무결성 검사에 실패했습니다")
    return counts


def _refresh_r2(key: str, client: httpx.Client) -> dict[str, int]:
    with tempfile.TemporaryDirectory() as work:
        current = supplier_contact.download_current(get_settings(), Path(work))
        if current is None:
            raise CollectError("R2 에 현재 업체 연락처 자료 포인터가 없습니다")
        out = Path(work, "refreshed.sqlite")
        counts = refresh(current[0], out, key, client)
        with closing(sqlite3.connect(out)) as db:
            meta = dict(db.execute("SELECT key, value FROM meta"))
        publish_file(out, prefix=supplier_contact.PREFIX, schema=supplier_contact.SCHEMA,
                     state_name=supplier_contact.STATE_NAME, rows=int(meta["suppliers_ok"]), as_of=meta["data_as_of"])
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="국세청 사업자 상태 수집")
    parser.add_argument("--targets", type=Path, help="target_biznos.json")
    parser.add_argument("--out", type=Path, help="결과 JSONL")
    parser.add_argument("--refresh-r2", action="store_true", help="R2 의 현재 업체 연락처 자료에서 상태만 갱신")
    args = parser.parse_args(argv)
    if args.refresh_r2 and (args.targets or args.out):
        parser.error("--refresh-r2 는 --targets/--out 과 함께 쓸 수 없습니다")
    if not args.refresh_r2 and not (args.targets and args.out):
        parser.error("--targets 와 --out 이 필요합니다(또는 --refresh-r2)")
    key = os.environ.get("G2B_RESEARCH_SERVICE_KEY", "").strip()
    if not key:
        print("G2B_RESEARCH_SERVICE_KEY 환경변수가 없습니다.", file=sys.stderr)
        return 2
    try:
        with httpx.Client(timeout=30) as client:
            counts = _refresh_r2(key, client) if args.refresh_r2 else collect(args.targets, args.out, key, client)
    except CollectError as exc:
        print(f"수집 중단(결과는 그대로): {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        if not args.refresh_r2:
            raise
        # R2·SQLite 예외 글에는 주소가 섞일 수 있어 종류만 남긴다
        print(f"갱신 중단: {type(exc).__name__}", file=sys.stderr)
        return 1
    print(" · ".join(f"{label} {count:,}건" for label, count in counts.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
