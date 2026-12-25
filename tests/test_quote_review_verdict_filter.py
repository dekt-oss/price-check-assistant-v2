"""견적서 검토 4b: 판정으로 거르기, 거른 표의 행 위치 ↔ 품목 번호, 이전·다음, 다른 화면에 다녀와도 유지."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

from openpyxl import Workbook
from streamlit.testing.v1 import AppTest

from purchase_price.domain import MatchGrade
from purchase_price.services.quote_extraction import QuoteExtractionResult, QuoteItem
from purchase_price.ui import quote_market_research as qmr
from purchase_price.ui import quote_review_layout as layout
from purchase_price.ui.quote_review_layout import (
    VERDICT_CHECK,
    VERDICT_IN_RANGE,
    VERDICT_INSUFFICIENT,
    build_item_comparison,
)
from purchase_price.ui.quote_review_state import QUOTE_REVIEW_STATE_SESSION_KEY, QuoteReviewState

TODAY = date(2026, 10, 9)
ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "pages" / "2_견적_검토.py"
ALL = layout.VERDICT_FILTER_ALL if hasattr(layout, "VERDICT_FILTER_ALL") else "전체"
THREE = ("4000000", "4400000", "4800000")  # 가운데 값 440만 원


def _trade(price: str):
    return SimpleNamespace(
        supplier="납품사", transaction_date="2026-03-01", price=Decimal(price), quantity=Decimal("1"),
        total_amount=Decimal(price), unit="대", match_grade=MatchGrade.A, demand_institution="서울대학교병원",
        amount_check="consistent", manufacturer="제조사", model_name="M", specification="",
        transaction_type="납품요구", product_title="제품", delta_percent=None, reference_reason="",
    )


def _track_b(*prices: str):
    return SimpleNamespace(status="success", candidates=tuple(_trade(p) for p in prices), reference_candidates=())


def _item(model: str, price: str) -> QuoteItem:
    return QuoteItem(
        source_sheet="Sheet1", source_row=2, product_name="환자감시장치", manufacturer="(주)메디아나",
        model_name=model, unit="대", quantity=Decimal("2"), unit_price=Decimal(price), total_amount=None,
        vat_status="VAT 포함",
    )


# 0 확인 필요, 1 범위 안, 2 확인 필요, 3 범위 안, 4 근거 부족
PRICES = ("6500000", "4500000", "6500000", "4500000", "9000000")
TRADES = (THREE, THREE, THREE, THREE, ("8000000",))


def _comparisons(prices=PRICES, trades=TRADES):
    return [
        build_item_comparison(i, _item(f"M{i}", p), _track_b(*t), today=TODAY)
        for i, (p, t) in enumerate(zip(prices, trades, strict=True))
    ]


# ── 순수 함수 ──


def test_verdict_names_are_the_verdict_constants_and_zero_item_verdicts_are_left_out() -> None:
    comparisons = _comparisons()
    assert layout.verdict_filter_options(comparisons) == [ALL, VERDICT_CHECK, VERDICT_INSUFFICIENT, VERDICT_IN_RANGE]
    only_ok = _comparisons(PRICES[1:2], TRADES[1:2])
    assert layout.verdict_filter_options(only_ok) == [ALL, VERDICT_IN_RANGE]
    assert layout.verdict_filter_options([]) == [ALL]


def test_labels_carry_the_count_but_the_option_value_does_not() -> None:
    comparisons = _comparisons()
    assert layout.verdict_filter_label(comparisons, ALL) == "전체 5"
    assert layout.verdict_filter_label(comparisons, VERDICT_CHECK) == f"{VERDICT_CHECK} 2"
    assert layout.verdict_filter_label(comparisons, VERDICT_INSUFFICIENT) == f"{VERDICT_INSUFFICIENT} 1"
    assert layout.verdict_filter_label(comparisons, VERDICT_IN_RANGE) == f"{VERDICT_IN_RANGE} 2"
    assert VERDICT_IN_RANGE == "거래 범위 안 (조건 미확인)"


def test_resolve_falls_back_to_all_for_none_unknown_or_a_verdict_with_no_items() -> None:
    comparisons = _comparisons()
    assert layout.resolve_verdict_filter(comparisons, None) == ALL
    assert layout.resolve_verdict_filter(comparisons, "없는 판정") == ALL
    assert layout.resolve_verdict_filter(comparisons, VERDICT_CHECK) == VERDICT_CHECK
    no_thin = _comparisons(PRICES[:4], TRADES[:4])
    assert layout.resolve_verdict_filter(no_thin, VERDICT_INSUFFICIENT) == ALL


def test_filtering_keeps_the_items_of_one_verdict_in_their_order() -> None:
    comparisons = _comparisons()
    assert [c.index for c in layout.filter_comparisons(comparisons, ALL)] == [0, 1, 2, 3, 4]
    assert [c.index for c in layout.filter_comparisons(comparisons, VERDICT_CHECK)] == [0, 2]
    assert [c.index for c in layout.filter_comparisons(comparisons, VERDICT_IN_RANGE)] == [1, 3]
    assert [c.index for c in layout.filter_comparisons(comparisons, VERDICT_INSUFFICIENT)] == [4]
    assert [c.index for c in layout.filter_comparisons(comparisons, None)] == [0, 1, 2, 3, 4]


def test_a_table_row_is_the_position_in_the_filtered_list_not_the_item_number() -> None:
    filtered = layout.filter_comparisons(_comparisons(), VERDICT_IN_RANGE)  # 품목 1·3
    assert layout.item_for_row(filtered, 0) == 1
    assert layout.item_for_row(filtered, 1) == 3
    assert layout.item_for_row(filtered, 2) is None and layout.item_for_row(filtered, -1) is None
    assert layout.row_for_item(filtered, 3) == 1
    assert layout.row_for_item(filtered, 0) == 0  # 목록에 없는 품목이면 첫 행


def test_changing_the_filter_keeps_the_chosen_item_if_listed_else_takes_the_first() -> None:
    comparisons = _comparisons()
    checks = layout.filter_comparisons(comparisons, VERDICT_CHECK)  # 0·2
    assert layout.item_after_filter(checks, 2) == 2
    assert layout.item_after_filter(checks, 3) == 0
    assert layout.item_after_filter(layout.filter_comparisons(comparisons, VERDICT_IN_RANGE), 0) == 1
    assert layout.item_after_filter([], 3) == 3  # 빈 목록은 거를 수 없다: 그대로


def test_previous_and_next_move_inside_the_filtered_list_and_stop_at_its_ends() -> None:
    checks = layout.filter_comparisons(_comparisons(), VERDICT_CHECK)  # 0·2
    assert layout.neighbor_items(checks, 0) == (None, 2)
    assert layout.neighbor_items(checks, 2) == (0, None)
    everything = layout.filter_comparisons(_comparisons(), ALL)
    assert layout.neighbor_items(everything, 0) == (None, 1)
    assert layout.neighbor_items(everything, 2) == (1, 3)
    assert layout.neighbor_items(everything, 4) == (3, None)
    only = layout.filter_comparisons(_comparisons(), VERDICT_INSUFFICIENT)
    assert layout.neighbor_items(only, 4) == (None, None)


# ── 화면 (AppTest) ──


def _page_state(fingerprint: str = "fp-a", prices=PRICES, trades=TRADES) -> QuoteReviewState:
    items = [_item(f"M{i}", p) for i, p in enumerate(prices)]
    state = QuoteReviewState(file_name="견적서.pdf", file_fingerprint=fingerprint, file_kind="pdf")
    state.extraction = QuoteExtractionResult(items=tuple(items), warnings=())
    state.items = items
    for index, t in enumerate(trades):
        state.track_b_db[index] = _track_b(*t)
        state.track_b_live_status[index] = "up_to_date"
        state.mfds_identity[index] = None
        state.safety_lookup[index] = None
    return state


def _run(state: QuoteReviewState | None = None, **session) -> AppTest:
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state[QUOTE_REVIEW_STATE_SESSION_KEY] = state or _page_state()
    for key, value in session.items():
        app.session_state[key] = value
    app.run()
    assert [e.value for e in app.exception] == []
    return app


def _filter_pills(app: AppTest):
    return next(p for p in app.get("button_group") if p.key == qmr.VERDICT_FILTER_WIDGET_KEY)


def _grids(app: AppTest):
    return [frame.value for frame in app.dataframe if "차이 %" in frame.value.columns]


def _html(app: AppTest) -> str:
    return " ".join(str(m.value) for m in app.markdown)


def _selected(app: AppTest) -> int:
    return app.session_state[qmr.SELECTED_ITEM_SESSION_KEY]


def _version(app: AppTest) -> int:
    return int(app.session_state[qmr.TABLE_VERSION_SESSION_KEY]) if qmr.TABLE_VERSION_SESSION_KEY in app.session_state else 0


def _click_row(app: AppTest, row: int, *, name: str = "wide") -> AppTest:
    key = f"quote_review_table_{name}_{_version(app)}"
    app.session_state[key] = {"selection": {"rows": [row], "columns": [], "cells": []}}
    app.run()
    assert [e.value for e in app.exception] == []
    return app


def test_the_screen_starts_on_all_with_one_row_of_buttons_named_by_verdict_and_count() -> None:
    app = _run()
    pills = _filter_pills(app)
    assert pills.value == ALL
    labels = [str(o) for o in pills.options]
    assert labels == ["전체 5", f"{VERDICT_CHECK} 2", f"{VERDICT_INSUFFICIENT} 1", f"{VERDICT_IN_RANGE} 2"]
    assert [len(g) for g in _grids(app)] == [5, 5]


def test_picking_one_verdict_filters_both_tables_but_not_the_conclusion_band_or_excel() -> None:
    app = _run()
    before_html = _html(app)
    conclusion = re.search(r'<p class="qr-conclusion">.*?</p>', before_html, re.S).group(0)
    app.get("button_group")[0].select(VERDICT_CHECK).run()
    assert [e.value for e in app.exception] == []

    grids = _grids(app)
    assert len(grids) == 2 and all(list(g["번호"]) == [1, 3] for g in grids if "번호" in g.columns)
    assert [len(g) for g in grids] == [2, 2]
    assert all(set(g["모델"]) == {"M0", "M2"} for g in grids)
    html = _html(app)
    assert conclusion in html and "qr-share-bar" in html
    assert any("Excel" in str(getattr(b, "label", "")) for b in app.get("download_button"))
    assert app.session_state[qmr.VERDICT_FILTER_SESSION_KEY] == VERDICT_CHECK


def test_unselecting_the_chosen_button_goes_back_to_all() -> None:
    app = _run()
    app.get("button_group")[0].select(VERDICT_CHECK).run()
    app.get("button_group")[0].unselect(VERDICT_CHECK).run()
    assert [e.value for e in app.exception] == []
    assert app.session_state[qmr.VERDICT_FILTER_SESSION_KEY] == ALL
    assert _filter_pills(app).value == ALL
    assert [len(g) for g in _grids(app)] == [5, 5]


def test_changing_the_filter_keeps_the_chosen_item_when_listed_else_takes_the_first() -> None:
    app = _run(**{qmr.SELECTED_ITEM_SESSION_KEY: 2})
    app.get("button_group")[0].select(VERDICT_CHECK).run()
    assert _selected(app) == 2  # 품목 2 는 확인 필요 목록 안

    app.get("button_group")[0].select(VERDICT_IN_RANGE).run()
    assert _selected(app) == 1  # 목록에 없으니 첫 품목
    assert "2번 품목 견적 조건" in _html(app)


def test_filter_change_bumps_the_table_version_so_the_selection_mark_follows() -> None:
    app = _run()
    before = _version(app)
    app.get("button_group")[0].select(VERDICT_IN_RANGE).run()
    assert _version(app) > before


def test_picking_a_row_in_the_filtered_table_saves_that_rows_item_number() -> None:
    app = _run()
    app.get("button_group")[0].select(VERDICT_CHECK).run()  # 표는 품목 0·2
    assert _selected(app) == 0
    _click_row(app, 1)
    assert _selected(app) == 2  # 행 위치 1 이 아니라 품목 번호 2
    html = _html(app)
    assert "3번 품목 견적 조건" in html and "선택한 품목" in html


def test_the_compact_table_row_maps_the_same_way() -> None:
    app = _run()
    app.get("button_group")[0].select(VERDICT_IN_RANGE).run()  # 품목 1·3
    _click_row(app, 1, name="compact")
    assert _selected(app) == 3


def test_previous_and_next_walk_the_filtered_list_and_switch_off_at_its_ends() -> None:
    app = _run()
    app.get("button_group")[0].select(VERDICT_CHECK).run()  # 품목 0·2
    previous = next(b for b in app.button if b.key == "quote_review_previous_item")
    following = next(b for b in app.button if b.key == "quote_review_next_item")
    assert previous.disabled and not following.disabled

    following.click().run()
    assert _selected(app) == 2
    previous = next(b for b in app.button if b.key == "quote_review_previous_item")
    following = next(b for b in app.button if b.key == "quote_review_next_item")
    assert not previous.disabled and following.disabled
    assert "선택한 품목 3 / 5" in _html(app)  # 오른쪽 칸의 번호 표시는 견적서 전체 기준

    previous.click().run()
    assert _selected(app) == 0


def test_unfiltered_previous_and_next_still_step_one_item_at_a_time() -> None:
    app = _run(**{qmr.SELECTED_ITEM_SESSION_KEY: 1})
    next(b for b in app.button if b.key == "quote_review_next_item").click().run()
    assert _selected(app) == 2
    next(b for b in app.button if b.key == "quote_review_previous_item").click().run()
    assert _selected(app) == 1


def test_a_filter_whose_items_are_gone_goes_back_to_all_without_an_error() -> None:
    # 근거 부족 품목이 없는 견적서에 근거 부족으로 거른 값이 남아 있다(읽은 값을 고쳐 판정이 바뀐 뒤와 같은 상태)
    app = _run(_page_state(prices=PRICES[:4], trades=TRADES[:4]), **{qmr.VERDICT_FILTER_SESSION_KEY: VERDICT_INSUFFICIENT})
    assert app.session_state[qmr.VERDICT_FILTER_SESSION_KEY] == ALL
    assert _filter_pills(app).value == ALL
    assert [len(g) for g in _grids(app)] == [4, 4]


def test_when_only_the_chosen_item_changes_verdict_the_first_listed_item_takes_over() -> None:
    # 품목 2(확인 필요)를 고르고 확인 필요로 거른 상태에서 품목 2 가 범위 안으로 바뀐 경우
    prices = ("6500000", "4500000", "4500000", "4500000", "9000000")
    app = _run(
        _page_state(prices=prices),
        **{qmr.VERDICT_FILTER_SESSION_KEY: VERDICT_CHECK, qmr.SELECTED_ITEM_SESSION_KEY: 2},
    )
    assert _selected(app) == 0
    assert [len(g) for g in _grids(app)] == [1, 1]


def _carry(app: AppTest) -> dict[str, object]:
    """다른 화면에 다녀온 뒤에 남는 것: 위젯 값만 지워지고 일반 세션 값은 그대로다."""

    keys = (
        qmr.SELECTED_ITEM_SESSION_KEY,
        qmr.TABLE_VERSION_SESSION_KEY,
        qmr.VERDICT_FILTER_SESSION_KEY,
        qmr.VIEW_OWNER_SESSION_KEY,
        "quote_review_detail_synced_item_v1",
    )
    return {k: app.session_state[k] for k in keys if k in app.session_state}


def test_the_filter_and_the_chosen_item_survive_a_trip_to_another_screen() -> None:
    app = _run()
    app.get("button_group")[0].select(VERDICT_CHECK).run()
    next(b for b in app.button if b.key == "quote_review_next_item").click().run()
    assert _selected(app) == 2
    state = app.session_state[QUOTE_REVIEW_STATE_SESSION_KEY]

    back = _run(state, **_carry(app))  # 위젯 값(거르기 단추·표·상세 고르기)은 없는 새 실행
    assert _filter_pills(back).value == VERDICT_CHECK
    assert [len(g) for g in _grids(back)] == [2, 2]
    assert _selected(back) == 2
    assert "3번 품목 견적 조건" in _html(back)


def test_the_detail_fold_follows_the_chosen_item_after_the_trip_back() -> None:
    app = _run()
    app.get("button_group")[0].select(VERDICT_CHECK).run()
    next(b for b in app.button if b.key == "quote_review_next_item").click().run()
    assert app.session_state["quote_review_item_selector"] == 2

    back = _run(app.session_state[QUOTE_REVIEW_STATE_SESSION_KEY], **_carry(app))
    assert back.session_state["quote_review_item_selector"] == 2  # 0번으로 튀지 않는다


def test_a_new_quote_resets_the_chosen_item_and_the_filter() -> None:
    app = _run()
    app.get("button_group")[0].select(VERDICT_CHECK).run()
    next(b for b in app.button if b.key == "quote_review_next_item").click().run()
    assert _selected(app) == 2
    before = _version(app)

    carried = _carry(app)
    other = _run(_page_state("fp-b"), **carried)  # 가격 조사에서 다른 견적서를 올려 새 상태를 만든 경우
    assert _selected(other) == 0
    assert other.session_state[qmr.VERDICT_FILTER_SESSION_KEY] == ALL
    assert _filter_pills(other).value == ALL
    assert [len(g) for g in _grids(other)] == [5, 5]
    assert _version(other) > before
    assert other.session_state[qmr.VIEW_OWNER_SESSION_KEY] == "fp-b"


def test_the_same_quote_does_not_reset_and_an_unknown_owner_is_only_recorded() -> None:
    app = _run(**{qmr.SELECTED_ITEM_SESSION_KEY: 3})  # 이 기능이 들어오기 전부터 열려 있던 창: 주인 값이 없다
    assert _selected(app) == 3 and app.session_state[qmr.VIEW_OWNER_SESSION_KEY] == "fp-a"
    again = _run(app.session_state[QUOTE_REVIEW_STATE_SESSION_KEY], **_carry(app))
    assert _selected(again) == 3


def test_reading_a_new_file_on_this_screen_resets_both() -> None:
    source = (ROOT / "src" / "purchase_price" / "ui" / "quote_market_research.py").read_text(encoding="utf-8")
    body = source.split("if newly_extracted and uploaded is not None:", 1)[1].split("if state.extraction is None:", 1)[0]
    assert "_reset_quote_view" in body


# ── 같은 화면에서 새 견적서를 읽을 때(실제 올리기) ──

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DETAIL_SELECTOR = "quote_review_item_selector"


def _synthetic_xlsx() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Quote"
    sheet.append(["품명", "제조사", "모델명", "규격", "수량", "단위", "단가", "금액", "부가세"])
    for i, price in enumerate(PRICES):
        sheet.append([f"SYNTH-UAT-DEVICE-{i}", "SYNTH-MAKER", f"SYNTH-MODEL-{i}", "SYNTH-SPEC", 2, "대", int(price), int(price) * 2, "포함"])
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _fake_lookups(monkeypatch) -> None:
    """나라장터·식약처 조회를 외부에 나가지 않는 가짜로 바꾼다(모든 품목에 같은 거래 3건, 허가 값 없음)."""

    def track_b(state) -> None:
        for index in range(len(state.items)):
            state.track_b_db[index] = _track_b(*THREE)
            state.track_b_live_status[index] = "up_to_date"

    def empty(attribute: str):
        def fill(state) -> None:
            for index in range(len(state.items)):
                getattr(state, attribute).setdefault(index, None)

        return fill

    monkeypatch.setattr(qmr, "_ensure_track_b_comparison", track_b)
    monkeypatch.setattr(qmr, "_ensure_mfds_identity", empty("mfds_identity"))
    monkeypatch.setattr(qmr, "_ensure_safety_lookup", empty("safety_lookup"))


def _upload_another_quote(app: AppTest) -> AppTest:
    app.file_uploader[0].upload("synthetic-quote-b.xlsx", _synthetic_xlsx(), XLSX_MIME)
    app.run(timeout=60)
    assert [e.value for e in app.exception] == []
    return app


def test_uploading_a_new_file_on_this_screen_resets_item_filter_and_detail_picker(monkeypatch) -> None:
    _fake_lookups(monkeypatch)
    app = _run(**{qmr.VERDICT_FILTER_SESSION_KEY: VERDICT_CHECK, qmr.SELECTED_ITEM_SESSION_KEY: 2})
    assert _selected(app) == 2 and app.session_state[DETAIL_SELECTOR] == 2

    _upload_another_quote(app)
    assert app.session_state[QUOTE_REVIEW_STATE_SESSION_KEY].file_name == "synthetic-quote-b.xlsx"
    assert _selected(app) == 0
    assert app.session_state[qmr.VERDICT_FILTER_SESSION_KEY] == ALL and _filter_pills(app).value == ALL
    assert app.session_state[DETAIL_SELECTOR] == 0
    assert [len(g) for g in _grids(app)] == [5, 5]


def test_uploading_a_new_file_also_resets_a_detail_picker_the_reader_moved_by_hand(monkeypatch) -> None:
    # 위쪽 고른 품목은 0 인 채로 아래 고르기 칸만 2 로 바꾼 뒤 다른 견적서를 올린 경우(위쪽과 맞춘 번호가 둘 다 0 이라 따로 맞추지 않던 자리)
    _fake_lookups(monkeypatch)
    app = _run()
    app.get("button_group")[0].select(VERDICT_CHECK).run()
    app.radio(key=DETAIL_SELECTOR).set_value(2).run()
    assert _selected(app) == 0 and app.session_state[DETAIL_SELECTOR] == 2

    _upload_another_quote(app)
    assert _selected(app) == 0 and app.session_state[qmr.VERDICT_FILTER_SESSION_KEY] == ALL
    assert app.session_state[DETAIL_SELECTOR] == 0


# ── 두 표의 선택 표시는 항상 같은 품목 ──


def _marked_rows(app: AppTest) -> dict[str, list[int]]:
    """Each table's own selection (row positions) as the screen would draw it."""

    marked: dict[str, list[int]] = {}
    for name in ("wide", "compact"):
        value = app.session_state[f"quote_review_table_{name}_{_version(app)}"]
        selection = value["selection"] if "selection" in value else value.selection
        marked[name] = [int(r) for r in selection["rows"]]
    return marked


def test_both_tables_mark_the_same_item_after_a_pick_in_the_wide_table_when_filtered() -> None:
    app = _run()
    app.get("button_group")[0].select(VERDICT_CHECK).run()  # 표는 품목 0·2
    before = _version(app)
    _click_row(app, 1, name="wide")
    assert _selected(app) == 2
    assert _marked_rows(app) == {"wide": [1], "compact": [1]}
    assert _version(app) == before + 1  # 한 번 고르면 표 버전은 한 번만 올라간다(다시 그리기가 이어지지 않는다)


def test_both_tables_mark_the_same_item_after_a_pick_in_the_compact_table_when_filtered() -> None:
    app = _run()
    app.get("button_group")[0].select(VERDICT_IN_RANGE).run()  # 표는 품목 1·3
    _click_row(app, 1, name="compact")
    assert _selected(app) == 3
    assert _marked_rows(app) == {"wide": [1], "compact": [1]}


def test_both_tables_mark_the_same_item_after_a_pick_when_not_filtered() -> None:
    app = _run()
    _click_row(app, 3, name="wide")
    assert _selected(app) == 3 and _marked_rows(app) == {"wide": [3], "compact": [3]}
    _click_row(app, 4, name="compact")
    assert _selected(app) == 4 and _marked_rows(app) == {"wide": [4], "compact": [4]}


def test_both_tables_follow_previous_next_and_a_filter_change() -> None:
    app = _run()
    app.get("button_group")[0].select(VERDICT_CHECK).run()
    next(b for b in app.button if b.key == "quote_review_next_item").click().run()
    assert _selected(app) == 2 and _marked_rows(app) == {"wide": [1], "compact": [1]}
    app.get("button_group")[0].select(VERDICT_IN_RANGE).run()
    assert _selected(app) == 1 and _marked_rows(app) == {"wide": [0], "compact": [0]}


# ── 구조·표식 ──


def test_the_filter_widget_is_a_pills_row_not_a_segmented_control() -> None:
    source = (ROOT / "src" / "purchase_price" / "ui" / "quote_market_research.py").read_text(encoding="utf-8")
    assert "st.pills(" in source and "st.segmented_control(" not in source
    body = source.split("def _render_item_table", 1)[1].split("\ndef ", 1)[0]
    assert body.index("_render_verdict_filter(") < body.index("_item_grid(")  # 표 바로 위
    assert "st.pills(" in source.split("def _render_verdict_filter", 1)[1].split("\ndef ", 1)[0]


def test_the_dashboard_does_not_import_the_new_names_and_both_pages_reload_layout_first() -> None:
    assert layout.QUOTE_REVIEW_VERDICT_FILTER_V1 is True and qmr.QUOTE_REVIEW_VERDICT_FILTER_V1 is True
    for page in ("pages/2_견적_검토.py", "pages/1_대시보드.py"):
        text = (ROOT / page).read_text(encoding="utf-8")
        pairs = re.findall(r'\("(purchase_price\.[\w.]+)", "(QUOTE_REVIEW_VERDICT_FILTER_V1)"\)', text)
        assert [name for name, _ in pairs] == ["purchase_price.ui.quote_review_layout", "purchase_price.ui.quote_market_research"], page
    dashboard = (ROOT / "pages" / "1_대시보드.py").read_text(encoding="utf-8")
    assert "VERDICT_FILTER_SESSION_KEY" not in dashboard and "VIEW_OWNER_SESSION_KEY" not in dashboard


def test_the_handoff_still_carries_no_item_number() -> None:
    source = (ROOT / "src" / "purchase_price" / "ui" / "quote_market_research.py").read_text(encoding="utf-8")
    body = source.split("def _render_detail_card", 1)[1].split("\ndef ", 1)[0]
    assert "PURCHASE_WORKSPACE_HANDOFF_SESSION_KEY" in body and "switch_page" in body
    assert '"source": "quote_review"}' in body


def test_first_upload_folds_the_uploader_and_a_failed_read_drops_the_old_name(monkeypatch) -> None:
    _fake_lookups(monkeypatch)
    app = _run(QuoteReviewState())
    assert "지금 보는 견적서" not in _html(app)
    _upload_another_quote(app)  # 처음 올림: 결과 화면으로 바로 넘어간다
    assert "지금 보는 견적서: synthetic-quote-b.xlsx · 품목 5개" in _html(app)

    app.file_uploader[0].upload("broken.xlsx", b"not a workbook", XLSX_MIME)
    app.run(timeout=60)
    assert [e.value for e in app.exception] == []
    assert "지금 보는 견적서" not in _html(app)  # 옛 이름과 "품목 0개"를 적지 않는다
    assert app.session_state[QUOTE_REVIEW_STATE_SESSION_KEY].extraction is None
