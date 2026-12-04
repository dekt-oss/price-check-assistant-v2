"""Collect the 주요장비 레이더 snapshot and publish it to R2 (plan 2026-12-03 R1).

    python -m purchase_price.scripts.collect_equipment_radar --days 30           # daily refresh
    python -m purchase_price.scripts.collect_equipment_radar --days 730          # first backfill
    python -m purchase_price.scripts.collect_equipment_radar --days 7 --dry-run --output radar.sqlite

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
from purchase_price.services import equipment_radar as radar
from purchase_price.services.g2b_market_sources import (
    G2BAwardResearchClient,
    G2BBidResearchClient,
    G2BPrespecResearchClient,
)

ROSTER = Path(__file__).resolve().parents[3] / "data" / "radar_institutions.csv"


def page_fetcher(service_key: str) -> radar.PageFetcher:
    clients = {
        "prespec": G2BPrespecResearchClient(service_key),
        "bid": G2BBidResearchClient(service_key),
        "award": G2BAwardResearchClient(service_key),
    }
    return lambda kind, params: clients[kind]._page(radar.OPERATIONS[kind], **params)


def spec_fetcher() -> radar.FileFetcher:
    """GET one 나라장터 attachment (HEAD answers 403 there). None on any failure, an error page or an oversize file."""

    import re
    import time
    from urllib.parse import unquote

    import httpx

    client = httpx.Client(timeout=60, follow_redirects=True)

    def fetch(url: str) -> tuple[bytes, str] | None:
        time.sleep(0.5)  # polite pace; no retry tricks, a failure is retried on the next daily run
        try:
            response = client.get(url)
        except httpx.HTTPError:
            return None
        kind = response.headers.get("content-type", "")
        if response.status_code != 200 or "json" in kind or "html" in kind or not response.content:
            return None
        if len(response.content) > radar.SPEC_MAX_BYTES:
            return None
        found = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)", response.headers.get("content-disposition", ""))
        return response.content, unquote(found.group(1)) if found else "규격서"

    return fetch


def spec_store(settings: Any) -> radar.FileStore:
    import hashlib
    from pathlib import PurePosixPath

    from purchase_price.storage.r2 import R2RawEvidenceStore

    raw = R2RawEvidenceStore.from_settings(settings)

    def store(content: bytes, name: str) -> dict[str, Any]:
        digest = hashlib.sha256(content).hexdigest()
        suffix = PurePosixPath(name).suffix.lower()[:8]
        key = f"{radar.SPEC_PREFIX}/{digest[:2]}/{digest}{suffix}"
        if raw._head_if_exists(key) is None:
            raw._assert_capacity_for_new_object(len(content))  # the 9 GB zero-cost guard
            raw._client.put_object(
                Bucket=raw.bucket, Key=key, Body=content, ContentLength=len(content),
                Metadata={"sha256": digest, "data-classification": "public-procurement-attachment"},
                StorageClass="STANDARD",
            )
        return {"key": key, "name": name, "bytes": len(content), "sha256": digest}

    return store


def run(days: int, *, end: date, dry_run: bool, output: Path | None) -> dict[str, Any]:
    if days < 1:
        raise SystemExit("--days must be 1 or more")
    settings = get_settings()
    service_key = (settings.resolved_g2b_research_service_key or "").strip()
    if not service_key:
        raise SystemExit("G2B research service key is not configured")
    roster = radar.load_roster(ROSTER)
    store = state = None
    existing: list[dict[str, Any]] = []
    current = None
    if not dry_run:
        from purchase_price.storage.r2_serving_index import R2ServingIndexRef, R2ServingIndexStore
        from purchase_price.storage.r2_state import R2OperationalStateStore

        store = R2ServingIndexStore.from_settings(settings, prefix=radar.RADAR_PREFIX, schema=radar.RADAR_SCHEMA)
        state = R2OperationalStateStore.from_settings(settings)
        current = state.read_json(radar.RADAR_STATE_NAME)
        if current:
            with tempfile.TemporaryDirectory() as tmp:
                ref = R2ServingIndexRef(current["key"], current["sha256"], 0, 0)
                existing, _ = radar.read_sqlite(store.download_sqlite(ref, Path(tmp) / "current.sqlite"))

    begin = end - timedelta(days=days - 1)
    raw = radar.collect(page_fetcher(service_key), begin, end)
    fresh = [row for kind, items in raw.items() for item in items if (row := radar.normalize(kind, item, roster))]
    rows = radar.merge(existing, fresh)
    if store is not None:  # 규격서 보관 only when publishing; a dry run touches no R2 object
        summary_specs = radar.archive_specs(rows, spec_fetcher(), spec_store(settings), limit=radar.SPEC_MAX_FILES_PER_RUN)
    else:
        summary_specs = {"candidates": len(radar.spec_candidates(rows))}
    summary: dict[str, Any] = {
        "window": [begin.isoformat(), end.isoformat()],
        "raw": {kind: len(items) for kind, items in raw.items()},
        "kept_fresh": len(fresh),
        "previous_rows": len(existing),
        "rows": len(rows),
        "data_as_of": end.isoformat(),
        "spec_files": summary_specs,
    }
    with tempfile.TemporaryDirectory() as tmp:
        path = output or Path(tmp) / "radar.sqlite"
        radar.write_sqlite(rows, path, as_of=end)
        if store is not None and state is not None:
            summary["published"] = publish(store, state, path, rows=len(rows), end=end, current=current)
    return summary


def publish(store: Any, state: Any, path: Path, *, rows: int, end: date, current: dict[str, Any] | None) -> str:
    """Upload (content-addressed, never overwrites) and then switch the pointer, keeping the previous one."""

    ref = store.put_sqlite(path)
    if current and current.get("key") == ref.key:
        return ref.key  # same content: keep the pointer and its rollback target as they are
    state.write_json(
        radar.RADAR_STATE_NAME,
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
    args = parser.parse_args()
    end = args.end or (datetime.now(ZoneInfo("Asia/Seoul")).date() - timedelta(days=1))
    print(json.dumps(run(args.days, end=end, dry_run=args.dry_run, output=args.output), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
