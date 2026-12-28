"""Collect the 주요장비 레이더 snapshot and publish it to R2 (plan 2026-12-03 R1).

    python -m purchase_price.scripts.collect_equipment_radar --days 30           # daily refresh
    python -m purchase_price.scripts.collect_equipment_radar --days 730          # first backfill
    python -m purchase_price.scripts.collect_equipment_radar --days 7 --dry-run --output radar.sqlite
    python -m purchase_price.scripts.collect_equipment_radar --target award-history --days 182 --end 2023-06-25

`--target award-history` collects the nationwide 의료기기 입찰·낙찰 이력 (services/award_history.py) into its own
snapshot and pointer (`award-history-current`); the radar snapshot is not read or written. It runs weekly from
.github/workflows/award-history-collect.yml. Its 5-year backfill
ran in 182-day pieces, oldest first (about 150 calls each; 공공데이터포털 allows 1,000 a day per operation).
Oldest first matters: an award is kept only when its bid notice is in the same piece or already in the snapshot.

Publishing order: download the current snapshot, collect (any gap aborts before writing anything),
merge, upload the new SQLite under a content-addressed key (never overwrites), then switch the
`equipment-radar-current` pointer, which also records the previous snapshot for rollback.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from purchase_price.config import get_settings
from purchase_price.services import award_history
from purchase_price.services import equipment_radar as radar
from purchase_price.services.g2b_market_sources import (
    G2BAwardResearchClient,
    G2BBidResearchClient,
    G2BPrespecResearchClient,
)

ROSTER = Path(__file__).resolve().parents[3] / "data" / "radar_institutions.csv"


def page_fetcher(service_key: str, *, timeout_seconds: float = 20.0) -> radar.PageFetcher:
    clients = {
        "prespec": G2BPrespecResearchClient(service_key, timeout_seconds=timeout_seconds),
        "bid": G2BBidResearchClient(service_key, timeout_seconds=timeout_seconds),
        "award": G2BAwardResearchClient(service_key, timeout_seconds=timeout_seconds),
    }
    return lambda kind, params: clients[kind]._page(radar.OPERATIONS[kind], **params)


def run(days: int, *, end: date, dry_run: bool, output: Path | None, target: str = "radar") -> dict[str, Any]:
    settings = get_settings()
    service_key = (settings.resolved_g2b_research_service_key or "").strip()
    if not service_key:
        raise SystemExit("G2B research service key is not configured")
    history = target == "award-history"
    prefix, schema, state_name, columns = (
        (award_history.PREFIX, award_history.SCHEMA, award_history.STATE_NAME, award_history.COLUMNS)
        if history
        else (radar.RADAR_PREFIX, radar.RADAR_SCHEMA, radar.RADAR_STATE_NAME, radar.COLUMNS)
    )
    store = state = None
    existing: list[dict[str, Any]] = []
    current = None
    if not dry_run:
        from purchase_price.storage.r2_serving_index import R2ServingIndexRef, R2ServingIndexStore
        from purchase_price.storage.r2_state import R2OperationalStateStore

        store = R2ServingIndexStore.from_settings(settings, prefix=prefix, schema=schema)
        state = R2OperationalStateStore.from_settings(settings)
        current = state.read_json(state_name)
        if current:
            with tempfile.TemporaryDirectory() as tmp:
                ref = R2ServingIndexRef(current["key"], current["sha256"], 0, 0)
                existing, _ = radar.read_sqlite(store.download_sqlite(ref, Path(tmp) / "current.sqlite"), schema=schema)
            existing = [{**dict.fromkeys(columns), **row} for row in existing]  # a column added since: empty

    begin = end - timedelta(days=days - 1)
    as_of = end
    if history:
        # A 999-row page took up to 55 s (2026-12-24), past the clients' 20 s default.
        raw = award_history.collect(page_fetcher(service_key, timeout_seconds=120.0), begin, end)
        fresh = award_history.rows(raw, {row["notice_no"] for row in existing if row["kind"] == "bid"})
        if current and current.get("data_as_of"):  # an older backfill piece must not move the date back
            as_of = max(end, date.fromisoformat(current["data_as_of"]))
    else:
        roster = radar.load_roster(ROSTER)
        raw = radar.collect(page_fetcher(service_key), begin, end)
        fresh = [row for kind, items in raw.items() for item in items if (row := radar.normalize(kind, item, roster))]
    rows = radar.merge(existing, fresh)
    summary: dict[str, Any] = {
        "window": [begin.isoformat(), end.isoformat()],
        "raw": {kind: len(items) for kind, items in raw.items()},
        "kept_fresh": len(fresh),
        "previous_rows": len(existing),
        "rows": len(rows),
        "data_as_of": as_of.isoformat(),
    }
    with tempfile.TemporaryDirectory() as tmp:
        path = output or Path(tmp) / "radar.sqlite"
        radar.write_sqlite(rows, path, as_of=as_of, schema=schema, columns=columns)
        if store is not None and state is not None:
            summary["published"] = publish(
                store, state, path, rows=len(rows), end=as_of, current=current, state_name=state_name
            )
    return summary


def publish(
    store: Any,
    state: Any,
    path: Path,
    *,
    rows: int,
    end: date,
    current: dict[str, Any] | None,
    state_name: str = radar.RADAR_STATE_NAME,
) -> str:
    """Upload (content-addressed, never overwrites) and then switch the pointer, keeping the previous one."""

    ref = store.put_sqlite(path)
    if current and current.get("key") == ref.key:
        return ref.key  # same content: keep the pointer and its rollback target as they are
    state.write_json(
        state_name,
        {
            "key": ref.key,
            "sha256": ref.sha256,
            "rows": rows,
            "data_as_of": end.isoformat(),
            "published_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "previous": {"key": current["key"], "sha256": current["sha256"]} if current else None,
        },
    )
    return ref.key


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--end", type=date.fromisoformat, default=None, help="last day (default: yesterday KST)")
    parser.add_argument("--dry-run", action="store_true", help="collect and write locally; touch no R2 object")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--target", choices=("radar", "award-history"), default="radar")
    args = parser.parse_args()
    end = args.end or (datetime.now(ZoneInfo("Asia/Seoul")).date() - timedelta(days=1))
    summary = run(args.days, end=end, dry_run=args.dry_run, output=args.output, target=args.target)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
