"""품목 검토 화면 위쪽(C안 PR 2a)이 실제로 그려지는지: 같은 제품 거래가 있는 결과를 AppTest 로 한 번 그린다."""

from __future__ import annotations

import importlib
import pathlib
from decimal import Decimal

from purchase_price.domain import MatchGrade
from purchase_price.evidence_domain import UnitPriceBasis
from purchase_price.schemas import ProductQuery
from purchase_price.services.purchase_review import PurchaseReviewInput
from purchase_price.services.track_b_db_quote_comparison import (
    TrackBQuoteCandidate,
    TrackBQuoteComparison,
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


def test_judge_uses_the_priced_median_not_the_mixed_in_calculated_prices() -> None:
    """원문 단가 100/110/120만 + 계산 단가 180~210만: 판정 줄·답 칸 ①·검토 의견 어디에도 계산 단가가 가운데 값으로 나오지 않는다."""

    app = _render(
        "1100000",
        source=["1000000", "1100000", "1200000"],
        calculated=["1800000", "1900000", "2000000", "2100000"],
    )
    assert not app.exception, [str(e.value) for e in app.exception]
    html = _html(app)
    memo = next(str(c.value) for c in app.code if "[가격 검토 의견]" in str(c.value))
    assert "가운데 값과 같습니다" in html
    assert "판정 기준 880,000~1,320,000원 (가운데 값 ±20%)" in html
    assert "실제 거래 1,000,000~1,200,000원" in html
    assert "가격 계산에 쓴 거래 3건" in html
    assert "1,800,000" not in memo and "가운데 값 1,100,000원" in memo and "3건" in memo
    judge = next(str(m.value) for m in app.markdown if "purchase-judge-v1" in str(m.value))
    board = next(str(m.value) for m in app.markdown if "purchase-answer-board-v1" in str(m.value))
    assert "1,800,000" not in judge and "1,100,000원" in board


def test_judge_line_names_amount_percent_and_keeps_basis_and_general_check() -> None:
    app = _render("6500000")
    html = _html(app)
    assert "가운데 값보다 <em" in html and "원(" in html and "높습니다" in html
    judge = next(str(m.value) for m in app.markdown if "purchase-judge-v1" in str(m.value))
    assert "같은 제품" in judge and "건 기준" in judge  # 옛 결론 카드의 거래 기준 문장
    strip = next(str(m.value) for m in app.markdown if "purchase-check-strip-v1" in str(m.value))
    assert "VAT·설치·옵션 조건이 같은지는 원문에서 확인하세요." in strip


def test_distribution_is_not_drawn_with_fewer_than_three_priced_trades() -> None:
    app = _render("1100000", source=["1000000", "1200000"], calculated=["1500000"])
    assert not app.exception, [str(e.value) for e in app.exception]
    assert "pc-hist" not in _html(app)


def _judge(app) -> str:
    return next(str(m.value) for m in app.markdown if "purchase-judge-v1" in str(m.value))


def _memo(app) -> str:
    return next(str(c.value) for c in app.code if "[가격 검토 의견]" in str(c.value))


def test_undecided_quote_does_not_use_stats_difference_and_shows_reference_line() -> None:
    """원문 100·120만 + 계산 180~210만, 견적 110만: 판정하지 않음, 계산 단가 포함 값은 참고 한 줄에만."""

    app = _render("1100000", source=["1000000", "1200000"], calculated=["1800000", "1900000", "2000000", "2100000"])
    assert not app.exception, [str(e.value) for e in app.exception]
    judge, memo = _judge(app), _memo(app)
    assert "내 견적가 1,100,000원은 판정하지 않았습니다." in judge
    for bad in ("40.5%", "750,000", "1,850,000원보다"):
        assert bad not in judge and bad not in memo
    assert judge.count("1,850,000") == 1 and "판정에는 쓰지 않음" in judge
    assert "판정: 판정하지 않음 — " in memo and "참고: 계산 단가까지 넣은 가운데 값 1,850,000원 (판정에는 쓰지 않음)" in memo
    assert "같은 제품 나라장터 거래: 6건 (가격 계산에 쓴 거래 2건)" in memo


def test_only_calculated_prices_say_so_in_judge_memo_and_board() -> None:
    app = _render("1100000", source=[], calculated=["1800000", "1900000", "2000000"])
    assert not app.exception, [str(e.value) for e in app.exception]
    judge, memo = _judge(app), _memo(app)
    assert "모두 총액÷수량으로 계산한 단가라 가격 계산에 쓸 거래가 없습니다" in judge
    assert "같은 제품 나라장터 거래: 3건" in memo and "가격 계산에 쓸 거래 없음" in memo
    assert "거래: 없음" not in memo
    assert "같은 제품 거래 3건 · 가격 계산에 쓸 거래 없음" in _html(app)


def test_judge_without_a_quote_uses_summary_count_and_range_not_stats() -> None:
    """견적 없음 + 원문 100·120만 + 계산 180~210만: 판정 줄에 계산 단가 포함 범위·6건 기준이 없다."""

    app = _render(None, source=["1000000", "1200000"], calculated=["1800000", "1900000", "2000000", "2100000"])
    assert not app.exception, [str(e.value) for e in app.exception]
    judge = _judge(app)
    assert "2,100,000" not in judge
    assert "6건 기준" not in judge and "2건 기준" in judge
    assert "1,100,000원" in judge and "실제 거래 1,000,000~1,200,000원" in judge
