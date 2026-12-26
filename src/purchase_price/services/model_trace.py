"""Read-only model trace snapshot. Estimated series never enter named-model prices."""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from contextlib import closing, contextmanager
from pathlib import Path
from statistics import median
from typing import Any

from purchase_price.services import equipment_radar as radar

SCHEMA = 'model-trace-sqlite-v1'
PREFIX = 'derived/v1/model-trace'
STATE_NAME = 'model-trace-current'
MODEL_LIMIT = 50
_PACK = re.compile(r'상자|박스|box|bx|갑|팩|pack|pg|case|봉지|팔렛|포$|병$|키트|kit', re.I)


def download_current(settings: Any, cache_dir: Path):
    return radar.download_current(settings, cache_dir, state_name=STATE_NAME, prefix=PREFIX,
                                  schema=SCHEMA, stem='model-trace')


@contextmanager
def _database(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        meta = dict(db.execute('SELECT key, value FROM meta').fetchall())
        if meta.get('schema') != SCHEMA:
            raise ValueError(f'not a {SCHEMA} snapshot: {meta.get("schema")}')
        yield db


def _key(query: str) -> str:
    return re.sub('[^0-9a-z가-힣]', '', query.lower())


def find_models(path, query: str) -> list[dict]:
    key = _key(query)
    if len(key) < 2:
        return []
    with _database(path) as db:
        return [dict(row) for row in db.execute('''
            SELECT model_key, model, maker, item, item_code, kind,
                   COUNT(*) AS trades, COUNT(unit_price) AS priced
            FROM trades WHERE basis = 'named' AND instr(model_key, ?) > 0
            GROUP BY item_code, model_key
            ORDER BY model_key = ? DESC, trades DESC, item_code, model_key LIMIT ?
        ''', (key, key, MODEL_LIMIT))]


_JOINED = '''SELECT t.*, n.url, n.spec_urls, n.budget, n.award_amount, n.winner,
                   n.participants, n.posted, n.award_date
            FROM trades t LEFT JOIN notices n ON n.notice_no = t.notice_no'''


def find_series(path, query: str) -> list[dict]:
    key = _key(query)
    if not key:
        return []
    with _database(path) as db:
        return [dict(row) for row in db.execute(_JOINED + '''
            WHERE t.basis = 'estimated' AND t.model_key != '' AND
              (t.model_key = ? OR (length(t.model_key) >= 3 AND
               ((length(?) >= 2 AND instr(t.model_key, ?) > 0) OR instr(?, t.model_key) > 0)))
            ORDER BY t.date DESC, t.id
        ''', (key, key, key, key))]


def trades(path, item_code, model_key) -> list[dict]:
    with _database(path) as db:
        return [dict(row) for row in db.execute(_JOINED + '''
            WHERE t.basis = 'named' AND t.item_code IS ? AND t.model_key = ?
            ORDER BY t.date DESC, t.id
        ''', (item_code, model_key))]


def detail(path, notice_no) -> tuple[dict | None, list[dict]]:
    if not notice_no:
        return None, []
    with _database(path) as db:
        notice = db.execute('SELECT * FROM notices WHERE notice_no = ?', (notice_no,)).fetchone()
        bidders = [dict(row) for row in db.execute('''
            SELECT * FROM bidders WHERE notice_no = ?
            ORDER BY rank IS NULL, rank, amount IS NULL, amount, company
        ''', (notice_no,))]
        return dict(notice) if notice else None, bidders


def data_as_of(path) -> str | None:
    with _database(path) as db:
        row = db.execute("SELECT value FROM meta WHERE key = 'data_as_of'").fetchone()
        return row[0] if row else None


def is_pack(row) -> bool:
    return bool(_PACK.search(row.get('unit') or ''))


def price_summaries(rows) -> dict[str, dict]:
    """Single units and boxes never share a range; numeric unit codes (034 …) join neither."""
    known = [r for r in rows if not re.fullmatch(r'[\d,]{2,}', (r.get('unit') or '').strip())]
    return {'single': price_summary([r for r in known if not is_pack(r)]),
            'pack': price_summary([r for r in known if is_pack(r)])}


def price_summary(rows) -> dict:
    contracts = {}
    for row in rows:
        if row.get('basis', 'named') == 'named' and row.get('unit_price') is not None:
            contracts.setdefault(row.get('contract_no'), row['unit_price'])
    amounts = list(contracts.values())
    enough = len(amounts) >= 3
    return dict(count=len(amounts), low=min(amounts) if enough else None,
                median=median(amounts) if enough else None, high=max(amounts) if enough else None)


def top_winners(rows, n=5) -> list[tuple[str, int]]:
    notices = {}
    for row in rows:
        if row.get('notice_no') and row.get('winner'):
            notices.setdefault(row['notice_no'], row['winner'])
    return Counter(notices.values()).most_common(n)
