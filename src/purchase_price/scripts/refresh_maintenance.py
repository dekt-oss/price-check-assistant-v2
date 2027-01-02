"""Refresh the maintenance cost data: monthly 나라장터 records, quarterly ALIO disclosures.

    python -m purchase_price.scripts.refresh_maintenance --target maintenance|alio [--dry-run]
    python -m purchase_price.scripts.refresh_maintenance --seed-from <PC data> [--publish-state]

Exit 0 with an unfinished collection means "resumed tomorrow"; --final-attempt turns it into 1.
Logs are public: counts only, and exceptions by type.
"""

from __future__ import annotations

import argparse
import collections
import json
import sqlite3
import sys
import tempfile
import urllib.parse
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from purchase_price.config import get_settings
from purchase_price.maintenance_refresh import collect, rules
from purchase_price.maintenance_refresh import state as source
from purchase_price.scripts import build_unified_ledger as ledger
from purchase_price.services import award_history, bid_detail, model_trace
from purchase_price.services import maintenance_cost as m

TABLES = ("contracts", "notices", "purchases")


def kst_today() -> date:
    return datetime.now(ZoneInfo("Asia/Seoul")).date()


def read_notices(state: source.State, facility) -> dict:
    return rules.read_notices(state.lines("notices.jsonl"), state.json("probe-notices.json", []),
                              facility)


def build_screen(state: source.State, work: Path) -> Path:
    """The maintenance-cost snapshot from the state and the R2 snapshots."""
    settings, cache = get_settings(), work / "cache"
    found = [service.download_current(settings, cache / name) for name, service in
             (("trace", model_trace), ("bids", bid_detail), ("awards", award_history))]
    if not all(found):
        raise ValueError("an input snapshot is missing")
    (trades, _), (bids, _), (awards, _) = found
    raw = [*state.lines("servc.jsonl"), *state.lines("thng.jsonl")]
    alio = state.json("contracts.json", [])
    facility = collections.Counter()
    rows = rules.maintenance_rows(rules.contracts(raw), alio, facility)
    notices = read_notices(state, facility)
    rules.link(rows, notices, raw)
    filed = rules.filed(notices)
    rules.add_conditions(filed, state.json("doc-text.json", {}))
    purchases = rules.read_purchases(alio, state.json("index.json", []))
    rules.add_records(purchases, trades, bids, ledger.read_notices(awards)[0])
    output = work / "maintenance-cost.sqlite"
    m.build(rows, output, data_as_of=state.meta["as_of"], notices=filed, purchases=purchases)
    return output


def counts(path: Path) -> dict[str, int]:
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        have = {r[0] for r in db.execute("SELECT name FROM sqlite_master")}
        return {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] if t in have else 0
                for t in TABLES}


def check_and_publish(output: Path, work: Path, *, dry_run: bool, report: dict) -> bool:
    """Publish only when no table lost more than 2% against the published snapshot."""
    settings = get_settings()
    current = m.download_current(settings, work / "published")
    before = counts(current[0]) if current else dict.fromkeys(TABLES, 0)
    after = counts(output)
    with closing(sqlite3.connect(output)) as db:
        intact = db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    report["screen"] = dict(before=before, after=after, integrity=intact)
    if not intact or any(after[t] < 0.98 * before[t] for t in TABLES):
        report["screen"]["result"] = "게시 안 함: 98% 기준 미달 또는 파일 손상"
        return False
    if dry_run:
        report["screen"]["result"] = "dry-run: 게시 안 함"
        return True
    with closing(sqlite3.connect(output)) as db:
        meta = dict(db.execute("SELECT key, value FROM meta"))
    ledger.publish_file(output, prefix=m.PREFIX, schema=m.SCHEMA, state_name=m.STATE_NAME,
                        rows=after["contracts"], as_of=meta["data_as_of"])
    back = m.download_current(settings, work / "readback")
    if not back or back[0].read_bytes() != output.read_bytes():
        report["screen"]["result"] = "게시 후 되읽기가 다름"
        return False
    report["screen"]["result"] = "게시함"
    return True


def run(state: source.State, target: str, work: Path, *, dry_run: bool, final: bool,
        today: date, report: dict) -> int:
    month, quarter = f"{today:%Y-%m}", f"{today.year}-Q{(today.month - 1) // 3 + 1}"
    flag, period = (("maintenance_done", month) if target == "maintenance"
                    else ("alio_done", quarter))
    if state.meta.get(flag) == period:
        report["result"] = f"{period} 은 이미 끝남"
        return 0

    def save():
        if not dry_run:
            source.publish(state, work, as_of=today.isoformat())

    try:
        if target == "maintenance":
            key = urllib.parse.unquote((get_settings().resolved_g2b_research_service_key or "").strip())
            if not key:
                raise ValueError("G2B_RESEARCH_SERVICE_KEY is not set")
            with httpx.Client(timeout=httpx.Timeout(120, connect=20)) as client:
                complete = collect.contracts(state, client, key, today, report)
                complete &= collect.notices(state, client, key, today, report)
            if complete:
                state.meta["as_of"] = today.isoformat()
                found = rules.filed(read_notices(state, collections.Counter()))
                urls = [n.get(f"{d}_url") for n in found if n["kinds"]
                        for d in ("work", "terms", "detail")]
                collect.documents(state, filter(None, urls), work, report)
        else:
            with httpx.Client(timeout=60, follow_redirects=True) as client:
                complete = collect.alio(state, client, work, today, report)
            if state.meta.get("alio_new") == quarter:
                state.meta["as_of"] = today.isoformat()
    except BaseException:
        try:
            save()  # progress is kept when the run stops half way
        except Exception as error:  # noqa: BLE001 - the first error is the one to report
            report["save_error"] = type(error).__name__
        raise
    save()

    if not complete:
        report["result"] = "수집이 덜 끝남: 내일 이어받기"
        return 1 if final else 0
    kept = report["alio"]["kept_years"] if target == "alio" else 0
    if target == "alio" and state.meta.get("alio_new") != quarter and not kept:
        report["result"] = "새 공시 없음"
        return 1 if final else 0
    if not check_and_publish(build_screen(state, work), work, dry_run=dry_run, report=report):
        report["result"] = "실패"
        return 1
    state.meta[flag] = period
    save()
    report["result"] = f"옛 자료 유지 {kept}개 연도" if kept else "완료"
    return 1 if kept else 0


def seed(data: Path) -> source.State:
    """The first state from the PC data; contract rows are reduced to the wanted ones."""
    folder, state, seen, have = data / "maintenance", source.State(), set(), set()
    for stem in collect.JOBS:
        kept = []
        with (folder / f"{stem}.jsonl").open(encoding="utf-8") as f:
            for line in f:
                row = json.loads(line)
                number = row.get("untyCntrctNo")
                first = number not in seen
                seen.add(number)
                # A number whose first row is not wanted never counts (first row wins).
                if first and rules.wanted(row):
                    have.add(number)
                if number in have and rules.wanted(row):
                    kept.append(row)
        state.add_lines(f"{stem}.jsonl", kept)
    for name in ("servc.done", "thng.done", "notices.done"):
        state.mark(name, (folder / name).read_text("utf-8").splitlines())
    for name in ("notices.jsonl", "probe-notices.json", "doc-text.json"):
        state.files[name] = (folder / name).read_text("utf-8")
    for name in ("contracts.json", "index.json"):
        state.files[name] = (data / "alio" / name).read_text("utf-8")
    # the date publish_maintenance.py would have written
    newest = max((folder / "maintenance.json").stat().st_mtime,
                 (data / "alio/contracts.json").stat().st_mtime)
    state.meta["as_of"] = date.fromtimestamp(newest).isoformat()
    return state


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--target", choices=("maintenance", "alio"))
    parser.add_argument("--dry-run", action="store_true", help="write nothing to R2")
    parser.add_argument("--final-attempt", action="store_true")
    parser.add_argument("--work-dir", type=Path)
    parser.add_argument("--seed-from", type=Path)
    parser.add_argument("--publish-state", action="store_true", help="upload the seeded state")
    args = parser.parse_args(argv)
    if not (args.target or args.seed_from):
        parser.error("--target or --seed-from is required")
    report: dict = {}
    try:
        with tempfile.TemporaryDirectory() as temporary:
            work = args.work_dir or Path(temporary)
            work.mkdir(parents=True, exist_ok=True)
            if args.seed_from:
                state = seed(args.seed_from)
                path = state.save(work / "state.sqlite")
                report["state_mb"] = round(path.stat().st_size / 1e6, 2)
                if args.publish_state and not args.dry_run:
                    source.publish(state, work, as_of=state.meta["as_of"])
                    report["result"] = "상태 올림"
                code = 0
            else:
                state = source.download(get_settings(), work)
                if state is None:
                    raise ValueError("no state in R2: seed it first")
                code = run(state, args.target, work, dry_run=args.dry_run,
                           final=args.final_attempt, today=kst_today(), report=report)
    except (Exception, SystemExit) as error:  # type only: messages can hold URLs or names
        report["error"], code = type(error).__name__, 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
