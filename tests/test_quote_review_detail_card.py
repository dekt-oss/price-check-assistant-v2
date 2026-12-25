"""견적서 검토 4c: 오른쪽 칸(고른 품목) — 단추가 맨 위, 비교 보류 큰 글, 판정 기준 띠, 납품업체 한 줄."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from purchase_price.domain import MatchGrade
from purchase_price.services.purchase_workspace_handoff import (
    PURCHASE_WORKSPACE_HANDOFF_SESSION_KEY,
    build_purchase_workspace_handoff,
)
from purchase_price.services.quote_extraction import QuoteExtractionResult, QuoteItem
from purchase_price.ui import quote_market_research as qmr
from purchase_price.ui import quote_review_layout as layout
from purchase_price.ui import result_board
from purchase_price.ui.quote_review_layout import (
    DIFFERENCE_HELD,
    VERDICT_CHECK,
    VERDICT_IN_RANGE,
    VERDICT_INSUFFICIENT,
    build_item_comparison,
    detail_card_html,
    table_rows,
)
from purchase_price.ui.quote_review_state import QUOTE_REVIEW_STATE_SESSION_KEY, QuoteReviewState

TODAY = date(2026, 10, 9)
ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "pages" / "2_견적_검토.py"
THREE = ("4000000", "4400000", "4800000")  # 가운데 값 440만 원
BANNED_WORDS = ("추천", "대표", "인기", "우수", "적정가", "구매권고", "공식 총판")


def _trade(price: str):
    return SimpleNamespace(
        supplier="납품사", transaction_date="2026-03-01", price=Decimal(price), quantity=Decimal("1"),
        total_amount=Decimal(price), unit="대", match_grade=MatchGrade.A, demand_institution="서울대학교병원",
        amount_check="consistent", manufacturer="제조사", model_name="M", specification="",
        transaction_type="납품요구", product_title="제품", delta_percent=None, reference_reason="",
    )


def _track_b(*prices: str):
    return SimpleNamespace(status="success", candidates=tuple(_trade(p) for p in prices), reference_candidates=())


def _item(**overrides) -> QuoteItem:
    values = {
        "source_sheet": "Sheet1", "source_row": 2, "product_name": "환자감시장치", "manufacturer": "(주)메디아나",
        "model_name": "M40", "unit": "대", "quantity": Decimal("2"), "unit_price": Decimal("6500000"),
        "total_amount": None, "vat_status": "VAT 포함",
    }
    values.update(overrides)
    return QuoteItem(**values)


def _comparison(quote: str | None, prices=THREE, track_b=None):
    item = _item(unit_price=Decimal(quote) if quote else None)
    return build_item_comparison(0, item, track_b if track_b is not None else _track_b(*prices), today=TODAY)


def _card(comparison, **kwargs) -> str:
    return detail_card_html(comparison, total=3, **kwargs)


# ── 큰 글: 비교 근거 부족은 비교 보류, 나머지는 부호 붙은 % ──


@pytest.mark.parametrize(
    "comparison",
    [
        _comparison("5000000", prices=("8000000",)),  # 거래 1건, 견적이 20% 넘게 낮음
        _comparison("9000000", prices=("8000000", "8200000")),  # 거래 2건
        _comparison("9000000", track_b=None, prices=()),  # 거래 0건
        _comparison(None),  # 견적 단가 없음
    ],
    ids=["one-trade-low", "two-trades", "no-trades", "no-quote"],
)
def test_thin_items_say_held_back_in_grey_and_show_no_percent(comparison) -> None:
    assert comparison.verdict.kind == VERDICT_INSUFFICIENT
    card = _card(comparison)

    assert f'<div class="qr-delta qr-muted">{DIFFERENCE_HELD}</div>' in card
    assert "가운데 값보다" not in card and "차이를 계산하지 않았습니다" not in card
    assert "%" not in card  # 큰 글·확인할 점 어디에도 차이 %가 없다
    assert "견적 단가" in card and "거래 가운데 값" in card and comparison.verdict.reason[:8] in card


def test_the_held_back_text_follows_the_verdict_even_when_a_percent_exists() -> None:
    comparison = _comparison("9000000", prices=("8000000",))
    assert comparison.delta_percent is not None  # 표의 숫자(Excel)는 그대로 남는다
    assert table_rows([comparison])[0]["차이 %"] == float(comparison.delta_percent)
    assert DIFFERENCE_HELD in _card(comparison)


def test_judged_items_keep_the_signed_percent_in_the_verdict_tone() -> None:
    high = _card(_comparison("6500000"))
    low = _card(_comparison("2000000"))
    ok = _card(_comparison("4500000"))

    assert 'class="qr-delta qr-warn">가운데 값보다 +47.7%' in high
    assert 'class="qr-delta qr-warn">가운데 값보다 -54.5%' in low
    assert 'class="qr-delta qr-ok">가운데 값보다 +2.3%' in ok
    assert DIFFERENCE_HELD not in high + low + ok


# ── 확인할 점 ──


def test_thin_trade_point_sends_the_reader_to_the_item_research() -> None:
    comparison = _comparison("9000000", prices=("8000000", "8200000"))
    assert "같은 제품 거래가 2건뿐입니다. 품목 상세 조사에서 거래 원문을 보세요." in comparison.check_points
    assert not any("차이 %" in point or "가격 조사 화면" in point for point in comparison.check_points)


def test_the_lower_than_median_sentence_is_gone_for_thin_items() -> None:
    comparison = _comparison("5000000", prices=("8000000",))  # 가운데 값보다 37.5% 낮음
    assert comparison.delta_percent is not None and comparison.delta_percent < -20
    assert comparison.check_points == (
        "같은 제품 거래가 1건뿐입니다. 품목 상세 조사에서 거래 원문을 보세요.",
    )
    assert "%" not in _card(comparison)


def test_judged_low_item_keeps_the_component_check_point() -> None:
    comparison = _comparison("2000000")
    assert comparison.verdict.kind == VERDICT_CHECK
    assert "구성품·설치·보증 조건이 거래된 제품과 같은지 견적처에 확인하세요." in comparison.check_points


# ── 판정 기준 띠 (가격 조사 결과 화면과 같은 그림) ──


def test_comparison_keeps_the_prices_the_verdict_used_for_display_only() -> None:
    comparison = _comparison("4500000")
    assert comparison.comparable_prices == tuple(Decimal(p) for p in THREE)
    assert comparison.low_price == comparison.comparable_prices[0] and comparison.high_price == comparison.comparable_prices[-1]
    assert _comparison("4500000", prices=("8000000",)).comparable_prices == (Decimal("8000000"),)
    assert layout.QuoteItemComparison.__dataclass_fields__["comparable_prices"].default == ()


def test_the_prices_never_reach_the_table_or_the_excel_rows() -> None:
    comparison = _comparison("4500000")
    row = table_rows([comparison])[0]
    assert tuple(row) == layout.TABLE_COLUMNS
    assert not any("단가 목록" in key or "prices" in key for key in row)
    state = QuoteReviewState(file_name="견적서.pdf", file_fingerprint="x", file_kind="pdf")
    state.items = [_item(unit_price=Decimal("4500000"))]
    state.track_b_db[0] = _track_b(*THREE)
    summary, trades, _ = qmr.quote_review_export_rows(state, [comparison], {})
    assert not any(isinstance(value, (tuple, list)) for value in summary[0].values())
    assert all(not isinstance(value, (tuple, list)) for r in trades for value in r.values())


def test_the_distribution_is_the_same_picture_as_the_price_research_screen() -> None:
    comparison = _comparison("6500000")
    expected = result_board.distribution_html(
        result_board.build_distribution(
            tuple(Decimal(p) for p in THREE), low=Decimal("4000000"), high=Decimal("4800000"),
            median=Decimal("4400000"), quote=Decimal("6500000"),
        ),
        quote=Decimal("6500000"),
        verdict_ok=False,
    )
    card = _card(comparison)

    assert expected in card
    assert "pc-hist" in card and "pc-band" in card and "내 견적" in card
    assert "최저 4,000,000" in card and "최고 4,800,000" in card
    assert "거래 가격 " not in card  # 그림의 축에 최저·최고가 있다
    assert "옅은 띠가 판정 기준 · 막대 하나는 가격 구간 하나" in card


def test_the_distribution_marks_an_in_range_quote_as_ok() -> None:
    card = _card(_comparison("4500000"))
    assert "pc-me pc-ok" in card
    assert "pc-me pc-ok" not in _card(_comparison("6500000"))


def test_the_distribution_uses_only_the_trades_the_verdict_used() -> None:
    mixed = SimpleNamespace(
        status="success",
        candidates=(*(_trade(p) for p in THREE), SimpleNamespace(**{**_trade("99000000").__dict__, "unit": "박스"})),
        reference_candidates=(),
    )
    comparison = _comparison("4500000", track_b=mixed)
    assert comparison.comparable_prices == tuple(Decimal(p) for p in THREE)
    card = _card(comparison)
    assert "최고 4,800,000" in card and "99,000,000" not in card


@pytest.mark.parametrize(
    "comparison",
    [_comparison("9000000", prices=("8000000", "8200000")), _comparison("9000000", prices=()), _comparison(None)],
    ids=["two-trades", "no-trades", "no-quote"],
)
def test_no_picture_for_thin_items_or_items_without_a_quote(comparison) -> None:
    card = _card(comparison)
    assert "pc-hist" not in card and "pc-axis" not in card and "옅은 띠" not in card


def test_a_quote_less_item_gets_no_picture_even_with_three_trades() -> None:
    # build_distribution alone would draw it (tests/test_result_board.py), so the card gates on the verdict.
    comparison = _comparison(None)
    assert comparison.verdict.kind == VERDICT_INSUFFICIENT and comparison.comparable_count == 3
    assert result_board.build_distribution(
        comparison.comparable_prices, low=comparison.low_price, high=comparison.high_price,
        median=comparison.median_price, quote=None,
    ) is not None
    assert "pc-hist" not in _card(comparison)


def test_the_price_range_line_stays_only_where_there_is_no_picture() -> None:
    thin = _card(_comparison("9000000", prices=("8000000", "8200000")))
    assert "거래 가격 8,000,000원 ~ 8,200,000원" in thin
    assert "거래 가격 " not in _card(_comparison("4500000"))


def test_a_picture_that_cannot_be_built_keeps_the_range_line(monkeypatch) -> None:
    monkeypatch.setattr(result_board, "build_distribution", lambda *a, **k: None)
    card = _card(_comparison("4500000"))
    assert "pc-hist" not in card and "거래 가격 4,000,000원 ~ 4,800,000원" in card


# ── 납품업체 한 줄 · 다른 모델 한 줄 ──


def test_supplier_line_names_at_most_two_makers_and_counts_all() -> None:
    card = _card(_comparison("4500000"), suppliers=[("가업체", 5), ("나업체", 3), ("다업체", 1)])
    assert "많이 납품한 곳 · 가업체 5건 · 나업체 3건 · 모두 3곳 · 나라장터 납품 이력 기준" in card
    assert "다업체" not in card


def test_supplier_line_with_one_or_two_makers() -> None:
    one = _card(_comparison("4500000"), suppliers=[("가업체", 2)])
    two = _card(_comparison("4500000"), suppliers=[("가업체", 2), ("나업체", 2)])
    assert "많이 납품한 곳 · 가업체 2건 · 모두 1곳 · 나라장터 납품 이력 기준" in one
    assert "많이 납품한 곳 · 가업체 2건 · 나업체 2건 · 모두 2곳 · 나라장터 납품 이력 기준" in two


def test_supplier_line_without_data_says_so_once() -> None:
    for suppliers in ((), None):
        card = _card(_comparison("4500000"), **({} if suppliers is None else {"suppliers": suppliers}))
        assert "많이 납품한 곳 · 나라장터 납품 이력 없음" in card
        assert "나라장터 납품 이력 기준" not in card


def _unsearched(quote: str = "4500000"):
    comparison = build_item_comparison(0, _item(unit_price=Decimal(quote)), None, today=TODAY)
    assert comparison.data_problem
    return comparison


def test_supplier_line_says_not_checked_when_the_trades_could_not_be_read() -> None:
    for failed in (False, True):
        comparison = build_item_comparison(0, _item(), None, today=TODAY, failed=failed)
        card = _card(comparison, suppliers=[])
        assert "많이 납품한 곳 · 확인하지 못했습니다" in card
        assert "납품 이력 없음" not in card


def test_supplier_line_keeps_the_no_history_text_when_the_search_worked() -> None:
    comparison = _comparison("4500000", track_b=_track_b())
    assert comparison.data_problem is None
    assert "많이 납품한 곳 · 나라장터 납품 이력 없음" in _card(comparison, suppliers=[])


def test_supplier_line_lists_makers_whatever_the_data_problem() -> None:
    card = _card(_unsearched(), suppliers=[("가업체", 5)])
    assert "많이 납품한 곳 · 가업체 5건 · 모두 1곳 · 나라장터 납품 이력 기준" in card
    assert "확인하지 못했습니다" not in card


def test_supplier_names_are_escaped_and_wrap_instead_of_being_cut() -> None:
    card = _card(_comparison("4500000"), suppliers=[("<b>x</b>&사", 4)])
    assert "&lt;b&gt;x&lt;/b&gt;&amp;사 4건" in card and "<b>x</b>&사" not in card
    assert "word-break:keep-all" in layout.LAYOUT_CSS and "overflow-wrap:anywhere" in layout.LAYOUT_CSS


def test_other_models_line_only_points_to_the_item_research() -> None:
    card = _card(_comparison("4500000"))
    assert "같은 품목의 다른 모델 · 품목 상세 조사에서 봅니다" in card


def test_the_lines_come_after_the_check_points() -> None:
    card = _card(_comparison("6500000"), suppliers=[("가업체", 5)])
    assert card.index("확인할 점") < card.index("많이 납품한 곳") < card.index("같은 품목의 다른 모델")


@pytest.mark.parametrize("quote", ["6500000", "4500000", "9000000", None])
def test_no_rating_words_and_only_qr_classes_are_new(quote) -> None:
    comparison = _comparison(quote, prices=THREE if quote != "9000000" else ("8000000",))
    card = _card(comparison, suppliers=[("가업체", 5), ("나업체", 3)])
    visible = re.sub(r"<[^>]+>", " ", card)
    assert not any(word in visible for word in BANNED_WORDS)
    classes = {name for group in re.findall(r'class="([^"]+)"', card) for name in group.split()}
    allowed_old = {"pc-pill", "pc-info", "pc-ok", "pc-warn", "pc-muted", "pc-hist", "pc-axis", "pc-band", "pc-me", "pc-end"}
    assert {name for name in classes if not name.startswith("qr-")} <= allowed_old


def test_new_css_stays_in_the_screen_css_with_the_qr_prefix() -> None:
    for selector in (".qr-supplier", ".qr-histnote"):
        assert selector in layout.LAYOUT_CSS
    assert ".qr-supplier" not in __import__("purchase_price.ui.theme", fromlist=["THEME_CSS"]).THEME_CSS
    # 다시 쓰는 그림의 CSS 는 원래 것(공통 THEME_CSS)이 싣는다 — 복사해 새로 쓰지 않는다.
    assert ".pc-hist" not in layout.LAYOUT_CSS and ".pc-axis" not in layout.LAYOUT_CSS


# ── 재시작 없는 배포 표식 ──


def test_marker_exists_in_both_modules_and_both_pages_reload_the_layout_first() -> None:
    assert layout.QUOTE_REVIEW_DETAIL_CARD_V2 is True and qmr.QUOTE_REVIEW_DETAIL_CARD_V2 is True
    for page in ("pages/2_견적_검토.py", "pages/1_대시보드.py"):
        text = (ROOT / page).read_text(encoding="utf-8")
        pairs = re.findall(r'\("(purchase_price\.[\w.]+)", "(QUOTE_REVIEW_DETAIL_CARD_V2)"\)', text)
        assert [name for name, _ in pairs] == ["purchase_price.ui.quote_review_layout", "purchase_price.ui.quote_market_research"], page
    text = (ROOT / "pages/2_견적_검토.py").read_text(encoding="utf-8")
    for module, marker in (
        ("purchase_price.ui.theme", "THEME_RESULT_BOARD_V1"),
        ("purchase_price.ui.result_board", "RESULT_BOARD_START_FLOW_V1"),
        ("purchase_price.ui.purchase_workspace", "LIVE_RAW_KEY_V2"),
    ):
        assert f'("{module}", "{marker}")' in text


def test_the_screen_module_uses_the_modules_not_single_names_from_them() -> None:
    layout_source = (ROOT / "src/purchase_price/ui/quote_review_layout.py").read_text(encoding="utf-8")
    assert "from purchase_price.ui import result_board" in layout_source
    assert "from purchase_price.ui.result_board import" not in layout_source


# ── 화면 (AppTest) ──


def _flatten(block):
    for el in block:
        yield el
        children = getattr(el, "children", None)
        if children:
            yield from _flatten(children.values())


def _page_state() -> QuoteReviewState:
    # 0 확인 필요(높음), 1 범위 안, 2 비교 근거 부족, 3 품명·모델명이 없는 품목
    items = [
        _item(model_name="M-HIGH", unit_price=Decimal("6500000")),
        _item(model_name="M-OK", unit_price=Decimal("4500000")),
        _item(model_name="M-THIN", unit_price=Decimal("9000000")),
        _item(model_name="", product_name="", manufacturer="", unit_price=Decimal("4500000")),
    ]
    state = QuoteReviewState(file_name="견적서.pdf", file_fingerprint="x", file_kind="pdf")
    state.extraction = QuoteExtractionResult(items=tuple(items), warnings=())
    state.items = items
    for index, prices in enumerate((THREE, THREE, ("8000000",), THREE)):
        state.track_b_db[index] = _track_b(*prices)
        state.track_b_live_status[index] = "up_to_date"
        state.mfds_identity[index] = None
        state.mfds_workspace[index] = None
        state.safety_lookup[index] = None
    return state


def _run(selected: int = 0, **session) -> AppTest:
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state[QUOTE_REVIEW_STATE_SESSION_KEY] = _page_state()
    app.session_state[qmr.SELECTED_ITEM_SESSION_KEY] = selected
    for key, value in session.items():
        app.session_state[key] = value
    app.run()
    assert [e.value for e in app.exception] == []
    return app


def _order(app: AppTest) -> list[str]:
    """What the right-hand card shows, top to bottom: the button keys and the card HTML."""

    seen = []
    for el in _flatten(app.main):
        if el.type == "button" and str(el.key).startswith(("quote_review_previous_item", "quote_review_next_item", "quote_open_purchase_workspace_")):
            seen.append(str(el.key))
        elif el.type == "markdown" and 'class="qr-detail"' in str(el.value):
            seen.append("card")
    return list(dict.fromkeys(seen))  # the tree walk meets a nested block more than once


def test_the_buttons_come_before_the_card_on_screen() -> None:
    order = _order(_run(0))
    assert order == ["quote_review_previous_item", "quote_review_next_item", "quote_open_purchase_workspace_0", "card"]


def test_button_texts_are_short_and_the_open_button_explains_itself() -> None:
    app = _run(1)
    buttons = {b.key: b for b in app.button}
    assert buttons["quote_review_previous_item"].label == "← 이전"
    assert buttons["quote_review_next_item"].label == "다음 →"
    open_button = buttons["quote_open_purchase_workspace_1"]
    assert open_button.label == "품목 상세 조사" and open_button.proto.type == "primary"
    assert open_button.help == "가격 조사에서 이 품목 자세히 보기"
    assert "가격 조사에서 이 품목 자세히 보기 →" not in " ".join(str(getattr(b, "label", "")) for b in app.button)


def test_an_item_that_cannot_be_handed_over_shows_two_buttons_then_the_notice_then_the_card() -> None:
    app = _run(3)
    keys = [b.key for b in app.button]
    assert "quote_open_purchase_workspace_3" not in keys
    notice = "품명이나 모델명이 없어 가격 조사 화면으로 넘길 수 없습니다."
    seen = []
    for el in _flatten(app.main):
        if el.type == "button" and el.key in {"quote_review_previous_item", "quote_review_next_item"}:
            seen.append(el.key)
        elif el.type == "caption" and notice in str(el.value):
            seen.append("notice")
        elif el.type == "markdown" and 'class="qr-detail"' in str(el.value):
            seen.append("card")
    assert list(dict.fromkeys(seen)) == ["quote_review_previous_item", "quote_review_next_item", "notice", "card"]


def test_the_open_button_hands_over_the_same_values_and_switches_to_the_price_research(monkeypatch) -> None:
    jumps: list[str] = []
    monkeypatch.setattr(qmr.st, "switch_page", lambda page, **kw: jumps.append(page))
    app = _run(1)
    next(b for b in app.button if b.key == "quote_open_purchase_workspace_1").click().run()

    item = _page_state().items[1]
    handoff = build_purchase_workspace_handoff(
        product_name=item.product_name, manufacturer=item.manufacturer, model_name=item.model_name,
        specification=item.specification, quote_unit_price=item.unit_price,
    )
    assert jumps == ["pages/1_대시보드.py"]
    assert app.session_state[PURCHASE_WORKSPACE_HANDOFF_SESSION_KEY] == {**handoff.to_session_payload(), "source": "quote_review"}


def test_previous_and_next_still_move_inside_the_list_and_stop_at_its_ends() -> None:
    app = _run(0)
    previous = next(b for b in app.button if b.key == "quote_review_previous_item")
    following = next(b for b in app.button if b.key == "quote_review_next_item")
    assert previous.disabled and not following.disabled

    following.click().run()
    assert app.session_state[qmr.SELECTED_ITEM_SESSION_KEY] == 1
    next(b for b in app.button if b.key == "quote_review_previous_item").click().run()
    assert app.session_state[qmr.SELECTED_ITEM_SESSION_KEY] == 0


def test_the_screen_card_has_the_new_pieces_per_item() -> None:
    def card(app: AppTest) -> str:
        return next(str(m.value) for m in app.markdown if 'class="qr-detail"' in str(m.value))

    thin = card(_run(2))
    assert DIFFERENCE_HELD in thin and "pc-hist" not in thin and "거래 가격 8,000,000원 ~" not in thin
    judged = card(_run(0))
    assert "가운데 값보다 +47.7%" in judged and "pc-hist" in judged
    assert "많이 납품한 곳 · 납품사 3건 · 모두 1곳 · 나라장터 납품 이력 기준" in judged
    assert "같은 품목의 다른 모델 · 품목 상세 조사에서 봅니다" in judged
    assert VERDICT_IN_RANGE in card(_run(1))


def test_the_detail_card_function_keeps_the_handoff_inside_its_body() -> None:
    source = (ROOT / "src/purchase_price/ui/quote_market_research.py").read_text(encoding="utf-8")
    body = source.split("def _render_detail_card", 1)[1].split("\ndef ", 1)[0]
    assert "PURCHASE_WORKSPACE_HANDOFF_SESSION_KEY" in body
    assert 'st.switch_page("pages/1_대시보드.py")' in body
    assert '"source": "quote_review"}' in body
    assert 'key=f"quote_open_purchase_workspace_{index}"' in body
    assert body.index("quote_review_previous_item") < body.index("detail_card_html(")


def test_an_item_whose_lookup_failed_never_says_no_delivery_history(monkeypatch) -> None:
    def boom(*args, **kwargs):
        raise RuntimeError("조회 실패")

    monkeypatch.setattr(qmr, "lookup_track_b_quote_with_live", boom)
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    state = _page_state()
    del state.track_b_db[0]
    app.session_state[QUOTE_REVIEW_STATE_SESSION_KEY] = state
    app.session_state[qmr.SELECTED_ITEM_SESSION_KEY] = 0
    app.run()
    assert [e.value for e in app.exception] == []
    cards = [str(el.value) for el in _flatten(app.main) if el.type == "markdown" and 'class="qr-detail"' in str(el.value)]
    assert cards and "많이 납품한 곳 · 확인하지 못했습니다" in cards[0]
    assert "납품 이력 없음" not in cards[0]
