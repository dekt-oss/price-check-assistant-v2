"""One row per traded model in the Track B serving SQLite, for "did you mean" model suggestions.

Plan docs/plans/2026-12-03-similar-models-and-category-fallback.md (3.1). Listing the distinct
models from the 3.7 M trade lines takes minutes, far too slow for a search, so the serving-index
publisher builds this small table and the app only reads it. ``trades`` is a reference count (all
change orders, every maker); prices are deliberately not stored: one normalized model name can be
two makers' products, and only the graded price lookup may say which trades are the same product.
"""

from __future__ import annotations

import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MODEL_STATS_TABLE = "track_b_model_stats"
MODEL_STATS_META = "track_b_model_stats_meta"
# v2: only the latest change order of a line (v1 also counted older orders of cancelled lines).
MODEL_STATS_VERSION = "track-b-model-stats-v2"
_MAKER_KEY = re.compile(r"[^0-9a-z가-힣]+")
# The full rebuild reads every line (minutes on a CI runner); suggestions only show reference counts,
# so the table is rebuilt once the trade rows moved by more than 1% and used while within 1%.
REBUILD_DRIFT = 0.01


def within_drift(built_rows: int | None, trade_rows: int | None) -> bool:
    if built_rows is None or trade_rows is None:
        return built_rows is not None and trade_rows is None
    return abs(int(built_rows) - int(trade_rows)) <= int(trade_rows) * REBUILD_DRIFT


@dataclass(frozen=True)
class ModelStat:
    model_key: str
    model_name: str
    trades: int
    main_maker: str
    makers: int
    detail_code: str
    product_class: str
    code_share: float


def _table_exists(connection: Any, name: str) -> bool:
    return (
        connection.exec_driver_sql(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
        ).first()
        is not None
    )


def _built_rows(connection: Any) -> int | None:
    """Trade rows the table was built from; None when missing or built by another version."""

    if not _table_exists(connection, MODEL_STATS_META):
        return None
    meta = dict(connection.exec_driver_sql(f"SELECT key, value FROM {MODEL_STATS_META}").fetchall())
    if meta.get("version") != MODEL_STATS_VERSION or "trade_rows" not in meta:
        return None
    return int(meta["trade_rows"])


def build_rows(groups: Any) -> list[ModelStat]:
    """``groups``: (model_key, model_name, manufacturer, detail_code, product_class, count) rows (pure)."""

    names: dict[str, Counter[str]] = defaultdict(Counter)
    makers: dict[str, Counter[str]] = defaultdict(Counter)
    maker_names: dict[str, str] = {}
    codes: dict[str, Counter[tuple[str, str]]] = defaultdict(Counter)
    for key, name, maker, code, product_class, count in groups:
        if not key:
            continue
        names[key][str(name or key)] += count
        maker_key = _MAKER_KEY.sub("", str(maker or "").casefold())
        if maker_key:
            makers[key][maker_key] += count
            maker_names.setdefault(maker_key, str(maker).strip())
        codes[key][(str(code or ""), str(product_class or ""))] += count
    stats = []
    for key, name_counts in names.items():
        total = sum(name_counts.values())
        (code, product_class), code_count = codes[key].most_common(1)[0]
        top_maker = makers[key].most_common(1)[0][0] if makers[key] else ""
        stats.append(
            ModelStat(
                model_key=key,
                model_name=name_counts.most_common(1)[0][0],
                trades=total,
                main_maker=maker_names.get(top_maker, ""),
                makers=len(makers[key]),
                detail_code=code,
                product_class=product_class,
                code_share=round(code_count / total, 3),
            )
        )
    return stats


def ensure_model_stats(connection: Any, *, trade_rows: int) -> dict[str, Any]:
    """(Re)build the table when it is missing, from another version, or >1% of trade rows behind.

    ``built`` tells the publisher the file changed and must be published even without new rows.
    """

    if _table_exists(connection, MODEL_STATS_TABLE) and within_drift(_built_rows(connection), trade_rows):
        count = connection.exec_driver_sql(f"SELECT COUNT(*) FROM {MODEL_STATS_TABLE}").scalar()
        return {"version": MODEL_STATS_VERSION, "built": False, "models": int(count or 0)}
    groups = connection.exec_driver_sql(
        "SELECT model_key, model_name, manufacturer, detail_code, product_class, COUNT(*) "
        "FROM track_b_delivery_lines AS l "
        "WHERE model_key IS NOT NULL AND length(model_key) >= 2 AND unit_price > 0 "
        "AND identity_conflict = 0 AND (quantity IS NULL OR quantity != 0) "
        # Only the latest change order of a line, like the price lookup: an older positive order
        # of a line cancelled later (00: +1, 01: 0) is no trade (Codex review 2026-12-03).
        "AND NOT EXISTS (SELECT 1 FROM track_b_delivery_lines AS n "
        "WHERE n.delivery_request_number = l.delivery_request_number "
        "AND n.product_sequence = l.product_sequence AND n.change_order_number > l.change_order_number) "
        "GROUP BY 1, 2, 3, 4, 5"
    ).fetchall()
    stats = build_rows(groups)
    connection.exec_driver_sql(f"DROP TABLE IF EXISTS {MODEL_STATS_TABLE}")
    connection.exec_driver_sql(
        f"CREATE TABLE {MODEL_STATS_TABLE} (model_key TEXT PRIMARY KEY, model_name TEXT NOT NULL, "
        "trades INTEGER NOT NULL, main_maker TEXT, makers INTEGER NOT NULL, detail_code TEXT, "
        "product_class TEXT, code_share REAL NOT NULL)"
    )
    connection.exec_driver_sql(
        f"INSERT INTO {MODEL_STATS_TABLE} VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (s.model_key, s.model_name, s.trades, s.main_maker, s.makers, s.detail_code, s.product_class, s.code_share)
            for s in stats
        ],
    )
    connection.exec_driver_sql(
        f"CREATE TABLE IF NOT EXISTS {MODEL_STATS_META} (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    )
    connection.exec_driver_sql(
        f"INSERT OR REPLACE INTO {MODEL_STATS_META} VALUES ('trade_rows', ?), ('version', ?)",
        (str(trade_rows), MODEL_STATS_VERSION),
    )
    return {"version": MODEL_STATS_VERSION, "built": True, "models": len(stats)}


def read_model_stats(path: Path, *, expected_rows: int | None) -> list[ModelStat] | None:
    """The table, or None when this file has none or it was built for other trade rows."""

    connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    try:
        if not connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (MODEL_STATS_TABLE,)
        ).fetchone():
            return None
        meta = dict(connection.execute(f"SELECT key, value FROM {MODEL_STATS_META}").fetchall())
        if meta.get("version") != MODEL_STATS_VERSION:
            return None  # built by another version of the rules: wait for the next publish
        built_rows = int(meta["trade_rows"]) if str(meta.get("trade_rows") or "").isdigit() else None
        if built_rows is None or not within_drift(built_rows, expected_rows):
            return None
        return [ModelStat(*row) for row in connection.execute(f"SELECT * FROM {MODEL_STATS_TABLE}")]
    except sqlite3.Error:
        return None
    finally:
        connection.close()
