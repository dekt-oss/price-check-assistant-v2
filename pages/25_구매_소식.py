"""구매 소식: 식약처 회수·나라장터 공고/낙찰·보건복지부 신의료기술 고시를 날짜순 한 표로 보여 준다.

NAVER 뉴스 기사는 이 화면에 한 건도 넣지 않는다(네이버 API 약관 특약 2.1).
외부 AI 호출 없음, 가격 판정 없음, 업체 대표자 이름 미표시.
"""

# ruff: noqa: E402  (imports follow the stale-module refresh below)
from __future__ import annotations

import importlib
import sys
import tempfile
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import streamlit as st

_RUNTIME_MARKERS = (
    ("purchase_price.services.mfds_recall", "MFDS_RECALL_LIST_RECENT_V1"),
    ("purchase_price.services.mfds_recall", "MFDS_RECALL_REPORT_DATE_V4"),
    ("purchase_price.services.mfds_recall", "MFDS_RECALL_TAIL_RETRY_V1"),
    ("purchase_price.services.mfds_recent_changes", "MFDS_RECENT_CHANGES_EQUIPMENT_V3"),
    ("purchase_price.services.purchase_notices", "COUNT_UNIT"),
    ("purchase_price.services.equipment_radar", "EMPTY_POINTER_IS_ERROR_V1"),
    ("purchase_price.ui.purchase_feed", "PURCHASE_FEED_HELPER_V1"),
    ("purchase_price.ui.theme", "THEME_FILTER_BAR_V1"),
    ("purchase_price.services.purchase_news", "PURCHASE_NEWS_V1"),
)
for _name, _marker in _RUNTIME_MARKERS:
    _stale = sys.modules.get(_name)
    if _stale is not None and not hasattr(_stale, _marker):
        try:
            importlib.invalidate_caches()
            importlib.reload(_stale)
        except Exception:
            pass

from purchase_price.config import get_settings
from purchase_price.services import medtech, mfds_recall, purchase_news
from purchase_price.services.safety_support import MFDS_RECALL_PAGE_URL
from purchase_price.ui import medtech_map, purchase_feed, theme
from purchase_price.ui.number_columns import number_column_config
from purchase_price.ui.runtime_secrets import hydrate_streamlit_runtime_secrets

hydrate_streamlit_runtime_secrets()

_CACHE_DIR = Path(tempfile.gettempdir()) / "price-check-equipment-radar"
RECALL_HELD_KEY = "purchase_news_recalls_held_v1"
# 가격 쪽과 뉴스 쪽은 서로 import 하지 않아 두 화면에 같은 값을 둔다.
NEWS_TABS = (("pages/25_구매_소식.py", "구매 소식"), ("pages/20_병원_News_Radar.py", "병원 뉴스"))
PERIOD_OPTIONS = (7, 30, 90)
DEFAULT_PERIOD = 30
MAX_ROWS = 200
ALL_KIND = "전체"
COLUMN_WIDTHS = {"날짜": 100, "구분": 64, "내용": 320, "기관·업체": 150, "설명": 190, "금액(원)": 130, "원문": 64}


class _RecentRecallsError(Exception):
    def __init__(self, result: Any) -> None:
        self.result = result


@st.cache_resource(ttl=600, max_entries=1, show_spinner="병원 구매 자료를 불러오는 중…")
def _load_notices() -> tuple[list[dict], str, list[str]]:
    return purchase_feed.load_notices(get_settings(), _CACHE_DIR)


@st.cache_data(ttl=21600, show_spinner="식약처 회수·판매중지 목록을 불러오는 중…")
def _load_recalls_cached() -> Any:
    result = mfds_recall.list_recent_recalls(settings=get_settings())
    if result.status not in {"success", "success_0", "partial"}:
        raise _RecentRecallsError(result)
    stale_before = (datetime.now(ZoneInfo("Asia/Seoul")).date() - timedelta(days=30)).isoformat()
    newest = max((str(r.report_submit_date or "") for r in result.records), default="")
    if result.status == "partial" and newest < stale_before:
        # 옛 자료만 받았다: 0건으로 보이지 않게 실패로 다루고 캐시하지 않는다.
        raise _RecentRecallsError(replace(result, status="failure", records=()))
    return result


@st.cache_data(ttl=3600, show_spinner=False)
def _load_medtech_cached(stamp: tuple[int | None, ...]) -> tuple[medtech.TechCard, ...]:
    del stamp
    return medtech.load_catalog()


def _matches_query(event: dict[str, Any], tokens: list[str]) -> bool:
    if not tokens:
        return True
    haystack = "".join(f"{event.get('title', '')} {event.get('who', '')} {event.get('detail', '')} {event.get('models', '')}".split()).casefold()
    return all(token in haystack for token in tokens)


def _fetch_sources() -> tuple[list[dict], str, Any, tuple[medtech.TechCard, ...], list[str]]:
    """세 원천을 따로 읽는다. 실패한 원천은 경고 목록에 담고 나머지는 그대로 보여 준다."""

    failed: list[str] = []

    notice_rows: list[dict] = []
    notice_as_of = ""
    try:
        notice_rows, notice_as_of, notice_failed = _load_notices()
        if notice_failed:
            _load_notices.clear()
            failed.append(f"공고·낙찰({', '.join(notice_failed)})")
    except Exception as exc:  # noqa: BLE001 - 다른 원천으로 화면을 보인다
        _load_notices.clear()
        failed.append(f"공고·낙찰({type(exc).__name__})")

    recall_result = st.session_state.get(RECALL_HELD_KEY)
    if recall_result is None:
        try:
            recall_result = _load_recalls_cached()
        except _RecentRecallsError as exc:
            recall_result = exc.result
            st.session_state[RECALL_HELD_KEY] = recall_result
        except Exception as exc:  # noqa: BLE001 - 실패는 캐시하지 않고 세션에만 잠깐 보관
            recall_result = mfds_recall.MfdsRecentRecallsResult(
                status="failure",
                error_type=type(exc).__name__,
            )
            st.session_state[RECALL_HELD_KEY] = recall_result
    if getattr(recall_result, "status", "") not in {"success", "success_0", "partial"}:
        label = getattr(recall_result, "status_label", "") or "확인하지 못함"
        failed.append(f"회수({label})")
        recall_result = None

    medtech_cards: tuple[medtech.TechCard, ...] = ()
    try:
        stamp = medtech_map.data_stamp(medtech.DEFAULT_DATA_DIR)
        medtech_cards = _load_medtech_cached(stamp)
    except Exception as exc:  # noqa: BLE001 - 다른 원천으로 화면을 보인다
        failed.append(f"고시({type(exc).__name__})")

    return notice_rows, notice_as_of, recall_result, medtech_cards, failed


st.markdown(theme.page_header_html("구매 소식"), unsafe_allow_html=True)
theme.switch_links(NEWS_TABS, "pages/25_구매_소식.py")

today = datetime.now(ZoneInfo("Asia/Seoul")).date()
today_iso = today.isoformat()

notice_rows, notice_as_of, recall_result, medtech_cards, failed_sources = _fetch_sources()

def _clear_held_recalls() -> None:
    st.session_state.pop(RECALL_HELD_KEY, None)


if failed_sources:
    st.warning(f"불러오지 못한 자료: {', '.join(failed_sources)}")
    st.button("다시 불러오기", key="purchase_news_reload", on_click=_clear_held_recalls)

bar = theme.filter_bar("purchase_news")
col_period, col_query, col_equip = bar.columns([1.1, 3.0, 1.1], vertical_alignment="bottom")
period_days = col_period.selectbox(
    "기간",
    PERIOD_OPTIONS,
    index=PERIOD_OPTIONS.index(DEFAULT_PERIOD),
    format_func=lambda days: f"최근 {days}일",
    key="purchase_news_period",
)
search_text = col_query.text_input(
    "찾기",
    placeholder="품목·병원·업체·모델",
    key="purchase_news_query",
)
equipment_only = col_equip.checkbox(
    "의료장비만",
    value=True,
    key="purchase_news_equipment_only",
)

since_iso = (today - timedelta(days=int(period_days))).isoformat()
recalls_partial = bool(recall_result is not None and getattr(recall_result, "partial", False))

recall_group = (
    purchase_news.recall_events(recall_result.records, since_iso, url=MFDS_RECALL_PAGE_URL)
    if recall_result is not None
    else []
)
notice_group = purchase_news.notice_events(notice_rows, since_iso) if notice_rows else []
medtech_group = purchase_news.medtech_events(medtech_cards, since_iso, today_iso) if medtech_cards else []

all_events = purchase_news.merge(recall_group, notice_group, medtech_group, today=today_iso)
tokens = ["".join(word.split()).casefold() for word in search_text.split() if word.strip()]
scoped = [
    event
    for event in all_events
    if (not equipment_only or event.get("is_equipment")) and _matches_query(event, tokens)
]
kind_counts = purchase_news.counts(scoped)
pill_options = (ALL_KIND, *purchase_news.KINDS)


unread_kinds = set()
if recall_result is None:
    unread_kinds.add("회수")
if not notice_rows and any(name.startswith("공고·낙찰(") for name in failed_sources):
    unread_kinds.update(("공고", "낙찰"))
if any(name.startswith("고시(") for name in failed_sources):
    unread_kinds.add("고시")


def _pill_label(value: str) -> str:
    if value in unread_kinds:
        return f"{value} 확인 안 됨"
    total = len(scoped) if value == ALL_KIND else kind_counts.get(value, 0)
    return f"{value} {total:,}"


picked_kind = (
    st.pills(
        "구분",
        pill_options,
        selection_mode="single",
        default=ALL_KIND,
        format_func=_pill_label,
        label_visibility="collapsed",
        key="purchase_news_kind",
    )
    or ALL_KIND
)

shown = scoped if picked_kind == ALL_KIND else [e for e in scoped if e.get("kind") == picked_kind]

with theme.sheet("purchase_news"):
    if not shown:
        st.info("이 조건의 소식이 없습니다.")
    else:
        if len(shown) > MAX_ROWS:
            st.caption(f"최근 {MAX_ROWS}건만 보입니다 · 전체 {len(shown):,}건")
        display_rows = [
            {
                "날짜": event["date"],
                "구분": event["kind"],
                "내용": event["title"],
                "기관·업체": event["who"],
                "설명": event["detail"],
                "금액(원)": event["amount"],
                "원문": event["url"],
            }
            for event in shown[:MAX_ROWS]
        ]
        columns = number_column_config(
            display_rows,
            {"원문": st.column_config.LinkColumn("원문", display_text="열기")},
        )
        # 폭 합계가 1440px 화면의 표 너비(약 1,036px)를 넘으면 금액이 잘린다.
        for name, width in COLUMN_WIDTHS.items():
            columns[name] = {**columns.get(name, st.column_config.Column()), "width": width}
        st.dataframe(
            display_rows,
            hide_index=True,
            row_height=36,
            height=36 * (min(len(display_rows), 18) + 1) + 2,
            placeholder="—",
            width="stretch",
            column_config=columns,
        )

if recalls_partial:
    st.caption("회수는 최근 등록분부터 일부만 확인했습니다.")

medtech_as_of = max((card.data_as_of for card in medtech_cards), default=None)
basis_parts = []
if notice_as_of:
    basis_parts.append(f"공고·낙찰: {notice_as_of}")
if medtech_as_of is not None:
    basis_parts.append(f"고시: {medtech_as_of.isoformat()} 기준")
if basis_parts:
    st.caption(" · ".join(basis_parts))
st.caption("공고·낙찰: 나라장터 · 회수: 식약처 · 고시: 보건복지부")
