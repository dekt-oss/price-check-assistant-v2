"""Bid detail snapshots and offline single-notice lookup contracts."""

import sqlite3
from types import SimpleNamespace

import pytest

from purchase_price.services import bid_detail as service


def _ledger(path):
    with sqlite3.connect(path) as db:
        db.executescript('''
            CREATE TABLE meta(key TEXT, value TEXT);
            INSERT INTO meta VALUES ('schema', 'unified-ledger-sqlite-v1'), ('data_as_of', '2026-12-23');
            CREATE TABLE bidders(notice_no TEXT, rank INTEGER, company TEXT, amount INTEGER,
                                 rate REAL, remark TEXT, lot TEXT);
            INSERT INTO bidders VALUES ('R1', NULL, '가상A', NULL, NULL, '', NULL),
                                       ('R1', 2, '가상B', 200, 90, '', '1'),
                                       ('R1', 1, '가상C', 100, 80, '', '1');
            CREATE TABLE spec_docs(id INTEGER PRIMARY KEY, notice_no TEXT, seq INTEGER, name TEXT, role TEXT, url TEXT);
        ''')
        db.executemany('INSERT INTO spec_docs VALUES (?,?,?,?,?,?)', [
            (1, 'R1', 3, '02_20211244078-00_1640830286012_제품사양서(안경용품).pdf', '규격서', 'https://example.org/a'),
            (2, 'R1', 2, '01_20211244078-00_1640830286012_규격.zip::파일.pdf', '규격서', 'https://example.org/z'),
            (3, 'R1', 4, '다른파일.pdf', '규격서', 'https://example.org/z'),
            (4, 'R1', 1, '공고.hwp', '공고문', 'https://example.org/n'),
            (5, 'R2', 1, '규격.pdf', '규격서', ''),
        ])


def test_build_counts_names_order_and_read_only_source(tmp_path):
    ledger, output = tmp_path / 'ledger.sqlite', tmp_path / 'detail.sqlite'
    _ledger(ledger)
    before = ledger.read_bytes()
    assert service.build(ledger, output) == dict(schema=service.SCHEMA, data_as_of='2026-12-23',
                                                bidder_notices=1, spec_notices=1)
    assert ledger.read_bytes() == before
    assert service.spec_counts(output, ['R1', 'R2', *[f'N{i}' for i in range(40000)]]) == {
        'R1': (2, 'https://example.org/z')}
    bidders, specs = service.detail(output, 'R1')
    assert [b['rank'] for b in bidders] == [1, 2, None]
    assert [s['name'] for s in specs] == ['규격.zip', '제품사양서(안경용품).pdf']
    assert service.detail(output, 'missing') == ([], [])
    with sqlite3.connect(output) as db:
        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert len(db.execute('PRAGMA index_list(bidders)').fetchall()) == 1


def test_failed_build_preserves_old_output_and_cleans_temp(tmp_path, monkeypatch):
    ledger, output = tmp_path / 'ledger.sqlite', tmp_path / 'detail.sqlite'
    _ledger(ledger)
    output.write_bytes(b'old')
    monkeypatch.setattr(service.os, 'replace', lambda *_: (_ for _ in ()).throw(OSError('blocked')))
    with pytest.raises(OSError):
        service.build(ledger, output)
    assert output.read_bytes() == b'old' and not list(tmp_path.glob('*.tmp'))
    with pytest.raises(ValueError):
        service.build(ledger, ledger)


def test_live_pages_latest_rebid_sort_and_public_fields(monkeypatch):
    calls = []

    class Client:
        def __init__(self, key, **kw):
            assert key == 'fake' and kw == dict(timeout_seconds=15, max_retries=0)

        def _page(self, operation, **params):
            calls.append(params)
            assert operation == 'getOpengResultListInfoOpengCompt'
            assert params['bidNtceNo'] == 'R1' and params['bidNtceOrd'] == '002'
            assert params['numOfRows'] == 100
            if params['pageNo'] == 1:
                return SimpleNamespace(total_count=104, items=[dict(rbidNo='0', prcbdrNm='이전')] * 100)
            return SimpleNamespace(total_count=104, items=[
                dict(rbidNo='1', opengRank='2', prcbdrNm='가상B', bidprcAmt='200', bidprcrt='90',
                     prcbdrBizno='fictional', prcbdrCeoNm='가상대표'),
                dict(rbidNo='1', opengRank='1', prcbdrNm='가상A', bidprcAmt='100', bidprcrt='80'),
                dict(rbidNo='1', prcbdrNm='탈락B', rmrk='미달'), dict(rbidNo='1', prcbdrNm='탈락A', rmrk='미달'),
            ])

    monkeypatch.setattr(service, 'G2BAwardResearchClient', Client)
    rows = service.live_bidders('fake', 'R1', 2)
    assert len(calls) == 2 and [r['company'] for r in rows] == ['가상A', '가상B', '탈락A', '탈락B']
    assert all(set(r) == {'notice_no', 'rank', 'company', 'amount', 'rate', 'remark', 'lot'} for r in rows)
    assert rows[0]['amount'] == 100 and rows[0]['rate'] == 80


@pytest.mark.parametrize('mode', ['empty', 'failure', 'limit', 'incomplete', 'missing_count'])
def test_live_empty_is_distinct_from_failure(monkeypatch, mode):
    class Client:
        def __init__(self, *_args, **_kwargs):
            pass

        def _page(self, *_args, **_kwargs):
            if mode == 'failure':
                raise RuntimeError('fake failure')
            total = {'empty': 0, 'limit': 1001, 'incomplete': 2, 'missing_count': None}[mode]
            return SimpleNamespace(total_count=total, items=[])

    monkeypatch.setattr(service, 'G2BAwardResearchClient', Client)
    if mode == 'empty':
        assert service.live_bidders('fake', 'R1', None) == []
    else:
        with pytest.raises((RuntimeError, ValueError)):
            service.live_bidders('fake', 'R1', None)
