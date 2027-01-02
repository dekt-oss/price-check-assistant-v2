# ruff: noqa: E402  (imports follow the stale-module refresh below)
import importlib
import sys

import streamlit as st

# A Streamlit process that started before a deploy keeps the old copies of imported modules (the
# page file updates, its imports do not). Reload the ones whose wording or table changed, in
# dependency order, before this page imports names from them.
_UI_RUNTIME_MARKERS = (
    # 2026-12-23 원산지 표시 (JP)·(DE)…: 이름으로 가져다 쓰는 순서대로, 다른 줄보다 먼저 다시 읽는다.
    ("purchase_price.services.product_matching", "ORIGIN_COUNTRIES_V1"),
    ("purchase_price.services.track_b_db_quote_comparison", "ORIGIN_COUNTRIES_V1"),
    ("purchase_price.services.track_b_live_gap_fill", "ORIGIN_COUNTRIES_V1"),
    ("purchase_price.services.track_b_quote_with_live", "ORIGIN_COUNTRIES_V1"),
    # 2027-01-01: 폐업·휴업 딱지(서비스 -> 화면, 쓰이는 모듈 -> 쓰는 모듈).
    ("purchase_price.services.supplier_contact", "CLOSED_BADGE_V2"),
    ("purchase_price.ui.supplier_contact", "CLOSED_BADGE_V2"),
    ("purchase_price.ui.result_board", "CLOSED_BADGE_V2"),
    ("purchase_price.ui.category_market", "CLOSED_BADGE_V2"),
    ("purchase_price.ui.trade_ledger", "CLOSED_BADGE_V2"),
    # 2026-12-27: 단위 규칙을 가져다 쓰는 모듈은 의존 순서대로 다시 읽는다.
    ("purchase_price.services.price_entry_check", "MACHINE_UNITS_V1"),
    ("purchase_price.services.category_market", "MACHINE_UNITS_V1"),
    ("purchase_price.services.price_metrics", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.result_summary", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.result_board", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.result_layout", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.quote_review_layout", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.quote_item_intelligence", "MACHINE_UNITS_V1"),
    ("purchase_price.services.market_survey_export", "MACHINE_UNITS_V1"),
    ("purchase_price.services.model_trace", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.model_trace", "MACHINE_UNITS_V1"),
    ("purchase_price.ui.theme", "TRADE_LEDGER_V5"),
    ("purchase_price.ui.trade_ledger", "TRADE_LEDGER_V5"),
    ("purchase_price.services.track_b_db_quote_comparison", "ONE_PRODUCT_V1"),
    ("purchase_price.services.track_b_live_gap_fill", "ONE_PRODUCT_V1"),
    ("purchase_price.services.track_b_quote_with_live", "ONE_PRODUCT_V1"),
    ("purchase_price.services.price_entry_check", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.services.price_metrics", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.services.category_market", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.theme", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.track_b_transactions", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.result_summary", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.result_layout", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.result_board", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.purchase_workspace", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.workspace_header", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.category_market", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.device_page", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.services.market_survey_export", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.quote_review_layout", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.quote_item_intelligence", "QUOTE_REVIEW_NO_MODEL_INFO_V1"),
    ("purchase_price.ui.quote_item_intelligence", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.quote_review_summary", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.quote_market_research", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.services.quote_upload_security", "QUOTE_UPLOAD_IMAGES_V1"),
    # 올린 파일 크기 한도: 검사 모듈 먼저, 그 예외를 가져오는 화면 모듈 나중.
    ("purchase_price.services.quote_upload_security", "QUOTE_UPLOAD_LIMITS_V1"),
    ("purchase_price.ui.quote_review_steps", "QUOTE_UPLOAD_LIMITS_V1"),
    ("purchase_price.ui.track_b_transactions", "ENTRY_ERRORS_EXCLUDED_V1"),
    ("purchase_price.ui.quote_review_layout", "QUOTE_REVIEW_ACCEPTANCE_V3"),
    # 인자가 바뀐 모듈: 아래 어느 줄이 quote_market_research 를 다시 읽든 그보다 먼저 새 판이어야 한다.
    ("purchase_price.ui.quote_item_intelligence", "QUOTE_REVIEW_ACCEPTANCE_V3"),
    ("purchase_price.ui.quote_review_summary", "QUOTE_REVIEW_ACCEPTANCE_V3"),
    ("purchase_price.ui.quote_review_steps", "QUOTE_REVIEW_ACCEPTANCE_V3"),
    ("purchase_price.ui.quote_review_s4", "QUOTE_REVIEW_ACCEPTANCE_V3"),
    ("purchase_price.ui.quote_review_s5_s6", "QUOTE_REVIEW_ACCEPTANCE_V3"),
    ("purchase_price.ui.quote_market_research", "QUOTE_REVIEW_ACCEPTANCE_V3"),
    ("purchase_price.ui.quote_market_research", "HANDOFF_SOURCE_V1"),
    ("purchase_price.ui.quote_review_layout", "QUOTE_REVIEW_IDENTITY_V1"),
    ("purchase_price.ui.quote_market_research", "QUOTE_REVIEW_IDENTITY_V1"),
    # 1대 가격 아님 trades are left out of the median: reload in dependency order.
    ("purchase_price.ui.quote_review_layout", "QUOTE_REVIEW_ENTRY_ERRORS_V1"),
    ("purchase_price.ui.quote_item_intelligence", "QUOTE_REVIEW_ENTRY_ERRORS_V1"),
    ("purchase_price.ui.quote_review_summary", "QUOTE_REVIEW_ENTRY_ERRORS_V1"),
    ("purchase_price.ui.quote_market_research", "QUOTE_REVIEW_ENTRY_ERRORS_V1"),
    # The per-item status row became wrapping cards (no "…" cut-off).
    ("purchase_price.ui.track_b_transactions", "QUANTITY_COMMAS_V1"),
    ("purchase_price.ui.product_identity", "PRODUCT_IDENTITY_V2"),
    ("purchase_price.ui.quote_review_layout", "QUOTE_REVIEW_CARD_WRAP_V1"),
    ("purchase_price.ui.quote_review_steps", "QUOTE_REVIEW_MFDS_INDEX_V1"),
    ("purchase_price.ui.quote_item_intelligence", "QUOTE_REVIEW_ITEM_STATUS_V1"),
    ("purchase_price.ui.quote_market_research", "QUOTE_REVIEW_ITEM_STATUS_V1"),
    # 모든 품목 조사 상태: wrapping per-item cards instead of a cut-off table.
    ("purchase_price.ui.quote_item_intelligence", "QUOTE_REVIEW_STATUS_OVERVIEW_V1"),
    ("purchase_price.ui.quote_market_research", "QUOTE_REVIEW_STATUS_OVERVIEW_V1"),
    # 구매 검토 요약: wrapping cards; quote_market_research must re-import the new render function.
    ("purchase_price.ui.quote_review_summary", "QUOTE_REVIEW_SUMMARY_CARDS_V1"),
    ("purchase_price.ui.quote_market_research", "QUOTE_REVIEW_SUMMARY_CARDS_V1"),
    # #395: short quote models use the search model table (helper first, then its users).
    ("purchase_price.services.unified_search_intent", "QUOTE_MODEL_ALIAS_V1"),
    ("purchase_price.ui.quote_review_steps", "QUOTE_MODEL_ALIAS_V1"),
    ("purchase_price.ui.quote_market_research", "QUOTE_MODEL_ALIAS_V1"),
    # 2026-12 A1: 협상 카드 (negotiation_card is a new module; reload its importer).
    ("purchase_price.ui.quote_market_research", "NEGOTIATION_CARD_V1"),
    ("purchase_price.services.market_survey_export", "QUOTE_REVIEW_EXCEL_V1"),
    ("purchase_price.ui.quote_market_research", "QUOTE_REVIEW_EXCEL_V1"),
    # 판정 기준 문장을 쉬운 말로: quote_market_research imports rule_sentence by name.
    ("purchase_price.ui.quote_review_layout", "QUOTE_REVIEW_PLAIN_RULE_V1"),
    ("purchase_price.ui.quote_market_research", "QUOTE_REVIEW_PLAIN_RULE_V1"),
    # 2026-12-22 심평원 신고 사례: 품목마다 한 줄, Excel 요약의 마지막 두 열과 안내.
    ("purchase_price.ui.hira_report", "HIRA_REPORT_SHORT_V1"),
    ("purchase_price.services.market_survey_export", "QUOTE_REVIEW_HIRA_NOTE_V1"),
    ("purchase_price.ui.quote_market_research", "QUOTE_REVIEW_HIRA_REPORT_V1"),
    # C안 PR 4a: 결론 문장·금액 비중 띠·견적 금액 칸·비교 보류(layout 먼저, 그것을 가져오는 화면 모듈 나중).
    ("purchase_price.ui.quote_review_layout", "QUOTE_REVIEW_AMOUNT_SHARE_V1"),
    ("purchase_price.ui.quote_market_research", "QUOTE_REVIEW_AMOUNT_SHARE_V1"),
    # C안 PR 4b: 판정으로 거르기·고른 품목 유지(layout 먼저, 그것을 가져오는 화면 모듈 나중).
    ("purchase_price.ui.quote_review_layout", "QUOTE_REVIEW_VERDICT_FILTER_V1"),
    ("purchase_price.ui.quote_market_research", "QUOTE_REVIEW_VERDICT_FILTER_V1"),
    # C안 PR 4c: 오른쪽 칸 정리. 이 화면이 result_board·purchase_workspace 를 모듈째 쓰므로 그 표식도 함께 확인하고
    # (theme → result_board → purchase_workspace → layout → 화면 모듈 순), 옛 사본이 남아 있으면 다시 읽는다.
    ("purchase_price.ui.theme", "THEME_RESULT_BOARD_V1"),
    ("purchase_price.ui.result_board", "RESULT_BOARD_SECTIONS_V1"),
    ("purchase_price.ui.purchase_workspace", "LIVE_RAW_KEY_V2"),
    ("purchase_price.ui.quote_review_layout", "QUOTE_REVIEW_DETAIL_CARD_V2"),
    ("purchase_price.ui.quote_market_research", "QUOTE_REVIEW_DETAIL_CARD_V2"),
    # 2026-12-23: 느린 식약처 형명 API 를 자동으로 부르지 않는다.
    ("purchase_price.ui.quote_market_research", "QUOTE_REVIEW_NO_MODEL_INFO_V1"),
    ("purchase_price.ui.quote_market_research", "ORIGIN_COUNTRIES_V1"),
    ("purchase_price.ui.quote_market_research", "ONE_PRODUCT_V1"),
    ("purchase_price.ui.market_research", "ALL_CANDIDATES_V1"),
    ("purchase_price.ui.quote_market_research", "QUOTE_REVIEW_ALL_NAMES_V1"),
)


def _refresh_ui_modules() -> None:
    """Reload retained pre-deploy copies once; never raises."""

    for name, marker in _UI_RUNTIME_MARKERS:
        module = sys.modules.get(name)
        if module is None or hasattr(module, marker):
            continue
        try:
            importlib.invalidate_caches()
            importlib.reload(module)
        except Exception:
            pass


_refresh_ui_modules()

from purchase_price.ui.quote_market_research import (
    SELECTED_ITEM_SESSION_KEY,
    render_quote_market_research,
)
from purchase_price.ui.quote_review_s4 import render_s4
from purchase_price.ui.quote_review_s5_s6 import render_s5, render_s6
from purchase_price.ui.quote_review_state import (
    QUOTE_REVIEW_STATE_SESSION_KEY,
    QuoteReviewState,
)
from purchase_price.ui.quote_review_steps import (
    render_item_list,
    render_path_card,
    render_s2,
    render_s3,
    render_stepper,
)
from purchase_price.ui.theme import page_header_html

PAGE_TITLE = "견적서 검토"
DETAIL_EXPANDER_LABEL = "상세 검증 (선택) · 원문 확인 · 조건 대조 · 승인"
DETAIL_SYNCED_ITEM_KEY = "quote_review_detail_synced_item_v1"

st.set_page_config(page_title=PAGE_TITLE, page_icon=":material/receipt_long:", layout="wide")

if QUOTE_REVIEW_STATE_SESSION_KEY not in st.session_state:
    st.session_state[QUOTE_REVIEW_STATE_SESSION_KEY] = QuoteReviewState()
state: QuoteReviewState = st.session_state[QUOTE_REVIEW_STATE_SESSION_KEY]

st.markdown(
    page_header_html(
        PAGE_TITLE,
        subtitle="견적서를 올리면 품목마다 나라장터에서 같은 제품이 거래된 가격과 견적 단가를 나란히 비교합니다.",
    ),
    unsafe_allow_html=True,
)

render_quote_market_research(state)

# 상세 검증·최종 판정: the older step-by-step review stays available, folded at the bottom.
if state.extraction is not None and state.items:
    if state.step < 2:
        state.step = 2

    # Open the step-by-step review on the item chosen in the table above.
    main_selected = st.session_state.get(SELECTED_ITEM_SESSION_KEY, 0)
    # 다른 화면에 다녀오면 위젯 값(고르기 칸)만 지워지고 DETAIL_SYNCED_ITEM_KEY 는 남으므로, 칸이 비었을 때도 다시 맞춘다.
    needs_sync = (
        st.session_state.get(DETAIL_SYNCED_ITEM_KEY) != main_selected
        or "quote_review_item_selector" not in st.session_state
    )
    if needs_sync and 0 <= main_selected < len(state.items):
        st.session_state["quote_review_item_selector"] = main_selected
        st.session_state[DETAIL_SYNCED_ITEM_KEY] = main_selected

    with st.expander(DETAIL_EXPANDER_LABEL, expanded=False):
        st.caption(
            "꼭 거칠 필요는 없습니다. 위 비교표의 판정은 이 단계 없이도 볼 수 있습니다. 결재 문서에 근거를 "
            "남겨야 할 때처럼 더 꼼꼼히 확인하고 싶을 때, 견적서 원문과 품목을 맞춰 보고 부가세·설치·보증 같은 "
            "거래 조건이 같은지 따져 담당자가 비교할 거래를 하나씩 승인합니다."
        )
        render_stepper(state)

        nav_left, nav_right = st.columns([1, 5])
        with nav_left:
            if state.step > 2 and st.button("← 이전 검증 단계", key="quote_review_back"):
                state.step -= 1
                st.rerun()
        with nav_right:
            st.caption(f"상세 검증 단계 {state.step}/6")

        left, center, right = st.columns([0.9, 2.4, 1.1], gap="small")
        with left:
            selected_index = render_item_list(state)
        with center:
            if state.step <= 2:
                render_s2(state, selected_index)
            elif state.step == 3:
                render_s3(state, selected_index)
            elif state.step == 4:
                render_s4(state, selected_index)
            elif state.step == 5:
                render_s5(state, selected_index)
            else:
                st.info(
                    "거래 조건을 확인하지 못했거나 서로 맞지 않는 가격 자료는 승인에서 빠지고 참고용으로만 남습니다. "
                    "담당자가 같은 조건임을 직접 확인해 승인한 가격 자료만 이 단계의 견적 위치 계산에 씁니다."
                )
                render_s6(state, selected_index)
        with right:
            render_path_card(state)
