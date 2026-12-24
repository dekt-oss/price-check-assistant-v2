"""품목 검토 화면 위쪽(C안 PR 2a)이 실제로 그려지는지: 같은 제품 거래가 있는 결과를 AppTest 로 한 번 그린다."""

from __future__ import annotations

import importlib
import pathlib
from decimal import Decimal

from purchase_price.domain import MatchGrade
from purchase_price.schemas import ProductQuery
from purchase_price.services.purchase_review import PurchaseReviewInput
from purchase_price.services.track_b_db_quote_comparison import (
    TrackBQuoteCandidate,
    TrackBQuoteComparison,
)

AppTest = importlib.import_module("streamlit.testing.v1").AppTest
PAGE = pathlib.Path(__file__).resolve().parents[1] / "pages" / "1_대시보드.py"


def _candidate(i: int, price: str, supplier: str) -> TrackBQuoteCandidate:
    return TrackBQuoteCandidate(
        source_record_id=f"r{i}",
        product_title="환자감시장치",
        price=Decimal(price),
        match_grade=MatchGrade.A,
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


def _state(quote: str | None) -> dict:
    prices = ["4000000", "4400000", "4400000", "4400000", "4800000", "5200000"]
    track_b = TrackBQuoteComparison(
        status="success",
        candidates=tuple(_candidate(i, p, "가업체" if i % 2 else "나업체") for i, p in enumerate(prices)),
        examined=6,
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


def _render(quote: str | None):
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state["home_unified_search_result"] = _state(quote)
    app.run()
    return app


def _html(app) -> str:
    return " ".join(str(m.value) for m in app.markdown)


def test_result_top_has_flow_judge_board_and_memo_with_a_quote() -> None:
    app = _render("6500000")
    assert not app.exception, [str(e.value) for e in app.exception]
    html = _html(app)
    for needle in ("pc-flow", "purchase-judge-v1", "purchase-answer-board-v1", "얼마에 거래됐나", "누가 파는가", "비슷한 모델은"):
        assert needle in html, needle
    assert "내 견적가 6,500,000원은" in html
    assert "판정 기준 3,520,000~5,280,000원 (가운데 값 ±20%)" in html
    assert "purchase-workspace-runtime-v43" in html
    assert any("[가격 검토 의견]" in str(c.value) for c in app.code)
    assert "입찰·계약 참고자료" in html or any("입찰·계약 참고자료" in str(m.value) for m in app.markdown)


def test_result_top_without_a_quote_gives_the_guide_sentence() -> None:
    app = _render(None)
    assert not app.exception, [str(e.value) for e in app.exception]
    html = _html(app)
    assert "견적 단가를 넣으면 거래 가운데 값 4,400,000원과 견줘 판정합니다" in html
    assert "판정 기준 3,520,000" not in html
