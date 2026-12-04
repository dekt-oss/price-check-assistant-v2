"""Aggregate HIRA 의료장비 상세 현황 CSVs and publish the 도입 추세 snapshot to R2 (plan 2026-12-03 R3).

    python -m purchase_price.scripts.publish_equipment_trends <2023.csv> <2024.csv> <2025.csv> [--dry-run --output x.sqlite]

Run by hand once a year when HIRA publishes a new file (the CSVs are downloaded from data.go.kr 15051055;
past years from the HIRA open-data portal). The year comes from the file name (..._YYYYMMDD.csv).
"""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from pathlib import Path

from purchase_price.config import get_settings
from purchase_price.services import equipment_trends as trends


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", nargs="+", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    frames = {}
    for path in args.csv:
        match = re.search(r"(\d{4})\d{4}\.csv$", path.name)
        if not match:
            raise SystemExit(f"year not found in file name: {path.name}")
        year = int(match.group(1))
        if year in frames:
            raise SystemExit(f"two files for {year}: give one file per year")
        frames[year] = trends.read_hira_csv(path)
    rows = trends.aggregate(frames)
    source = "건강보험심사평가원_의료장비 상세 현황 (data.go.kr 15051055, 공공누리 1유형)"
    with tempfile.TemporaryDirectory() as tmp:
        path = args.output or Path(tmp) / "trends.sqlite"
        trends.write_sqlite(rows, path, years=sorted(frames), source=source)
        summary = {"years": sorted(frames), "rows": len(rows), "bytes": path.stat().st_size}
        if not args.dry_run:
            from purchase_price.storage.r2_serving_index import R2ServingIndexStore
            from purchase_price.storage.r2_state import R2OperationalStateStore

            settings = get_settings()
            ref = R2ServingIndexStore.from_settings(settings, prefix=trends.TRENDS_PREFIX, schema=trends.TRENDS_SCHEMA).put_sqlite(path)
            state = R2OperationalStateStore.from_settings(settings)
            current = state.read_json(trends.TRENDS_STATE_NAME)
            if not current or current.get("key") != ref.key:
                state.write_json(trends.TRENDS_STATE_NAME, {
                    "key": ref.key, "sha256": ref.sha256, "years": sorted(frames), "rows": len(rows),
                    "previous": {"key": current["key"], "sha256": current["sha256"]} if current else None,
                })
            summary["published"] = ref.key
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
