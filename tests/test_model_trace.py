import sqlite3
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from purchase_price.services import model_trace as service
from purchase_price.ui import model_trace as view

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def snapshot(tmp_path):
    path = tmp_path / 'trace.sqlite'
    with sqlite3.connect(path) as db:
        db.executescript('''
        CREATE TABLE meta(key TEXT, value TEXT);
        INSERT INTO meta VALUES ('schema','model-trace-sqlite-v1');
        CREATE TABLE trades(id INTEGER PRIMARY KEY, basis TEXT, model TEXT, model_key TEXT,
          maker TEXT, item TEXT, item_code TEXT, kind TEXT, date TEXT, institution TEXT,
          contract_no TEXT, notice_no TEXT, title TEXT, quantity REAL, unit TEXT,
          unit_price REAL, price_note TEXT, total_amount REAL, supplier TEXT, contract_type TEXT, key_specs TEXT);
        CREATE TABLE notices(notice_no TEXT, title TEXT, posted TEXT, url TEXT, spec_urls TEXT,
          budget INTEGER, award_amount INTEGER, winner TEXT, participants INTEGER, award_date TEXT);
        CREATE TABLE bidders(notice_no TEXT, rank INTEGER, company TEXT, amount INTEGER,
          rate REAL, remark TEXT, lot TEXT);
        INSERT INTO notices VALUES ('N1','공고','2026-01-01','https://example.com/n',
          '["https://example.com/s", "javascript:alert(1)"]',500,400,'업체A',3,'2026-01-02');
        INSERT INTO bidders VALUES ('N1',NULL,'탈락B',300,80,'하한선 미달','1'),
          ('N1',2,'업체B',400,90,'','1'),('N1',1,'업체A',350,85,'','1'),
          ('N1',NULL,'탈락A',200,70,'하한선 미달','1');
        ''')
        for row in [
            (1,'named','AB-12','ab12','42','C1','N1',100),
            (2,'named','AB-12','ab12','42','C1','N1',999),
            (3,'named','AB-12','ab12','42','C2',None,200),
            (4,'named','AB-123','ab123','42','C3',None,None),
            (5,'named','AB-12','ab12','43','C4',None,300),
            (6,'estimated','AB','ab','42','C5','N1',9999),
            (7,'estimated','AB-1','ab1','42','C6','N1',9999),
        ]:
            db.execute('''INSERT INTO trades(id,basis,model,model_key,item_code,contract_no,notice_no,unit_price,
              date,maker,item,key_specs,price_note) VALUES (?,?,?,?,?,?,?,?, '2026-01-01','제조사','품목','["규격 핵심"]','미확인')''', row)
    return path


def test_search_grouping_ranking_normalization(snapshot):
    found = service.find_models(snapshot, 'AB-12')
    assert [(r['item_code'], r['model_key'], r['trades'], r['priced']) for r in found] == [
        ('42','ab12',3,3), ('43','ab12',1,1), ('42','ab123',1,0)]
    assert service.find_models(snapshot, '-') == []
    assert service.find_models(snapshot, 'a') == []


def test_trades_detail_and_shared_market_price(snapshot):
    rows = service.trades(snapshot,'42','ab12')
    assert len(rows) == 3 and rows[0]['winner'] == '업체A'
    summary, period = service.market_summary(rows)
    assert (summary.priced_count, summary.low, summary.median, summary.high) == (3, 100, 200, 999)
    assert period.label == '최근 3년'
    assert service.market_summary([])[0].median is None
    assert service.top_winners(rows) == [('업체A',1)]
    notice, bidders = service.detail(snapshot,'N1')
    assert notice['budget'] == 500
    assert [r['company'] for r in bidders] == ['업체A','업체B','탈락A','탈락B']
    assert service.detail(snapshot,None) == (None,[])
    assert service.detail(snapshot,'missing') == (None,[])


def test_read_only_schema_and_download(snapshot,tmp_path,monkeypatch):
    before = snapshot.read_bytes()
    service.find_models(snapshot,'AB12')
    assert snapshot.read_bytes() == before
    with pytest.raises(sqlite3.OperationalError):
        service.find_models(tmp_path/'missing.sqlite','ab')
    assert not (tmp_path/'missing.sqlite').exists()
    with sqlite3.connect(snapshot) as db:
        db.execute("UPDATE meta SET value='wrong'")
    with pytest.raises(ValueError):
        service.find_models(snapshot,'ab')
    calls = []
    monkeypatch.setattr(service.radar,'download_current',lambda *a,**kw: calls.append(kw))
    service.download_current(object(),tmp_path)
    assert calls == [dict(state_name='model-trace-current',prefix='derived/v1/model-trace',
                          schema='model-trace-sqlite-v1',stem='model-trace')]


def test_table_numbers_and_links(snapshot):
    rows = view.table_rows(service.trades(snapshot,'42','ab12'))
    assert rows[0]['단위당 가격(원)'] == 100
    assert view.safe_url('javascript:alert(1)') is None
    assert view.safe_url('https://example.com') == 'https://example.com'


def test_search_limit_exact_priority_and_latest_trades(snapshot):
    with sqlite3.connect(snapshot) as db:
        for i in range(60):
            db.execute('''INSERT INTO trades(basis,model,model_key,item_code)
              VALUES ('named',?,?, '42')''', (f'AB-12-{i}', f'ab12{i}'))
        db.execute("UPDATE trades SET date='2026-12-01' WHERE id=3")
    found = service.find_models(snapshot, 'AB12')
    assert len(found) == 50
    assert [r['model_key'] for r in found[:2]] == ['ab12', 'ab12']
    assert service.trades(snapshot,'42','ab12')[0]['id'] == 3


def page(monkeypatch, path):
    monkeypatch.setattr(service,'download_current',lambda *args: (path,{}) if path else None)
    # No secrets/settings loading or remote work in AppTest.
    monkeypatch.setattr('purchase_price.ui.runtime_secrets.hydrate_streamlit_runtime_secrets',lambda: None)
    monkeypatch.setattr('purchase_price.config.get_settings',lambda: None)
    import streamlit as st
    st.cache_data.clear()
    app = AppTest.from_file(str(ROOT/'pages/24_모델_추적.py'))
    app.query_params['model'] = 'AB12'
    return app.run(timeout=30)


@pytest.mark.parametrize('source',['missing','broken'])
def test_page_unavailable(snapshot,monkeypatch,source):
    app = page(monkeypatch, snapshot.with_name('absent.sqlite') if source == 'broken' else None)
    assert not app.exception
    assert len(app.info) + len(app.warning) == 1


def test_menu_registration():
    text = (ROOT/'Home.py').read_text(encoding='utf-8')
    assert 'url_path="model-trace"' in text
    assert '_menu_link(model_trace_page' not in text  # 주소로만 열린다


def test_page_one_market_price_and_details_only_after_selection(snapshot, monkeypatch):
    app = page(monkeypatch, snapshot)
    assert not app.exception
    assert len(app.selectbox[0].options) == 3
    assert '3건' in app.selectbox[0].options[0]
    assert any('200원' in m.value and '최근 3년 거래 3건' in m.value for m in app.markdown)
    assert app.expander[0].label == '거래 3건 자세히 보기'
    assert len(app.dataframe) == 1
    assert not app.subheader and not app.info
    app.selectbox[0].select_index(1).run()
    assert not app.exception
    assert any('300원' in m.value and '거래가 적어 참고만 하세요' in m.value for m in app.markdown)
    assert len(app.dataframe) == 1 and not app.subheader
    app.selectbox[0].select_index(2).run()
    assert not app.exception
    assert any('1대 가격이 확인된 거래가 없습니다.' in x.value for x in app.caption)
    app.text_input[0].set_value('XXAB1XX').run()
    assert not app.exception
    assert any('명시 거래가 없습니다' in x.value for x in app.info)
    assert not app.dataframe and not app.subheader


def test_bulk_filter_only_appears_when_fifty_or_more(snapshot, monkeypatch):
    app = page(monkeypatch, snapshot)
    assert not app.checkbox
    with sqlite3.connect(snapshot) as db:
        db.execute("UPDATE trades SET quantity=50 WHERE id=1")
        db.execute("UPDATE trades SET quantity=49 WHERE id=2")
    app = page(monkeypatch, snapshot)
    assert not app.exception
    assert app.checkbox[0].label == '대량 구매(50개 이상)만 보기'
    assert len(app.dataframe[0].value) == 3
    app.checkbox[0].check().run()
    assert not app.exception
    assert len(app.dataframe[0].value) == 1
    assert app.dataframe[0].value.iloc[0]['수량'] == 50
    assert not app.subheader


def test_only_selected_trade_is_rendered(monkeypatch):
    from types import SimpleNamespace
    calls = []
    monkeypatch.setattr(view, 'render_detail', lambda path, row: calls.append((path, row)))
    selected = []
    monkeypatch.setattr(view.st, 'dataframe', lambda *a, **kw: SimpleNamespace(selection=SimpleNamespace(rows=selected)))
    rows = [dict(id=1), dict(id=2)]
    view.render_trades('snapshot', rows, key='k')
    assert calls == []
    selected.append(1)
    view.render_trades('snapshot', rows, key='k')
    assert calls == [('snapshot', rows[1])]


def test_linked_notice_details_and_missing_bidders(snapshot):
    def detail_app(path):
        from purchase_price.services import model_trace as service
        from purchase_price.ui import model_trace as view
        view.render_detail(path, service.trades(path, '42', 'ab12')[0])
    app = AppTest.from_function(detail_app, args=(str(snapshot),)).run()
    assert not app.exception
    assert any('낙찰업체 업체A' in x.value and '낙찰금액(공고 전체) 400원' in x.value for x in app.text)
    assert len(app.dataframe) == 1
    assert [b.label for b in app.button] == []
    with sqlite3.connect(snapshot) as db:
        db.execute('DELETE FROM bidders')
    app = AppTest.from_function(detail_app, args=(str(snapshot),)).run()
    assert not app.exception
    assert any('아직 모으지 않았거나' in x.value for x in app.info)
    assert not any('입찰 공고를 찾지 못했습니다' in x.value for x in app.info)


def test_model_trace_matches_price_investigation_with_exclusions_units_and_periods():
    import csv
    import gzip
    from datetime import date
    from decimal import Decimal

    from purchase_price.services import price_metrics as metrics
    from purchase_price.ui.result_summary import choose_period
    with gzip.open(ROOT/'data/price_exclusions.csv.gz', 'rt', encoding='utf-8') as source:
        excluded = next(csv.DictReader(source))['record_id']
    rows = [dict(id='a', unit='대', unit_price=1000, date='2022-01-01'),
            dict(id='b', unit='대', unit_price=2000, date='2022-02-01', quantity=50),
            dict(id=excluded, unit='대', unit_price=999999, date='2026-02-02'),
            dict(id='c', unit='', unit_price=3000, date='2022-03-01'),
            dict(id='d', unit='상자', unit_price=50000, date='2022-04-01'),
            dict(id='e', unit='대', unit_price=None, date='2026-01-01')]
    today = date(2026, 12, 27)
    actual, period = service.market_summary(rows, today=today)
    trades = [metrics.PriceTrade(record_id=r['id'], unit_price=Decimal(r['unit_price']),
                                unit=r['unit'], trade_date=r['date'],
                                quantity=Decimal(r['quantity']) if r.get('quantity') else None)
              for r in rows if r['unit_price'] is not None]
    choice = choose_period([t.trade_date for t in trades if t.entry_error_reason is None],
                           requested=None, user_chose=False, today=today)
    expected = metrics.summarize_same_model(trades, cutoff=choice.cutoff, preferred_unit='대')
    assert actual == expected
    assert period.label == '최근 5년'
    assert (actual.median, actual.priced_count, actual.entry_error_count, actual.other_unit_count) == (2000, 3, 1, 1)
    assert service.market_summary([dict(unit_price=1234, date='2010-01-01')], today=today)[1].label == '전체'


def test_a_numeric_unit_code_is_read_as_unknown(snapshot):
    with sqlite3.connect(snapshot) as db:
        db.execute("UPDATE trades SET unit = CASE id WHEN 3 THEN '166' ELSE '대' END")
    units = {row['id']: row['unit'] for row in service.trades(snapshot, '42', 'ab12')}
    assert units[3] == '' and units[1] == '대'


def test_top_winners_counts_notices_once():
    assert service.top_winners([
        dict(notice_no='N1', winner='A'), dict(notice_no='N1', winner='A'),
        dict(notice_no='N2', winner='A'), dict(notice_no='N3', winner='B'),
        dict(notice_no=None, winner='C')], n=1) == [('A', 2)]


@pytest.fixture
def with_specs(snapshot):
    import zlib
    with sqlite3.connect(snapshot) as db:
        db.execute('CREATE TABLE spec_docs(notice_no TEXT, seq INTEGER, name TEXT, status TEXT, chars INTEGER, url TEXT, text BLOB)')
        db.executemany('INSERT INTO spec_docs VALUES (?,?,?,?,?,?,?)', [
            ('N1', 2, '02_그림.pdf', 'empty', 0, None, None),
            ('N1', 0, '00_규격서.pdf', 'ok', 20, 'https://example.com/s0', zlib.compress('<b>본문</b> 규격 내용'.encode())),
            ('N1', 3, '03_묶음.zip::내역서.hwp', 'unsupported', 0, None, None),
            ('N1', 4, '04_없음.pdf', 'missing', 0, None, None),
            ('N9', 0, '00_다른공고.pdf', 'ok', 3, None, zlib.compress('다른'.encode())),
        ])
    return snapshot


def spec_app(path, trade_id):
    def detail_app(path, trade_id):
        from purchase_price.services import model_trace as service
        from purchase_price.ui import model_trace as view
        view.render_detail(path, next(r for r in service.trades(path, '42', 'ab12') if r['id'] == trade_id))
    return AppTest.from_function(detail_app, args=(str(path), trade_id)).run()


def test_spec_files_and_text_unpack_only_the_chosen_file(with_specs):
    files = service.spec_files(with_specs, 'N1')
    assert [f['name'] for f in files] == ['00_규격서.pdf', '02_그림.pdf', '03_묶음.zip::내역서.hwp', '04_없음.pdf']
    assert [bool(f['has_text']) for f in files] == [True, False, False, False]
    assert service.spec_text(with_specs, files[0]['doc_id']) == '<b>본문</b> 규격 내용'
    assert service.spec_text(with_specs, files[1]['doc_id']) is None and service.spec_text(with_specs, -1) is None


def test_spec_view_is_off_by_default_then_shows_text_per_file(with_specs):
    app = spec_app(with_specs, 1)
    assert not app.exception
    assert [t.label for t in app.toggle] == ['규격서 내용 보기'] and app.toggle[0].value is False
    assert not app.selectbox and not any('규격 내용' in x.value for x in app.text) and not app.expander
    app.toggle[0].set_value(True).run()
    assert not app.exception
    assert [o for o in app.selectbox[0].options] and len(app.selectbox[0].options) == 4
    assert any(x.value == '<b>본문</b> 규격 내용' for x in app.text)  # 글자 그대로, HTML 로 그리지 않는다
    assert not any('<b>' in m.value for m in app.markdown)
    for index, message in ((1, '그림으로 된 문서라'), (2, '형식의 파일은 글을 읽지 못했습니다'), (3, '글을 찾지 못했습니다')):
        app.selectbox[0].select_index(index).run()
        assert not app.exception
        assert any(message in c.value and '규격서 링크에서 확인하세요' in c.value for c in app.caption)
        assert not any('규격 내용' in x.value for x in app.text)


def test_spec_view_shows_nothing_without_specs_or_for_old_snapshots(with_specs, snapshot):
    assert not spec_app(with_specs, 3).toggle  # 공고와 이어지지 않은 거래
    with sqlite3.connect(with_specs) as db:
        db.execute("DELETE FROM spec_docs WHERE notice_no = 'N1'")
    assert not spec_app(with_specs, 1).toggle
    with sqlite3.connect(snapshot) as db:
        db.execute('DROP TABLE spec_docs')  # 옛 앱 자료: spec_docs 표가 없다
    app = spec_app(snapshot, 1)
    assert not app.exception and not app.toggle and len(app.dataframe) == 1
    assert service.spec_files(snapshot, 'N1') == []


def test_single_spec_file_has_no_picker(with_specs):
    with sqlite3.connect(with_specs) as db:
        db.execute("DELETE FROM spec_docs WHERE notice_no = 'N1' AND seq <> 0")
    app = spec_app(with_specs, 1)
    app.toggle[0].set_value(True).run()
    assert not app.exception and not app.selectbox
    assert any('규격 내용' in x.value for x in app.text)


def test_page_marks_both_modules_for_reload_in_dependency_order():
    import ast
    tree = ast.parse((ROOT/'pages'/'24_모델_추적.py').read_text(encoding='utf-8'))
    listed = next(ast.literal_eval(n.value) for n in tree.body
                  if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', '') == '_UI_RUNTIME_MARKERS')
    new = [name for name, marker in listed if marker == 'SPEC_DOCS_V1']
    assert new == ['purchase_price.services.model_trace', 'purchase_price.ui.model_trace']
    assert service.SPEC_DOCS_V1 and view.SPEC_DOCS_V1 and service.ONE_MARKET_PRICE_V1 and view.ONE_MARKET_PRICE_V1
