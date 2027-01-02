"""병원 구매정보 도우미 홈 — "오늘" 화면(C안 PR 3b).

맨 위에서 바로 가격 조사를 시작하고, 이 창에서 최근 검토한 것을 이어서 보고, 참고 소식(병원 뉴스 · 신의료기술 고시)은
눌러서 원문이나 상세 화면으로 갈 수 있는 목록으로 본다. 숫자는 모두 이 세션에서 실제로 확인된 것만 보여 주고, 자료를 못 읽으면 그렇게 말한다.
"""

from __future__ import annotations

import importlib
import sys
from datetime import UTC, date, datetime

import streamlit as st
from streamlit.errors import StreamlitPageNotFoundError

from purchase_price.config import get_settings
from purchase_price.services import medtech
from purchase_price.services import news_radar as radar
from purchase_price.services import news_radar_index as nri
from purchase_price.ui import (
    medtech_map,
    news_board,
    quote_input,
    recent_reviews,
    table_actions,
    theme,
)
from purchase_price.ui.runtime_secrets import hydrate_streamlit_runtime_secrets
from purchase_price.ui.theme import APP_NAME, esc, page_header_html

hydrate_streamlit_runtime_secrets()

if not hasattr(recent_reviews, "RECENT_REVIEWS_STAGE_OPEN_V1"):  # 재시작 없이 배포되면 옛 사본이 남는다: 이 모듈만 다시 읽는다
    try:
        importlib.invalidate_caches()
        importlib.reload(recent_reviews)
    except Exception:  # noqa: BLE001 - 홈은 이 때문에 멈추지 않는다
        pass
_stale_news: tuple = ()
if getattr(radar, "MODULES_REVISION", "") != "2027-01-03-busanpaik-first":
    # 뉴스 화면은 이 표식만 보고 다시 읽으므로, 여기서 읽을 때 같은 모듈을 모두 읽는다.
    _stale_news = tuple(
        f"purchase_price.{name}"
        for name in ("services.news_radar", "services.news_radar_index", "services.news_alerts", "ui.news_board")
    )
elif not hasattr(news_board, "article_list_html"):
    _stale_news = ("purchase_price.ui.news_board",)
for _name in _stale_news:  # 재시작 없이 배포되면 옛 사본이 남는다
    try:
        importlib.invalidate_caches()
        if _name in sys.modules:
            importlib.reload(sys.modules[_name])
    except Exception:  # noqa: BLE001 - 홈은 이 때문에 멈추지 않는다
        pass

NEWS_STATE_KEY = "news_radar_state"
# The stored news list is re-read at most this often (same as the 병원 뉴스 page).
NEWS_INDEX_CACHE_SECONDS = 300
PRICE_PAGE = "pages/1_대시보드.py"
NEWS_PAGE = "pages/20_병원_News_Radar.py"
MEDTECH_PAGE = "pages/23_의료기술_지도.py"
RECENT_TABLE = "today_recent_table"
HOME_LINES = 5  # 참고 소식 칸마다 보여 줄 줄 수
HOME_OUR_LINES = 3  # 그중 부산백병원 기사
SEARCH_PLACEHOLDER = "모델명 · 품목명 · 업체명 · 허가번호"

HOME_CSS = """
<style>
.pc-home-head {display:flex; align-items:baseline; justify-content:space-between; flex-wrap:wrap; gap:0 16px; margin-bottom:6px;}
.pc-home-date {font-size:15px; color:var(--pc-muted); margin:0 0 6px 0;}
.pc-home-h {font-size:17px; font-weight:700; color:var(--pc-navy); margin:0 0 8px 0;}
.pc-home-sub {font-size:14px; color:var(--pc-text-2); line-height:1.6; margin:0; word-break:keep-all;}
.pc-home-sec {font-size:17px; font-weight:700; color:var(--pc-navy); margin:22px 0 6px 0;}
.pc-home-ref {display:flex; flex-wrap:wrap; align-items:baseline; gap:0 10px;}
.pc-home-ref h4 {margin:0; padding:0; font-size:18px; font-weight:750; letter-spacing:-0.4px; color:var(--pc-navy);}
.pc-home-ref > span {font-size:14px; color:var(--pc-muted);}
.pc-home-group {margin:10px 0 2px; font-size:14px; font-weight:700; color:var(--pc-text-2);}
.pc-home-note {margin:8px 0 6px; font-size:13.5px; line-height:1.6; color:var(--pc-muted);}
/* 고시 줄: 줄 전체가 상세 화면으로 가는 링크 */
.st-key-pc_sheet_home_medtech [data-testid="stVerticalBlock"], .st-key-home_medtech_rows {gap:0;}
.st-key-home_medtech_rows {margin:8px 0 6px;}
.st-key-home_medtech_rows [data-testid="stPageLink-NavLink"] {padding:11px 0; border-radius:0; border-bottom:1px solid var(--pc-border);}
.st-key-home_medtech_rows [data-testid="stElementContainer"]:last-child [data-testid="stPageLink-NavLink"] {border-bottom:0;}
.st-key-home_medtech_rows [data-testid="stPageLink-NavLink"] p {font-size:16px; line-height:1.5; white-space:normal; word-break:keep-all; color:var(--pc-text);}
.st-key-home_medtech_rows [data-testid="stPageLink-NavLink"]:hover {background:transparent;}
.st-key-home_medtech_rows [data-testid="stPageLink-NavLink"]:hover p {color:var(--pc-primary); text-decoration:underline; text-underline-offset:3px;}
@media (max-width: 1100px) {
  .st-key-home_ref > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {flex-wrap:wrap;}
  .st-key-home_ref > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {flex:1 1 100%; min-width:100%;}
}
</style>
"""


def today_text(today: date) -> str:
    """'2026년 12월 24일 목요일'"""

    return f"{medtech_map.date_text(today)} {'월화수목금토일'[today.weekday()]}요일"


def news_overview(
    index: nri.NewsRadarIndex, groups: tuple[radar.KeywordGroup, ...], *, now: datetime
) -> tuple[int, datetime | None, str]:
    """(오늘 제목 일치 기사 수, 마지막 자동 확인 시각, 최신 기사 목록 HTML) from the stored list.

    Shows HOME_LINES articles whose title matches a keyword: the newest 부산백병원 ones first, then
    the newest of the others, each newest first (as received). The home has no group toggles, so
    every group counts.
    """

    keywords = [keyword for group in groups for keyword in group.keywords]
    ranked = [r for r in radar.rank_entries(index.items.values(), keywords, include_ignored=True) if r.relevant]
    relevant = [r.entry for r in ranked]
    ours = [r.entry for r in ranked if radar.OUR_HOSPITAL in r.matched_keywords][:HOME_OUR_LINES]
    others = [r.entry for r in ranked if radar.OUR_HOSPITAL not in r.matched_keywords][: HOME_LINES - len(ours)]
    articles_html = "".join(
        f'<div class="pc-home-group">{title}</div>{news_board.article_list_html(entries, keywords)}'
        for title, entries in ((radar.OUR_HOSPITAL, ours), ("그 밖의 최신 기사", others))
        if entries
    )
    today_count = radar.summarize(relevant, today=radar.to_seoul(now).date()).today
    last_run = index.last_run
    return (
        today_count,
        last_run.finished_at if last_run is not None else None,
        articles_html,
    )


def _news_store() -> nri.NewsRadarStore | None:
    try:
        return nri.resolve_store(get_settings())
    except Exception:  # broken settings must not take the home down
        return None


@st.cache_data(ttl=NEWS_INDEX_CACHE_SECONDS, show_spinner=False)
def _load_news_overview(source: str) -> tuple[int, datetime | None, str] | tuple[()] | None:
    """Stored-list numbers; ``()`` when no list has been collected yet; None when it cannot be read.
    ``source`` only keys the cache."""

    del source
    store = _news_store()
    if store is None:
        return None
    try:
        index = store.read_index()
        if index is None:
            return ()
        return news_overview(index, radar.load_keyword_groups(), now=datetime.now(UTC))
    except Exception:
        return None


@st.cache_data(show_spinner=False)
def _load_medtech_recent(stamp: tuple[int | None, ...], today_iso: str) -> tuple[tuple[str, str, str], ...] | None:
    """새로 시작한 순서의 (기술 번호, 시작일 글, 이름) — None when the notices cannot be read.
    ``stamp`` (the data files' change marks) only keys the cache, so a monthly update shows up."""

    del stamp
    try:
        # the 신의료기술 고시 screen's own date shape
        from purchase_price.ui.medtech_notices_view import date_dots

        cards = medtech.recently_started(medtech.load_catalog(), date.fromisoformat(today_iso), limit=HOME_LINES)
        return tuple(
            (card.item.tech_id, date_dots(card.item.start), card.curation.easy_name if card.curation else card.item.title)
            for card in cards
        )
    except Exception:
        return None


def _page_link(path: str, label: str, **query_params: str) -> None:
    """Link to a sibling page; when this file runs on its own (startup smoke) just say so."""

    try:
        st.page_link(path, label=label, width="stretch", query_params=query_params or None)
    except StreamlitPageNotFoundError:
        st.caption(f"{label} (홈 화면에서 열 수 있습니다)")


def _open_price_page(query: str, *, quote_text: str = "", period_label: str = "") -> None:
    """Leave for the 가격 조사 page on ``query``. The quote and period wait in the session (not the address)."""

    target = recent_reviews.stage_open(st.session_state, query, quote_text=quote_text, period_label=period_label)
    st.switch_page(PRICE_PAGE, query_params={"q": target})


def _reference_html(title: str, sub: str, body_html: str = "", note: str = "") -> str:
    return (
        f'<div class="pc-home-ref"><h4>{esc(title)}</h4><span>{esc(sub)}</span></div>{body_html}'
        + (f'<p class="pc-home-note">{esc(note)}</p>' if note else "")
    )


def _news_html() -> str:
    title, sub = "병원 뉴스", "최신 기사"
    news_store = _news_store()
    if news_store is not None:
        # Auto-collected list (H1): the newest title-matching articles, as received.
        overview = _load_news_overview(news_store.describe())
        if overview is None:
            note = "자동 수집 자료를 불러오지 못했습니다. 병원 뉴스 화면에서 다시 확인해 주세요."
            return _reference_html(title, f"{sub} 확인 안 됨", note=note)
        if overview == ():
            return _reference_html(title, sub, note="아직 자동 수집 자료가 없습니다. 다음 자동 확인 뒤 표시됩니다.")
        today_count, last_checked, articles_html = overview
        return _reference_html(
            title,
            sub,
            articles_html,
            f"오늘 기사 {today_count}건 · 자동 확인 {radar.seoul_time_text(last_checked)}",
        )
    # No stored list (no R2 and no local file): fall back to what this session checked by hand.
    radar_state = st.session_state.get(NEWS_STATE_KEY)
    if not isinstance(radar_state, radar.NewsRadarState):
        radar_state = radar.NewsRadarState()
    if radar_state.last_scan_at is None:
        note = (
            "이 세션에서 아직 기사를 확인하지 않았습니다."
            if get_settings().naver_configured
            else "뉴스 검색 연결 설정이 아직 없습니다."
        )
    else:
        note = f"마지막 확인 {radar.seoul_time_text(radar_state.last_scan_at)}"
    return _reference_html(title, f"새 관심기사 {radar.summarize(radar_state.entries.values()).unread}건", note=note)


def _render_medtech(today: date) -> None:
    """새로 시작한 고시부터. 줄을 누르면 그 기술의 상세 화면이 열린다."""

    recent = _load_medtech_recent(medtech_map.data_stamp(medtech.DEFAULT_DATA_DIR), today.isoformat())
    note = ""
    if recent is None:
        note = "고시 자료를 읽지 못했습니다. 신의료기술 고시 화면에서 다시 확인해 주세요."
    elif not recent:
        note = "지금 고시 기간 중인 기술이 없습니다."
    st.markdown(_reference_html("신의료기술 고시", "최근 시작한 순", note=note), unsafe_allow_html=True)
    if recent:
        with st.container(key="home_medtech_rows"):
            for tech_id, start, name in recent:
                _page_link(MEDTECH_PAGE, f":gray[{start}]  {name}", tech=tech_id)


def _render_start_box() -> None:
    """머리글 바로 아래 한 상자: 가격 조사 시작(왼쪽)과 견적서 올리기(오른쪽)."""

    with theme.sheet("home_start"):
        with st.container():
            st.markdown('<div class="pc-home-h">가격 조사</div>', unsafe_allow_html=True)
            with st.form("today_price_search", border=False):
                query_col, quote_col, go_col = st.columns([5, 2.4, 1.4], gap="small", vertical_alignment="bottom")
                query = query_col.text_input("검색어", placeholder=SEARCH_PLACEHOLDER)
                quote_text = quote_col.text_input("견적 단가 (선택)", placeholder="예: 6,500,000 · 650만")
                submitted = go_col.form_submit_button("가격 조사", type="primary", width="stretch")
            if submitted:
                parsed = quote_input.parse_quote_input(quote_text)  # 가격 조사 화면과 같은 읽기·같은 안내
                if not query.strip():
                    st.warning("검색어를 넣어 주세요. 모델명 · 품목명 · 업체명 · 허가번호 가운데 하나면 됩니다.")
                elif parsed.error:
                    st.warning(parsed.error)
                else:
                    _open_price_page(query, quote_text=quote_text.strip())
        note_col, upload_col = st.columns([5, 1.4], gap="small", vertical_alignment="center")
        with note_col:
            st.markdown(
                '<div class="pc-home-sub"><b>견적서로 여러 품목 한 번에</b> · PDF · Excel · 사진 견적서를 올리면 모든 품목을 한 번에 비교합니다.</div>',
                unsafe_allow_html=True,
            )
        with upload_col:
            if st.button("견적서 올리기", key="today_upload_quote", width="stretch"):
                # 이전 검색 결과가 남아 있으면 올리는 칸이 접힌 결과 화면이 열린다: 지우고 시작 화면으로 보낸다.
                recent_reviews.stage_open(st.session_state, "")
                st.switch_page(PRICE_PAGE)


def _render_recent() -> None:
    """최근 검토: 가격 조사 시작 화면과 같은 기록·같은 칸 글. 행을 고르면 그 검색을 견적·거래 기간과 함께 다시 연다."""

    st.markdown('<div class="pc-home-sec">최근 검토</div>', unsafe_allow_html=True)
    items = recent_reviews.records(st.session_state.get(recent_reviews.SESSION_KEY))
    if not items:
        st.caption("이 창에서 조사한 것이 여기에 남습니다.")
        return
    st.caption("이 창에서 조사한 것 · 행을 누르면 이어서 봅니다")
    event = st.dataframe(
        recent_reviews.table_rows(items, datetime.now(recent_reviews.KST)),
        use_container_width=True,
        hide_index=True,
        key=table_actions.table_key(RECENT_TABLE),
        on_select="rerun",
        selection_mode="single-row",
    )
    picked = table_actions.selected_row(event)
    if picked is not None:
        # 표의 key 판을 올려 선택을 비운다: 이동하지 못해 이 화면에 남아도 같은 행이 되풀이해 열리지 않는다.
        st.session_state[f"{RECENT_TABLE}::version"] = int(st.session_state.get(f"{RECENT_TABLE}::version", 0)) + 1
        if 0 <= picked < len(items):
            _open_price_page(
                items[picked]["query"],
                quote_text=str(items[picked].get("quote") or ""),
                period_label=str(items[picked].get("period") or ""),
            )


def _render_reference(today: date) -> None:
    """참고 소식: 뉴스는 최신 기사로, 고시는 그 기술의 상세 화면으로 바로 간다(화면 이동은 세션을 지키는 page_link)."""

    st.markdown('<div class="pc-home-sec">참고 소식</div>', unsafe_allow_html=True)
    with st.container(key="home_ref"):
        with_medtech = medtech_map.enabled()
        columns = st.columns([1.25, 1] if with_medtech else 1, gap="small")
        with columns[0], theme.sheet("home_news"):
            st.markdown(_news_html(), unsafe_allow_html=True)
            _page_link(NEWS_PAGE, "병원 뉴스 모두 보기")
        if with_medtech:
            with columns[1], theme.sheet("home_medtech"):
                _render_medtech(today)
                _page_link(MEDTECH_PAGE, "신의료기술 고시 모두 보기")


_today = medtech_map.today_kst()
# 모양 규칙을 제목과 한 덩어리로 넣는다: 따로 두면 빈 칸만큼 제목이 다른 메뉴보다 내려간다.
st.markdown(
    f'{HOME_CSS}<div class="pc-home-head">{page_header_html(APP_NAME)}<div class="pc-home-date">{esc(today_text(_today))}</div></div>',
    unsafe_allow_html=True,
)
_render_start_box()
_render_recent()
_render_reference(_today)
st.caption(
    "자료 안내 · 병원 뉴스는 자동 수집한 목록, 신의료기술 고시는 보건복지부 고시를 옮겨 담은 자료입니다. "
    "최근 검토는 이 브라우저 창에만 남습니다."
)
