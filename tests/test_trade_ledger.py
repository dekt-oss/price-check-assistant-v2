from decimal import Decimal
from html.parser import HTMLParser
from types import SimpleNamespace

import pytest

from purchase_price.ui import result_board, table_actions, theme
from purchase_price.ui import trade_ledger as ledger


@pytest.mark.parametrize(('buyer', 'group'), [
    ('서울특별시서울의료원', '병원·보건'), ('대한적십자사 통영적십자병원', '병원·보건'),
    ('인하대학교 의과대학 부속병원', '대학병원'), ('전북특별자치도 익산시 보건소', '병원·보건'),
    ('전남광주통합특별시 구례소방서', '소방'), ('제주특별자치도 소방안전본부', '소방'),
    ('국립소방병원', '병원·보건'), ('보건복지부 국립재활원', '병원·보건'), ('보건복지부 국립정신건강센터', '병원·보건'), ('중앙119구조본부', '소방'), ('육군 제1191부대', '그 밖'), ('제119보병여단', '그 밖'),
    ('승일희망재단', '그 밖'), ('한국공항공사 양양공항', '그 밖'),
    ('전북대학교', '그 밖'), ('서울특별시의회', '그 밖'), ('운영위원회', '그 밖'),
    ('국회의원회', '그 밖'), ('행복의원', '병원·보건'), ('', '그 밖'), (None, '그 밖'),
    ('서울대학교병원', '대학병원'), ('학교법인 ○○학원 ○○대학교 ○○병원', '대학병원'),
    ('연세대학교 의료원', '대학병원'), ('○○대학교 치과병원', '대학병원'),
    ('○○대학교 수의과대학 동물병원', '병원·보건'), ('○○대학교 산학협력단', '그 밖'), ('○○대학교', '그 밖'),
])
def test_buyer_groups(buyer, group):
    assert ledger.buyer_group(buyer) == group


def test_university_hospital_choice_keeps_only_university_hospital_trades():
    rows = [row(1, 구매처='서울대학교병원'), row(2, 구매처='서울특별시서울의료원'), row(3, 구매처='○○대학교')]
    assert ledger.select_rows(rows, table_actions.TradeFilter(), group='대학병원') == rows[:1]
    assert ledger.select_rows(rows, table_actions.TradeFilter(), group='병원·보건') == rows[1:2]


def row(i, price=100, day='2026-01-01', **extra):
    return {'원천기록': f'delivery:R{i}|change:00|line:1', '가격': price, '거래일': day,
            '구매처': '가 병원', '판매처': '가 업체', '사업명': '장비 구매', '단위': '대',
            '수량': 1, '총액': price, **extra}


def test_stable_sort_missing_prices_dates_and_limit_after_sort():
    rows = [row(1), row(2, 100, ''), row(3, None, '2026-02-01'), row(4), row(5, 50), row(6, 200)]
    def ids(rows):
        return [r['원천기록'] for r in rows]
    assert ids(ledger.sort_rows(rows, '최신순')) == ids([rows[i] for i in [2, 0, 3, 4, 5, 1]])
    assert ids(ledger.sort_rows(rows, '싼 순')) == ids([rows[i] for i in [4, 0, 3, 1, 5, 2]])
    assert ids(ledger.sort_rows(rows, '비싼 순')) == ids([rows[i] for i in [5, 0, 3, 1, 4, 2]])
    rows = [row(i, i, **{'사업명': f'project-{i:04}'}) for i in range(305)]
    html = ledger.ledger_html(rows, priced_ids=set(), key='x', order='비싼 순')
    assert html.count('type="radio"') == 300
    assert 'project-0304' in html and 'project-0004' not in html
    assert '더 보기 (290줄)</span><b>접기</b></label><span class="pc-ledger-limit">단가가 높은 순 300건만' in html
    assert html.index('class="pc-ledger-limit"') < html.index('class="pc-ledger-details"')
    assert 'display:inline-block' in theme.LEDGER_CSS and 'margin:0 8px 8px' in theme.LEDGER_CSS


def test_combined_filters_and_bins_use_only_priced_record_ids():
    rows = [row(1, 100), row(2, 150), row(3, 150, **{'단위': '개'}),
            row(4, 150, **{'구매처': '소방서'}), row(5, 150, '2025-01-01'),
            row(6, 150, **{'판매처': '나 업체'})]
    picked = ledger.select_rows(rows, table_actions.TradeFilter(supplier='가 업체', year='2026'),
                                group='병원·보건', bounds=(Decimal(100), Decimal(200)),
                                priced_ids={r['원천기록'] for r in rows if r['단위'] == '대'}, order='비싼 순')
    assert picked == [rows[1], rows[0]]
    assert ledger.select_rows(rows, table_actions.TradeFilter(), group='그 밖') == []
    assert '이 조건에 맞는 거래가 없습니다' in ledger.ledger_html([], priced_ids=set(), key='x')


def test_source_formatted_won_prices_sort_filter_and_render_as_numbers():
    rows = [row(1, '4,400,000원'), row(2, '3,000,000원'), row(3, '미확인')]
    assert ledger.sort_rows(rows, '싼 순') == [rows[1], rows[0], rows[2]]
    assert ledger.select_rows(rows, table_actions.TradeFilter(), bounds=(Decimal(4000000), Decimal(4500000)),
                              priced_ids={r['원천기록'] for r in rows}) == rows[:1]
    html = ledger.ledger_html(rows, priced_ids=set(), key='won')
    assert '4,400,000원' in html and '3,000,000원' in html
    assert '<b>미확인</b>' not in html


def test_bin_ranges_match_graph_and_boundary_tail_counts():
    prices = [Decimal(p) for p in (10, 100, 100, 110, 120, 1000)]
    summary = SimpleNamespace(median=Decimal(105), priced_trades=[SimpleNamespace(unit_price=p) for p in prices])
    bins = result_board.build_price_bins(summary, quote=Decimal(115))
    ranges = ledger.price_ranges(summary, Decimal(115))
    assert (None, bins.start) in ranges.values() and (bins.end, None) in ranges.values()
    assert sum(int(label.rsplit('(', 1)[1][:-1]) for label in ranges) == len(prices)
    for i in range(len(bins.counts)):
        low = bins.start + i * bins.step
        assert (low, low + bins.step) in ranges.values()


def test_html_escaping_radio_accessibility_no_checked_and_units():
    class Inputs(HTMLParser):
        def __init__(self):
            super().__init__()
            self.inputs = []

        def handle_starttag(self, tag, attrs):
            if tag == 'input':
                self.inputs.append(dict(attrs))

    rows = [row(1, **{'사업명': '<script>"&', '구매처': '<img onerror="bad">', '단위': 'SET'})]
    html = ledger.ledger_html(rows, priced_ids=set(), key='"<bad>')
    parser = Inputs()
    parser.feed(html)
    assert len(parser.inputs) == 1 and 'checked' not in parser.inputs[0]
    assert parser.inputs[0]['aria-label'].endswith('거래 상세')
    assert '<script>' not in html and '&lt;script&gt;&quot;&amp;' in html
    assert '1SET 기준' in html and '가격 계산에서 뺌' in html
    assert 'target="_blank" rel="noopener"' in html
    used = ledger.ledger_html(rows, priced_ids={rows[0]['원천기록']}, key='x')
    assert '가격 계산에서 뺌' not in used
    assert 'input:focus-visible' in theme.LEDGER_CSS
    assert 'input {display:none' not in theme.LEDGER_CSS
    assert '@media(max-width:1100px)' in theme.LEDGER_CSS
    # 좁은 화면에서 단가·납품업체를 옆으로 밀지 않는다
    assert '@container (max-width:528px)' in theme.LEDGER_CSS and 'overflow-x' not in theme.LEDGER_CSS


def test_apptest_filters_supplier_sync_clear_and_stale_options():
    from streamlit.testing.v1 import AppTest

    def app():
        from decimal import Decimal
        from types import SimpleNamespace

        import streamlit as st

        from purchase_price.ui import result_board, table_actions, trade_ledger

        rows = [
            {'원천기록': 'a', '가격': 100, '구매처': '가 병원', '판매처': '가 업체', '거래일': '2026-01-01'},
            {'원천기록': 'b', '가격': 200, '구매처': '소방서', '판매처': '나 업체', '거래일': '2025-01-01'},
            {'원천기록': 'c', '가격': 150, '구매처': '대학교', '판매처': '가 업체', '거래일': ''},
        ]
        if st.session_state.get('narrow'):
            rows = rows[1:2]
        summary = SimpleNamespace(median=Decimal(150), priced_trades=[
            SimpleNamespace(record_id=r['원천기록'], unit_price=Decimal(r['가격'])) for r in rows])
        st.markdown(f'시장단가 {summary.median}원')
        st.markdown(result_board.price_bins_html(summary))
        table_actions.remember_tab_target('q', 'tabs', '거래 내역')
        tabs = table_actions.result_tabs(['거래 내역', '납품업체'], result_key='q', tabs_key='tabs')
        with tabs[0]:
            selected, ids, order = trade_ledger.render_conditions(rows, summary=summary, quote=None,
                                                                 quote_key='q', period_label='최근 3년')
            st.markdown(trade_ledger.ledger_html(selected, priced_ids=ids, key='q', order=order))
            st.text(f"supplier={table_actions.get_filter('q').supplier};count={len(selected)}")
        with tabs[1]:
            def picked():
                table_actions.set_filter('q', supplier='나 업체')
                table_actions.show_trade_tab('q')
            st.button('납품업체 행 선택', on_click=picked)
            st.button('기간 축소', on_click=lambda: st.session_state.update(narrow=True))
            st.button('새 검색', on_click=table_actions.clear_all_filters)

    at = AppTest.from_function(app).run()
    assert not at.exception
    market = [m.value for m in at.markdown][:2]
    group_key = 'trade_filter::q::ledger::최근 3년::group'
    supplier_key = 'trade_filter::q::ledger::최근 3년::supplier'

    def _group(app):
        return next(g for g in app.get('button_group') if g.key == group_key)

    _group(at).set_value('병원·보건').run()
    assert not at.exception
    assert [m.value for m in at.markdown][:2] == market
    assert 'count=1' in at.text[0].value and any('3건 중 1건' in c.value for c in at.caption)
    assert at.session_state['tabs'] == '거래 내역'
    next(b for b in at.button if b.label == '전체 보기').click().run()
    next(b for b in at.button if b.label == '납품업체 행 선택').click().run()
    assert at.selectbox(key=supplier_key).value == '나 업체'
    at.selectbox(key=supplier_key).select('가 업체').run()
    assert 'supplier=가 업체;count=2' in at.text[0].value
    next(b for b in at.button if b.label == '기간 축소').click().run()
    assert not at.exception and at.selectbox(key=supplier_key).value == ''
    _group(at).set_value('소방').run()
    next(b for b in at.button if b.label == '새 검색').click().run()
    assert not at.exception and at.session_state[group_key] == ''


def test_line_breaks_in_names_do_not_break_the_table():
    data = row(1, 구매처='가\n\n병원', 사업명='장비\r\n\r\n구매')
    html = ledger.ledger_html([data], priced_ids={data['원천기록']}, key='k')
    assert '가 병원' in html and '장비 구매' in html and '가\n' not in html


def test_excluded_unit_reason_and_machine_aliases_are_escaped():
    rows = [row(1), row(2, **{"단위": "개"}), row(3, **{"단위": "SET"}), row(4, **{"단위": "<box>"})]
    html = ledger.ledger_html(rows, priced_ids={rows[0]["원천기록"]}, key="units")
    assert "단위가 달라(개) 가격 계산에서 뺌" in html
    assert "단위가 달라(SET)" not in html
    assert "단위가 달라(&lt;box&gt;) 가격 계산에서 뺌" in html
    assert '<small class="pc-ledger-out">가격 계산에서 뺌</small>' in html
    only_other = ledger.ledger_html(rows[1:2], priced_ids={rows[0]["원천기록"]}, key="units", main_unit="대")
    assert "단위가 달라(개) 가격 계산에서 뺌" in only_other
