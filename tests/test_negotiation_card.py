from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from purchase_price.domain import MatchGrade
from purchase_price.services.supplier_names import (
    distinct_name_counts,
    normalize_supplier_name,
    same_supplier,
)
from purchase_price.ui import negotiation_card as card
from purchase_price.ui import quote_review_summary as summary
from purchase_price.ui.quote_review_layout import build_item_comparison
from purchase_price.ui.quote_review_state import QuoteReviewState

SAME = [
    ("(주)메디칼코리아", "주식회사 메디칼코리아"),
    ("㈜메디칼코리아", "메디칼 코리아"),
    ("메디칼코리아(주)", "주식회사메디칼코리아"),
    ("(유)한빛의료기", "유한회사 한빛의료기"),
    ("(재)서울의료재단", "재단법인 서울의료재단"),
    ("GE Healthcare Korea", "ge healthcare korea"),
    ("Philips-Korea", "Philips Korea"),
    ("주식회사 에이치·엠", "(주)에이치엠"),
    ("  대한메디칼  ", "대한메디칼"),
    ("(주) 삼성메디슨", "삼성메디슨 주식회사"),
]
DIFFERENT = [
    ("메디칼코리아", "메디칼코리아서비스"),
    ("한빛의료기", "한빛의료"),
    ("서울메디칼", "부산메디칼"),
    ("GE Healthcare", "GE Healthcare Korea"),
    ("", ""),
]


@pytest.mark.parametrize(("left", "right"), SAME)
def test_company_form_spacing_and_case_variants_merge(left: str, right: str) -> None:
    assert same_supplier(left, right)


@pytest.mark.parametrize(("left", "right"), DIFFERENT)
def test_names_that_still_differ_are_never_merged(left: str, right: str) -> None:
    assert not same_supplier(left, right)


def test_distinct_name_counts_reports_before_and_after() -> None:
    assert normalize_supplier_name(None) == ""
    assert distinct_name_counts(["(주)A상사", "A상사", "주식회사 A상사", "B상사", "", None]) == (4, 2)


def _trade(supplier, when, price, *, grade=MatchGrade.A, institution="서울대학교병원", quantity="1"):
    return SimpleNamespace(
        supplier=supplier,
        transaction_date=when,
        price=Decimal(price),
        quantity=Decimal(quantity),
        total_amount=Decimal(price) * Decimal(quantity),
        unit="대",
        match_grade=grade,
        demand_institution=institution,
        amount_check="consistent",
    )


def _track_b():
    return SimpleNamespace(
        status="success",
        candidates=(
            _trade("(주)메디칼코리아", "2025-03-02", "12000000"),
            _trade("메디칼코리아", "2026-01-15", "11500000", institution="부산대학교병원"),
            _trade("한빛의료기", "2025-11-20", "13000000"),
            _trade("메디칼코리아", "2024-05-01", "99000000", grade=MatchGrade.C),  # reference only
            _trade("메디칼코리아", "2026-02-01", "1"),  # 입력 오류 의심: left out like the verdict does
        ),
        reference_candidates=(),
    )


def test_supplier_options_one_spelling_each_most_trades_first() -> None:
    assert card.supplier_options(_track_b()) == ["(주)메디칼코리아", "한빛의료기"]


def test_history_lists_own_same_model_rows_newest_first_without_new_figures() -> None:
    rows, others = card.supplier_history(_track_b(), "주식회사 메디칼코리아")

    assert [row["거래일"] for row in rows] == ["2026-01-15", "2025-03-02"]
    assert rows[0] == {
        "거래일": "2026-01-15",
        "수요기관": "부산대학교병원",
        "단가": "11,500,000원",
        "수량": "1",
        "단위": "대",
    }
    assert others == 1
    assert card.supplier_history(_track_b(), "없는업체") == ([], 3)


def test_switch_defaults_on_and_zero_turns_it_off(monkeypatch) -> None:
    monkeypatch.delenv("PRICE_CHECK_NEGOTIATION_CARD", raising=False)
    assert card.enabled()
    monkeypatch.setenv("PRICE_CHECK_NEGOTIATION_CARD", "0")
    assert not card.enabled()


def _comparison_and_summary(track_b):
    item = SimpleNamespace(
        product_name="FLOW-C",
        model_name="FLOW-C",
        manufacturer="Getinge",
        specification="",
        quantity=Decimal("1"),
        unit="대",
        unit_price=Decimal("12500000"),
        total_amount=Decimal("12500000"),
    )
    state = QuoteReviewState()
    state.items = [item]
    state.item_confirmed = {0: True}
    state.track_b_db[0] = track_b
    return (
        build_item_comparison(0, item, track_b, today=date(2026, 12, 4)),
        summary.build_purchase_review_summary_rows(state),
    )


@pytest.mark.parametrize("switch", ["1", "0"])
def test_card_on_or_off_leaves_verdict_and_summary_numbers_unchanged(monkeypatch, switch) -> None:
    track_b = _track_b()
    before = _comparison_and_summary(track_b)

    monkeypatch.setenv("PRICE_CHECK_NEGOTIATION_CARD", switch)
    card.supplier_options(track_b)
    card.supplier_history(track_b, "메디칼코리아")

    assert _comparison_and_summary(track_b) == before


def _card_app(track_b) -> None:
    from purchase_price.ui.negotiation_card import render_negotiation_card

    render_negotiation_card(track_b, key="t")


def test_render_draws_card_and_hides_it_when_switched_off(monkeypatch) -> None:
    from streamlit.testing.v1 import AppTest

    monkeypatch.delenv("PRICE_CHECK_NEGOTIATION_CARD", raising=False)
    app = AppTest.from_function(_card_app, args=(_track_b(),)).run(timeout=60)
    assert not app.exception
    assert len(app.expander) == 1
    assert app.selectbox[0].options == ["(주)메디칼코리아", "한빛의료기", card.DIRECT_INPUT]
    app.selectbox[0].select("(주)메디칼코리아").run(timeout=60)
    assert len(app.dataframe) == 1
    assert card.CAPTION in [caption.value for caption in app.caption]

    monkeypatch.setenv("PRICE_CHECK_NEGOTIATION_CARD", "0")
    off = AppTest.from_function(_card_app, args=(_track_b(),)).run(timeout=60)
    assert not off.exception
    assert len(off.expander) == 0
