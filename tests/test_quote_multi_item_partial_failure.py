from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from purchase_price.services.quote_extraction import QuoteItem
from purchase_price.ui import quote_market_research as module
from purchase_price.ui.quote_review_state import QuoteReviewState


def _with_live(lookup):
    """Wrap an index-only fake lookup in the (result, live) shape of the shared live lookup."""

    from purchase_price.services.track_b_live_gap_fill import TrackBLiveGapFill

    def wrapped(query, *, quote_unit_price):
        return lookup(query, quote_unit_price=quote_unit_price), TrackBLiveGapFill("up_to_date")

    return wrapped


def _item(name: str, model: str) -> QuoteItem:
    return QuoteItem(
        source_sheet="Sheet1",
        source_row=2,
        product_name=name,
        manufacturer="제조사",
        model_name=model,
        specification="",
        quantity=Decimal("1"),
        unit="대",
        unit_price=Decimal("1000"),
    )


def test_track_b_failure_on_one_item_does_not_block_later_items(monkeypatch) -> None:
    state = QuoteReviewState(items=[_item("품목A", "FAIL"), _item("품목B", "OK")])

    def fake_lookup(query, *, quote_unit_price):
        if query.model_name == "FAIL":
            raise RuntimeError("boom")
        return SimpleNamespace(
            status="success_0",
            candidates=(),
            reference_candidates=(),
            suggestions=(),
        )

    monkeypatch.setattr(module, "lookup_track_b_quote_with_live", _with_live(fake_lookup))

    module._ensure_track_b_comparison(state)

    assert 0 not in state.track_b_db
    assert 1 in state.track_b_db
    assert state.item_research_failures[0]["나라장터 가격"] == "RuntimeError"
    assert 1 not in state.item_research_failures


def test_clear_research_clears_failure_state_for_explicit_full_retry() -> None:
    state = QuoteReviewState(items=[_item("품목A", "A")])
    state.item_research_failures = {0: {"나라장터 가격": "RuntimeError"}}
    state.track_b_db = {0: SimpleNamespace(status="success_0")}

    module._clear_research(state)

    assert state.item_research_failures == {}
    assert state.track_b_db == {}


def test_successful_retry_clears_only_the_recovered_stage(monkeypatch) -> None:
    state = QuoteReviewState(items=[_item("품목A", "A")])
    state.item_research_failures = {
        0: {
            "나라장터 가격": "RuntimeError",
            "추가 공개자료": "TimeoutError",
        }
    }

    monkeypatch.setattr(module, "lookup_track_b_quote_with_live", _with_live(lambda query, *, quote_unit_price: SimpleNamespace(
            status="success_0",
            candidates=(),
            reference_candidates=(),
            suggestions=(),
        )),
    )

    module._ensure_track_b_comparison(state)

    assert "나라장터 가격" not in state.item_research_failures[0]
    assert state.item_research_failures[0]["추가 공개자료"] == "TimeoutError"


def test_quote_market_ui_exposes_partial_failure_and_retry_contract() -> None:
    from pathlib import Path

    source = Path("src/purchase_price/ui/quote_market_research.py").read_text(
        encoding="utf-8"
    )

    assert "다른 품목의 결과는 유지" in source
    assert "실패 품목 전체 다시 조사" in source
    assert "state.item_research_failures" in source
    assert "_record_item_failure" in source
    assert "_clear_item_failure" in source


def test_processing_counts_are_mutually_exclusive() -> None:
    state = QuoteReviewState(
        items=[
            _item("품목A", "A"),
            _item("품목B", "B"),
            _item("품목C", "C"),
        ]
    )
    state.track_b_db = {
        0: SimpleNamespace(status="success_0"),
        1: SimpleNamespace(status="success_0"),
    }
    state.item_research_failures = {
        1: {"Safety": "RuntimeError"},
    }

    assert module._quote_processing_counts(state) == (3, 1, 1, 1)


def test_retrying_track_b_failure_keeps_external_research() -> None:
    state = QuoteReviewState(items=[_item("품목A", "A")])
    state.track_b_db = {0: SimpleNamespace(status="success")}
    state.search_runs = {0: SimpleNamespace(results=[])}
    state.item_research_failures = {0: {"나라장터 가격": "RuntimeError"}}

    module._retry_failed_stage(state, 0, "나라장터 가격")

    assert 0 not in state.track_b_db
    assert 0 in state.search_runs
    assert state.item_research_failures == {}


def test_retrying_external_research_preserves_track_b() -> None:
    state = QuoteReviewState(items=[_item("품목A", "A")])
    track_b = SimpleNamespace(status="success")
    state.track_b_db = {0: track_b}
    state.search_runs = {0: SimpleNamespace(results=[])}
    state.discoveries = {0: object()}
    state.market_bundles = {0: object()}
    state.item_research_failures = {0: {"추가 공개자료": "TimeoutError"}}

    module._retry_failed_stage(state, 0, "추가 공개자료")

    assert state.track_b_db[0] is track_b
    assert 0 not in state.search_runs
    assert 0 not in state.discoveries
    assert 0 not in state.market_bundles
    assert state.item_research_failures == {}


def test_quote_market_ui_exposes_status_summary_and_source_retry() -> None:
    from pathlib import Path

    source = Path("src/purchase_price/ui/quote_market_research.py").read_text(
        encoding="utf-8"
    )

    assert '"정상 처리"' in source
    assert '"부분 실패"' in source
    assert '"대기"' in source
    assert "실패한 조사만 다시 하기" in source
    assert "_retry_failed_stage" in source
