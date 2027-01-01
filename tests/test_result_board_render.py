"""품목 검토 화면 위쪽(C안 PR 2a)이 실제로 그려지는지: 같은 제품 거래가 있는 결과를 AppTest 로 한 번 그린다."""

from __future__ import annotations

import dataclasses
import importlib
import pathlib
import re
from concurrent.futures import Future
from decimal import Decimal

import pytest

from purchase_price.domain import MatchGrade
from purchase_price.evidence_domain import UnitPriceBasis
from purchase_price.schemas import ProductQuery
from purchase_price.services.purchase_review import PurchaseReviewInput
from purchase_price.services.track_b_db_quote_comparison import (
    TrackBQuoteCandidate,
    TrackBQuoteComparison,
    TrackBReferenceCandidate,
)

AppTest = importlib.import_module("streamlit.testing.v1").AppTest
PAGE = pathlib.Path(__file__).resolve().parents[1] / "pages" / "1_대시보드.py"


def _candidate(
    i: int,
    price: str,
    supplier: str,
    *,
    calculated: bool = False,
) -> TrackBQuoteCandidate:
    return TrackBQuoteCandidate(
        unit_price_basis=UnitPriceBasis.CALCULATED_UNIT_PRICE if calculated else UnitPriceBasis.SOURCE_UNIT_PRICE,
        match_grade=MatchGrade.B if calculated else MatchGrade.A,
        source_record_id=f"r{i}",
        product_title="환자감시장치",
        price=Decimal(price),
        match_note="",
        delta_percent=None,
        raw_object_key="",
        amount_check="",
        transaction_date=f"2026-0{1 + i % 9}-1{i % 9}",
        supplier=supplier,
        demand_institution=f"기관{i}",
        quantity=Decimal("1"),
        unit="대",
        model_name="M40",
    )


def _state(quote: str | None, source: list[str] | None = None, calculated: list[str] | None = None) -> dict:
    prices = source if source is not None else ["4000000", "4400000", "4400000", "4400000", "4800000", "5200000"]
    rows = [(p, False) for p in prices] + [(p, True) for p in calculated or []]
    track_b = TrackBQuoteComparison(
        status="success",
        candidates=tuple(
            _candidate(i, p, "가업체" if i % 2 else "나업체", calculated=calc) for i, (p, calc) in enumerate(rows)
        ),
        examined=len(rows),
    )
    return {
        "route": "workspace",
        "search_text": "M40",
        "heading": "M40",
        "review_input": PurchaseReviewInput(
            model_name="M40", quote_unit_price=Decimal(quote) if quote else None
        ),
        "query": ProductQuery(model_name="M40"),
        "track_b": track_b,
        "mfds_procurement_crosslinks": [],
        "same_product_identity": (),
        "exact_identity_crosslinks": [],
        "model_probe_used": False,
    }


def _render(quote: str | None, **kw):
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state["home_unified_search_result"] = _state(quote, **kw)
    app.run()
    return app


def _html(app) -> str:
    return " ".join(str(m.value) for m in app.markdown)


def test_result_top_has_section_bar_judge_and_answers_with_a_quote() -> None:
    app = _render("6500000")
    assert not app.exception, [str(e.value) for e in app.exception]
    html = _html(app)
    for needle in ("purchase-price-line-v1", "purchase-judge-v1", "purchase-answer-board-v1", "시장단가", "납품업체"):
        assert needle in html, needle
    assert "내 견적가 6,500,000원은" in html
    assert "판정 기준 3,520,000~5,280,000원 (시장단가 ±20%)" in html
    assert "purchase-workspace-runtime-v43" in html
    assert "검토 의견" not in html and not any("[가격 검토 의견]" in str(c.value) for c in app.code)  # 2026-12-26 소유자 결정
    assert html.count('class="pc-pt') == 6 and "?q=" in html  # 거래 한 건이 점 하나, 업체는 링크
    assert "입찰·계약 참고자료" in html or any("입찰·계약 참고자료" in str(m.value) for m in app.markdown)


def test_result_top_without_a_quote_gives_the_guide_sentence() -> None:
    app = _render(None)
    assert not app.exception, [str(e.value) for e in app.exception]
    html = _html(app)
    assert "견적 단가를 넣으면 시장단가 4,400,000원과 비교해 드립니다" in html
    assert "판정 기준 3,520,000" not in html


@pytest.mark.parametrize('pending', [False, True])
def test_warning_is_once_in_price_card_and_sources_once_in_left_column_even_after_redraw(monkeypatch, pending):
    from purchase_price.ui import result_board, same_item_cache

    state = _state('6500000')
    state['track_b'] = dataclasses.replace(state['track_b'], candidates=tuple(
        dataclasses.replace(c, business_name='소방 구급차 구매',
                            source_record_id=f'delivery:TEST{i:08}|change:00|line:1')
        for i, c in enumerate(state['track_b'].candidates)
    ))
    if pending:
        state['same_item_pending'] = {'ready': True}
        future = Future()
        future.set_result({'crosslinks': [], 'market': None, 'cache': 'hit'})
        monkeypatch.setattr(same_item_cache, 'take', lambda _: future)
    calls = []
    original = result_board.answer_html

    def capture(*args, **kwargs):
        html = original(*args, **kwargs)
        calls.append(html)
        return html

    monkeypatch.setattr(result_board, 'answer_html', capture)
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state['home_unified_search_result'] = state
    app.run()
    assert not app.exception, [str(e.value) for e in app.exception]
    assert len(calls) == 2
    price_boards = [board for board in calls if '<section id="rl-price">' in board]
    assert len(price_boards) == 1
    for board in price_boards:
        price = board[board.index('<section id="rl-price">'):board.index('</section>')]
        warning = "비교 거래 6건 중 6건(100%)의 사업명에 &#x27;구급차&#x27;·&#x27;소방&#x27; 관련 말이 있습니다. 묶음 구매인지 원문을 확인하세요."
        assert price.count(warning) == board.count(warning) == 1
        assert board.count('최근 거래 원문') == 1
        assert board.index('</section>') < board.index('purchase-basis-v1') < board.index('최근 거래 원문') < board.index('pc-answer-side')
    html = _html(app)
    assert html.count('최근 거래 원문') == 1 and html.count('묶음 구매인지 원문을 확인하세요.') == 1


def test_judge_uses_the_priced_median_not_the_mixed_in_calculated_prices() -> None:
    """원문 단가 100/110/120만 + 계산 단가 180~210만: 판정 줄·답 구역 어디에도 계산 단가가 가운데 값으로 나오지 않는다."""

    app = _render(
        "1100000",
        source=["1000000", "1100000", "1200000"],
        calculated=["1800000", "1900000", "2000000", "2100000"],
    )
    assert not app.exception, [str(e.value) for e in app.exception]
    html = _html(app)
    assert "시장단가와 같습니다" in html
    assert "판정 기준 880,000~1,320,000원 (시장단가 ±20%)" in html
    assert "실제 거래 1,000,000~1,200,000원" not in html
    assert "가격 계산에 쓴 거래 3건" in html
    judge = next(str(m.value) for m in app.markdown if 'id="purchase-judge-v1"' in str(m.value))
    board = next(str(m.value) for m in app.markdown if "purchase-answer-board-v1" in str(m.value))
    price = board[board.index('<section id="rl-price">'):board.index('</section>')]
    assert "1,800,000" not in judge + price and "1,100,000원" in price
    assert board.count("1,800,000원 (판정에는 쓰지 않음)") == 1  # 참고 줄도 이제 왼쪽 열 안에 있다


def test_judge_line_names_amount_percent_and_keeps_basis_and_general_check() -> None:
    app = _render("6500000")
    html = _html(app)
    assert "시장단가보다 <em" in html and "원(" in html and "높습니다" in html
    judge = next(str(m.value) for m in app.markdown if 'id="purchase-judge-v1"' in str(m.value))
    assert "같은 제품" not in judge  # 거래 기준 문장은 답 세 칸 아래로 내렸다
    assert "같은 제품" in _basis(app) and "건 기준" in _basis(app)
    # 일반 안내는 위쪽 띠에서 빠지고 접힌 상세 자료와 견적 조건 줄에 남는다.
    captions = _texts(app.caption)
    assert "VAT·설치·옵션 조건이 같은지는 따로 확인해야 하며" in captions
    assert "나라장터 거래가 같은 조건이었는지는 따로 확인해야 합니다" in captions


def test_distribution_is_not_drawn_with_fewer_than_three_priced_trades() -> None:
    app = _render("1100000", source=["1000000", "1200000"], calculated=["1500000"])
    assert not app.exception, [str(e.value) for e in app.exception]
    assert "pc-pt" not in _html(app)


def _basis(app) -> str:
    return next(str(m.value) for m in app.markdown if "purchase-basis-v1" in str(m.value))


def _judge(app) -> str:
    return next(str(m.value) for m in app.markdown if 'id="purchase-judge-v1"' in str(m.value))


def test_undecided_quote_does_not_use_stats_difference_and_shows_reference_line() -> None:
    """원문 100·120만 + 계산 180~210만, 견적 110만: 판정하지 않음, 계산 단가 포함 값은 참고 한 줄에만."""

    app = _render("1100000", source=["1000000", "1200000"], calculated=["1800000", "1900000", "2000000", "2100000"])
    assert not app.exception, [str(e.value) for e in app.exception]
    judge = _judge(app)
    assert "내 견적가 1,100,000원은 판정하지 않았습니다." in judge
    for bad in ("40.5%", "750,000", "1,850,000원보다"):
        assert bad not in judge
    assert "1,850,000" not in judge
    assert _basis(app).count("1,850,000") == 1 and "판정에는 쓰지 않음" in _basis(app)


def test_only_calculated_prices_say_so_in_judge_and_answers() -> None:
    app = _render("1100000", source=[], calculated=["1800000", "1900000", "2000000"])
    assert not app.exception, [str(e.value) for e in app.exception]
    judge = _judge(app)
    assert "모두 총액÷수량으로 계산한 단가라 가격 계산에 쓸 거래가 없습니다" in judge
    assert "같은 제품 거래 3건 · 가격 계산에 쓸 거래 없음" in _html(app)


def test_judge_without_a_quote_uses_summary_count_and_range_not_stats() -> None:
    """견적 없음 + 원문 100·120만 + 계산 180~210만: 판정 줄에 계산 단가 포함 범위·6건 기준이 없다."""

    app = _render(None, source=["1000000", "1200000"], calculated=["1800000", "1900000", "2000000", "2100000"])
    assert not app.exception, [str(e.value) for e in app.exception]
    judge, basis = _judge(app), _basis(app)
    assert "2,100,000" not in judge
    assert "6건 기준" not in judge + basis and "2건 기준" in basis
    assert "1,100,000원" in judge and "실제 거래" not in judge and "근거 수준" not in judge


# ── 근거 구역 탭 넷 (C안 PR 2b) ──


def _outside_tabs(app) -> list:
    """탭 블록의 자손이 아닌 요소만. AppTest 는 탭 안팎을 가리지 않고 평평하게 돌려주므로 트리를 직접 걷는다."""

    found: list = []

    def walk(block) -> None:
        for child in getattr(block, "children", {}).values():
            if getattr(child, "type", None) == "tab":
                continue
            if hasattr(child, "children"):
                walk(child)
            else:
                found.append(child)

    walk(app.main)
    return found


def _texts(elements) -> str:
    return " ".join(str(getattr(e, "value", "")) for e in elements)


def _tab_names(app) -> list[str]:
    return [tab.label.split(" (")[0] for tab in app.tabs]


def _tab_texts(tab) -> str:
    out: list[str] = []

    def walk(block) -> None:
        for child in getattr(block, "children", {}).values():
            if hasattr(child, "children"):
                walk(child)
            else:
                out.append(str(getattr(child, "value", "")))

    walk(tab)
    return " ".join(out)


def test_evidence_is_four_tabs_in_the_asked_order_with_counts() -> None:
    app = _render("6500000")
    assert not app.exception, [str(e.value) for e in app.exception]
    assert _tab_names(app) == ["가격정보", "다른 모델", "구매·납품", "규격·입찰", "유지보수", "허가·안전"]
    trades, models, suppliers, specs, _maintenance, safety = (_tab_texts(t) for t in app.tabs)
    assert "전체 6건 모두 가격 계산에 썼습니다" in trades
    assert "가격 분포" in trades and "입찰·계약 참고자료" in specs
    assert "가격 분포" not in models + suppliers + specs + safety
    # 조건·장부 다음에 접힌 원본 표, 펼쳐진 연도별 추이, 접힌 단위·조건별 표가 이어진다.
    positions = [trades.index(m) for m in ("이 조건은 거래 내역에만 적용됩니다", 'class="pc-ledger"', "#### 연도별 가격 추이", "물가 보정 없이", "##### 단위·조건별")]
    assert positions == sorted(positions)
    expanders = {e.label: e for e in app.tabs[0].expander}
    assert not expanders['표로 보기 · 줄을 누르면 조달청 공개 원문'].proto.expanded
    assert not expanders['단위·조건별 표'].proto.expanded
    folded = _tab_texts(expanders['단위·조건별 표'])
    assert "##### 단위·조건별" in folded
    assert not any(text in folded for text in ("연도별 가격 추이", "물가 보정 없이"))
    assert not any(m in trades for m in ("##### 기간별", "##### 연도별"))  # 제목은 하나
    assert "'거래 전체'" not in trades and "연도를 누르면 위 표가 그 연도 거래만 보여줍니다" in trades
    assert "rl-who" in suppliers and "최근 납품" in suppliers
    # 업체가 적어도 누르면 걸러지는 표가 있다(요약 표만 남기면 거르기와 업허가 확인이 사라진다).
    assert "업체를 누르면 '가격정보' 탭의 거래 내역에 그 업체 거래만 보입니다" in suppliers
    assert any((f.key or "").startswith("workspace_supplier_table::") for f in app.tabs[2].dataframe)
    assert trades.index("가격 분포") < trades.index('id="rl-trades"') < trades.index("#### 거래 내역")
    assert "rl-who" not in trades + models + specs + safety
    assert models == "자료가 없습니다."
    assert "##### 안전·회수" in safety and "##### 식약처 원자료" in safety


def test_trade_count_line_in_the_tab_adds_up_with_calculated_prices() -> None:
    app = _render("1100000", source=["1000000", "1100000", "1200000"], calculated=["1800000", "1900000"])
    assert not app.exception, [str(e.value) for e in app.exception]
    assert "전체 5건 − 계산 단가 2건 = 가격 계산에 쓴 거래 3건" in _tab_texts(app.tabs[0])


def test_ledger_buyer_filter_keeps_real_page_market_and_graph_unchanged() -> None:
    state = _state('6500000')
    state['track_b'] = dataclasses.replace(state['track_b'], candidates=tuple(
        dataclasses.replace(c, demand_institution='서울의료원' if i % 2 else '구례소방서')
        for i, c in enumerate(state['track_b'].candidates)
    ))
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state['home_unified_search_result'] = state
    app.run()
    assert not app.exception
    board = next(m.value for m in app.markdown if 'purchase-answer-board-v1' in m.value)
    buyer = next(s for s in app.get('button_group') if s.label == '구매 기관')
    buyer.set_value('병원·보건').run()
    assert not app.exception
    assert next(m.value for m in app.markdown if 'purchase-answer-board-v1' in m.value) == board
    html = next(m.value for m in app.markdown if 'class="pc-ledger"' in m.value)
    assert html.count('type="radio"') == 3
    assert '4,400,000원' in html
    assert '서울의료원' in html and '구례소방서' not in html
    assert next(s for s in app.get('button_group') if s.label == '구매 기관').value == '병원·보건'


def test_ledger_supplier_row_and_selectbox_share_filter_and_year_clear() -> None:
    import json

    from streamlit.proto.WidgetStates_pb2 import WidgetState

    from purchase_price.ui import table_actions

    app = _render('6500000')

    def pick(frame, index):
        # AppTest has no dataframe row-selection helper: send the frontend's selection event.
        widgets = app._tree.get_widget_states()
        widgets.widgets.append(WidgetState(id=frame.proto.id, string_value=json.dumps(
            {'selection': {'rows': [index], 'columns': [], 'cells': []}})))
        app._run(widget_state=widgets)
        assert not app.exception

    supplier = next(f for f in app.dataframe if (f.key or '').startswith('workspace_supplier_table::'))
    pick(supplier, 0)
    supplier_box = next(s for s in app.selectbox if s.label == '납품업체')
    assert supplier_box.value == supplier.value.iloc[0]['납품업체']
    result_key = supplier_box.key.split('::ledger::')[0].removeprefix('trade_filter::')
    supplier_box.select('나업체' if supplier_box.value == '가업체' else '가업체').run()
    supplier_box = next(s for s in app.selectbox if s.label == '납품업체')
    assert table_actions.get_filter(result_key, app.session_state).supplier == supplier_box.value
    years = next(f for f in app.dataframe if (f.key or '').startswith('workspace_year_table::'))
    pick(years, 0)
    assert table_actions.get_filter(result_key, app.session_state).year == str(years.value.iloc[0]['연도'])
    next(b for b in app.button if b.label == '전체 보기').click().run()
    assert not app.exception
    assert not table_actions.get_filter(result_key, app.session_state).active
    assert next(s for s in app.selectbox if s.label == '납품업체').value == ''


def test_supplier_tab_lists_every_supplier_it_counts() -> None:
    state = _state(None, source=["4400000"] * 13)
    state['track_b'] = dataclasses.replace(state['track_b'], candidates=tuple(
        dataclasses.replace(c, supplier=f'업체{i:02}') for i, c in enumerate(state['track_b'].candidates)
    ))
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state['home_unified_search_result'] = state
    app.run()
    assert not app.exception
    assert _tab_names(app) == ['가격정보', '다른 모델', '구매·납품', '규격·입찰', '유지보수', '허가·안전']
    assert '13곳' in _tab_texts(app.tabs[2])
    assert any(e.label == '전체 납품업체' and not e.proto.expanded for e in app.tabs[2].expander)
    table = next(f for f in app.dataframe if (f.key or '').startswith('workspace_supplier_table::'))
    assert len(table.value) == 13
    assert not any('곳은 Excel에 있습니다' in str(c.value) for c in app.caption)


def test_links_to_the_tabs_name_a_tab_that_exists() -> None:
    state = _state(None, source=["4400000"] * 13)
    state['track_b'] = dataclasses.replace(state['track_b'], candidates=tuple(
        dataclasses.replace(c, supplier=f'업체{i:02}') for i, c in enumerate(state['track_b'].candidates)
    ))
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state['home_unified_search_result'] = state
    app.run()
    assert not app.exception
    labels = _tab_names(app)
    assert labels[0] == '가격정보'  # data-tab 이 없는 링크가 여는 탭
    assert set(re.findall(r'data-tab="([^"]+)"', _html(app))) <= set(labels)
    assert any('pcTabLinks' in h.proto.body and h.proto.unsafe_allow_javascript for h in app.get('html'))


def test_answer_texts_the_ops_check_reads_come_from_outside_the_tabs() -> None:
    """운영 점검은 탭을 누르지 않은 보이는 글을 읽는다: 이 글들이 탭 안에서 나오면 숨어 버린다(AppTest 는 가시성을 모른다)."""

    app = _render("6500000")
    outside = _texts(_outside_tabs(app))
    for needle in ("시장단가 · 1대", "4,400,000원", "내 견적가 6,500,000원은"):
        assert needle in outside, needle
    # 안전정보·식약처 원자료는 허가·회수 확인 탭으로 옮겼고, 상세 자료 접기에는 남은 내용만 있다.
    assert "##### 안전·회수" not in outside and "##### 식약처 원자료" not in outside
    assert "견적 조건 · 자료 기준" in [e.label for e in app.expander]


def test_without_same_product_trades_the_page_has_no_tabs_and_keeps_its_heading() -> None:
    """탭은 같은 제품 거래가 1건 이상일 때만. 0건이면 지금 화면 그대로(제목·안내 문장·접기 제목)."""

    state = _state("6500000", source=[])
    # 같은 제품 거래는 0건이지만 비슷한 품목 거래가 1건 있어 "찾지 못했습니다" 화면이 아니라 결과 화면이 그려진다.
    state["track_b"] = dataclasses.replace(
        state["track_b"],
        reference_candidates=(
            TrackBReferenceCandidate(
                source_record_id="ref1",
                product_title="환자감시장치",
                price=Decimal("3000000"),
                reference_reason="비슷한 품목",
                raw_object_key="",
                transaction_date="2026-03-10",
            ),
        ),
    )
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state["home_unified_search_result"] = state
    app.run()
    assert not app.exception, [str(e.value) for e in app.exception]
    assert _tab_names(app) == ["가격정보", "다른 모델", "구매·납품", "규격·입찰", "유지보수", "허가·안전"]
    assert "비슷한 품목 거래" in " ".join(e.label for e in app.tabs[0].expander)
    assert "이 모델과 같은 제품으로 확인된 나라장터 거래가 없습니다." in _texts(app.info)
    assert "견적 조건 · 자료 기준" in [e.label for e in app.expander]


def test_quote_field_comes_before_the_no_trade_box_even_without_a_market() -> None:
    state = _state("6500000", source=[])
    state["track_b"] = dataclasses.replace(
        state["track_b"],
        reference_candidates=(
            TrackBReferenceCandidate(
                source_record_id="ref1",
                product_title="환자감시장치",
                price=Decimal("3000000"),
                reference_reason="비슷한 품목",
                raw_object_key="",
                transaction_date="2026-03-10",
            ),
        ),
    )
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state["home_unified_search_result"] = state
    app.run()
    assert not app.exception, [str(e.value) for e in app.exception]

    def walk(node):
        yield node
        for child in getattr(node, "children", {}).values():
            yield from walk(child)

    nodes = list(walk(app.main))
    box = next(i for i, n in enumerate(nodes) if 'class="rl-' in str(getattr(n, "value", "")) and "거래" in str(n.value))
    quote = next(i for i, n in enumerate(nodes) if str(getattr(n, "key", "")).startswith("workspace_quote_price::"))
    title = next(i for i, n in enumerate(nodes) if 'class="pi-title"' in str(getattr(n, "value", "")))
    assert quote < title and quote < box


def test_a_supplier_pick_goes_to_the_first_tab_and_a_year_pick_stays() -> None:
    source = PAGE.read_text(encoding="utf-8")
    assert 'table_actions_ui.remember_tab_target(quote_key, tabs_key, tab_titles[0])' in source
    year_branch = source.index('if field == "year":')
    supplier_branch = source.index("else:\n                table_actions_ui.set_filter(result_key, supplier=values[index])", year_branch)
    assert "show_trade_tab" not in source[year_branch:supplier_branch]
    assert "table_actions_ui.show_trade_tab(result_key)" in source[supplier_branch : supplier_branch + 200]


def test_market_main_keeps_reference_basis_outside_model_conclusion_and_fills_spy(monkeypatch) -> None:
    import streamlit as st

    monkeypatch.setattr(st, "page_link", lambda *a, **k: None)  # 한 화면만 띄운 시험에는 다른 메뉴가 없다
    from purchase_price.services import category_market as cm

    state = _state("6500000", source=[])
    state["track_b"] = dataclasses.replace(state["track_b"], reference_candidates=(
        TrackBReferenceCandidate(source_record_id="ref1", product_title="환자감시장치",
                                 price=Decimal("3000000"), reference_reason="비슷한 품목", raw_object_key="", transaction_date="2026-03-10"),
    ))
    state["category_market"] = cm.build_category_market([], product_name="환자감시장치")
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state["home_unified_search_result"] = state
    app.run()
    assert not app.exception, [str(e.value) for e in app.exception]
    html = _html(app)
    assert html.count("이 제품군에도 1대 가격을 계산할 거래가 없습니다") == 1
    assert '제품군 시세 · 1단위' in html
    assert "넣으면 판정과 그림 속 위치가 나옵니다" not in html
    assert "cm-reference-heading" not in html and "pc-spy" not in html
    assert "모델명이 적힌 나라장터 거래가 없습니다" not in html
    assert _tab_names(app) == ["가격정보", "다른 모델", "구매·납품", "규격·입찰", "유지보수", "허가·안전"]
    assert "계산 기준" in _tab_texts(app.tabs[0])
    assert "category-market-status-v1" in _tab_texts(app.tabs[5])
    assert "purchase-safety-diagnostic-v1" in html


def _recall(status, late=None):
    from purchase_price.services.mfds_recall import MfdsRecallLookupResult

    return MfdsRecallLookupResult(status=status, query_type="model", query="M40", late=late)


def _recall_app(lookup):
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state["home_unified_search_result"] = {**_state(None), "safety_lookup": lookup}
    app.run()
    assert not app.exception, [str(e.value) for e in app.exception]
    return app


def _retry_buttons(app):
    return [b for b in app.button if b.label == "회수 정보 다시 확인"]


def test_late_recall_answer_replaces_the_failure() -> None:
    late = Future()
    app = _recall_app(_recall("failure", late))
    assert "안전정보 조회 실패" in _html(app) and not _retry_buttons(app)
    assert any("답이 오면 자동으로 바뀝니다" in str(c.value) for c in app.caption)
    late.set_result(_recall("success_0"))
    note = next(t for t in app.text_input if t.label == "설치·운송 등 조건")
    note.set_value("설치 포함").run()  # typed just as the answer arrives: must not be lost
    assert not app.exception, [str(e.value) for e in app.exception]
    assert next(t for t in app.text_input if t.label == "설치·운송 등 조건").value == "설치 포함"
    assert "확인된 회수 없음" in _html(app) and "안전정보 조회 실패" not in _html(app)


@pytest.mark.parametrize("raises", [False, True])
def test_late_recall_failure_stays_a_failure_and_can_be_asked_again(monkeypatch, raises) -> None:
    from purchase_price.services import mfds_recall

    late = Future()
    late.set_exception(RuntimeError("x")) if raises else late.set_result(_recall("failure"))
    app = _recall_app(_recall("failure", late))
    assert "안전정보 조회 실패" in _html(app)
    monkeypatch.setattr(mfds_recall, "lookup_mfds_recall_within", lambda **_: _recall("success_0"))
    _retry_buttons(app)[0].click().run()
    assert not app.exception, [str(e.value) for e in app.exception]
    assert "확인된 회수 없음" in _html(app) and not _retry_buttons(app)


def test_nothing_found_page_also_waits_for_the_late_recall_answer() -> None:
    late = Future()
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state["home_unified_search_result"] = {
        **_state(None, source=[]), "safety_lookup": _recall("failure", late)
    }
    app.run()
    assert not app.exception, [str(e.value) for e in app.exception]
    assert "찾지 못했습니다" in _html(app)
    assert any("답이 오면 자동으로 바뀝니다" in str(c.value) for c in app.caption)
    late.set_result(_recall("failure"))
    app.run()
    assert _retry_buttons(app)


def test_spec_conditions_follow_the_models_own_trades_when_no_permit_was_found(monkeypatch) -> None:
    from purchase_price.ui import award_history, spec_conditions

    asked: list[list[str]] = []
    award_codes = []
    monkeypatch.setattr(award_history, 'snapshot_path', lambda: 'fake')
    monkeypatch.setattr(award_history, 'notices', lambda path, codes: (award_codes.append(list(codes)) or [], '', ''))
    monkeypatch.setattr(spec_conditions, "render", lambda codes=(), *, name="", expanded=False: asked.append((list(codes), expanded)))
    state = _state(None)
    rows = tuple(dataclasses.replace(row, detail_code="4218190401") for row in state["track_b"].candidates)
    state["track_b"] = dataclasses.replace(state["track_b"], candidates=rows)
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state["home_unified_search_result"] = state
    app.run()
    assert not app.exception, [str(e.value) for e in app.exception]
    assert asked == [(["4218190401"], True)]
    assert award_codes == [codes for codes, expanded in asked]



@pytest.mark.parametrize("has_trades", [False, True])
def test_quote_card_precedes_product_title_and_warning_stays_below_card(has_trades) -> None:
    state = _state("6500000", source=None if has_trades else [])
    if not has_trades:
        state["track_b"] = dataclasses.replace(state["track_b"], reference_candidates=(
            TrackBReferenceCandidate(source_record_id="ref1", product_title="환자감시장치",
                                     price=Decimal("3000000"), reference_reason="비슷한 품목",
                                     raw_object_key="", transaction_date="2026-03-10"),
        ))
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state["home_unified_search_result"] = state
    app.run()
    assert not app.exception
    next(t for t in app.text_input if t.label == "내 견적 단가").set_value("잘못된 값").run()
    assert not app.exception

    def walk(node):
        yield node
        for child in getattr(node, "children", {}).values():
            yield from walk(child)

    nodes = list(walk(app.main))
    quote = next(i for i, n in enumerate(nodes) if str(getattr(n, "key", "")).startswith("workspace_quote_price::"))
    title = next(i for i, n in enumerate(nodes) if 'class="pi-title"' in str(getattr(n, "value", "")))
    warning = next(i for i, n in enumerate(nodes) if getattr(n, "type", "") == "warning")
    assert quote < warning < title



@pytest.mark.parametrize("lookup_fails", [False, True])
def test_category_market_receives_notices_and_survives_lookup_errors(monkeypatch, lookup_fails):
    import streamlit as st

    from purchase_price.services import category_market as cm
    from purchase_price.ui import award_history, category_market

    monkeypatch.setattr(st, "page_link", lambda *a, **k: None)
    monkeypatch.setattr(award_history, "enabled", lambda: True)
    monkeypatch.setattr(award_history, "snapshot_path", lambda: "fake")
    monkeypatch.setattr(award_history, "detail_path", lambda: None)
    notices = [{"institution": "기관", "winner": "판매사", "posted": "2026-01-01"}]
    asked, received = [], []

    def lookup(path, codes):
        asked.append(list(codes))
        if lookup_fails:
            raise ValueError("unreadable snapshot")
        return notices, "", ""

    monkeypatch.setattr(award_history, "notices", lookup)
    monkeypatch.setattr(category_market, "render_result_section", lambda *a, **kw: received.append((kw["part"], kw["notices"])))
    state = _state("6500000", source=[])
    state["track_b"] = dataclasses.replace(state["track_b"], reference_candidates=(
        TrackBReferenceCandidate(source_record_id="ref1", product_title="환자감시장치",
                                 price=Decimal("3000000"), reference_reason="비슷한 품목",
                                 raw_object_key="", transaction_date="2026-03-10"),
    ))
    state["category_market"] = cm.build_category_market(
        [], product_name="환자감시장치", codes=(cm.DetailCode("4218190401", "환자감시장치"),)
    )
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state["home_unified_search_result"] = state
    app.run()
    assert not app.exception, [str(e.value) for e in app.exception]
    assert ["4218190401"] in asked
    assert received == [(part, [] if lookup_fails else [{**notices[0], "spec_url": None}])
                        for part in ("prices", "buyers", "models")]


def test_empty_result_does_not_leave_a_quote_card():
    app = _render(None, source=[])
    assert not app.exception
    assert not any(t.label == "내 견적 단가" for t in app.text_input)

    def walk(node):
        yield node
        for child in getattr(node, "children", {}).values():
            yield from walk(child)

    assert not any(getattr(n, "key", None) == "rl_settings" for n in walk(app.main))
