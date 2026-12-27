"""Read-only named-model trace snapshot with the shared market price contract."""

from __future__ import annotations

import re
import sqlite3
import zlib
from collections import Counter
from contextlib import closing, contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from purchase_price.services import equipment_radar as radar
from purchase_price.services import price_metrics
from purchase_price.services.price_entry_check import unit_text
from purchase_price.ui import result_summary

SCHEMA = 'model-trace-sqlite-v1'
PREFIX = 'derived/v1/model-trace'
STATE_NAME = 'model-trace-current'
MODEL_LIMIT = 50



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


def trades(path, item_code, model_key) -> list[dict]:
    with _database(path) as db:
        return [dict(row, unit=unit_text(row['unit'])) for row in db.execute(_JOINED + '''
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


def spec_files(path, notice_no) -> list[dict]:
    """그 공고의 규격서 파일 목록(글은 싣지 않는다). 옛 자료에 spec_docs 표가 없으면 빈 목록."""
    if not notice_no:
        return []
    with _database(path) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'spec_docs'").fetchone():
            return []
        return [dict(row) for row in db.execute('''
            SELECT rowid AS doc_id, seq, name, status, chars, url, text IS NOT NULL AS has_text
            FROM spec_docs WHERE notice_no = ? ORDER BY seq IS NULL, seq, name, rowid
        ''', (notice_no,))]


def spec_text(path, doc_id) -> str | None:
    """고른 파일 하나의 글만 푼다."""
    with _database(path) as db:
        row = db.execute('SELECT text FROM spec_docs WHERE rowid = ?', (doc_id,)).fetchone()
    return zlib.decompress(row[0]).decode('utf-8', errors='replace') if row and row[0] else None


def data_as_of(path) -> str | None:
    with _database(path) as db:
        row = db.execute("SELECT value FROM meta WHERE key = 'data_as_of'").fetchone()
        return row[0] if row else None


def market_summary(rows, *, today: date | None = None):
    """가격 조사와 같은 기간 자동 선택 및 같은 제품·단위 단가 집계."""
    priced = []
    for row in rows:
        if row.get('unit_price') is None:
            continue
        priced.append(price_metrics.PriceTrade.from_mapping(dict(
            record_id=row.get('source_record_id') or row.get('id'),
            unit_price=row['unit_price'], unit=row.get('unit'),
            quantity=row.get('quantity'), total_amount=row.get('total_amount'),
            trade_date=row.get('date'), institution=row.get('institution'), supplier=row.get('supplier'),
        )))
    valid = [trade for trade in priced if trade.entry_error_reason is None]
    period = result_summary.choose_period(
        [trade.trade_date for trade in valid], requested=None, user_chose=False,
        today=today or datetime.now(ZoneInfo("Asia/Seoul")).date(),
    )
    preferred = price_metrics.main_unit(valid)
    return price_metrics.summarize_same_model(priced, cutoff=period.cutoff, preferred_unit=preferred), period


def top_winners(rows, n=5) -> list[tuple[str, int]]:
    notices = {}
    for row in rows:
        if row.get('notice_no') and row.get('winner'):
            notices.setdefault(row['notice_no'], row['winner'])
    return Counter(notices.values()).most_common(n)


ONE_MARKET_PRICE_V1 = True
SPEC_DOCS_V1 = True

MACHINE_UNITS_V1 = True
