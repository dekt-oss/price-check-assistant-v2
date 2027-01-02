# ruff: noqa: E402  (imports follow the stale-module refresh below)
import importlib
import sys
from datetime import date

import pandas as pd
import streamlit as st

# A Streamlit process that started before a deploy keeps the old copies of imported modules (the page
# file updates, its imports do not). Reload the ones this page uses, in dependency order, so the 거래가격
# section applies the same 1대 가격 아님 rule as 가격 조사 and the page can use the new helpers.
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
    ("purchase_price.services.mfds_item_status_index", "STATUS_TO_CHECK"),
    ("purchase_price.ui.product_identity", "STATUS_TO_CHECK_V1"),
    ("purchase_price.services.price_entry_check", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.services.price_metrics", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.services.category_market", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.theme", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.track_b_transactions", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.result_summary", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.result_layout", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.category_market", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.ui.device_page", "ONE_MARKET_PRICE_V1"),
    ("purchase_price.services.price_entry_check", "ENTRY_CHECK_V1"),
    ("purchase_price.services.mfds_device_intelligence", "MFDS_PAGE_ITEM_ROWS_V1"),
    ("purchase_price.services.mfds_recall", "MFDS_RECALL_LIST_RECENT_V1"),
    ("purchase_price.services.mfds_recall", "MFDS_RECALL_REPORT_DATE_V4"),
    ("purchase_price.services.mfds_recall", "MFDS_RECALL_TAIL_RETRY_V1"),
    ("purchase_price.services.mfds_recent_changes", "MFDS_RECENT_CHANGES_V1"),
    ("purchase_price.services.mfds_recent_changes", "MFDS_RECENT_CHANGES_EQUIPMENT_V3"),
    ("purchase_price.ui.track_b_transactions", "ENTRY_ERRORS_EXCLUDED_V1"),
    ("purchase_price.ui.track_b_transactions", "QUANTITY_COMMAS_V1"),
    ("purchase_price.ui.result_layout", "RESULT_LAYOUT_SEARCH_FIXES_V1"),
    ("purchase_price.ui.model_links", "MODEL_LINKS_V1"),
    ("purchase_price.ui.device_page", "DEVICE_PAGE_UDI_INPUT_V1"),
    ("purchase_price.ui.device_page", "DEVICE_PAGE_IDENTITY_V1"),
    ("purchase_price.ui.device_page", "DEVICE_PAGE_ENTRY_ERRORS_V1"),
    ("purchase_price.ui.device_page", "DEVICE_PAGE_TRADE_PERIOD_V1"),
    ("purchase_price.ui.device_page", "DEVICE_PAGE_HANDOFF_WORDING_V1"),
    ("purchase_price.ui.device_page", "DEVICE_PAGE_HIRA_REPORT_V1"),
    ("purchase_price.ui.device_page", "DEVICE_PAGE_RECENT_CHANGES_V1"),
    ("purchase_price.ui.device_page", "DEVICE_PAGE_RECENT_CHANGES_V2"),
    ("purchase_price.ui.device_page", "DEVICE_PAGE_FILL_RESET_V1"),
    ("purchase_price.ui.device_page", "DEVICE_PAGE_STATUS_TO_CHECK_V1"),
)
for _name, _marker in _UI_RUNTIME_MARKERS:
    _stale = sys.modules.get(_name)
    if _stale is not None and not hasattr(_stale, _marker):
        try:
            importlib.invalidate_caches()
            importlib.reload(_stale)
        except Exception:
            pass

from purchase_price.clients.data_go_kr import PublicDataClientError
from purchase_price.config import get_settings
from purchase_price.schemas import ProductQuery
from purchase_price.services.market_research_support import (
    alternative_research_gate,
    build_alternative_web_search_links,
    build_web_supplier_search_links,
    extract_mfds_business_supplier_candidates,
)
from purchase_price.services.medical_lookup_handoff import (
    WIDGET_MANUFACTURER,
    WIDGET_MODEL,
    WIDGET_PRODUCT,
    WIDGET_UDI,
    apply_handoff,
)
from purchase_price.services.mfds_api_keys import (
    mfds_json_client,
    mfds_model_info_json_client,
    mfds_service_key_candidates,
)
from purchase_price.services.mfds_device_intelligence import (
    MFDS_BUSINESS_LICENSE_BASE_URL,
    MFDS_MODEL_INFO_BASE_URL,
    MfdsBusinessLicenseClient,
    MfdsModelInfoClient,
    resolve_exact_model_identity,
)
from purchase_price.services.mfds_identity_r2 import lookup_mfds_identity_from_r2
from purchase_price.services.mfds_item_status_r2 import (
    item_status_label,
    lookup_item_status_from_r2,
)
from purchase_price.services.mfds_recall import (
    MfdsRecallRecord,
    MfdsRecentRecallsResult,
    list_recent_recalls,
    lookup_mfds_recall,
)
from purchase_price.services.mfds_recent_changes import (
    KIND_CANCELLED,
    MfdsChangeItem,
    MfdsRecentChangesSnapshot,
    WeeklyBucket,
    filter_equipment,
    filter_items_by_bucket,
    filter_recalls_by_bucket,
    is_medical_equipment,
    load_recent_changes,
    recall_date_iso,
    weekly_buckets,
)
from purchase_price.services.mfds_udi import (
    MFDS_UDI_CODE_BASE_URL,
    MFDS_UDI_PRODUCT_INFO_BASE_URL,
    MfdsUdiCodeClient,
    MfdsUdiProductInfoClient,
    lookup_udi_with_fallback,
)
from purchase_price.services.purchase_workspace_handoff import (
    PURCHASE_WORKSPACE_HANDOFF_SESSION_KEY,
    build_purchase_workspace_handoff,
)
from purchase_price.services.safety_support import (
    MFDS_ADMIN_SANCTION_PAGE_URL,
    MFDS_RECALL_PAGE_URL,
    MFDS_SAFETY_LETTER_PAGE_URL,
    MFDS_UDI_PORTAL_URL,
)
from purchase_price.services.track_b_quote_with_live import lookup_track_b_quote_with_live
from purchase_price.ui import device_page as dev
from purchase_price.ui import equipment_radar as equipment_radar_view
from purchase_price.ui import hira_report as hira_report_view
from purchase_price.ui import model_links
from purchase_price.ui.production_runtime_compat import (
    mfds_recall_exception_result,
    normalize_mfds_recall_lookup,
)
from purchase_price.ui.theme import (
    TONE_WARN,
    board_html,
    metric_card_html,
    notice_html,
    page_header_html,
    sheet,
    switch_links,
)

if not hasattr(equipment_radar_view, "INSIGHT_TABS"):  # 재시작 없는 배포: 옛 모듈을 다시 읽는다
    equipment_radar_view = importlib.reload(equipment_radar_view)

st.set_page_config(page_title=dev.PAGE_TITLE, page_icon=":material/verified_user:", layout="wide")
_head_col, _info_col = st.columns([6, 1.3], vertical_alignment="top")
_head_col.markdown(page_header_html(dev.PAGE_TITLE), unsafe_allow_html=True)
with _info_col.container(horizontal=True, horizontal_alignment="right"):
    with st.popover(dev.DATA_NOTES_POPOVER_LABEL):
        st.markdown(dev.data_notes_markdown())
if equipment_radar_view.enabled():  # 「의료장비 최신동향」 아래 화면: 두 화면이 제목 바로 아래 같은 전환 버튼을 쓴다
    switch_links(equipment_radar_view.INSIGHT_TABS, "pages/4_의료기기_조회.py")
# 모양 규칙은 제목 아래에 둔다: 위에 두면 빈 칸 하나만큼 제목이 다른 메뉴보다 내려간다.
st.markdown(dev.DEVICE_CSS, unsafe_allow_html=True)

settings = get_settings()
mfds_key = (mfds_service_key_candidates(settings) or ("",))[0]
g2b_key = (settings.resolved_g2b_service_key or "").strip()
chips_slot = st.empty()  # filled at the end of the script, only when a service is not ready
SERVICE_STATES_KEY = "device_service_states_v1"


def _set_service_state(service: str, state: str) -> None:
    states = st.session_state.setdefault(SERVICE_STATES_KEY, {})
    states[service] = state


def _note_lookup(service: str, error: object = "", *, answered: bool = False) -> None:
    """Remember what the last call of a service showed: not approved -> 연결 전, answered -> 사용 가능."""

    if error and dev.is_not_approved_error(error):
        _set_service_state(service, dev.STATE_PENDING)
    elif answered:
        _set_service_state(service, dev.STATE_READY)


dev.apply_pending_fill(st.session_state)
handoff = apply_handoff(st.session_state)
handoff_caption = (
    dev.handoff_caption_text(str(handoff.get("source") or "")) if handoff is not None else ""
)

# Results live in session state so a retry button or another widget rerun does not repeat API calls.
MARKET_SLOT = "device_market_v1"
RECALL_SLOT = "device_recall_v1"
COMPANY_SLOT = "device_company_v1"
UDI_SLOT = "device_udi_v1"
HIRA_REPORT_SLOT = "device_hira_report_v1"


def _request_retry(slot: str) -> None:
    st.session_state[f"{slot}::retry"] = True


def _params_to_run(slot: str, submitted: bool, params: object) -> object | None:
    """The parameters to look up now: a fresh submit, or the saved ones after a retry click."""

    retry = bool(st.session_state.pop(f"{slot}::retry", False))
    if submitted:
        return params
    saved = st.session_state.get(slot)
    if retry and saved:
        return saved["params"]
    return None


def _retry_button(slot: str, suffix: str = "") -> None:
    st.button(
        dev.RETRY_BUTTON,
        key=f"{slot}::retry_button::{suffix}",
        on_click=_request_retry,
        args=(slot,),
    )


def _table(rows: list[dict[str, object]] | list[dict[str, str]], **kwargs: object) -> None:
    st.dataframe(
        pd.DataFrame(rows), use_container_width=True, hide_index=True, row_height=36, placeholder="—", **kwargs
    )


def _lookup_recall(model_name: str, product_name: str) -> object:
    """Recall lookup that always returns a state; a crash becomes "확인하지 못함", never "0건"."""

    try:
        return normalize_mfds_recall_lookup(
            lookup_mfds_recall(model_name=model_name, product_name=product_name)
        )
    except Exception as exc:  # noqa: BLE001 - safety is its own axis; show a failed state instead
        return mfds_recall_exception_result(exc, model_name=model_name, product_name=product_name)


def _model_info_client() -> MfdsModelInfoClient:
    return MfdsModelInfoClient(
        mfds_key,
        client=mfds_model_info_json_client(settings),
        base_url=settings.mfds_model_info_base_url or MFDS_MODEL_INFO_BASE_URL,
        timeout_seconds=settings.mfds_request_timeout_seconds,
        max_retries=settings.mfds_max_retries,
    )


def _business_client() -> MfdsBusinessLicenseClient:
    return MfdsBusinessLicenseClient(
        mfds_key,
        client=mfds_json_client(settings),
        base_url=settings.mfds_business_license_base_url or MFDS_BUSINESS_LICENSE_BASE_URL,
        timeout_seconds=settings.mfds_request_timeout_seconds,
        max_retries=settings.mfds_max_retries,
    )


# ---------------------------------------------------------------- 최근 허가·회수 소식


class _RecentChangesError(Exception):
    def __init__(self, snapshot: MfdsRecentChangesSnapshot) -> None:
        self.snapshot = snapshot


class _RecentRecallsError(Exception):
    def __init__(self, result: MfdsRecentRecallsResult) -> None:
        self.result = result


@st.cache_data(ttl=3600, show_spinner="최근 허가 변경 자료를 불러오는 중입니다.")
def _load_recent_changes_cached(today_iso: str) -> MfdsRecentChangesSnapshot:
    snapshot = load_recent_changes(settings=get_settings(), today=date.fromisoformat(today_iso))
    if snapshot.status != "ok":
        raise _RecentChangesError(snapshot)  # 실패·미적재 상태는 캐시에 붙잡지 않는다
    return snapshot


@st.cache_data(ttl=21600, show_spinner="식약처 회수·판매중지 목록을 불러오는 중입니다.")
def _load_recent_recalls_cached(cache_tag: str) -> MfdsRecentRecallsResult:
    del cache_tag
    result = list_recent_recalls(settings=get_settings())
    if not result.complete:
        raise _RecentRecallsError(result)  # 일부만 받은 목록과 실패는 모두가 쓰는 캐시에 붙잡지 않는다
    return result


def _dialog_buttons(*, key: str, product: str, model: str, company: str, permit: str = "", source_url: str = "") -> None:
    columns = st.columns(3 if source_url else 2)
    price_url = dev.safe_http_url(model_links.model_search_url(model)) if model else ""
    if price_url:
        columns[0].link_button("이 모델 가격 보기", price_url, use_container_width=True)
    if columns[1].button("아래 조회칸에 넣기", type="primary", use_container_width=True, key=f"dlg_fill::{key}"):
        dev.stage_lookup_fill(
            st.session_state, product_name=product, model_name=model, company=company, permit_number=permit
        )
        dev.reset_widget(st.session_state, dev.RECENT_TABLE_NO_KEY)  # 창이 다시 열리지 않게 줄 선택을 지운다
        st.rerun()
    if source_url:
        columns[2].link_button("식약처 원문 보기", source_url, use_container_width=True)


def _change_detail(item: MfdsChangeItem) -> None:
    cancelled = item.kind == KIND_CANCELLED
    kind_label = dev.RECENT_TAB_CANCELLED if cancelled else dev.RECENT_TAB_NEW
    fields = [
        ("구분", kind_label + (f" ({item.permission_type})" if item.permission_type else "")),
        ("허가번호", item.item_number),
        ("업체", item.company),
        ("등급", dev.grade_text(item.grade) if item.grade else ""),
        ("허가일", item.permit_date),
    ]
    if cancelled:
        fields.append(("취소·취하일", item.cancellation_date))
    fields.append(("모델", ", ".join(item.models)))
    st.markdown(dev.detail_fields_html(fields, wide=("모델",)), unsafe_allow_html=True)

    key = f"{item.item_number}::{item.change_date}"
    model = item.models[0] if item.models else ""
    if len(item.models) > 1:
        model = st.selectbox("가격·조회에 쓸 모델", list(item.models), key=f"dlg_model::{key}") or model
    _dialog_buttons(
        key=key, product=item.product_name, model=model, company=item.company, permit=item.item_number
    )


def _recall_detail(record: MfdsRecallRecord) -> None:
    product = str(record.product_name or record.classification_name or "")
    model = str(record.model_name or "")
    company = str(record.manufacturer_name or "")
    report_date = recall_date_iso(record.report_submit_date) or str(record.report_submit_date or "")
    fields = [
        ("모델", model),
        ("업체", company),
        ("회수 구분 · 상태", " · ".join(p for p in (record.report_kind_name, record.report_state_name) if p)),
        ("등급", dev.grade_text(record.grade) if record.grade else ""),
        ("보고일", report_date),
    ]
    if record.reason:
        fields.append(("회수 사유", record.reason))
    st.markdown(dev.detail_fields_html(fields, wide=("회수 사유",)), unsafe_allow_html=True)
    _dialog_buttons(
        key=f"recall::{record.recall_item_seq or model}::{report_date}",
        product=product,
        model=model,
        company=company,
        source_url=MFDS_RECALL_PAGE_URL,
    )


def _recent_title(title: str, note: str = "") -> None:
    note_html = f'<span class="pc-dev-count">{note}</span>' if note else ""
    st.markdown(f'<div class="pc-section-title">{title}{note_html}</div>', unsafe_allow_html=True)


def _pick_week(
    buckets: tuple[WeeklyBucket, ...], *, scope: str, count_label: str, known_until: str | None = None
) -> WeeklyBucket | None:
    """Draw the weekly bars and return the chosen week (None = all weeks)."""

    selected_week = st.session_state.get(dev.RECENT_WEEK_KEY)
    selected = next((b for b in buckets if b.week_start == selected_week), None)
    chart_key = f"device_recent_chart::{scope}::{st.session_state.get(dev.RECENT_CHART_NO_KEY, 0)}"

    def _on_click() -> None:
        week = dev.extract_selected_week(st.session_state.get(chart_key))
        if week:
            dev.select_week(st.session_state, week)

    st.altair_chart(
        dev.build_recent_weekly_chart(
            buckets,
            count_label=count_label,
            selected_week=selected.week_start if selected else None,
            known_until=known_until,
        ),
        use_container_width=True,
        on_select=_on_click,
        selection_mode="week_pick",
        key=chart_key,
    )
    if selected is not None:
        text_col, button_col = st.columns([4, 1.3], vertical_alignment="center")
        unread = dev.week_is_unread(selected, known_until)
        text_col.markdown(f"**{dev.week_title(selected)} · {'확인 전' if unread else f'{selected.count:,}건'}**")
        button_col.button(
            "전체 주 보기",
            key="device_recent_all_weeks",
            use_container_width=True,
            on_click=dev.select_week,
            args=(st.session_state, None),
        )
    return selected


def _recent_table(rows: list[dict[str, str]], *, scope: str) -> int | None:
    """Full-width table; returns the clicked row number."""

    event = st.dataframe(
        pd.DataFrame(rows),
        use_container_width=True,
        hide_index=True,
        row_height=36,
        placeholder="—",
        height=36 * (min(len(rows), 10) + 1) + 2,
        column_config={
            name: st.column_config.TextColumn(width=width)
            for name, width in (("날짜", 90), ("품목", 170), ("모델", 170), ("업체", 150))
        },
        on_select="rerun",
        selection_mode="single-row",
        key=f"device_recent_table::{scope}::{st.session_state.get(dev.RECENT_TABLE_NO_KEY, 0)}",
    )
    row = dev.extract_selected_row_index(event)
    return row if row is not None and 0 <= row < len(rows) else None


def _open_detail(title: str, body, item: object) -> None:
    def _on_close() -> None:  # 줄 선택을 지워 창이 저절로 다시 열리지 않고, 같은 줄을 또 누를 수 있게 한다
        dev.reset_widget(st.session_state, dev.RECENT_TABLE_NO_KEY)

    st.dialog(title, on_dismiss=_on_close)(body)(item)


def _clear_week() -> None:
    dev.select_week(st.session_state, None)


def _render_recent_changes_section() -> None:
    with sheet("device_recent_changes"):
        ctrl1, ctrl2 = st.columns([4, 1.2], vertical_alignment="center")
        mode = (
            ctrl1.segmented_control(
                "소식 구분",
                list(dev.RECENT_TABS),
                default=dev.RECENT_TAB_CANCELLED,
                label_visibility="collapsed",
                key="device_recent_mode",
                on_change=_clear_week,
            )
            or dev.RECENT_TAB_CANCELLED
        )
        if mode == dev.RECENT_TAB_RECALL:  # 안전 정보라서 거르지 않은 목록이 기본이다
            equipment_only = ctrl2.toggle(
                "의료장비만", value=False, key="device_recent_recall_equipment_only", on_change=_clear_week
            )
            _render_recent_recalls(show_all=not equipment_only)
            return
        show_all = ctrl2.toggle("모두 보기", value=False, key="device_recent_show_all", on_change=_clear_week)

        cancelled = mode == dev.RECENT_TAB_CANCELLED
        title = "최근 허가 취소·취하" if cancelled else "최근 새 허가"
        try:
            snapshot = _load_recent_changes_cached(dev.kst_now().date().isoformat())
        except _RecentChangesError as exc:
            snapshot = exc.snapshot

        problem = ""
        if snapshot.status == "unavailable":
            problem = dev.recent_changes_unavailable_html()
        elif snapshot.status == "not_ingested":
            problem = dev.idle_html("허가 변경 자료를 준비하는 중입니다.")
        elif cancelled and not snapshot.cancelled_verified:
            problem = dev.idle_html(dev.UNVERIFIED_CANCELLED_TEXT, tone=dev.TONE_WARN)
        if problem:
            _recent_title(title)
            st.markdown(problem, unsafe_allow_html=True)
            return

        raw_items = snapshot.cancelled if cancelled else snapshot.new_permits
        items = filter_equipment(raw_items, show_all=show_all)
        # 자료는 며칠 늦게 들어온다: 마지막 기록 뒤의 주는 0건이 아니라 「확인 전」이다.
        known_until = max((item.change_date for item in raw_items), default="")
        until_text = f" · {int(known_until[5:7])}월 {int(known_until[8:])}일까지 자료" if known_until else ""
        scope_text = "전체 품목" if show_all else "의료장비"
        _recent_title(title, f"최근 12주 품목 수 · {len(items):,}건 ({scope_text}){until_text}")

        scope = f"{mode}::{int(show_all)}"
        bucket = _pick_week(
            weekly_buckets((item.change_date for item in items), today=snapshot.as_of),
            scope=scope,
            count_label="품목 수",
            known_until=known_until,
        )
        visible = filter_items_by_bucket(items, bucket)
        if not visible:
            if bucket is not None and dev.week_is_unread(bucket, known_until):
                empty = "이 주의 자료는 아직 들어오지 않았습니다."
            else:
                empty = f"이 {'주' if bucket else '기간'}의 {mode} 기록이 없습니다."
            st.markdown(dev.idle_html(empty), unsafe_allow_html=True)
            return
        row = _recent_table(dev.recent_change_rows(visible), scope=scope)
        if row is not None:
            _open_detail(dev.dialog_title(visible[row].product_name), _change_detail, visible[row])


RECALL_HELD_KEY = "device_recent_recalls_held_v2"


def _recall_reload_buttons() -> None:
    link_col, reload_col = st.columns([3, 1.2])
    link_col.link_button("식약처 회수·판매중지 페이지 열기", MFDS_RECALL_PAGE_URL)
    reload_col.button(
        dev.RELOAD_BUTTON,
        key="device_recent_recalls_reload",
        use_container_width=True,
        on_click=lambda: st.session_state.pop(RECALL_HELD_KEY, None),
    )


def _render_recent_recalls(*, show_all: bool) -> None:
    # 일부·실패 결과는 이 접속에만 들고 있어, 화면을 만질 때마다 수십 쪽을 다시 부르지 않는다.
    recall_res = st.session_state.get(RECALL_HELD_KEY)
    if recall_res is None:
        try:
            recall_res = _load_recent_recalls_cached("mfds-recent-recalls-v3")
        except _RecentRecallsError as exc:
            recall_res = st.session_state[RECALL_HELD_KEY] = exc.result

    _note_recall_state(recall_res)
    if recall_res.status not in {"success", "success_0", "partial"}:
        _recent_title("회수·판매중지")
        st.markdown(
            dev.recall_feed_error_html(recall_res.status, recall_res.error_message or ""),
            unsafe_allow_html=True,
        )
        _recall_reload_buttons()
        return

    filtered = tuple(
        item
        for item in recall_res.records
        if show_all or is_medical_equipment(item.product_name or item.classification_name)
    )
    scope = f"recall::{int(show_all)}"
    bucket = None
    if recall_res.partial:
        # 일부만 받은 목록은 「최근」이라고 부르지 않고, 주별 그림도 그리지 않는다.
        _recent_title("회수·판매중지 (일부만 확인)")
        st.markdown(
            dev.recall_feed_partial_html(len(recall_res.records), recall_res.total_count),
            unsafe_allow_html=True,
        )
        _recall_reload_buttons()
    else:
        scope_text = "전체 품목" if show_all else "의료장비"
        _recent_title("최근 회수·판매중지", f"최근 12주 보고 건수 · 전체 {len(filtered):,}건 ({scope_text})")
        bucket = _pick_week(
            weekly_buckets((item.report_submit_date for item in filtered), today=dev.kst_now().date()),
            scope=scope,
            count_label="건수",
        )

    visible = filter_recalls_by_bucket(filtered, bucket)
    if not visible:
        st.markdown(dev.idle_html("이 조건의 항목이 없습니다."), unsafe_allow_html=True)
        return
    row = _recent_table(dev.recent_recall_rows(visible), scope=scope)
    if row is not None:
        picked = visible[row]
        _open_detail(
            dev.dialog_title(picked.product_name, picked.classification_name, picked.model_name),
            _recall_detail,
            picked,
        )


# ---------------------------------------------------------------- 개별 제품 조회 (4개 탭)


def _collect_market(params: dev.MarketParams, step) -> dev.MarketResult:
    """Run the 허가·시장조사 lookups. Each source fails on its own and says so."""

    result = dev.MarketResult(params=params, checked_at=dev.kst_time_text())
    step("식약처 등록 자료에서 품목을 찾는 중입니다.")
    try:
        result.records = tuple(_model_info_client().search_models(params.product_name))
        _note_lookup(dev.SERVICE_PERMIT, answered=True)
    except (PublicDataClientError, ValueError) as exc:
        result.records_error = dev.safe_error_text(exc) or "응답을 받지 못했습니다"
        _note_lookup(dev.SERVICE_PERMIT, exc)

    step("회수·판매중지 정보를 확인하는 중입니다.")
    result.recall = _lookup_recall(params.model_name, params.product_name)
    _note_recall_state(result.recall)

    if not result.records_failed:
        exact = resolve_exact_model_identity(result.records, params.model_name) if params.model_name else None
        result.exact = exact

    if params.model_name:
        # Same index as 가격 조사 and 견적서 검토: permit number, company, grade and UDI-DI of the model.
        try:
            result.identity = lookup_mfds_identity_from_r2(params.model_name)
            if getattr(result.identity, "status", "") == "success":
                permits = result.identity.permit_numbers
                statuses = lookup_item_status_from_r2(permits) if permits else None
                for permit in permits:
                    found = statuses.get(permit) if statuses is not None else None
                    label = item_status_label(found, cycle_verified=bool(statuses and statuses.cycle_verified))
                    if label:
                        result.status_labels["".join(permit.split())] = label
        except Exception:  # noqa: BLE001 - optional enrichment; the grid still draws without it
            result.identity = None

    if params.manufacturer:
        step("식약처 업체 허가·신고를 확인하는 중입니다.")
        businesses = ()
        try:
            businesses = _business_client().search_company(params.manufacturer)
            _note_lookup(dev.SERVICE_COMPANY, answered=True)
        except (PublicDataClientError, ValueError) as exc:
            result.business_error = dev.safe_error_text(exc) or "응답을 받지 못했습니다"
            _note_lookup(dev.SERVICE_COMPANY, exc)
        for candidate in extract_mfds_business_supplier_candidates(businesses):
            result.supplier_rows.append(
                {
                    "업체": candidate.name,
                    "자료 출처": candidate.source.value,
                    "설명": dev.supplier_evidence_text(candidate.evidence),
                }
            )

    if params.product_name or params.model_name:
        # The same lookup as the 가격 조사 page, so the numbers on both screens agree.
        step("나라장터에서 같은 제품의 거래를 찾는 중입니다.")
        query = ProductQuery(
            product_name=params.product_name,
            manufacturer=params.manufacturer,
            model_name=params.model_name,
            specification=params.specification,
        )
        try:
            track_b, live = lookup_track_b_quote_with_live(query, quote_unit_price=None)
            result.track_b = track_b
            result.track_b_live = str(getattr(live, "status", "") or "")
            if dev.track_b_unavailable(track_b):
                _set_service_state(dev.SERVICE_G2B, dev.STATE_PENDING)
            else:
                result.trades = dev.build_trade_summary(track_b)
                _set_service_state(dev.SERVICE_G2B, dev.STATE_READY)
                result.supplier_rows.extend(dev.trade_supplier_rows(result.trades))
        except Exception as exc:  # noqa: BLE001 - one source must not blank the whole page
            result.track_b_error = dev.safe_error_text(exc) or "응답을 받지 못했습니다"
    return result


def _note_recall_state(lookup: object) -> None:
    status = str(getattr(lookup, "status", "") or "")
    if status == "not_authorized":
        _set_service_state(dev.SERVICE_RECALL, dev.STATE_PENDING)
    elif status in {"success", "success_0", "partial"}:
        _set_service_state(dev.SERVICE_RECALL, dev.STATE_READY)


def _render_market(result: dev.MarketResult) -> None:
    params = result.params
    recall = dev.recall_view(result.recall, searched=params.model_name or params.product_name)

    # 1. A recall / sale-stop hit goes above everything else.
    if recall.is_hit:
        st.markdown(recall.banner, unsafe_allow_html=True)

    st.markdown(dev.identity_header_html(result), unsafe_allow_html=True)
    st.markdown(dev.meta_chips_html(params, result.checked_at), unsafe_allow_html=True)
    st.markdown(board_html(dev.permit_board_cells(result)), unsafe_allow_html=True)

    if recall.is_hit:
        with st.expander(f"회수·판매중지 정보 {len(recall.rows)}건 보기", expanded=True):
            _table(list(recall.rows))
            st.markdown(
                '<div class="pc-dev-hint">회수 기록에는 허가번호가 없어 모델명·품목명이 비슷한 정보를 보여줍니다. '
                "우리가 쓰는 제품이 대상인지는 원문에서 확인하세요.</div>",
                unsafe_allow_html=True,
            )
    elif recall.notice and recall.state != "none" and not (result.records_failed and recall.state == "failed"):
        st.markdown(recall.notice, unsafe_allow_html=True)
        if recall.state == "failed":
            _retry_button(MARKET_SLOT, "recall")

    # 2. Registered items.
    st.markdown(dev.section_html("식약처 등록 품목"), unsafe_allow_html=True)
    if result.records_failed:
        st.markdown(
            dev.lookup_failed_html("식약처 허가정보", result.records_error), unsafe_allow_html=True
        )
        if not dev.is_not_approved_error(result.records_error):
            _retry_button(MARKET_SLOT, "records")
    elif not result.records:
        st.markdown(dev.permit_not_found_html(params), unsafe_allow_html=True)
    else:
        _table(dev.permit_rows(result.records, params.model_name))
        st.markdown(dev.identity_notice_html(params.model_name, result.exact, dev.index_exact_permits(result)), unsafe_allow_html=True)
        if not result.active_count:
            st.markdown(dev.no_active_permit_html(result.records), unsafe_allow_html=True)
    st.markdown(
        hira_report_view.confirmed_permits_html(result.identity, model_name=params.model_name),
        unsafe_allow_html=True,
    )

    # 3. Same-product trades from 나라장터 (the same lookup as 가격 조사).
    if result.trades is not None or result.track_b_error or result.track_b is not None:
        st.markdown(dev.section_html("나라장터 거래가격"), unsafe_allow_html=True)
        _render_trades(result)

    # 4. Companies (only when there is something to say about them).
    if result.supplier_rows or result.business_error or params.manufacturer:
        st.markdown(dev.section_html("업체·납품업체"), unsafe_allow_html=True)
    if result.business_error:
        st.markdown(
            dev.lookup_failed_html("식약처 업체 허가·신고", result.business_error),
            unsafe_allow_html=True,
        )
        if not dev.is_not_approved_error(result.business_error):
            _retry_button(MARKET_SLOT, "business")
    if result.supplier_rows:
        _table(result.supplier_rows)
        st.markdown(f'<div class="pc-dev-hint">{dev.SUPPLIER_NOTE}</div>', unsafe_allow_html=True)
    elif not result.business_error and params.manufacturer:
        st.markdown(dev.company_not_found_html(params.manufacturer), unsafe_allow_html=True)

    # 5. Where to look next.
    st.markdown(dev.section_html("더 찾아볼 곳"), unsafe_allow_html=True)
    gate = alternative_research_gate(result.active_count)
    if gate.enabled:
        st.markdown(
            dev.idle_html(
                "효력이 확인된 국내용 등록이 없어 대신 쓸 장비를 찾아볼 수 있습니다.",
                "아래 웹 검색 결과는 후보일 뿐 같은 제품이 아닙니다.",
            ),
            unsafe_allow_html=True,
        )
        for label, url in build_alternative_web_search_links(
            product_name=params.product_name,
            intended_use=params.intended_use,
            key_specification=params.specification,
        ):
            st.link_button(label.replace("웹 · ", "웹에서 "), url)
    links = build_web_supplier_search_links(params.product_name, params.model_name)
    if links:
        columns = st.columns(len(links))
        for column, (label, url) in zip(columns, links, strict=False):
            column.link_button(label.replace("웹 · ", "웹에서 "), url, use_container_width=True)


def _open_price_research(params: dev.MarketParams) -> None:
    handoff_obj = build_purchase_workspace_handoff(
        product_name=params.product_name,
        manufacturer=params.manufacturer,
        model_name=params.model_name,
        specification=params.specification,
    )
    if handoff_obj is not None:
        st.session_state[PURCHASE_WORKSPACE_HANDOFF_SESSION_KEY] = {
            **handoff_obj.to_session_payload(),
            "source": "device",
        }
        st.switch_page("pages/1_대시보드.py")


def _render_trades(result: dev.MarketResult) -> None:
    params = result.params
    if result.track_b_error:
        st.markdown(
            dev.lookup_failed_html("나라장터 거래가격", result.track_b_error), unsafe_allow_html=True
        )
        _retry_button(MARKET_SLOT, "trades")
        return
    if dev.track_b_unavailable(result.track_b) or result.trades is None:
        st.markdown(dev.trade_unavailable_html(), unsafe_allow_html=True)
        _retry_button(MARKET_SLOT, "trades-unavailable")
        return
    summary = result.trades
    # "partial": the live check stopped before its last page, so recent trades may be missing too.
    if result.track_b_live in {"failure", "partial"}:
        st.markdown(notice_html(dev.LIVE_FAILURE_NOTE, TONE_WARN), unsafe_allow_html=True)
    st.markdown(dev.trade_summary_cards(summary), unsafe_allow_html=True)
    st.markdown(dev.entry_error_note_html(summary), unsafe_allow_html=True)
    if summary.period_note:
        st.markdown(f'<div class="pc-dev-hint">{summary.period_note}</div>', unsafe_allow_html=True)
    if summary.other_unit_count:
        st.markdown(
            f'<div class="pc-dev-hint">단위가 다른 거래 {summary.other_unit_count}건은 가운데 값과 범위에 섞지 않았습니다.</div>',
            unsafe_allow_html=True,
        )
    if summary.count:
        shown = min(summary.count, dev.TRADE_TABLE_LIMIT)
        _table(dev.trade_rows(summary))
        st.markdown(
            f'<div class="pc-dev-hint" style="margin-bottom:12px">같은 제품 거래 중 최근 {shown}건입니다. 금액은 부가세 포함 1단위 가격이며, '
            "전체 거래와 견적 비교는 가격 조사에서 볼 수 있습니다.</div>",
            unsafe_allow_html=True,
        )
    else:
        st.markdown(dev.trade_empty_html(params, summary), unsafe_allow_html=True)
    if st.button("가격 조사에서 자세히 보기 →", key="device_open_price_research", type="primary"):
        _open_price_research(params)


def _render_lookup_tabs(*, handoff_note: str) -> None:
    market_tab, safety_tab, udi_tab, hira_report_tab = st.tabs(list(dev.TAB_NAMES))

    with market_tab:
        if not mfds_key:
            st.markdown(dev.missing_key_notice_html("식약처 허가정보"), unsafe_allow_html=True)

        with st.form("medical-market-search"):
            c1, c2, c3 = st.columns([2, 2, 1], vertical_alignment="bottom")
            product_name = c1.text_input(
                "품목명 (식약처에 등록된 이름)", placeholder="예: 심장충격기", key=WIDGET_PRODUCT
            )
            model_name = c2.text_input("모델명 (선택)", placeholder="예: Efficia DFM100", key=WIDGET_MODEL)
            search_submitted = c3.form_submit_button(
                dev.SEARCH_BUTTON, type="primary", disabled=not bool(mfds_key)
            )
            # 값이 들어 있으면 접어서 숨기지 않는다.
            _detail_open = any(
                str(st.session_state.get(key, "")).strip()
                for key in (WIDGET_MANUFACTURER, "medical_specification", "medical_intended_use")
            )
            with st.expander("상세 조건", expanded=_detail_open):
                d1, d2, d3 = st.columns(3)
                manufacturer = d1.text_input("제조·수입업체 (선택)", key=WIDGET_MANUFACTURER)
                specification = d2.text_input("규격 (선택)", key="medical_specification")
                intended_use = d3.text_input("용도 (선택)", key="medical_intended_use")
        if handoff_note:
            st.caption(handoff_note)

        market_params = dev.MarketParams(
            product_name=product_name.strip(),
            model_name=model_name.strip(),
            manufacturer=manufacturer.strip(),
            specification=specification.strip(),
            intended_use=intended_use.strip(),
        )
        if search_submitted and not market_params.product_name:
            st.session_state.pop(MARKET_SLOT, None)
            st.markdown(
                dev.idle_html(
                    "품목명을 넣어 주세요.",
                    "식약처에 등록된 이름 그대로 넣습니다 (예: 심장충격기).",
                    dev.TONE_WARN,
                ),
                unsafe_allow_html=True,
            )
        else:
            to_run = _params_to_run(MARKET_SLOT, search_submitted, market_params)
            if isinstance(to_run, dev.MarketParams):
                with st.status("식약처 자료를 확인하는 중입니다.", expanded=True) as status:
                    collected = _collect_market(
                        to_run, lambda text: (status.update(label=text), st.write(text))
                    )
                    failed = collected.records_failed
                    status.update(
                        label=(
                            "일부를 확인하지 못했습니다. 아래 안내를 확인하세요."
                            if failed or collected.track_b_error
                            else "확인을 마쳤습니다."
                        ),
                        state="error" if failed else "complete",
                        expanded=False,
                    )
                st.session_state[MARKET_SLOT] = {"params": to_run, "result": collected}
            saved_market = st.session_state.get(MARKET_SLOT)
            if saved_market:
                _render_market(saved_market["result"])

    with safety_tab:
        st.markdown(dev.section_html("회수·판매중지 확인"), unsafe_allow_html=True)
        if not mfds_key:
            st.markdown(dev.missing_key_notice_html("회수·판매중지 정보"), unsafe_allow_html=True)
        st.session_state.setdefault("medical_safety_product", st.session_state.get(WIDGET_PRODUCT, ""))
        with st.form("medical-safety-search"):
            s1, s2, s3 = st.columns(3)
            safety_model = s1.text_input("모델명", key="medical_safety_model")
            safety_product = s2.text_input("품목명 (모델명이 없을 때)", key="medical_safety_product")
            permit_text = s3.text_input("허가번호 (여러 개면 쉼표로 구분)", key="medical_safety_permits")
            recall_submitted = st.form_submit_button(dev.RECALL_BUTTON, type="primary")
        permit_numbers = [part.strip() for part in permit_text.split(",") if part.strip()]
        recall_params = (safety_model.strip(), safety_product.strip())
        if recall_submitted and not any(recall_params):
            st.session_state.pop(RECALL_SLOT, None)
            st.markdown(dev.safety_not_checked_html(False), unsafe_allow_html=True)
        else:
            recall_to_run = _params_to_run(RECALL_SLOT, recall_submitted, recall_params)
            if isinstance(recall_to_run, tuple):
                with st.spinner("회수·판매중지 정보를 확인하는 중입니다."):
                    lookup = _lookup_recall(*recall_to_run)
                _note_recall_state(lookup)
                st.session_state[RECALL_SLOT] = {
                    "params": recall_to_run,
                    "result": lookup,
                    "permits": permit_numbers,
                    "checked_at": dev.kst_time_text(),
                }
            saved_recall = st.session_state.get(RECALL_SLOT)
            if saved_recall:
                saved_model, saved_product = saved_recall["params"]
                view = dev.recall_view(saved_recall["result"], searched=saved_model or saved_product)
                if view.is_hit:
                    st.markdown(view.banner, unsafe_allow_html=True)
                st.markdown(
                    dev.safety_key_chips_html(
                        saved_model,
                        saved_recall["permits"],
                        saved_product,
                        checked_at=saved_recall["checked_at"],
                    ),
                    unsafe_allow_html=True,
                )
                st.markdown(
                    dev.single_metric_html(
                        metric_card_html("회수·판매중지", view.card_value, view.card_sub, view.card_tone)
                    ),
                    unsafe_allow_html=True,
                )
                if view.is_hit:
                    _table(list(view.rows))
                    st.markdown(
                        '<div class="pc-dev-hint">회수 기록에는 허가번호가 없어 모델명·품목명이 비슷한 정보를 '
                        "보여줍니다. 대상 모델·제조번호·조치일은 원문에서 확인하세요.</div>",
                        unsafe_allow_html=True,
                    )
                elif view.notice:
                    st.markdown(view.notice, unsafe_allow_html=True)
                if view.state == "failed":
                    _retry_button(RECALL_SLOT, "recall")

        st.markdown(dev.section_html("식약처 사이트에서 직접 확인"), unsafe_allow_html=True)
        link1, link2, link3 = st.columns(3)
        link1.link_button("회수·판매중지 보기", MFDS_RECALL_PAGE_URL, use_container_width=True)
        link2.link_button("행정처분 보기", MFDS_ADMIN_SANCTION_PAGE_URL, use_container_width=True)
        link3.link_button("안전성 서한 보기", MFDS_SAFETY_LETTER_PAGE_URL, use_container_width=True)

        st.markdown(dev.section_html("업체 허가·신고 확인"), unsafe_allow_html=True)
        with st.form("medical-company-search"):
            safety_company = st.text_input("업체명", key="medical_safety_company")
            company_submitted = st.form_submit_button(dev.COMPANY_BUTTON, disabled=not bool(mfds_key))
        company_text = safety_company.strip()
        if company_submitted and not company_text:
            st.session_state.pop(COMPANY_SLOT, None)
            st.markdown(
                dev.idle_html("업체명을 넣어 주세요.", "", dev.TONE_WARN),
                unsafe_allow_html=True,
            )
        else:
            company_to_run = _params_to_run(COMPANY_SLOT, company_submitted, company_text)
            if isinstance(company_to_run, str):
                outcome: dict[str, object] = {"params": company_to_run, "rows": [], "error": ""}
                with st.spinner("식약처 업체 허가·신고를 확인하는 중입니다."):
                    try:
                        outcome["rows"] = dev.business_rows(_business_client().search_company(company_to_run))
                        _note_lookup(dev.SERVICE_COMPANY, answered=True)
                    except (PublicDataClientError, ValueError) as exc:
                        outcome["error"] = dev.safe_error_text(exc) or "응답을 받지 못했습니다"
                        _note_lookup(dev.SERVICE_COMPANY, exc)
                st.session_state[COMPANY_SLOT] = outcome
            saved_company = st.session_state.get(COMPANY_SLOT)
            if saved_company:
                if saved_company["error"]:
                    st.markdown(
                        dev.lookup_failed_html("식약처 업체 허가·신고", str(saved_company["error"])),
                        unsafe_allow_html=True,
                    )
                    if not dev.is_not_approved_error(saved_company["error"]):
                        _retry_button(COMPANY_SLOT, "company")
                elif saved_company["rows"]:
                    _table(saved_company["rows"])
                else:
                    st.markdown(dev.company_not_found_html(str(saved_company["params"])), unsafe_allow_html=True)

    with udi_tab:
        st.markdown(dev.section_html("UDI-DI 확인"), unsafe_allow_html=True)
        if not mfds_key:
            st.markdown(dev.missing_key_notice_html("UDI-DI"), unsafe_allow_html=True)
        with st.form("medical-udi-search"):
            udi_di = st.text_input("UDI-DI", placeholder="알고 있는 UDI-DI를 입력하세요", key=WIDGET_UDI)
            udi_submitted = st.form_submit_button(dev.UDI_BUTTON, type="primary", disabled=not bool(mfds_key))
        udi_text, udi_problem = dev.check_udi_di_input(udi_di)
        if udi_submitted and udi_problem:
            st.session_state.pop(UDI_SLOT, None)
            st.markdown(
                dev.idle_html(udi_problem, "" if udi_text else "제품 라벨에 적힌 번호를 그대로 넣습니다.", dev.TONE_WARN),
                unsafe_allow_html=True,
            )
        else:
            udi_to_run = _params_to_run(UDI_SLOT, udi_submitted, udi_text)
            if isinstance(udi_to_run, str):
                with st.spinner("식약처 UDI 자료를 확인하는 중입니다."):
                    udi_json = mfds_json_client(settings)
                    outcome = lookup_udi_with_fallback(
                        udi_to_run,
                        product_client=MfdsUdiProductInfoClient(
                            mfds_key,
                            client=udi_json,
                            base_url=settings.mfds_product_info_base_url or MFDS_UDI_PRODUCT_INFO_BASE_URL,
                            timeout_seconds=settings.mfds_request_timeout_seconds,
                            max_retries=settings.mfds_max_retries,
                        ),
                        code_client=MfdsUdiCodeClient(
                            mfds_key,
                            client=udi_json,
                            base_url=settings.mfds_udi_code_base_url or MFDS_UDI_CODE_BASE_URL,
                            timeout_seconds=settings.mfds_request_timeout_seconds,
                            max_retries=settings.mfds_max_retries,
                        ),
                    )
                st.session_state[UDI_SLOT] = {"params": udi_to_run, "outcome": outcome}
            saved_udi = st.session_state.get(UDI_SLOT)
            if saved_udi:
                udi_outcome = saved_udi["outcome"]
                if udi_outcome.state == "not_connected":
                    _set_service_state(dev.SERVICE_UDI, dev.STATE_PENDING)
                    st.markdown(dev.udi_not_connected_html(), unsafe_allow_html=True)
                elif udi_outcome.state == "failed":
                    st.markdown(
                        dev.lookup_failed_html("UDI-DI", udi_outcome.error), unsafe_allow_html=True
                    )
                    _retry_button(UDI_SLOT, "udi")
                else:
                    _set_service_state(dev.SERVICE_UDI, dev.STATE_READY)
                    if udi_outcome.product_records:
                        st.markdown(
                            dev.udi_match_note_html(str(saved_udi["params"]), len(udi_outcome.product_records)),
                            unsafe_allow_html=True,
                        )
                        _table(dev.udi_product_rows(udi_outcome.product_records))
                    elif udi_outcome.code_records:
                        st.markdown(
                            dev.udi_match_note_html(str(saved_udi["params"]), len(udi_outcome.code_records)),
                            unsafe_allow_html=True,
                        )
                        _table(dev.udi_rows(udi_outcome.code_records))
                    else:
                        st.markdown(dev.udi_not_found_html(str(saved_udi["params"])), unsafe_allow_html=True)
        st.link_button(dev.UDI_PORTAL_BUTTON, MFDS_UDI_PORTAL_URL)

    with hira_report_tab:
        st.markdown(dev.section_html("심평원 신고 사례"), unsafe_allow_html=True)
        with st.form("medical-hira-report-search"):
            hira_report_text = st.text_input(
                hira_report_view.SEARCH_LABEL,
                placeholder=hira_report_view.SEARCH_PLACEHOLDER,
                key="medical_hira_report_text",
            ).strip()
            hira_report_submitted = st.form_submit_button(hira_report_view.SEARCH_BUTTON, type="primary")
        if hira_report_submitted:
            st.session_state[HIRA_REPORT_SLOT] = hira_report_text
        saved_hira_report = st.session_state.get(HIRA_REPORT_SLOT)
        if saved_hira_report:
            hira_report_found = hira_report_view.search_view(saved_hira_report)
            st.markdown(hira_report_found.notice, unsafe_allow_html=True)
            if hira_report_found.rows:
                _table(list(hira_report_found.rows))
            if hira_report_found.source:
                st.markdown(hira_report_found.source, unsafe_allow_html=True)
        elif hira_report_submitted:
            st.markdown(
                dev.idle_html("허가번호나 장비 종류 이름을 넣어 주세요.", "", dev.TONE_WARN), unsafe_allow_html=True
            )


if handoff is not None:
    _render_lookup_tabs(handoff_note=handoff_caption)
    _render_recent_changes_section()
else:
    _render_recent_changes_section()
    _render_lookup_tabs(handoff_note="")

_chips_html = dev.connection_chips_html(
    mfds_ready=bool(mfds_key),
    g2b_ready=bool(g2b_key),
    service_states=st.session_state.get(SERVICE_STATES_KEY),
)
if _chips_html:
    chips_slot.markdown(_chips_html, unsafe_allow_html=True)
