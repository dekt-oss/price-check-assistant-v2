"""The result screen keeps prices visible and moves evidence into exactly six tabs."""

import dataclasses
import json

import pytest
from streamlit.proto.WidgetStates_pb2 import WidgetState
from streamlit.testing.v1 import AppTest
from test_category_market import _Record, _trade
from test_result_board_render import PAGE, _outside_tabs, _state, _tab_texts, _texts

from purchase_price.services import category_market as cm
from purchase_price.services.track_b_db_quote_comparison import TrackBReferenceCandidate
from purchase_price.ui import award_history, spec_conditions

LABELS = ["가격정보", "다른 모델", "구매·납품", "규격·입찰", "유지보수", "허가·안전"]


@pytest.fixture
def market(monkeypatch):
    import streamlit as st

    monkeypatch.setattr(st, "page_link", lambda *a, **k: None)
    monkeypatch.setattr(award_history, "enabled", lambda: False)
    monkeypatch.setattr(spec_conditions, "load", lambda: {})
    return cm.build_category_market([
        _trade("90000000", model="AX1", supplier="가 상사", institution="가 병원", number="1"),
        _trade("100000000", model="AX2", supplier="나 상사", institution="나 병원", number="2"),
        _trade("110000000", model="AX2", supplier="나 상사", institution="다 병원", number="3"),
    ], product_name="가스 마취기", codes=(cm.DetailCode("4227250101", "가스마취기"),))


def render(state):
    if state.get('track_b') is not None and not state['track_b'].candidates and state['track_b'].status == 'success':
        state['track_b'] = dataclasses.replace(state['track_b'], reference_candidates=(
            TrackBReferenceCandidate(source_record_id="ref", product_title="가스 마취기", price=None,
                                     reference_reason="비슷한 품목", raw_object_key="", transaction_date="2026-03-01"),
        ))
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state["home_unified_search_result"] = state
    app.run()
    assert not app.exception, [str(e.value) for e in app.exception]
    assert [t.label.split(" (")[0] for t in app.tabs] == LABELS
    def walk(node):
        yield node
        for child in getattr(node, 'children', {}).values():
            yield from walk(child)

    nodes = list(walk(app.main))
    prices = [i for i, node in enumerate(nodes) if node.type == 'markdown' and 'id="purchase-price-line-v1"' in str(node.value)]
    if prices:
        assert len(prices) == 1 and prices[0] < next(i for i, node in enumerate(nodes) if node.type == 'tab')
    return app


def assert_only(tabs, index, text):
    assert text in _tab_texts(tabs[index])
    assert all(text not in _tab_texts(tab) for i, tab in enumerate(tabs) if i != index)


@pytest.mark.parametrize("direct", [False, True])
def test_price_and_evidence_locations(market, direct):
    state = _state("6500000", source=None if direct else [])
    state["category_market"] = market
    app = render(state)
    outside = _texts(_outside_tabs(app))
    assert "purchase-price-line-v1" in outside
    assert ("4,400,000원" if direct else "100,000,000원") in outside
    assert ("시장단가 · 1대" if direct else "제품군 시세 · 1대") in outside
    # 제품군 이름은 그 모델의 가격이 아닐 때만, 숫자보다 먼저 나온다.
    group = '<div class="pc-price-group">가스 마취기<small>'
    assert (group in outside) is not direct
    assert direct or outside.index(group) < outside.index('<dd class="pc-price-value">100,000,000원')
    assert "pc-spy" not in outside and "cm-reference-heading" not in outside
    assert outside.count("거래가 없어, 이 제품군 전체의 시세를 보여줍니다") == (0 if direct else 1)
    assert_only(app.tabs, 0, "가격 분포" if direct else "연도별 시세")
    assert_only(app.tabs, 1, "같은 품목 모델" if direct else "많이 거래된 모델")
    assert_only(app.tabs, 2, "rl-who" if direct else "##### 구매 기관")
    assert_only(app.tabs, 3, "입찰·계약 참고자료")
    assert_only(app.tabs, 5, "##### 식약처 원자료")
    assert 'class="pc-metrics"' not in _tab_texts(app.tabs[0])
    assert [e.label for e in app.expander if "견적 조건" in e.label] == ["견적 조건 · 자료 기준"]


def test_product_overview_uses_same_tabs_and_keeps_model_picker(market):
    record = _Record("허가1", "AX1", "등록업체")
    app = render({"route": "product_overview", "heading": "가스 마취기", "search_text": "가스 마취기",
                  "overview_records": [record], "overview_crosslinks": [], "category_market": market})
    assert "100,000,000원" in _texts(_outside_tabs(app))
    assert_only(app.tabs, 0, "연도별 시세")
    assert_only(app.tabs, 1, "많이 거래된 모델")
    assert_only(app.tabs, 1, "##### 업체별 모델과 나라장터 가격")
    assert_only(app.tabs, 2, "##### 구매 기관")
    assert_only(app.tabs, 5, "##### 분류번호·등급별")
    assert app.tabs[5].dataframe[0].value.iloc[0]['등급'] == "3"
    assert app.tabs[1].selectbox[0].label == "다른 모델 고르기"


def test_category_supplier_selection_filters_buyers_and_keeps_market_price(market):
    state = {**_state(None, source=[]), "category_market": market}
    app = render(state)
    price = next(m.value for m in app.markdown if 'id="purchase-price-line-v1"' in m.value)
    supplier = next(f for f in app.tabs[2].dataframe if (f.key or '').startswith('cm_suppliers::'))
    name = supplier.value.iloc[0]['납품업체']
    widgets = app._tree.get_widget_states()
    widgets.widgets.append(WidgetState(id=supplier.proto.id, string_value=json.dumps(
        {'selection': {'rows': [0], 'columns': [], 'cells': []}},
    )))
    app._run(widget_state=widgets)
    assert not app.exception
    buyers = next(f for f in app.tabs[2].dataframe if (f.key or '').startswith('cm_buyers::'))
    assert set(buyers.value['납품업체']) == {name}
    assert len(buyers.value) == sum(t.trade.supplier == name for t in market.equipment)
    assert price == next(m.value for m in app.markdown if 'id="purchase-price-line-v1"' in m.value)


def test_lookup_failure_is_not_labelled_as_no_trades(market):
    state = _state(None)
    state['track_b'] = dataclasses.replace(state['track_b'], status="unavailable", candidates=())
    state['category_market'] = market
    app = render(state)
    text = _texts(app.warning) + _texts(app.markdown) + _texts(app.info)
    assert "가격 자료에 연결하지 못했습니다" in text
    assert "거래가 없어, 이 제품군 전체의 시세를 보여줍니다" not in text
    assert "이 모델과 같은 제품으로 확인된 나라장터 거래가 없습니다" not in text


def test_fallback_warning_is_once_and_preserves_the_reason(market):
    state = {**_state(None, source=[]), "fallback_market": market,
             "model_alternatives": {"fallback_code": "4227250101", "fallback_reason": "모델 이름 철자 일치"}}
    app = render(state)
    text = _texts(app.markdown)
    assert text.count("철자가 비슷한 모델이 속한 제품군의 시세입니다") == 1
    assert "거래가 없어, 이 제품군 전체의 시세를 보여줍니다" not in text
    assert "모델 이름 철자 일치" in _texts(app.tabs[0].caption)
    assert 'id="purchase-category-fallback-v1"' in _tab_texts(app.tabs[0])


def test_reference_price_keeps_the_data_warnings_outside_the_tabs(market):
    state = {**_state(None, source=[]), "category_market": market, "track_b_refresh_failed": True,
             "track_b_data_as_of": "2020-01-01"}
    outside = _texts(_outside_tabs(render(state)))
    assert outside.count("거래가 없어, 이 제품군 전체의 시세를 보여줍니다") == 1
    assert "2020-01-01" in outside and "purchase-result-chips-v1" in outside


def test_reference_price_without_any_priced_trade_does_not_promise_one(market):
    empty = cm.build_category_market([], product_name="가스 마취기", codes=market.codes,
                                     identity_records=[_Record("허가1", "AX1", "등록업체")])
    assert empty is not None and empty.level.median is None
    outside = _texts(_outside_tabs(render({**_state(None, source=[]), "category_market": empty})))
    assert "이 제품군에도 1대 가격을 계산할 거래가 없습니다" in outside
    assert "시세를 보여줍니다" not in outside


@pytest.mark.parametrize("direct", [False, True])
def test_tab_titles_count_what_the_tabs_list(market, direct):
    state = _state("6500000", source=None if direct else [])
    state["category_market"] = market
    titles = [t.label for t in render(state).tabs]
    # 직접 거래: 거래 6건, 다른 모델 2개(AX1·AX2). 없으면 제품군 거래 3건, 모델 등록 수는 식약처 자료가 없어 0 → 숫자 없음.
    assert titles[0] == ("가격정보 (6)" if direct else "가격정보 (3)")
    assert titles[1] == ("다른 모델 (2)" if direct else "다른 모델")
    assert titles[2] == "구매·납품 (2)"
    assert titles[5] == "허가·안전"
