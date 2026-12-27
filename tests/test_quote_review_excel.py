from datetime import date
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace

from openpyxl import load_workbook

from purchase_price.domain import MatchGrade
from purchase_price.services import hira_report
from purchase_price.services.market_survey_export import build_quote_review_workbook
from purchase_price.services.mfds_identity_index import MfdsIdentityLookup, MfdsIdentityRecord
from purchase_price.ui.hira_report import DATA_ERROR_TEXT, excel_note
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
    # 4a: 품목 요약에는 견적 금액 칸 하나만 더해지고 화면 표와 같은 값이다. 차이 %는 숫자 그대로.
    assert header[header.index("견적 단가") + 1] == "견적 금액" and values["견적 금액"] == screen["견적 금액"] == 12500000
    assert isinstance(values["차이 %"], float) and values["차이 %"] == screen["차이 %"]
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


def _identity(*permits, status="success"):
    records = tuple(MfdsIdentityRecord(None, "품목", None, None, p, None, "FLOW-C", None, "업체") for p in permits)
    return MfdsIdentityLookup(status, "FLOW-C", "model" if records else None, records)


HIRA_COLUMNS = ["심평원 신고 사례", "심평원 신고 분류"]


def _summary_row(identity):
    state, comparisons = _state()
    if identity is not None:
        state.mfds_identity[0] = identity
    return quote_review_export_rows(state, comparisons, {})[0][0]


def test_summary_ends_with_the_two_hira_columns() -> None:
    cases = [
        (_identity("제인 23-5024 호"), ["신고 사례 있음", "지속적 혈압측정기"]),
        (_identity("제허97-91호"), ["신고 사례 있음 · 분류 갈림", "적외선조사기 73.9% 외 1개 분류"]),
        (_identity("제인 23-5024 호", "제허97-91호"), ["허가번호 2건 · 번호별 확인 필요", ""]),
        (_identity("제허99-99999호"), ["신고 사례 없음", ""]),
        (_identity(status="unavailable"), ["확인 전", ""]),
        (None, ["확인 전", ""]),
    ]
    for identity, expected in cases:
        row = _summary_row(identity)
        assert list(row)[-2:] == HIRA_COLUMNS and [row[c] for c in HIRA_COLUMNS] == expected


def test_hira_columns_do_not_change_the_other_columns_or_the_verdict() -> None:
    rows = [_summary_row(identity) for identity in (None, _identity("제인 23-5024 호"), _identity("제허99-99999호"))]
    rest = [{k: v for k, v in row.items() if k not in HIRA_COLUMNS} for row in rows]
    assert rest[0] == rest[1] == rest[2]
    assert list(rest[0])[-4:] == ["판정", "판정 이유", "같은 제품 거래", "비교 기간"]


def test_workbook_explains_the_hira_columns_and_survives_broken_data(tmp_path, monkeypatch) -> None:
    def info_and_summary():
        state, comparisons = _state()
        state.mfds_identity[0] = _identity("제인 23-5024 호")
        summary, trades, _ = quote_review_export_rows(state, comparisons, {})
        data = build_quote_review_workbook(
            file_name="q.pdf", rule="", summary_rows=summary, trade_rows=trades, hira_note=excel_note()
        )
        book = load_workbook(BytesIO(data))
        info = {row[0].value: row[1].value for row in book["안내"].iter_rows()}
        return info["심평원 신고 사례"], [c.value for c in book["품목 요약"][1]], [c.value for c in book["품목 요약"][2]]

    note, header, values = info_and_summary()
    assert header[-2:] == HIRA_COLUMNS and values[-2:] == ["신고 사례 있음", "지속적 혈압측정기"]
    assert "신고 대상이 아니라는 뜻이 아닙니다." in note and "기준일 2025-12-31" in note and "<b>" not in note

    monkeypatch.setattr(hira_report, "DEFAULT_DATA_DIR", tmp_path / "없는폴더")
    hira_report._load.cache_clear()
    try:
        note, _header, values = info_and_summary()
    finally:
        hira_report._load.cache_clear()
    assert note == DATA_ERROR_TEXT and values[-2] == DATA_ERROR_TEXT


def test_item_result_shows_the_hira_line_right_under_the_permit() -> None:
    from streamlit.testing.v1 import AppTest

    def page(state):
        from purchase_price.ui.quote_market_research import _render_item_result

        _render_item_result(state, 0)

    state, _comparisons = _state()
    state.track_b_db.clear()
    state.mfds_identity[0] = _identity("제인 23-5024 호")
    app = AppTest.from_function(page, default_timeout=30, args=(state,)).run()
    assert not app.exception
    captions = [c.value for c in app.caption]
    permit = captions.index("허가번호 · 제인 23-5024 호")
    assert "심평원 신고 사례 있음(지속적 혈압측정기)" in captions[permit + 1]
    assert "신고 대상 여부는 고시 별표 1에서 확인하세요." in captions[permit + 1] and "기준일 2025-12-31" in captions[permit + 1]
