"""Re-publish the current R2 search index in another compression and point the app at it.

Plan docs/plans/2026-12-02-zstd-index-compression.md (3.7): switches an index between gzip and
zstd without re-running its collector, and switches it back the same way. The current object is
downloaded and hash-verified, the same uncompressed file is uploaded in the target format (an
object with the same hash and format is reused, not uploaded again), and the pointer is copied with
only ``key``, ``stored_bytes`` and ``previous_key`` changed (plus ``recompressed_at``). The SHA-256 and every
other pointer field stay as they were, so the app sees the same index in a different wrapper.

Run it only while the index's publisher workflow is idle: the pointer is re-read right before it is
written, but a publisher writing in the milliseconds between that read and this write would be
overwritten (Codex review 2026-12-02; no shared lock with the publishers). The write is read back.

    python -m purchase_price.scripts.recompress_r2_index --index track-b --to zstd --dry-run
"""

from __future__ import annotations

import argparse
import json
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from purchase_price.config import Settings
from purchase_price.storage.streaming_gzip import COMPRESSIONS, compression_for_key


@dataclass(frozen=True)
class IndexTarget:
    pointer_state: str
    store: Callable[[Settings], Any]
    ref_type: Callable[..., Any]


def _targets() -> dict[str, IndexTarget]:
    from purchase_price.services.mfds_item_status_index import (
        MFDS_ITEM_STATUS_PREFIX,
        MFDS_ITEM_STATUS_SCHEMA,
    )
    from purchase_price.services.track_b_pipeline_state import SERVING_INDEX_STATE_NAME
    from purchase_price.storage.r2_mfds_identity_index import (
        MfdsIdentityIndexRef,
        R2MfdsIdentityIndexStore,
    )
    from purchase_price.storage.r2_serving_index import R2ServingIndexRef, R2ServingIndexStore

    return {
        "track-b": IndexTarget(SERVING_INDEX_STATE_NAME, R2ServingIndexStore.from_settings, R2ServingIndexRef),
        "mfds-identity": IndexTarget(
            "mfds-identity-index-pointer", R2MfdsIdentityIndexStore.from_settings, MfdsIdentityIndexRef
        ),
        "mfds-item-status": IndexTarget(
            "mfds-item-status-index-pointer",
            lambda settings: R2MfdsIdentityIndexStore.from_settings(
                settings, prefix=MFDS_ITEM_STATUS_PREFIX, schema=MFDS_ITEM_STATUS_SCHEMA
            ),
            MfdsIdentityIndexRef,
        ),
    }


def switched_pointer(pointer: Mapping[str, Any], new_ref: Any, now: datetime) -> dict[str, Any]:
    """The same pointer with only the object it names changed (pure; unit-tested)."""

    if str(new_ref.sha256) != str(pointer.get("sha256")):
        raise ValueError("re-compressed index hash differs from the pointer's hash")
    updated = dict(pointer)
    updated["key"] = new_ref.key
    updated["stored_bytes"] = new_ref.stored_bytes
    updated["previous_key"] = pointer.get("key")
    # updated_at stays: the screen shows it as when the data changed, and the data did not.
    updated["recompressed_at"] = now.astimezone(UTC).isoformat()
    return updated


def recompress(
    index: str,
    to: str,
    *,
    dry_run: bool,
    settings: Settings | None = None,
    state_store: Any = None,
    artifact_store: Any = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    if to not in COMPRESSIONS:
        raise ValueError(f"--to must be one of {COMPRESSIONS}")
    target = _targets()[index]
    settings = settings or Settings()
    if state_store is None:
        from purchase_price.storage.r2_state import R2OperationalStateStore

        state_store = R2OperationalStateStore.from_settings(settings)
    pointer = state_store.read_json(target.pointer_state)
    if not pointer or not pointer.get("key") or not pointer.get("sha256"):
        raise RuntimeError(f"{index}: no usable pointer at {target.pointer_state}")
    current = compression_for_key(str(pointer["key"]))
    report: dict[str, Any] = {
        "index": index,
        "from": current,
        "to": to,
        "key": pointer["key"],
        "sha256": pointer["sha256"],
        "stored_bytes": pointer.get("stored_bytes"),
    }
    if current == to:
        return {**report, "action": "already"}
    if dry_run:
        return {**report, "action": "dry-run"}

    store = artifact_store or target.store(settings)
    ref = target.ref_type(
        key=str(pointer["key"]),
        sha256=str(pointer["sha256"]),
        stored_bytes=int(pointer.get("stored_bytes") or 0),
        uncompressed_bytes=int(pointer.get("uncompressed_bytes") or 0),
    )
    with tempfile.TemporaryDirectory(prefix="recompress-r2-index-") as folder:
        local = Path(folder) / "index.sqlite"
        store.download_sqlite(ref, local)  # verifies the hash
        new_ref = store.put_sqlite(local, compression=to)
    # Re-read right before writing: a publisher that ran meanwhile owns the pointer now.
    latest = state_store.read_json(target.pointer_state) or {}
    if latest.get("key") != pointer["key"]:
        return {**report, "action": "skipped: pointer changed while re-compressing", "new_key": new_ref.key}
    state_store.write_json(target.pointer_state, switched_pointer(pointer, new_ref, now or datetime.now(UTC)))
    written = (state_store.read_json(target.pointer_state) or {}).get("key")
    action = "switched" if written == new_ref.key else f"check: pointer now names {written}"
    return {**report, "action": action, "new_key": new_ref.key, "new_stored_bytes": new_ref.stored_bytes}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--index", required=True, choices=("track-b", "mfds-identity", "mfds-item-status"))
    parser.add_argument("--to", required=True, choices=COMPRESSIONS)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    print(json.dumps(recompress(args.index, args.to, dry_run=args.dry_run), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
