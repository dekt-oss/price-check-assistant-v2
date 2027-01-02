"""국세청 사업자 상태(계속·휴업·폐업)를 업체 연락처 자료용 JSONL 로 받는다. PC 에서 손으로 돌린다.

키는 환경변수 G2B_RESEARCH_SERVICE_KEY 만 쓴다. 키·사업자번호·URL·응답 원문은 출력하거나 저장하지 않는다.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from datetime import date
from pathlib import Path
from urllib.parse import unquote

import httpx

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="국세청 사업자 상태 수집")
    parser.add_argument("--targets", required=True, type=Path, help="target_biznos.json")
    parser.add_argument("--out", required=True, type=Path, help="결과 JSONL")
    args = parser.parse_args(argv)
    key = os.environ.get("G2B_RESEARCH_SERVICE_KEY", "").strip()
    if not key:
        print("G2B_RESEARCH_SERVICE_KEY 환경변수가 없습니다.", file=sys.stderr)
        return 2
    try:
        with httpx.Client(timeout=30) as client:
            counts = collect(args.targets, args.out, key, client)
    except CollectError as exc:
        print(f"수집 중단(결과 파일은 그대로): {exc}", file=sys.stderr)
        return 1
    print(" · ".join(f"{label} {count:,}건" for label, count in counts.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
