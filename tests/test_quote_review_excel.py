from datetime import date
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace

from openpyxl import load_workbook

from purchase_price.domain import MatchGrade
from purchase_price.services.market_survey_export import build_quote_review_workbook
from purchase_price.ui.quote_market_research import quote_review_export_rows
from purchase_price.ui.quote_review_layout import build_item_comparison, rule_sentence
from purchase_price.ui.quote_review_layout import table_rows as screen_rows
from purchase_price.ui.quote_review_state import QuoteReviewState


def _trade(supplier, when, price, grade=MatchGrade.A):
    return SimpleNamespace(
        supplier=supplier, transaction_date=when, price=Decimal(price), quantity=Decimal("1"),
        total_amount=Decimal(price), unit="대", match_grade=grade, demand_institution="서울대학교병원",
        amount_check="consistent", manufacturer="Getinge", model_name="FLOW-C", specification="",
        transaction_type="납품요구", product_title="마취기 FLOW-C", delta_percent=None, reference_reason="모델 일부 일치",
    )


def _state():
    item = SimpleNamespace(product_name="마취기", model_name="FLOW-C", manufacturer="Getinge", specification="",
                           quantity=Decimal("1"), unit="대", unit_price=Decimal("12500000"),
                           total_amount=Decimal("12500000"))
    track_b = SimpleNamespace(
        status="success",
        candidates=(_trade("(주)메디칼코리아", "2025-03-02", "12000000"), _trade("한빛의료기", "2025-11-20", "13000000"),
                    _trade("메디칼코리아", "2026-01-15", "11500000")),
        reference_candidates=(_trade("기타상사", "2024-01-01", "9000000", MatchGrade.C),),
    )
    state = QuoteReviewState(file_name="견적서.pdf")
    state.items = [item]
    state.track_b_db[0] = track_b
    return state, [build_item_comparison(0, item, track_b, today=date(2026, 12, 4))]


def test_excel_holds_exactly_what_the_screen_shows() -> None:
    state, comparisons = _state()
    summary, trades, negotiation = quote_review_export_rows(state, comparisons, {})
    screen = screen_rows(comparisons, state.items)[0]
    assert summary[0]["견적 단가"] == screen["견적 단가"] and summary[0]["거래 가운데 값"] == screen["거래 가운데 값"]
    assert summary[0]["판정"] == comparisons[0].verdict.label
    assert [t["구분"] for t in trades].count("동일성 확인") == 3 and trades[-1]["구분"].startswith("검색 참고")
    assert negotiation == []

    data = build_quote_review_workbook(file_name=state.file_name, rule=rule_sentence(), summary_rows=summary,
                                       trade_rows=trades, negotiation_rows=negotiation)
    book = load_workbook(BytesIO(data))
    assert book.sheetnames == ["안내", "품목 요약", "품목별 거래", "협상 카드"]
    header = [c.value for c in book["품목 요약"][1]]
    values = dict(zip(header, [c.value for c in book["품목 요약"][2]], strict=True))
    assert values["견적 단가"] == screen["견적 단가"] and values["판정"] == comparisons[0].verdict.label
    assert book["품목별 거래"].max_row == 1 + len(trades)


def test_chosen_supplier_changes_the_negotiation_sheet() -> None:
    state, comparisons = _state()
    _, _, none = quote_review_export_rows(state, comparisons, {})
    _, _, chosen = quote_review_export_rows(state, comparisons, {0: "메디칼코리아"})
    assert none == [] and len(chosen) == 2  # (주)메디칼코리아 and 메디칼코리아 are the same supplier
    assert {row["견적 업체"] for row in chosen} == {"메디칼코리아"}


def test_choices_survive_items_that_are_not_drawn(monkeypatch) -> None:
    from purchase_price.ui import quote_market_research as qmr

    monkeypatch.setattr(qmr.st, "session_state", {"negotiation_card_chosen": {"quote_negotiation_0": "메디칼코리아", "quote_negotiation_2": "한빛의료기"}})
    assert qmr._chosen_suppliers(3) == {0: "메디칼코리아", 2: "한빛의료기"}
