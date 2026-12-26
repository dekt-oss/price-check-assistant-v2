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


def test_search_grouping_ranking_normalization_and_series(snapshot):
    found = service.find_models(snapshot, 'AB-12')
    assert [(r['item_code'], r['model_key'], r['trades'], r['priced']) for r in found] == [
        ('42','ab12',3,3), ('43','ab12',1,1), ('42','ab123',1,0)]
    assert service.find_models(snapshot, '-') == []
    assert service.find_models(snapshot, 'a') == []
    assert [r['model_key'] for r in service.find_series(snapshot,'AB-12')] == ['ab1']
    assert {r['model_key'] for r in service.find_series(snapshot,'AB')} == {'ab','ab1'}
    assert service.find_series(snapshot,'') == []


def test_trades_detail_and_price_contract_deduplication(snapshot):
    rows = service.trades(snapshot,'42','ab12')
    assert len(rows) == 3 and rows[0]['winner'] == '업체A'
    assert service.price_summary(rows) == dict(count=2, low=None, median=None, high=None)
    assert service.price_summary(rows + [dict(contract_no='C9',unit_price=300)]) == dict(
        count=3,low=100,median=200,high=300)
    assert service.price_summary([])['count'] == 0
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


def test_summary_never_includes_estimated_and_winners_count_notices():
    rows = [dict(contract_no='C1',unit_price=100), dict(contract_no='C1',unit_price=900),
            dict(contract_no='C2',unit_price=200), dict(contract_no='C3',unit_price=300),
            dict(contract_no='E1',unit_price=9999,basis='estimated')]
    assert service.price_summary(rows) == dict(count=3, low=100, median=200, high=300)
    assert service.top_winners([
        dict(notice_no='N1',winner='A'), dict(notice_no='N1',winner='A'),
        dict(notice_no='N2',winner='A'), dict(notice_no='N3',winner='B'),
        dict(notice_no=None,winner='C')], n=1) == [('A',2)]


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


def test_page_multiple_models_small_sample_no_bidders_and_series(snapshot,monkeypatch):
    app = page(monkeypatch,snapshot)
    assert not app.exception
    assert len(app.selectbox[0].options) == 3
    assert '3건' in app.selectbox[0].options[0]
    assert any('참고 계약 2건' in x.value for x in app.markdown)
    assert any('낙찰업체 업체A' in x.value and '낙찰금액(공고 전체) 400원' in x.value for x in app.text)
    assert len(app.dataframe) == 4  # named and estimated, each with its bidders
    assert any('규격서로 추정한 같은 계열 거래' in x.value for x in app.subheader)
    app.selectbox[0].select_index(1).run()
    assert not app.exception
    assert any('입찰 공고를 찾지 못했습니다' in x.value for x in app.info)


def test_page_price_range_and_estimated_only(snapshot,monkeypatch):
    with sqlite3.connect(snapshot) as db:
        db.execute("UPDATE trades SET contract_no='C7' WHERE id=2")
    app = page(monkeypatch,snapshot)
    assert not app.exception
    assert any('가운데 **200원**' in m.value for m in app.markdown)
    app.text_input[0].set_value('AB1').run()
    assert not app.exception
    # Narrowing to an estimated series still leaves its own detail available.
    app.text_input[0].set_value('XXAB1XX').run()
    assert not app.exception
    assert any('명시 거래가 없습니다' in i.value for i in app.info)
    assert any('규격서로 추정한 같은 계열 거래' in s.value for s in app.subheader)
    assert not any('최저' in m.value for m in app.markdown)


@pytest.mark.parametrize('source',['missing','broken'])
def test_page_unavailable(snapshot,monkeypatch,source):
    app = page(monkeypatch, snapshot.with_name('absent.sqlite') if source == 'broken' else None)
    assert not app.exception
    assert len(app.info) + len(app.warning) == 1


def test_linked_notice_without_bidders_is_not_called_missing(snapshot,monkeypatch):
    with sqlite3.connect(snapshot) as db:
        db.execute('DELETE FROM bidders')
    app = page(monkeypatch,snapshot)
    assert not app.exception
    assert any('아직 모으지 않았거나' in x.value for x in app.info)
    assert not any('입찰 공고를 찾지 못했습니다' in x.value for x in app.info)


def test_box_and_single_prices_never_share_a_range():
    rows = [dict(contract_no=f'{unit}{i}', unit=unit, unit_price=price) for unit, price in
            (('개', 1000), ('상자', 50000), ('034', 9), (None, 1000), ('BOX', 50000)) for i in range(3)]
    got = service.price_summaries(rows)
    assert got['single'] == dict(count=6, low=1000, median=1000, high=1000)
    assert got['pack'] == dict(count=6, low=50000, median=50000, high=50000)


def test_one_letter_series_matches_exactly_only(snapshot):
    with sqlite3.connect(snapshot) as db:
        db.execute("UPDATE trades SET model_key='v' WHERE id=6")
    assert [r['id'] for r in service.find_series(snapshot,'V')] == [6]
    assert service.find_series(snapshot,'a') == []


def test_menu_registration():
    text = (ROOT/'Home.py').read_text(encoding='utf-8')
    assert 'url_path="model-trace"' in text
    assert 'st.page_link(model_trace_page, label="모델 추적"' in text
