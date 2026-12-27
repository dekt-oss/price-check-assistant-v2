"""통합 장부 만들기: 작은 합성 입력으로 표·규칙·가림·점검·올리기를 확인한다(진짜 이름·번호는 쓰지 않는다)."""

import json
import os
import sqlite3
import zlib
from contextlib import closing
from pathlib import Path

import pytest

from purchase_price.scripts import build_unified_ledger as build
from purchase_price.services import model_trace as service

PII_TEXT = ('문의 010-1234-5678 / 메일 user@example.com\n담당자: 가나다\n주민 900101-1234567\n'
            '모델 02-1055 규격 3,040 x 3,036 부품 1588-2048-300')
OLD_COLUMNS = {
    'meta': ['key', 'value'],
    'trades': ['id', 'basis', 'model', 'model_key', 'maker', 'item', 'item_code', 'kind', 'date', 'institution',
               'contract_no', 'notice_no', 'title', 'quantity', 'unit', 'unit_price', 'price_note', 'total_amount',
               'supplier', 'contract_type', 'key_specs'],
    'notices': ['notice_no', 'title', 'posted', 'url', 'spec_urls', 'budget', 'award_amount', 'winner',
                'participants', 'award_date'],
    'bidders': ['notice_no', 'rank', 'company', 'amount', 'rate', 'remark', 'lot'],
}


def line(**kw):
    base = dict(grade='가', cat='1대 값', model='AB-1', model_key='ab1', maker='제조사', cls='품목', code='4212150601',
                dt='2025-10-20', inst='기관', d='C1', biz='사업', q=1.0, u='대', one=1000.0, p=1000.0, t=1000.0,
                supplier='공급', ct='총액계약')
    return {**base, **kw}


def write_jsonl(path, rows, tail=''):
    path.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows) + tail, encoding='utf-8')


def put_text(specs, notice, name, text):
    folder = specs / 'text' / notice
    folder.mkdir(parents=True, exist_ok=True)
    (folder / (build.safe_name(name))).write_text(text, encoding='utf-8')


@pytest.fixture
def inputs(tmp_path):
    specs, work = tmp_path / 'specs', tmp_path / 'work'
    (specs / 'kinds').mkdir(parents=True)
    work.mkdir()
    (specs / 'kinds' / 'final.txt').write_text('4212150601 F\n4212158901 E\n', encoding='utf-8')
    json.dump([
        line(),
        line(grade='나', d='C2', one=2000.0),
        line(grade='다', d='C3', model='AB-2', model_key='ab2'),
        line(grade=None, cat='임대', d='C4', model='AB-3', model_key='ab3'),
        line(grade=None, cat='입력 오류', d='C5'),
        line(model='Jet-AT', p=40000.0, d='C6'),
        line(model='Jet-AT', p=200000.0, d='C7', model_key='jetat'),
        line(d='C9', model='AB-9', model_key='ab9'),
        line(d='C8', dt=None),
    ], (work / 'final_lines.json').open('w', encoding='utf-8'), ensure_ascii=False)
    json.dump([
        {'contract_no': 'C1', 'notice_no': 'N1'}, {'contract_no': 'C1', 'notice_no': 'N2'},
        {'contract_no': 'C9', 'notice_no': 'N9'}, {'contract_no': None, 'notice_no': 'N5'},
    ], (work / 'freelink.json').open('w', encoding='utf-8'))
    json.dump([
        {'notice': 'N1', 'contract_no': 'C1', 'item': '품목', 'maker': '제조사', 'series': 'S',
         'key_specs': ['전화 010-1234-5678 규격'], 'evidence': ['근거 user@example.com']},
        {'notice': 'N8', 'contract_no': 'C8', 'item': '품목', 'maker': 'M', 'series': 'S', 'key_specs': ['규격']},
        {'notice': 'N1', 'contract_no': 'C1', 'item': '품목', 'key_specs': None},
    ], (work / 'fam_in.json').open('w', encoding='utf-8'), ensure_ascii=False)

    history = tmp_path / 'history.sqlite'
    with sqlite3.connect(history) as db:
        db.executescript('''
        CREATE TABLE notices(kind TEXT, notice_no TEXT, title TEXT, detail_name TEXT, detail_code TEXT,
          institution TEXT, posted TEXT, budget INTEGER, award_amount INTEGER, winner TEXT, participants INTEGER,
          spec_urls TEXT, url TEXT);
        CREATE TABLE meta(key TEXT, value TEXT);
        INSERT INTO meta VALUES ('data_as_of','2026-12-20');
        ''')
        urls = json.dumps([f'https://example.com/s{i}' for i in range(5)])
        db.executemany('INSERT INTO notices VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', [
            ('bid', 'N1', '입찰공고1', '품목명', '4212150601', '기관1', '2026-01-01', 500, None, None, None, urls, 'https://example.com/n1'),
            ('award', 'N1', '낙찰공고1', '다른품목', '9', '다른기관', '2026-01-09', 7, 400, '업체A', 3, None, None),
            ('bid', 'N2', '입찰공고2', None, None, '기관2', '2026-02-01', 100, None, None, None, '[]', 'https://example.com/n2'),
            ('award', 'N3', '낙찰공고3', '품목3', '3', '기관3', '2026-03-05', None, 300, '업체C', 2, None, None),
        ])

    write_jsonl(specs / 'bidders.jsonl', [
        {'n': 'N1', 'b': [
            {'rbidNo': '000', 'opengRank': '1', 'prcbdrNm': '옛 회차', 'bidprcAmt': '100', 'bidprcrt': '90', 'rmrk': '정상', 'bidClsfcNo': '1', 'prcbdrBizno': '1111111111'},
            {'rbidNo': '001', 'opengRank': '1', 'prcbdrNm': '업체A', 'bidprcAmt': '350', 'bidprcrt': '85.5', 'rmrk': '정상', 'bidClsfcNo': '1', 'prcbdrBizno': '2222222222'},
            {'rbidNo': '001', 'opengRank': '', 'prcbdrNm': '탈락', 'bidprcAmt': '0', 'bidprcrt': '', 'rmrk': '하한선 미달', 'bidClsfcNo': '1', 'prcbdrBizno': '3333333333'}]},
        {'n': 'N2', 'b': [{'rbidNo': '000', 'opengRank': '1', 'prcbdrNm': '앞 줄', 'bidprcAmt': '1', 'bidprcrt': '1', 'rmrk': '', 'bidClsfcNo': '1'}]},
        {'n': 'N2', 'b': [{'rbidNo': '000', 'opengRank': '1', 'prcbdrNm': '뒤 줄', 'bidprcAmt': '2', 'bidprcrt': '2', 'rmrk': '', 'bidClsfcNo': '1'}]},
        {'n': 'N7', 'b': [{'rbidNo': '000', 'opengRank': '1', 'prcbdrNm': '고아', 'bidprcAmt': '3', 'bidprcrt': '3', 'rmrk': '', 'bidClsfcNo': '1'}]},
    ], tail='{"n": "N9", "b": [')

    # 옛 기록은 한 줄, 새 파일(수정시각이 늦음)이 이긴다. 새 파일의 마지막 줄은 덜 쓰였다
    write_jsonl(specs / 'extract_log.jsonl', [
        {'notice_no': 'N1', 'files': [{'name': '00_옛.hwp', 'ext': '.hwp', 'size': 1, 'status': 'ok', 'chars': 1}]},
        {'notice_no': 'N2', 'files': [{'name': '00_규격서2.pdf', 'ext': '.pdf', 'size': 1, 'status': 'ok', 'chars': 5}]},
    ])
    big = 'x' * (build.APP_TEXT_LIMIT + 500)
    files = [
        ('00_1. 공고문.hwp', 'ok', PII_TEXT), ('01_2. 제품규격서.pdf', 'ok', PII_TEXT), ('02_3. 사양서.pdf', 'empty', None),
        ('03_물품내역서.xls', 'unsupported', None), ('04_4. 기타.hwp', 'err BadZipFile', None),
        ('05_묶음.zip::내역서.hwp', 'ok', '내역 본문'), ('06_AB.pdf', 'ok', '앞 파일 글'), ('06_ab.pdf', 'ok', '뒤 파일 글'),
        ('07_gone.pdf', 'ok', None), ('09_큰 규격서.pdf', 'ok', big),
    ]
    write_jsonl(specs / 'extract_log_1.jsonl', [
        {'notice_no': 'N1', 'files': [{'name': n, 'ext': os.path.splitext(n)[1], 'size': 1, 'status': s, 'chars': len(t) if t is not None else (5 if 'gone' in n else 0)} for n, s, t in files]},
        {'notice_no': 'N7', 'files': [{'name': '00_규격서.pdf', 'ext': '.pdf', 'size': 1, 'status': 'ok', 'chars': 3}]},
    ], tail='{"notice_no": "N2", "files": [{"na')
    os.utime(specs / 'extract_log.jsonl', (1000, 1000))
    os.utime(specs / 'extract_log_1.jsonl', (2000, 2000))
    for name, _, text in files:
        if text is not None:
            put_text(specs, 'N1', name, text)
    put_text(specs, 'N7', '00_규격서.pdf', '고아 글')
    put_text(specs, 'N2', '00_규격서2.pdf', '옛 기록의 글')
    return dict(specs=specs, work=work, history=history, out=tmp_path / 'out' / 'ledger.sqlite', app=tmp_path / 'out' / 'app.sqlite')


def argv(i):
    return ['--specs-dir', str(i['specs']), '--work-dir', str(i['work']), '--award-history', str(i['history']),
            '--output', str(i['out']), '--app-output', str(i['app'])]


@pytest.fixture
def built(inputs, capsys):
    assert build.main(argv(inputs)) == 0
    capsys.readouterr()
    return inputs


def rows(path, sql, *args):
    with sqlite3.connect(path) as db:
        db.row_factory = sqlite3.Row
        return [dict(r) for r in db.execute(sql, args)]


def meta(path):
    return {r['key']: r['value'] for r in rows(path, 'SELECT * FROM meta')}


def test_trades_follow_the_old_rules_and_order(built):
    t = rows(built['out'], 'SELECT * FROM trades ORDER BY id')
    assert [r['contract_no'] for r in t] == ['C1', 'C2', 'C3', 'C4', 'C7', 'C9']
    assert [r['id'] for r in t] == [1, 2, 3, 4, 5, 6]
    assert (t[0]['unit_price'], t[0]['price_note'], t[0]['kind'], t[0]['notice_no']) == (1000.0, None, '의료비품', 'N1')
    assert (t[1]['unit_price'], t[1]['notice_no']) == (2000.0, None)
    assert (t[2]['unit_price'], t[2]['price_note']) == (None, '근거가 약해 가격에서 뺌')
    assert (t[3]['unit_price'], t[3]['price_note']) == (None, '임대')
    assert t[4]['model'] == 'Jet-AT' and t[0]['key_specs'] is None and {r['basis'] for r in t} == {'named'}
    assert t[0]['date'] == '2025-10-20' and t[0]['total_amount'] == 1000.0
    m = meta(built['out'])
    assert (m['trades_in'], m['trades_skipped_excluded'], m['trades_skipped_jet'], m['trades_skipped_bad']) == ('9', '1', '1', '1')
    assert m['schema'] == 'unified-ledger-sqlite-v1' and m['data_as_of'] == '2026-12-20' and m['trades'] == '6'


def test_notices_merge_bid_and_award_with_bid_first(built):
    n = {r['notice_no']: r for r in rows(built['out'], 'SELECT * FROM notices')}
    assert set(n) == {'N1', 'N2', 'N3'}
    assert (n['N1']['title'], n['N1']['institution'], n['N1']['item'], n['N1']['item_code']) == ('입찰공고1', '기관1', '품목명', '4212150601')
    assert (n['N1']['posted'], n['N1']['budget'], n['N1']['award_amount'], n['N1']['winner'], n['N1']['award_date']) == (
        '2026-01-01', 500, 400, '업체A', '2026-01-09')
    assert (n['N3']['title'], n['N3']['posted'], n['N3']['url'], n['N3']['award_date']) == ('낙찰공고3', None, None, '2026-03-05')


def test_bidders_keep_last_round_and_later_line_wins(built):
    b = rows(built['out'], "SELECT * FROM bidders WHERE notice_no = 'N1' ORDER BY rowid")
    assert [(r['company'], r['rank'], r['amount'], r['rate']) for r in b] == [('업체A', 1, 350, 85.5), ('탈락', None, None, None)]
    assert [r['company'] for r in rows(built['out'], "SELECT * FROM bidders WHERE notice_no = 'N2'")] == ['뒤 줄']
    assert 'prcbdrBizno' not in str(rows(built['out'], 'SELECT * FROM bidders')) and 'bizno' not in meta(built['out'])
    m = meta(built['out'])
    assert (m['bidder_lines_duplicate'], m['bidder_lines_bad'], m['bidders']) == ('1', '1', '4')


def test_spec_docs_precedence_roles_status_and_collisions(built):
    assert [r['name'] for r in rows(built['out'], "SELECT name FROM spec_docs WHERE notice_no = 'N1' ORDER BY id")][0] == '00_1. 공고문.hwp'
    docs = {r['name']: r for r in rows(built['out'], "SELECT * FROM spec_docs WHERE notice_no = 'N1'")}
    assert '00_옛.hwp' not in docs  # 수정시각이 늦은 기록이 이긴다
    assert [r['name'] for r in rows(built['out'], "SELECT name FROM spec_docs WHERE notice_no = 'N2'")] == ['00_규격서2.pdf']  # 덜 쓰인 줄은 건너뜀
    assert meta(built['out'])['log_lines_bad'] == '1'
    spec = docs['01_2. 제품규격서.pdf']
    assert (spec['seq'], spec['role'], spec['status'], spec['url'], spec['local_path'], spec['ext']) == (
        1, '규격서', 'ok', 'https://example.com/s1', 'N1/01_2. 제품규격서.pdf', '.pdf')
    assert docs['00_1. 공고문.hwp']['role'] == '공고·계약서류' and docs['00_1. 공고문.hwp']['url'] == 'https://example.com/s0'
    assert docs['02_3. 사양서.pdf']['status'] == 'empty' and docs['02_3. 사양서.pdf']['text'] is None
    assert docs['03_물품내역서.xls']['status'] == 'unsupported' and docs['03_물품내역서.xls']['role'] == '규격서'
    assert docs['04_4. 기타.hwp']['status'] == 'error' and docs['04_4. 기타.hwp']['role'] == '기타'
    zipped = docs['05_묶음.zip::내역서.hwp']
    assert (zipped['role'], zipped['local_path'], zipped['url']) == ('규격서', 'N1/05_묶음.zip', None)
    assert zlib.decompress(zipped['text']).decode() == '내역 본문'
    assert (docs['06_AB.pdf']['status'], docs['06_AB.pdf']['text']) == ('missing', None)
    assert zlib.decompress(docs['06_ab.pdf']['text']).decode() == '뒤 파일 글' and docs['06_ab.pdf']['status'] == 'ok'
    assert (docs['07_gone.pdf']['status'], docs['07_gone.pdf']['text']) == ('missing', None)
    assert build.role_of('규격서.zip::공고문.hwp') == '공고·계약서류' and build.role_of('규격서.zip::a.hwp') == '규격서'
    assert build.role_of('계약 규격 안내') == '규격서' and build.role_of('x.pdf') == '기타'


def test_spec_text_is_redacted_and_rescan_is_clean(built):
    text = zlib.decompress(rows(built['out'], "SELECT text FROM spec_docs WHERE name = '01_2. 제품규격서.pdf'")[0]['text']).decode()
    for secret in ('010-1234-5678', 'user@example.com', '가나다', '900101-1234567'):
        assert secret not in text
    assert text.count('[가림]') == 4
    for kept in ('02-1055', '3,040 x 3,036', '1588-2048-300', '담당자:'):
        assert kept in text
    m = meta(built['out'])
    assert m['pii_remaining'] == '0' and (m['pii_suspect_phones'], m['pii_suspect_emails'], m['pii_suspect_ids']) == ('0', '0', '0')
    assert 'pii_suspects' not in m and m['redacted_docs'] == '2' and m['integrity_check'] == 'ok'
    readings = rows(built['out'], 'SELECT * FROM spec_readings')
    assert len(readings) == 2 and '010-1234' not in readings[0]['key_specs'] and 'user@' not in readings[0]['evidence']
    assert m['spec_readings_note'] == 'AI 추정' and m['spec_readings'] == '2'


@pytest.mark.parametrize('raw,masked', [
    ('연락 010-1234-5678', True), ('010 1234 5678', True), ('01012345678', True), ('02-123-4567', True),
    ('(02) 123-4567', True), ('02)123-4567', True), ('031.123.4567', True), ('070-1234-5678', True),
    ('0505-123-4567', True), ('010－1234－5678', True), ('a.b@c-d.co.kr', True), ('담당자: 가나다', True),
    ('담당자：가 나 다', True), ('담당: 과장 가나다', True), ('900101-1234567', True), ('9001011234567', True),
    ('02 123 4567', False), ('02-1055', False), ('3,040 x 3,036', False), ('1588-2048-300', False),
    ('A02-123-4567', False), ('02-123-4567-8', False), ('900101-1******', False), ('8801234567890', False),
    ('담당자: 구매팀', False), ('담당자: 미정', False), ('담당자 구매팀', False), ('900231-1234567', False),
])
def test_redact_cases(raw, masked):
    out = build.redact(raw)
    assert (build.MASK in out) is masked
    assert build.redact(out) == out  # 한 번 더 가려도 같다


def test_redact_long_text_is_fast_and_keeps_other_words():
    import time
    text = '가나다 12345 abc ' * 200_000 + 'a' * 2_000_000 + '@'
    start = time.time()
    assert build.redact(text) == text
    assert time.time() - start < 30


def test_orphans_are_counted_not_failed(built):
    m = meta(built['out'])
    assert m['orphan_trade_notices'] == '1'        # C9 -> N9
    assert m['orphan_bidder_notices'] == '1'       # N7
    assert m['orphan_spec_doc_notices'] == '1'     # N7
    assert m['orphan_spec_reading_notices'] == '1'  # N8
    assert m['trades_without_notice'] == '4'


def test_app_output_has_the_old_columns_and_only_linked_notices(built):
    with sqlite3.connect(built['app']) as db:
        for table, columns in OLD_COLUMNS.items():
            assert [r[1] for r in db.execute(f'PRAGMA table_info({table})')] == columns
        assert [r[1] for r in db.execute('PRAGMA table_info(spec_docs)')] == ['notice_no', 'seq', 'name', 'status', 'chars', 'url', 'text']
    app = meta(built['app'])
    assert app == {'schema': 'model-trace-sqlite-v1', 'data_as_of': '2026-12-20', 'rows': '6', 'bidder_notices': '1'}
    assert [r['notice_no'] for r in rows(built['app'], 'SELECT notice_no FROM notices')] == ['N1']
    assert {r['notice_no'] for r in rows(built['app'], 'SELECT notice_no FROM bidders')} == {'N1'}
    assert rows(built['app'], 'SELECT * FROM trades ORDER BY id') == rows(built['out'], 'SELECT * FROM trades ORDER BY id')
    names = {r['name'] for r in rows(built['app'], 'SELECT name FROM spec_docs')}
    assert names == {'01_2. 제품규격서.pdf', '02_3. 사양서.pdf', '03_물품내역서.xls', '05_묶음.zip::내역서.hwp', '09_큰 규격서.pdf'}
    big = rows(built['app'], "SELECT text FROM spec_docs WHERE name = '09_큰 규격서.pdf'")[0]['text']
    assert zlib.decompress(big).decode() == 'x' * build.APP_TEXT_LIMIT + build.TRUNCATED
    # 옛 읽기 코드가 그대로 읽는다
    assert service.data_as_of(built['app']) == '2026-12-20'
    assert len(service.trades(built['app'], '4212150601', 'ab1')) == 2
    assert service.detail(built['app'], 'N1')[0]['winner'] == '업체A'
    files = service.spec_files(built['app'], 'N1')
    assert [f['seq'] for f in files] == [1, 2, 3, 5, 9] and files[2]['has_text'] == 0
    assert service.spec_text(built['app'], files[0]['doc_id']).count('[가림]') == 4
    assert service.spec_text(built['app'], files[1]['doc_id']) is None
    assert service.spec_files(built['app'], 'N2') == [] and service.spec_files(built['app'], None) == []


def test_failed_check_keeps_old_outputs_and_exits_nonzero(inputs, monkeypatch, capsys):
    for key in ('out', 'app'):
        inputs[key].parent.mkdir(exist_ok=True)
        inputs[key].write_bytes(b'old ' + key.encode())
    monkeypatch.setattr(build, 'redact', lambda text: text + 'x')  # 한 번 더 훑으면 또 바뀐다 -> 남은 것이 있다
    assert build.main(argv(inputs)) == 1
    assert 'problems' in capsys.readouterr().out
    assert inputs['out'].read_bytes() == b'old out' and inputs['app'].read_bytes() == b'old app'
    assert not list(inputs['out'].parent.glob('*.building'))


def test_row_count_mismatch_fails(inputs, monkeypatch, capsys):
    original = build.write_ledger

    def tamper(path, *a):
        result = original(path, *a)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('DELETE FROM trades WHERE id = 1')
        result['problems'] = []  # 점검은 만들 때 한 번: 앱 자료 점검이 거래 수 차이를 잡아야 한다
        return result

    monkeypatch.setattr(build, 'write_ledger', tamper)
    assert build.main(argv(inputs)) == 1
    assert not inputs['out'].exists() and not inputs['app'].exists()
    assert '다릅니다' in capsys.readouterr().out


def test_nothing_is_uploaded_by_default_and_publish_uses_existing_code(inputs, monkeypatch, capsys):
    monkeypatch.setattr(build, '_open_stores', lambda *a: pytest.fail('기본은 네트워크를 쓰지 않는다'))
    assert build.main(argv(inputs)) == 0

    calls = []

    class Store:
        def __init__(self, prefix, schema):
            self.prefix, self.schema = prefix, schema

        def put_sqlite(self, path):
            calls.append(('put', self.prefix, self.schema, Path(path).name))
            return type('Ref', (), {'key': f'{self.prefix}/k', 'sha256': 'h'})()

    class State:
        def read_json(self, name):
            calls.append(('read', name))

        def write_json(self, name, value):
            calls.append(('write', name, value['key'], value['rows'], value['data_as_of'], value['previous']))

    monkeypatch.setattr(build, '_open_stores', lambda prefix, schema: (Store(prefix, schema), State()))
    assert build.main([*argv(inputs), '--publish-ledger', '--publish-app']) == 0
    assert calls == [
        ('read', 'unified-ledger-current'), ('put', 'derived/v1/unified-ledger', 'unified-ledger-sqlite-v1', 'ledger.sqlite'),
        ('write', 'unified-ledger-current', 'derived/v1/unified-ledger/k', 6, '2026-12-20', None),
        ('read', 'model-trace-current'), ('put', 'derived/v1/model-trace', 'model-trace-sqlite-v1', 'app.sqlite'),
        ('write', 'model-trace-current', 'derived/v1/model-trace/k', 6, '2026-12-20', None),
    ]


def test_bad_inputs_stop_before_building(inputs, tmp_path):
    (inputs['specs'] / 'kinds' / 'final.txt').unlink()
    with pytest.raises(SystemExit):
        build.main(argv(inputs))
    assert not inputs['out'].exists()
    with pytest.raises(SystemExit):
        build.main([*argv(inputs)[:-2], '--app-output', str(inputs['out'])])


# ---------------------------------------------------------------- 가림 규칙 (번호는 0000 같은 가짜만 쓴다)
@pytest.mark.parametrize('raw,gone', [
    ('(031 250-0000)', ['250-0000']), ('재정운용팀(031 250-0000)', ['250-0000']), ('(054)-750-0000~5', ['750-0000']),
    ('성명: 홍길동 (042)-580-0000', ['홍길동', '580-0000']), ('FAX032-000-0000', ['032-000-0000']),
    ('TEL02-000-0000', ['02-000-0000']), ('T.02-000-0000', ['02-000-0000']), ('(02)000 0000', ['000 0000']),
    ('055-000-0000,054-000-0000', ['055-000', '054-000']),
    ('전화 02 000 0000', ['02 000 0000']), ('연락처: 02 000 0000', ['02 000 0000']), ('Tel 0212340000', ['0212340000']),
    ('주민번호 8801011234567', ['8801011234567']), ('생년월일/등록번호 8801011234567', ['8801011234567']),
    ('기획부 주임 홍길동 (☎ 02-000-0000', ['홍길동']), ('담당자 홍길동(☏ 02-000-0000)', ['홍길동']),
    ('산학기획팀 홍길동 (02-000-0000)', ['홍길동']), ('통합구매파트 홍길동 ☎ 02-000-0000', ['홍길동']),
    ('홍길동 주임 (☎ 02-000-0000', ['홍길동']), ('작성자: 홍길동', ['홍길동']), ('문의: 홍길동', ['홍길동']),
    ('문의처: 홍길동', ['홍길동']),
    # 구분자는 한 곳에서 정한다: 붙임표·`)` 가 하나라도 끼면 나머지가 빈칸이어도 가린다
    ('031-000 0000', ['000 0000']), ('031 000-0000', ['000-0000']), ('(031)000 0000', ['000 0000']),
    ('031－000 0000', ['000 0000']), ('010 0000 0000', ['0000 0000']), ('010.0000.0000', ['0000.0000']),
    ('전화 031/000/0000', ['031/000']), ('문의 031·000·0000', ['031·000']), ('연락처 031~000~0000', ['031~000']),
    ('02 000.0000', ['000.0000']),
    # 이름: 쉼표·줄바꿈·표 칸·탭·전화 표시를 사이에 둔 이름, 가린 전화 뒤에 쉼표로 이어진 직함 붙은 이름
    ('장비구매팀, 홍길동, ☎ 02-000-0000', ['홍길동']), ('의공학과\n\n홍길동\n\n02-000-0000', ['홍길동']),
    ('팀장 홍길동\n\n☎ 02-000-0000', ['홍길동']), ('담당자[홍길동, ☎02-000-0000]', ['홍길동']),
    ('(☎ 02-000-0000, 홍길동 차장)', ['홍길동']), ('김철수\n(02-000-0000)', ['김철수']),
    ('| 김철수 | 02-000-0000 |', ['김철수']), ('김철수\t02-000-0000', ['김철수']),
])
def test_redact_f1_masks_and_is_stable(raw, gone):
    out = build.redact(raw)
    assert build.MASK in out and not any(g in out for g in gone), out
    assert build.redact(out) == out  # 한 번 더 가려도 같다(첫 번호를 가린 뒤에야 걸리는 번호도 한 번에 가린다)
    assert build.suspects(out) == (0, 0, 0)


@pytest.mark.parametrize('raw,expected', [
    ('02 100 2000', '02 100 2000'), ('전화' + 'x' * 25 + '02 100 2000', '전화' + 'x' * 25 + '02 100 2000'),
    ('전화\n02 100 2000', '전화\n02 100 2000'), ('0212340000', '0212340000'),
    ('바코드 8801011234567', '바코드 8801011234567'), ('AB02-000-0000', 'AB02-000-0000'),
    ('Ref 02-000-0000X', 'Ref 02-000-0000X'), ('12Vdc @ 0.25A', '12Vdc @ 0.25A'), ('담당자 홍길동', '담당자 홍길동'),
    ('문의 가능', '문의 가능'),
    ('회계과(☎02-000-0000)', '회계과(☎[가림])'), ('감사실(02-000-0000)', '감사실([가림])'),
    ('의공팀 (☎02-000-0000)', '의공팀 (☎[가림])'), ('연락처 02-000-0000', '연락처 [가림]'),
    # 빗금만으로 나뉘거나 표시 없는 번호, 부품번호·규격·날짜·제품코드는 그대로
    ('031/000/0000', '031/000/0000'), ('031·000·0000', '031·000·0000'), ('02-1055', '02-1055'),
    ('1588-2048-300', '1588-2048-300'), ('3,040 x 3,036', '3,040 x 3,036'), ('06-512104', '06-512104'),
    ('2026-12-27 2026.12.27', '2026-12-27 2026.12.27'), ('8801234567890', '8801234567890'), ('000-000-0000', '000-000-0000'),
    # 줄바꿈·표 칸으로 이어진 이름표(끝 글자 소·원·자·호·화·처·과…)와 4줄을 넘게 떨어진 이름은 그대로
    ('연락처\n\n02-000-0000', '연락처\n\n[가림]'), ('정보소\n\n02-000-0000', '정보소\n\n[가림]'),
    ('| 담당자 | 02-000-0000 |', '| 담당자 | [가림] |'), ('의공과\n02-000-0000', '의공과\n[가림]'),
    ('홍길동\n\n\n\n\n02-000-0000', '홍길동\n\n\n\n\n[가림]'), ('(☎ 02-000-0000, 홍길동)', '(☎ [가림], 홍길동)'),
])
def test_redact_f1_keeps_table_numbers_and_organisations(raw, expected):
    assert build.redact(raw) == expected


def test_suspects_counts_loose_shapes_and_ignores_voltage():
    assert build.suspects('표 02 100 2000 / 12Vdc @ 0.25A / a@b.co') == (1, 1, 0)
    assert build.suspects('12Vdc @ 0.25A 24Vdc@0.5A') == (0, 0, 0)
    assert build.suspects('바코드 8801234567890 / 000-000-0000') == (0, 0, 1)  # 유효 국번이 아닌 빈 양식은 전화로 세지 않는다


# ---------------------------------------------------------------- 코드 리뷰 지적(F2~F6)
def test_long_keeps_an_existing_extended_prefix():
    for prefix in ('\\\\?\\', '//?/'):
        path = prefix + 'C:/' + 'a' * 300
        assert build._long(path) == path and len(path) > 260
    if os.name == 'nt':
        assert build._long('C:/x/y').startswith('\\\\?\\C:\\x')


def add_notice_n3(i, files, texts):
    write_jsonl(i['specs'] / 'extract_log_2.jsonl', [{'notice_no': 'N3', 'files': files}])
    os.utime(i['specs'] / 'extract_log_2.jsonl', (3000, 3000))
    for name, text in texts.items():
        put_text(i['specs'], 'N3', name, text)


def test_only_records_with_chars_get_text_and_suspects_are_only_counted(inputs, capsys):
    add_notice_n3(inputs, [
        {'name': '00_규격서.pdf', 'ext': '.pdf', 'status': 'ok', 'chars': 0},  # 글자 0: 남은 옛 글 파일을 붙이지 않는다
        {'name': '01_규격서2.pdf', 'ext': '.pdf', 'status': 'ok', 'chars': 3},
        {'name': '02_오류.pdf', 'ext': '.pdf', 'status': 'err X', 'chars': 3},
    ], {'00_규격서.pdf': '남의 글', '01_규격서2.pdf': '표 02 100 2000', '02_오류.pdf': '오류 글'})
    assert build.main(argv(inputs)) == 0
    docs = {r['name']: r for r in rows(inputs['out'], "SELECT * FROM spec_docs WHERE notice_no = 'N3'")}
    assert (docs['00_규격서.pdf']['status'], docs['00_규격서.pdf']['text']) == ('empty', None)
    assert docs['02_오류.pdf']['status'] == 'error' and docs['02_오류.pdf']['text'] is None
    assert zlib.decompress(docs['01_규격서2.pdf']['text']).decode() == '표 02 100 2000'
    m = meta(inputs['out'])
    assert m['pii_remaining'] == '0'
    assert (m['pii_suspect_phones'], m['pii_suspect_emails'], m['pii_suspect_ids']) == ('1', '0', '0')


def test_broken_middle_lines_and_nameless_files_fail_the_check(inputs, capsys):
    bidders = inputs['specs'] / 'bidders.jsonl'
    bidders.write_text(bidders.read_text(encoding='utf-8').replace('{"n": "N2"', '{"n": "N2" BROKEN', 1), encoding='utf-8')
    assert build.main(argv(inputs)) == 1
    assert 'bidders.jsonl 2번째 줄이 깨졌습니다(마지막 줄이 아님)' in capsys.readouterr().out
    assert not inputs['out'].exists() and not inputs['app'].exists()


def test_nameless_attachment_fails(inputs, capsys):
    add_notice_n3(inputs, [{'ext': '.pdf', 'status': 'ok', 'chars': 3}], {})
    assert build.main(argv(inputs)) == 1
    assert '이름 없는 첨부' in capsys.readouterr().out and not inputs['out'].exists()


def test_broken_middle_line_in_a_log_fails_but_only_the_last_one_is_skipped(inputs, capsys):
    log = inputs['specs'] / 'extract_log_1.jsonl'
    lines = log.read_text(encoding='utf-8').splitlines()
    log.write_text('\n'.join([lines[0], '{"notice_no": "N5", "fi', *lines[1:]]), encoding='utf-8')
    assert build.main(argv(inputs)) == 1
    assert '마지막 줄이 아님' in capsys.readouterr().out and not inputs['out'].exists()


@pytest.mark.parametrize('target', ['history', 'bidders', 'final_lines', 'text_file'])
def test_output_over_an_input_file_is_refused_before_anything_is_written(inputs, target):
    path = {'history': inputs['history'], 'bidders': inputs['specs'] / 'bidders.jsonl',
            'final_lines': inputs['work'] / 'final_lines.json',
            'text_file': inputs['specs'] / 'text' / 'N1' / build.safe_name('01_2. 제품규격서.pdf')}[target]
    before = path.read_bytes()
    for flag in ('--output', '--app-output'):
        args = argv(inputs)
        args[args.index(flag) + 1] = str(path)
        with pytest.raises(SystemExit):
            build.main(args)
    assert path.read_bytes() == before and not list(path.parent.glob('*.building'))


def test_second_replace_failure_restores_the_first_so_the_pair_stays_matched(inputs, monkeypatch, capsys):
    for key in ('out', 'app'):
        inputs[key].parent.mkdir(exist_ok=True)
        inputs[key].write_bytes(b'old ' + key.encode())
    real = os.replace

    def flaky(src, dst):
        if str(src).endswith('app.sqlite.building'):
            raise OSError('disk full')
        return real(src, dst)

    monkeypatch.setattr(build.os, 'replace', flaky)
    assert build.main(argv(inputs)) == 1
    assert inputs['out'].read_bytes() == b'old out' and inputs['app'].read_bytes() == b'old app'
    assert not list(inputs['out'].parent.glob('*.building')) and not list(inputs['out'].parent.glob('*.previous'))


def test_first_run_second_replace_failure_leaves_no_half_pair(inputs, monkeypatch):
    real = os.replace
    monkeypatch.setattr(build.os, 'replace', lambda s, d: (_ for _ in ()).throw(OSError('x')) if str(s).endswith('app.sqlite.building') else real(s, d))
    assert build.main(argv(inputs)) == 1
    assert not inputs['out'].exists() and not inputs['app'].exists()


def test_app_bidder_notices_counts_linked_notices_that_have_a_line_even_if_empty(inputs, capsys):
    write_jsonl(inputs['specs'] / 'bidders.jsonl', [
        {'n': 'N1', 'b': [{'rbidNo': '000', 'opengRank': '1', 'prcbdrNm': '업체A', 'bidprcAmt': '1', 'bidprcrt': '1', 'rmrk': '', 'bidClsfcNo': '1'}]},
        {'n': 'N9', 'b': []},  # 거래와 이어졌고 줄은 있으나 비어 있다
        {'n': 'N7', 'b': []},  # 이어지지 않은 공고
    ])
    assert build.main(argv(inputs)) == 0
    assert meta(inputs['out'])['app_bidder_notices'] == '2' and meta(inputs['app'])['bidder_notices'] == '2'
    assert [r['notice_no'] for r in rows(inputs['app'], 'SELECT DISTINCT notice_no FROM bidders')] == ['N1']


def test_redacted_text_is_clean_in_the_stored_blob_and_the_app_copy(inputs):
    add_notice_n3(inputs, [{'name': '00_규격서.pdf', 'ext': '.pdf', 'status': 'ok', 'chars': 9}],
                  {'00_규격서.pdf': '문의 FAX032-000-0000 / 기획부 주임 홍길동 (☎ 055-000-0000,054-000-0000)'})
    write_jsonl(inputs['work'] / 'freelink.json', [])  # 아래에서 다시 쓴다
    json.dump([{'contract_no': 'C1', 'notice_no': 'N3'}], (inputs['work'] / 'freelink.json').open('w', encoding='utf-8'))
    assert build.main(argv(inputs)) == 0
    for path in (inputs['out'], inputs['app']):
        (row,) = rows(path, "SELECT text FROM spec_docs WHERE notice_no = 'N3'")
        text = zlib.decompress(row['text']).decode()
        assert text == '문의 FAX[가림] / 기획부 주임 [가림] (☎ [가림],[가림])', text


PHONE_DOC = """연락 031-000 0000 / 031 000-0000 / (031)000 0000
휴대 010 0000 0000
장비구매팀, 홍길동, ☎ 02-000-0000
의공학과

김철수

02-000-0000
팀장 홍길동

☎ 02-000-0000
담당자[홍길동, ☎02-000-0000]
(☎ 02-000-0000, 홍길동 차장)
| 김철수 | 02-000-0000 |
연락처

02-000-0000
031/000/0000 / 02 100 2000 / 02-1055 / 1588-2048-300 / 3,040 x 3,036 / 06-512104 / 2026-12-27 / 8801234567890
"""
PHONE_DOC_MASKED = """연락 [가림] / [가림] / [가림]
휴대 [가림]
장비구매팀, [가림], ☎ [가림]
의공학과

[가림]

[가림]
팀장 [가림]

☎ [가림]
담당자[[가림], ☎[가림]]
(☎ [가림], [가림] 차장)
| [가림] | [가림] |
연락처

[가림]
031/000/0000 / 02 100 2000 / 02-1055 / 1588-2048-300 / 3,040 x 3,036 / 06-512104 / 2026-12-27 / 8801234567890
"""


def test_f1_shapes_are_masked_in_the_stored_blob_and_the_app_copy_and_the_gate_numbers_are_split(inputs):
    add_notice_n3(inputs, [{'name': '00_규격서.pdf', 'ext': '.pdf', 'status': 'ok', 'chars': len(PHONE_DOC)}],
                  {'00_규격서.pdf': PHONE_DOC})
    json.dump([{'contract_no': 'C1', 'notice_no': 'N3'}], (inputs['work'] / 'freelink.json').open('w', encoding='utf-8'))
    assert build.main(argv(inputs)) == 0
    for path in (inputs['out'], inputs['app']):
        (row,) = rows(path, "SELECT text FROM spec_docs WHERE notice_no = 'N3'")
        assert zlib.decompress(row['text']).decode().replace('\r\n', '\n') == PHONE_DOC_MASKED  # 글 파일은 \r\n 으로 쓰였다
    m = meta(inputs['out'])
    # 남은 느슨한 모양: 표시 없는 `031/000/0000`·`02 100 2000`(전화 둘)과 13자리 제품코드 하나. 하나로 뭉친 pii_suspects 는 없다
    assert (m['pii_suspect_phones'], m['pii_suspect_emails'], m['pii_suspect_ids']) == ('2', '0', '1')
    assert 'pii_suspects' not in m and m['pii_remaining'] == '0'


@pytest.mark.parametrize('clash', ['same', 'app_is_ledger_building', 'app_is_ledger_previous', 'ledger_is_app_building',
                                   'ledger_is_app_previous', 'same_but_upper_case'])
def test_f5_output_paths_that_collide_are_refused_before_anything_changes(inputs, clash):
    out, app = inputs['out'], inputs['app']
    out.parent.mkdir(exist_ok=True)
    out_name, app_name = out.name, app.name
    paths = {'same': (out, out), 'app_is_ledger_building': (out, out.with_name(out_name + '.building')),
             'app_is_ledger_previous': (out, out.with_name(out_name + '.previous')),
             'ledger_is_app_building': (app.with_name(app_name + '.building'), app),
             'ledger_is_app_previous': (app.with_name(app_name + '.previous'), app),
             'same_but_upper_case': (out, out.with_name(out_name.upper()))}
    first, second = paths[clash]
    flags = argv(inputs)
    flags[flags.index('--output') + 1], flags[flags.index('--app-output') + 1] = str(first), str(second)
    before = {}
    for path in {first, second, out, app}:
        path.write_bytes(b'old ' + path.name.encode())
        before[path] = path.read_bytes()
    with pytest.raises(SystemExit):
        build.main(flags)
    assert {path: path.read_bytes() for path in before} == before
    assert sorted(p.name for p in out.parent.iterdir() if p.is_file()) == sorted(p.name for p in before)
