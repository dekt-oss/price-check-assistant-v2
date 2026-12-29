"""Small read-only bid detail snapshot and single-notice bidder lookup."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path

from purchase_price.services import equipment_radar as radar
from purchase_price.services.g2b_market_sources import G2BAwardResearchClient

SCHEMA = 'bid-detail-sqlite-v1'
PREFIX = 'derived/v1/bid-detail'
STATE_NAME = 'bid-detail-current'
BID_DETAIL_V1 = True
_COLUMNS = ('notice_no', 'rank', 'company', 'amount', 'rate', 'remark', 'lot')
_ORDER = 'rank IS NULL, rank, amount IS NULL, amount, company'


@contextmanager
def _database(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        if dict(db.execute('SELECT key, value FROM meta')).get('schema') != SCHEMA:
            raise ValueError('Invalid bid detail schema')
        yield db


def build(ledger: Path, output: Path) -> dict:
    """Copy only public bidder columns and unique specification attachments atomically."""
    if ledger.resolve() == output.resolve() or (output.exists() and os.path.samefile(ledger, output)):
        raise ValueError('Output must differ from ledger')
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=output.name + '.', suffix='.tmp', dir=output.parent)
    os.close(fd)
    tmp = Path(name)
    try:
        with closing(sqlite3.connect(ledger.resolve().as_uri() + '?mode=ro', uri=True)) as source, closing(sqlite3.connect(tmp)) as db:
            meta = dict(source.execute('SELECT key, value FROM meta'))
            if meta.get('schema') != 'unified-ledger-sqlite-v1':
                raise ValueError('Invalid ledger schema')
            db.executescript('''
                CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE bidders(notice_no TEXT, rank INTEGER, company TEXT, amount INTEGER,
                                     rate REAL, remark TEXT, lot TEXT);
                CREATE INDEX bidders_notice ON bidders(notice_no);
                CREATE TABLE specs(notice_no TEXT, seq INTEGER, name TEXT, url TEXT);
                CREATE INDEX specs_notice ON specs(notice_no);
            ''')
            db.executemany('INSERT INTO bidders VALUES (?,?,?,?,?,?,?)', source.execute(
                'SELECT notice_no, rank, company, amount, rate, remark, lot FROM bidders'))
            seen = set()
            for no, seq, name, url in source.execute('''
                SELECT notice_no, seq, name, url FROM spec_docs
                WHERE role = '규격서' AND url IS NOT NULL AND trim(url) != ''
                ORDER BY notice_no, seq, id
            '''):
                if (no, url) in seen:
                    continue
                seen.add((no, url))
                name = re.sub(r'^\d{2}_[^_]+-\d{2}_\d+_', '', (name or '').split('::', 1)[0])
                db.execute('INSERT INTO specs VALUES (?,?,?,?)', (no, seq, name, url))
            result = dict(schema=SCHEMA, data_as_of=meta.get('data_as_of', ''))
            for table, key in (('bidders', 'bidder_notices'), ('specs', 'spec_notices')):
                result[key] = db.execute(f'SELECT count(DISTINCT notice_no) FROM {table}').fetchone()[0]
            db.executemany('INSERT INTO meta VALUES (?,?)', [(k, str(v)) for k, v in result.items()])
            db.commit()
            if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Bid detail integrity check failed')
        os.replace(tmp, output)
        return result
    finally:
        tmp.unlink(missing_ok=True)


def download_current(settings, cache_dir):
    return radar.download_current(settings, cache_dir, state_name=STATE_NAME, prefix=PREFIX,
                                  schema=SCHEMA, stem='bid-detail')


def spec_counts(path, notice_nos) -> dict[str, tuple[int, str]]:
    with _database(path) as db:
        return {row['notice_no']: (row['n'], row['first_url']) for row in db.execute('''
            SELECT notice_no, count(*) AS n,
                   (SELECT url FROM specs s WHERE s.notice_no = specs.notice_no ORDER BY seq, url LIMIT 1) AS first_url
            FROM specs WHERE notice_no IN (SELECT value FROM json_each(?)) GROUP BY notice_no
        ''', (json.dumps(list(notice_nos)),))}


def detail(path, notice_no) -> tuple[list[dict], list[dict]]:
    with _database(path) as db:
        return ([dict(r) for r in db.execute(f'SELECT * FROM bidders WHERE notice_no = ? ORDER BY {_ORDER}', (notice_no,))],
                [dict(r) for r in db.execute('SELECT * FROM specs WHERE notice_no = ? ORDER BY seq, url', (notice_no,))])


def bidder_rows(notice_no: str, bids: list) -> list[tuple]:
    """Keep the latest rebid and public fields, using the ledger's numeric conversion."""
    def numeric(value):
        try:
            return float(value) if value not in (None, '') else None
        except (TypeError, ValueError):
            return None

    def integer(value):
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    bids = [i for i in bids if isinstance(i, dict)]
    last = max((integer(i.get('rbidNo')) for i in bids), default=0)
    return [(
        notice_no, int(str(i.get('opengRank') or '').strip()) if str(i.get('opengRank') or '').strip().isdigit() else None,
        i.get('prcbdrNm'), int(numeric(i.get('bidprcAmt')) or 0) or None, numeric(i.get('bidprcrt')),
        i.get('rmrk'), i.get('bidClsfcNo'),
    ) for i in bids if integer(i.get('rbidNo')) == last]


def live_bidders(service_key, notice_no, notice_order) -> list[dict]:
    """Fetch all pages of one notice; incomplete results raise rather than look empty."""

    client = G2BAwardResearchClient(service_key, timeout_seconds=15, max_retries=0)
    items = []
    for page_no in range(1, 11):
        page = client._page('getOpengResultListInfoOpengCompt', bidNtceNo=notice_no,
                            bidNtceOrd=str(notice_order or 0).zfill(3), pageNo=page_no, numOfRows=100)
        items.extend(page.items)
        if page.total_count is None or page.total_count < 0:
            raise ValueError('Missing bidder count')
        if page.total_count > 1000:
            raise ValueError('Bidder page limit exceeded')
        if len(items) >= page.total_count:
            rows = [dict(zip(_COLUMNS, r, strict=True)) for r in bidder_rows(notice_no, items)]
            return sorted(rows, key=lambda r: (r['rank'] is None, r['rank'], r['amount'] is None,
                                               r['amount'], r['company'] or ''))
        if not page.items:
            raise ValueError('Incomplete bidder pages')
    raise ValueError('Bidder page limit exceeded')
