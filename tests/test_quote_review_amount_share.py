"""견적서 검토 4a: 읽은 값 고치기가 위로, 결론 문장, 판정별 견적 금액 비중 띠, 표의 견적 금액·비교 보류."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from purchase_price.domain import MatchGrade
from purchase_price.services.quote_extraction import QuoteExtractionResult, QuoteItem
from purchase_price.ui import quote_market_research as qmr
from purchase_price.ui import quote_review_layout as layout
from purchase_price.ui.quote_review_layout import (
    VERDICT_CHECK,
    VERDICT_IN_RANGE,
    VERDICT_INSUFFICIENT,
    amount_share_html,
    amount_shares,
    build_item_comparison,
    conclusion_sentence,
    difference_text,
    overview_html,
    quote_amount,
    screen_table_rows,
    table_rows,
)
from purchase_price.ui.quote_review_state import QUOTE_REVIEW_STATE_SESSION_KEY, QuoteReviewState
from purchase_price.ui.result_summary import has_banned_term

TODAY = date(2026, 10, 9)
ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "pages" / "2_견적_검토.py"


def _trade(price: str):
    return SimpleNamespace(
        supplier="납품사", transaction_date="2026-03-01", price=Decimal(price), quantity=Decimal("1"),
        total_amount=Decimal(price), unit="대", match_grade=MatchGrade.A, demand_institution="서울대학교병원",
        amount_check="consistent", manufacturer="제조사", model_name="M", specification="",
        transaction_type="납품요구", product_title="제품", delta_percent=None, reference_reason="",
    )


def _track_b(*prices: str):
    return SimpleNamespace(status="success", candidates=tuple(_trade(p) for p in prices), reference_candidates=())


THREE = ("4000000", "4400000", "4800000")  # 가운데 값 440만 원


def _item(**overrides) -> QuoteItem:
    values = {
        "source_sheet": "Sheet1",
        "source_row": 2,
        "product_name": "환자감시장치",
        "manufacturer": "(주)메디아나",
        "model_name": "M40",
        "unit": "대",
        "quantity": Decimal("2"),
        "unit_price": Decimal("6500000"),
        "total_amount": None,
        "vat_status": "VAT 포함",
    }
    values.update(overrides)
    return QuoteItem(**values)


def _comparison(index: int, *, quote: str | None, prices=THREE, quantity="2", total=None, model=None):
    item = _item(
        model_name=model or f"M{index}",
        unit_price=Decimal(quote) if quote else None,
        quantity=Decimal(quantity) if quantity else None,
        total_amount=Decimal(total) if total else None,
    )
    return build_item_comparison(index, item, _track_b(*prices), today=TODAY)


def _high(index=0):  # 확인 필요, 높음 (+47.7%)
    return _comparison(index, quote="6500000")


def _low(index=1):  # 확인 필요, 낮음 (-54.5%)
    return _comparison(index, quote="2000000")


def _ok(index=2):  # 거래 범위 안
    return _comparison(index, quote="4500000")


def _thin(index=3):  # 비교 근거 부족 (거래 1건)
    return _comparison(index, quote="9000000", prices=("8000000",))


# ── 견적 금액 ──


def test_quote_amount_is_unit_price_times_quantity_then_the_written_amount() -> None:
    assert quote_amount(_item(unit_price=Decimal("1500000"), quantity=Decimal("3"))) == Decimal("4500000")
    # 단가나 수량이 없으면 견적서에 적힌 금액
    assert quote_amount(_item(unit_price=None, total_amount=Decimal("7000000"))) == Decimal("7000000")
    assert quote_amount(_item(quantity=None, total_amount=Decimal("7000000"))) == Decimal("7000000")
    # 단가 × 수량이 적힌 금액보다 먼저(읽은 값을 고치면 금액도 따라 바뀐다)
    assert quote_amount(_item(unit_price=Decimal("100"), quantity=Decimal("2"), total_amount=Decimal("999"))) == 200
    # 셋 다 없거나 0 이하면 금액 모름, 수량을 1로 가정하지 않는다
    assert quote_amount(_item(unit_price=Decimal("100"), quantity=None, total_amount=None)) is None
    assert quote_amount(_item(unit_price=None, quantity=None, total_amount=None)) is None
    assert quote_amount(_item(unit_price=Decimal("0"), quantity=Decimal("2"), total_amount=Decimal("0"))) is None
    assert quote_amount(_item(unit_price=Decimal("100"), quantity=Decimal("-1"), total_amount=Decimal("-5"))) is None


def test_the_amount_is_computed_once_in_the_comparison_and_never_reaches_the_verdict() -> None:
    comparison = _comparison(0, quote="6500000", quantity="2")
    assert comparison.quote_amount == Decimal("13000000")
    # 단가 없이 적힌 금액만 있는 품목: 금액은 나오되 판정·단가·차이는 그대로 비교 근거 부족
    only_total = _comparison(1, quote=None, quantity=None, total="9000000")
    assert only_total.quote_amount == Decimal("9000000")
    assert only_total.quote_unit_price is None and only_total.delta_percent is None
    assert only_total.verdict.kind == VERDICT_INSUFFICIENT
    # 금액이 달라도 판정과 가운데 값은 같다
    cheap_qty = _comparison(2, quote="6500000", quantity="1")
    assert (cheap_qty.verdict.kind, cheap_qty.delta_percent, cheap_qty.median_price) == (
        comparison.verdict.kind,
        comparison.delta_percent,
        comparison.median_price,
    )


# ── 결론 문장 ──


def test_conclusion_says_how_many_need_a_check_and_splits_high_and_low_by_the_sign() -> None:
    comparisons = [_high(0), _low(1), _ok(2), _thin(3)]
    assert conclusion_sentence(comparisons) == (
        "4개 품목 가운데 2개는 견적 조건을 확인해야 합니다. 거래보다 높음 1개, 낮음 1개입니다."
    )
    # 높음·낮음 수는 표의 차이 부호와 같다
    rows = table_rows(comparisons)
    checked = [r["차이 %"] for r in rows if r["판정"] == [VERDICT_CHECK]]
    assert (sum(v > 0 for v in checked), sum(v < 0 for v in checked)) == (1, 1)


def test_conclusion_without_a_check_item_mentions_the_thin_ones() -> None:
    assert conclusion_sentence([_ok(0), _thin(1), _thin(2)]) == (
        "3개 품목 가운데 확인 필요로 나온 품목은 없습니다. 2개는 비교할 근거가 부족해 판정하지 않았습니다."
    )


def test_conclusion_when_everything_is_in_range_or_everything_is_thin() -> None:
    assert conclusion_sentence([_ok(0), _ok(1)]) == (
        "2개 품목 모두 거래 범위 안입니다. 부가세·설치·옵션 조건이 같은지는 확인하지 않았습니다."
    )
    assert conclusion_sentence([_thin(0), _thin(1), _thin(2)]) == "3개 품목 모두 비교할 근거가 부족해 판정하지 않았습니다."
    assert conclusion_sentence([]) == ""


@pytest.mark.parametrize(
    "comparisons",
    [[_high(0), _low(1), _ok(2), _thin(3)], [_ok(0), _thin(1)], [_ok(0)], [_thin(0)]],
)
def test_conclusion_has_no_judging_or_recommending_words(comparisons) -> None:
    sentence = conclusion_sentence(comparisons)
    assert has_banned_term(sentence) is None
    assert not any(word in sentence for word in ("적정", "저렴", "비쌈", "권고", "권장", "추천"))


# ── 판정별 금액 비중 ──


def test_shares_add_up_to_the_quote_total_per_verdict() -> None:
    # 확인 필요 1300만 + 400만 / 비교 근거 부족 1800만 / 거래 범위 안 900만
    comparisons = [_high(0), _low(1), _thin(3), _ok(2)]
    shares = amount_shares(comparisons)

    assert [row.kind for row in shares.rows] == [VERDICT_CHECK, VERDICT_INSUFFICIENT, VERDICT_IN_RANGE]
    assert [row.count for row in shares.rows] == [2, 1, 1]
    assert [row.amount for row in shares.rows] == [Decimal("17000000"), Decimal("18000000"), Decimal("9000000")]
    assert shares.total == Decimal("44000000")
    assert sum(row.amount for row in shares.rows) == shares.total  # Decimal 기준으로 정확히 같다
    assert shares.unknown_count == 0


def test_html_shows_counts_amounts_percent_and_the_file_name_and_total() -> None:
    html = amount_share_html(amount_shares([_high(0), _low(1), _thin(3), _ok(2)]), file_name="견적서_<A>.xlsx")

    assert "확인 필요 2개 · 17,000,000원 (38.6%)" in html
    assert "비교 근거 부족 1개 · 18,000,000원 (40.9%)" in html
    assert f"{VERDICT_IN_RANGE} 1개 · 9,000,000원 (20.5%)" in html
    assert "견적 합계 44,000,000원" in html
    assert "견적서_&lt;A&gt;.xlsx" in html and "견적서_<A>" not in html
    assert 'role="img"' in html and 'aria-label="' in html
    # 판정 이름 글자가 색과 함께 있다
    assert all(name in html for name in (VERDICT_CHECK, VERDICT_INSUFFICIENT, VERDICT_IN_RANGE))
    assert "알 수 없는 품목" not in html


def test_items_without_an_amount_are_left_out_and_said_so() -> None:
    unknown = _comparison(4, quote=None, quantity=None, total=None)
    shares = amount_shares([_ok(0), unknown])
    html = amount_share_html(shares, file_name="q.pdf")

    assert shares.unknown_count == 1 and shares.total == Decimal("9000000")
    assert "금액을 알 수 없는 품목 1개는 비중에서 뺐습니다" in html
    assert f"{VERDICT_IN_RANGE} 1개 · 9,000,000원 (100.0%)" in html


def test_no_amount_at_all_draws_no_bar_but_keeps_the_file_name_and_counts() -> None:
    unknown = [_comparison(i, quote=None, quantity=None, total=None) for i in range(2)]
    html = amount_share_html(amount_shares(unknown), file_name="q.pdf")

    assert "견적 금액을 읽지 못해 금액 비중을 보여 주지 않습니다" in html
    assert 'role="img"' not in html and "qr-share-bar" not in html
    assert "q.pdf" in html and f"{VERDICT_INSUFFICIENT} 2개" in html
    assert "원 (" not in html and "알 수 없는 품목" not in html


def test_overview_has_the_sentence_and_no_summary_cards() -> None:
    html = overview_html([_high(0), _ok(1)], file_name="q.pdf")
    assert "qr-conclusion" in html and "2개 품목 가운데 1개는" in html
    assert "pc-metric" not in html and "qr-metrics" not in html
    assert not hasattr(layout, "summary_cards_html")
    assert "qr-metrics" not in layout.LAYOUT_CSS


def test_new_css_stays_in_the_screen_css_with_the_qr_prefix() -> None:
    added = re.findall(r"\.(qr-(?:share|conclusion)[\w-]*)", layout.LAYOUT_CSS)
    assert added and all(name.startswith("qr-") for name in added)
    theme = (ROOT / "src" / "purchase_price" / "ui" / "theme.py").read_text(encoding="utf-8")
    assert "qr-share" not in theme and "qr-conclusion" not in theme


# ── 표: 견적 금액 칸과 비교 보류 ──


def test_wide_table_has_the_amount_column_right_after_the_unit_price_and_compact_one_is_unchanged() -> None:
    columns = list(layout.TABLE_COLUMNS)
    assert columns[columns.index("견적 단가") + 1] == "견적 금액"
    assert layout.COMPACT_TABLE_COLUMNS == ("모델", "품명", "견적 단가", "거래 가운데 값", "차이 %", "판정")

    row = table_rows([_high(0)])[0]
    assert list(row) == columns
    assert row["견적 금액"] == 13000000.0 and row["차이 %"] == pytest.approx(47.7, abs=0.05)
    assert table_rows([_comparison(1, quote=None, quantity=None, total=None)])[0]["견적 금액"] is None


def test_difference_text_holds_back_thin_items_and_signs_the_rest() -> None:
    assert difference_text(12.34, VERDICT_CHECK) == "+12.3%"
    assert difference_text(-9.06, VERDICT_IN_RANGE) == "-9.1%"
    assert difference_text(-9.1, VERDICT_INSUFFICIENT) == "비교 보류"  # 숫자가 있어도 근거 부족이면 보류
    assert difference_text(None, VERDICT_INSUFFICIENT) == "비교 보류"
    assert difference_text(None, VERDICT_IN_RANGE) is None  # 값도 판정 글자도 없으면 빈 칸(— 로 보인다)


def test_screen_rows_change_only_the_difference_cell() -> None:
    rows = table_rows([_high(0), _thin(1)])
    shown = screen_table_rows(rows)

    assert [r["차이 %"] for r in shown] == [difference_text(rows[0]["차이 %"], VERDICT_CHECK), "비교 보류"]
    assert rows[1]["차이 %"] is not None and isinstance(rows[1]["차이 %"], float)  # 원본(Excel)은 숫자 그대로
    for before, after in zip(rows, shown, strict=True):
        assert {k: v for k, v in before.items() if k != "차이 %"} == {k: v for k, v in after.items() if k != "차이 %"}


def test_both_grids_draw_the_difference_as_a_right_aligned_text_column() -> None:
    for config in (qmr._wide_column_config(), qmr._compact_column_config()):
        column = config["차이 %"]
        assert column["type_config"]["type"] == "text" and column["alignment"] == "right"


def test_wide_grid_fixed_widths_leave_room_for_the_verdict_column() -> None:
    config = qmr._wide_column_config()
    assert list(config) == list(layout.TABLE_COLUMNS)
    assert "견적 금액" in config and config["품명"]["width"] is None  # 품명이 남는 폭을 가져간다
    assert sum(column["width"] or 0 for column in config.values()) <= 600


def test_layout_switch_points_follow_the_wider_table() -> None:
    css = layout.LAYOUT_CSS
    assert "@media (max-width: 1560px)" in css and "@media (max-width: 1200px)" in css
    assert "max-width: 1400px" not in css and "max-width: 1130px" not in css


def test_the_note_under_the_table_says_thin_items_are_held_back() -> None:
    source = (ROOT / "src" / "purchase_price" / "ui" / "quote_market_research.py").read_text(encoding="utf-8")
    assert "같은 제품 거래가 3건 미만이면 차이를 적지 않고 비교 보류로 둡니다" in source
    assert "차이 %가 있어도 거래가 3건 미만이면 판정하지 않습니다" not in source


def test_the_data_problem_hint_points_at_the_new_fold_name() -> None:
    assert "추출 내용 확인·수정" not in (ROOT / "src/purchase_price/ui/quote_review_layout.py").read_text(encoding="utf-8")
    c = build_item_comparison(0, _item(), SimpleNamespace(status="insufficient_identity", candidates=(), reference_candidates=()), today=TODAY)
    assert c.data_problem and "잘못 읽은 값 고치기" in c.data_problem


# ── 다시 읽기 표식 ──


def test_marker_exists_in_both_modules_and_both_pages_reload_layout_first() -> None:
    assert layout.QUOTE_REVIEW_AMOUNT_SHARE_V1 is True and qmr.QUOTE_REVIEW_AMOUNT_SHARE_V1 is True
    for page in ("pages/2_견적_검토.py", "pages/1_대시보드.py"):
        text = (ROOT / page).read_text(encoding="utf-8")
        pairs = re.findall(r'\("(purchase_price\.[\w.]+)", "(QUOTE_REVIEW_AMOUNT_SHARE_V1)"\)', text)
        assert [name for name, _ in pairs] == ["purchase_price.ui.quote_review_layout", "purchase_price.ui.quote_market_research"], page


# ── 화면 순서 ──


def _flatten(block):
    for el in block:
        yield el
        children = getattr(el, "children", None)
        if children:
            yield from _flatten(children.values())


def _page_state() -> QuoteReviewState:
    items = [
        _item(model_name="M-HIGH", unit_price=Decimal("6500000")),
        _item(model_name="M-OK", unit_price=Decimal("4500000")),
        _item(model_name="M-THIN", unit_price=Decimal("9000000")),
    ]
    state = QuoteReviewState(file_name="견적서.pdf", file_fingerprint="x", file_kind="pdf")
    state.extraction = QuoteExtractionResult(items=tuple(items), warnings=("확인할 점 하나",))
    state.items = items
    for index, prices in enumerate((THREE, THREE, ("8000000",))):
        state.track_b_db[index] = _track_b(*prices)
        state.track_b_live_status[index] = "up_to_date"
        # 이미 조회한 것으로 표시해 바깥 조회를 하지 않게 한다(값이 없어도 키가 있으면 건너뛴다)
        state.mfds_identity[index] = None
        state.mfds_workspace[index] = None
        state.safety_lookup[index] = None
    return state


def _run_page() -> AppTest:
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state[QUOTE_REVIEW_STATE_SESSION_KEY] = _page_state()
    app.run()
    assert [e.value for e in app.exception] == []
    return app


def test_reading_fixes_come_before_the_conclusion_and_the_table_on_screen() -> None:
    app = _run_page()
    order = []
    for el in _flatten(app.main):
        label = str(getattr(el, "label", "") or "")
        if el.type == "expander" and label.startswith("견적서에서 읽은 품목"):
            order.append("editor")
        elif el.type == "expander" and label.startswith("견적서를 읽을 때 확인할 점"):
            order.append("warnings")
        elif el.type == "markdown" and 'class="qr-conclusion"' in str(el.value):
            order.append("conclusion")
        elif el.type == "markdown" and 'class="qr-rule"' in str(el.value):
            order.append("rule")
        elif el.type == "dataframe" and "table" not in order:
            order.append("table")

    assert {"editor", "warnings", "conclusion", "rule", "table"} <= set(order), order
    assert order.index("warnings") < order.index("editor") < order.index("conclusion")
    assert order.index("conclusion") < order.index("rule") < order.index("table")

    labels = [str(getattr(el, "label", "")) for el in _flatten(app.main) if el.type == "expander"]
    assert "견적서에서 읽은 품목 3개 · 잘못 읽은 값 고치기" in labels
    assert not any("추출 내용 확인·수정" in label for label in labels)

    # 두 표(넓은 표·좁은 표) 모두 화면용 글자: 비교 근거 부족 품목은 비교 보류, 나머지는 부호 붙은 %
    grids = [frame.value for frame in app.dataframe if "차이 %" in frame.value.columns]
    assert len(grids) == 2
    for grid in grids:
        assert list(grid["차이 %"]) == ["+47.7%", "+2.3%", "비교 보류"]
        assert list(grid["견적 금액"]) == [13000000.0, 9000000.0, 18000000.0]
        assert list(grid.columns).index("견적 금액") == list(grid.columns).index("견적 단가") + 1


def test_screen_has_no_summary_cards_and_keeps_the_rule_line_and_excel_button() -> None:
    app = _run_page()
    html = " ".join(str(m.value) for m in app.markdown)

    assert "qr-metric" not in html
    assert "판정 기준" in html and "qr-share-bar" in html
    assert "3개 품목 가운데 1개는 견적 조건을 확인해야 합니다. 거래보다 높음 1개, 낮음 0개입니다." in html
    assert any("Excel" in str(getattr(b, "label", "")) for b in app.get("download_button"))


def test_the_fold_keeps_the_save_behavior_of_the_old_one() -> None:
    source = (ROOT / "src" / "purchase_price" / "ui" / "quote_market_research.py").read_text(encoding="utf-8")
    body = source.split("def _render_compact_item_editor", 1)[1].split("\ndef ", 1)[0]
    assert "_invalidate_item_review(state, int(index))" in body
    assert "견적서에서 읽은 품목" in body and "잘못 읽은 값 고치기" in body
    assert "expanded=False" in body
