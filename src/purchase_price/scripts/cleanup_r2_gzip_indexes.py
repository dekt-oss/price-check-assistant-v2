"""Delete the gzip copies of the R2 search indexes once every index has moved to zstd.

Plan docs/plans/2026-12-02-zstd-index-compression.md (4, 11): the gzip objects stay for a week as the
way back, then go (owner, 2026-12-03: "gzip 객체는 일주일 뒤에 지워줘"). A ``.sqlite.gz`` object
under an index prefix is deleted only when every index pointer names a ``.zst`` object (a rollback to
gzip stops the whole run) and no pointer names that object. Without ``--apply`` it only lists them.
The window keeps the scheduled workflow from doing anything outside 2026-12-09..2026-12-31.

    python -m purchase_price.scripts.cleanup_r2_gzip_indexes --not-before 2026-12-09 --not-after 2026-12-31
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, date, datetime
from typing import Any

from purchase_price.config import Settings
from purchase_price.scripts.recompress_r2_index import _targets


def plan_cleanup(pointers: dict[str, dict[str, Any]], listed: dict[str, list[tuple[str, int]]]) -> dict[str, Any]:
    """Which gzip objects may go (pure; unit-tested). ``listed`` is index -> [(key, bytes)]."""

    not_zstd = [name for name, pointer in pointers.items() if not str(pointer.get("key") or "").endswith(".zst")]
    if not_zstd:
        return {"action": "stop: not every index is on zstd", "indexes": not_zstd, "delete": []}
    named = {str(pointer.get("key")) for pointer in pointers.values()}
    delete = [
        {"index": name, "key": key, "bytes": size}
        for name, objects in listed.items()
        for key, size in objects
        if key.endswith(".sqlite.gz") and key not in named
    ]
    return {"action": "delete", "delete": delete, "bytes": sum(item["bytes"] for item in delete)}


def _list(store: Any) -> list[tuple[str, int]]:
    paginator = store._client.get_paginator("list_objects_v2")
    objects: list[tuple[str, int]] = []
    for page in paginator.paginate(Bucket=store.bucket, Prefix=f"{store.prefix}/"):
        objects += [(item["Key"], int(item.get("Size") or 0)) for item in page.get("Contents") or ()]
    return objects


def run(*, apply: bool, today: date, not_before: date | None, not_after: date | None) -> dict[str, Any]:
    if (not_before and today < not_before) or (not_after and today > not_after):
        return {"action": f"skip: {today} is outside the cleanup window", "delete": []}
    from purchase_price.storage.r2_state import R2OperationalStateStore

    settings = Settings()
    states = R2OperationalStateStore.from_settings(settings)
    targets = _targets()
    stores = {name: target.store(settings) for name, target in targets.items()}
    pointers = {name: states.read_json(target.pointer_state) or {} for name, target in targets.items()}
    report = plan_cleanup(pointers, {name: _list(store) for name, store in stores.items()})
    if apply and report["action"] == "delete":
        # Re-read the pointers: a publisher may have moved one while the prefixes were listed.
        latest = {name: states.read_json(target.pointer_state) or {} for name, target in targets.items()}
        still = plan_cleanup(latest, {item["index"]: [] for item in report["delete"]})
        if still["action"] != "delete":
            return {**still, "listed": report["delete"]}
        named = {str(pointer.get("key")) for pointer in latest.values()}
        deleted = 0
        for item in report["delete"]:
            if item["key"] in named:
                continue
            stores[item["index"]].delete(item["key"])  # refuses keys outside the index prefix
            deleted += 1
        report["deleted"] = deleted
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="delete; without it the objects are only listed")
    parser.add_argument("--not-before", type=date.fromisoformat)
    parser.add_argument("--not-after", type=date.fromisoformat)
    args = parser.parse_args(argv)
    report = run(
        apply=args.apply,
        today=datetime.now(UTC).date(),
        not_before=args.not_before,
        not_after=args.not_after,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
