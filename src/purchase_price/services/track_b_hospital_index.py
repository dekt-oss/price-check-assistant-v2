"""Small SQLite copy of the Track B serving index: only hospital medical-device (42) delivery lines.

The equipment-trend screen (pages/22_주요장비_Radar.py) needs a few hundred hospital delivery lines and the
per-model trade counts, but the full index is 717 MB compressed. The publisher (sync_g2b_track_b_r2_index)
builds this copy after every main-index publish and the screen downloads it instead. Table and column names
equal the original, so purchase_deliveries / track_b_model_stats read it unchanged (docs/metrics/price.md 9절).

Runs in the collection job, which has no pandas or streamlit: import neither here.
"""

from __future__ import annotations

import sqlite3
import tempfile
from collections.abc import Mapping
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from purchase_price.services import equipment_radar, purchase_notices
from purchase_price.services.track_b_model_stats import MODEL_STATS_META, MODEL_STATS_TABLE

HOSPITAL_INDEX_STATE_NAME = "track-b-hospital-index-current"
HOSPITAL_INDEX_PREFIX = "derived/v1/track-b-hospital"
HOSPITAL_INDEX_SCHEMA = "track-b-hospital-sqlite-v1"
POINTER_SCHEMA = "track-b-hospital-index-pointer-v1"
# Bump when the copied rows or columns change: the next publisher run then uploads a new copy.
HOSPITAL_INDEX_VERSION = "track-b-hospital-index-v2"
CACHE_DIR = Path(tempfile.gettempdir()) / "price-check-equipment-radar"

_TABLE = "track_b_delivery_lines"
# Exactly what purchase_deliveries._QUERY / _CODE_QUERY read and filter on.
_COLUMNS = (
    "transaction_date", "demand_institution", "product_class", "manufacturer", "model_name",
    "unit_price", "quantity", "unit", "supplier", "business_name",
    "delivery_request_number", "product_sequence", "change_order_number", "detail_code", "identity_conflict",
)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _order_key(row: tuple[Any, ...]) -> tuple[str, str] | None:
    """Same order key as purchase_deliveries._latest_lines (its _clean); None when both parts are empty."""

    key = (" ".join(str(row[10] or "").split()), " ".join(str(row[11] or "").split()))
    return key if key[0] or key[1] else None


def build(source: Path, destination: Path) -> dict[str, int]:
    """Write the copy of ``source`` to ``destination``. Same source, same content (rows are sorted)."""

    destination.unlink(missing_ok=True)
    with closing(sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)) as src, closing(
        sqlite3.connect(destination)
    ) as dst:
        types = {row[1]: row[2] for row in src.execute(f"PRAGMA table_info({_TABLE})")}
        dst.execute(f"CREATE TABLE {_TABLE} ({', '.join(f'{c} {types[c]}'.strip() for c in _COLUMNS)})")
        # All periods, conflicts and cancelled / changed orders stay: the readers decide (latest order wins).
        # An order is copied whole when any of its lines names a hospital, so a newest change order with an
        # empty or non-hospital institution still hides the older ones exactly like in the full index.
        rows = src.execute(
            f"SELECT {', '.join(_COLUMNS)} FROM {_TABLE} WHERE detail_code>='42' AND detail_code<'43'"
        ).fetchall()
        keys = [_order_key(row) for row in rows]
        hospital_orders = {
            key for row, key in zip(rows, keys) if key and purchase_notices.is_hospital(str(row[1] or ""))
        }
        lines = [
            row
            for row, key in zip(rows, keys)
            if (key in hospital_orders if key else purchase_notices.is_hospital(str(row[1] or "")))
        ]
        lines.sort(key=lambda row: tuple("" if value is None else str(value) for value in row))
        dst.executemany(f"INSERT INTO {_TABLE} VALUES ({', '.join('?' for _ in _COLUMNS)})", lines)
        dst.execute(f"CREATE INDEX track_b_hospital_detail_code ON {_TABLE} (detail_code)")
        models = 0
        for table, order in ((MODEL_STATS_TABLE, "model_key"), (MODEL_STATS_META, "key")):
            found = src.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
            if found is None:  # an index older than the model table: the copy has none either
                continue
            dst.execute(found[0])
            rows = src.execute(f"SELECT * FROM {table} ORDER BY {order}").fetchall()
            if rows:
                dst.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' for _ in rows[0])})", rows)
            if table == MODEL_STATS_TABLE:
                models = len(rows)
        dst.commit()
    return {"rows": len(lines), "models": models}


def publish(
    *,
    state_store: Any,
    artifact_store: Any,
    source_db: Path,
    source_sha256: str,
    data_as_of: str | None,
) -> dict[str, Any]:
    """Upload a copy of ``source_db`` unless the pointer already names one made from ``source_sha256``.

    The previous copy is deleted only after the new pointer is written. ``data_as_of`` alone changing
    only rewrites the pointer.
    """

    pointer = state_store.read_json(HOSPITAL_INDEX_STATE_NAME)
    current = (
        isinstance(pointer, Mapping)
        and pointer.get("schema") == POINTER_SCHEMA
        and pointer.get("source_sha256") == source_sha256
        and pointer.get("format_version") == HOSPITAL_INDEX_VERSION
    )
    if current:
        if pointer.get("data_as_of") != data_as_of:
            state_store.write_json(
                HOSPITAL_INDEX_STATE_NAME, {**pointer, "data_as_of": data_as_of, "updated_at": _now()}
            )
            return {"status": "POINTER_REFRESHED"}
        return {"status": "UNCHANGED"}

    with tempfile.TemporaryDirectory(prefix="track-b-hospital-") as temp_dir:
        copy = Path(temp_dir) / "track-b-hospital.sqlite"
        counts = build(source_db, copy)
        ref = artifact_store.put_sqlite(copy)
    state_store.write_json(
        HOSPITAL_INDEX_STATE_NAME,
        {
            "schema": POINTER_SCHEMA,
            "key": ref.key,
            "sha256": ref.sha256,
            "stored_bytes": ref.stored_bytes,
            "uncompressed_bytes": ref.uncompressed_bytes,
            "source_sha256": source_sha256,
            "format_version": HOSPITAL_INDEX_VERSION,
            "data_as_of": data_as_of,
            "updated_at": _now(),
            **counts,
        },
    )
    result: dict[str, Any] = {"status": "PUBLISHED", "index_key": ref.key, "stored_bytes": ref.stored_bytes, **counts}
    previous_key = pointer.get("key") if isinstance(pointer, Mapping) else None
    if previous_key and previous_key != ref.key:
        try:
            artifact_store.delete(str(previous_key))
        except Exception as error:  # noqa: BLE001 - the new pointer is live; a stale copy is only wasted space
            result["cleanup_error"] = type(error).__name__  # type name only: messages may carry addresses
    return result


def hospital_snapshot(settings: Any, cache_dir: Path = CACHE_DIR) -> tuple[Path | None, dict[str, Any] | None]:
    """Local path and pointer of the hospital copy. Storage errors are raised, never turned into "no data"."""

    found = equipment_radar.download_current(
        settings,
        cache_dir,
        state_name=HOSPITAL_INDEX_STATE_NAME,
        prefix=HOSPITAL_INDEX_PREFIX,
        schema=HOSPITAL_INDEX_SCHEMA,
        stem="track-b-hospital",
    )
    if found is not None:
        return found
    # shortcut: reads the full 717 MB index while no copy is published yet; delete this fallback once the
    # publisher has run once in production (the screen's 10-minute cache then switches to the copy).
    from purchase_price.services import track_b_r2_quote_index

    return track_b_r2_quote_index._local_index_snapshot(settings)
