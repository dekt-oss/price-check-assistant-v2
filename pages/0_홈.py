"""병원 구매정보 도우미 홈 — "오늘" 화면(C안 PR 3b).

맨 위에서 바로 가격 조사를 시작하고, 이 창에서 최근 검토한 것을 이어서 보고, 참고 소식(병원 뉴스 · 신의료기술 고시 ·
병원 경영 비교)은 한 줄씩만 본다. 숫자는 모두 이 세션에서 실제로 확인된 것만 보여 주고, 자료를 못 읽으면 그렇게 말한다.
"""

from __future__ import annotations

import importlib
from datetime import UTC, date, datetime

import streamlit as st
from streamlit.errors import StreamlitPageNotFoundError

from purchase_price.config import get_settings
from purchase_price.services import hospital_benchmark, hospital_report, medtech
from purchase_price.services import news_radar as radar
from purchase_price.services import news_radar_index as nri
from purchase_price.services.hospital_master import PEER_GROUP_LABELS, PEER_REGION
from purchase_price.services.news_radar import NewsRadarState, seoul_time_text, summarize
from purchase_price.ui import medtech_map, quote_input, recent_reviews, table_actions, theme
from purchase_price.ui.runtime_secrets import hydrate_streamlit_runtime_secrets
from purchase_price.ui.theme import (
    APP_NAME,
    BoardCell,
    RankRow,
    board_html,
    esc,
    page_header_html,
    rank_html,
)

hydrate_streamlit_runtime_secrets()

if not hasattr(recent_reviews, "RECENT_REVIEWS_STAGE_OPEN_V1"):  # 재시작 없이 배포되면 옛 사본이 남는다: 이 모듈만 다시 읽는다
    try:
        importlib.invalidate_caches()
        importlib.reload(recent_reviews)
    except Exception:  # noqa: BLE001 - 홈은 이 때문에 멈추지 않는다
        pass

NEWS_STATE_KEY = "news_radar_state"
# Runtime marker (UX v1.1 I0-b): the news cell counts the auto-collected 주요 이슈 (H1 index) and the
# management cell shows the newest 경영 브리핑 first line (H2) instead of session-only numbers.
HOME_TRACK_H_CARDS_V1 = True
# The stored news list is re-read at most this often (same as the 병원 뉴스 page).
NEWS_INDEX_CACHE_SECONDS = 300
# 우리 병원 for the home briefing; the 병원 경영 비교 page opens on the same hospital and peer group.
BRIEFING_TARGET_ID = "H-BUSAN-PAIK"
BRIEFING_PEER_KIND = PEER_REGION
PRICE_PAGE = "pages/1_대시보드.py"
RECENT_TABLE = "today_recent_table"
ENDING_SOON_DAYS = 90
HOME_LINES = 3  # 참고 소식 칸마다 보여 줄 줄 수
SEARCH_PLACEHOLDER = "모델명 · 품목명 · 업체명 · 허가번호"

HOME_CSS = """
<style>
.pc-home-head {display:flex; align-items:baseline; justify-content:space-between; flex-wrap:wrap; gap:0 16px;}
.pc-home-date {font-size:15px; color:var(--pc-muted); margin:0 0 6px 0;}
.pc-home-h {font-size:17px; font-weight:700; color:var(--pc-navy); margin:0 0 8px 0;}
.pc-home-sub {font-size:14px; color:var(--pc-text-2); line-height:1.6; margin:0; word-break:keep-all;}
.pc-home-sec {font-size:17px; font-weight:700; color:var(--pc-navy); margin:22px 0 6px 0;}
.pc-home-ref-2 .pc-board {grid-template-columns:repeat(2,minmax(0,1fr));}
@media (max-width: 1100px) {.pc-home-ref-2 .pc-board {grid-template-columns:1fr;}}
</style>
"""


def today_text(today: date) -> str:
    """'2026년 12월 24일 목요일'"""

    return f"{medtech_map.date_text(today)} {'월화수목금토일'[today.weekday()]}요일"


def news_overview(
    index: nri.NewsRadarIndex, groups: tuple[radar.KeywordGroup, ...], *, now: datetime
) -> tuple[int, int, datetime | None, tuple[tuple[str, int], ...]]:
    """(최근 3일 주요 이슈 수, 오늘 제목 일치 기사 수, 마지막 자동 확인 시각, 많이 보도된 이슈 (제목, 매체 수)) from the stored list.

    Same window as the 병원 뉴스 page (latest article within 72 hours). Only issues that more than one
    article reported count here — a single article is a cluster too, and counting those would show
    dozens of "주요 이슈". Today's count covers title-matching articles only. The home has no group
    toggles, so every group counts.
    """

    keywords = [keyword for group in groups for keyword in group.keywords]
    issues = [issue for issue in radar.recent_news_issues(index.issues, now=now) if issue.article_count >= 2]
    top = tuple(
        (issue.title, issue.source_count) for issue in sorted(issues, key=lambda issue: -issue.source_count)[:HOME_LINES]
    )
    relevant = (
        ranked.entry
        for ranked in radar.rank_entries(index.items.values(), keywords, include_ignored=True)
        if ranked.relevant
    )
    today_count = summarize(relevant, today=radar.to_seoul(now).date()).today
    last_run = index.last_run
    return len(issues), today_count, last_run.finished_at if last_run is not None else None, top


def briefing_line(briefing: object) -> str:
    """The one sentence the home shows under the briefing heading: the hold/status text, else the
    largest difference. Never a judgement — the briefing itself is built without them."""

    status = getattr(briefing, "status", None)
    if status:
        return str(status)
    differences = getattr(briefing, "differences", ())
    return str(differences[0].text) if differences else "허용폭을 넘는 차이가 없습니다."


def _news_store() -> nri.NewsRadarStore | None:
    try:
        return nri.resolve_store(get_settings())
    except Exception:  # broken settings must not take the home down
        return None


@st.cache_data(ttl=NEWS_INDEX_CACHE_SECONDS, show_spinner=False)
def _load_news_overview(source: str) -> tuple[int, int, datetime | None, tuple[tuple[str, int], ...]] | tuple[()] | None:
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
def _latest_briefing() -> tuple[str, int, int, str] | None:
    """(병원 이름, 회계연도, 비교병원 수, 한 줄) for 우리 병원 vs 지역 비교군 on the newest 회계연도.

    None when the committed 회계정보 공시 data is missing. The sentence comes from the same
    ``ManagementBriefing`` the 병원 경영 비교 page and its downloads use.
    """

    try:
        data = hospital_benchmark.load_benchmark_data()
        years = data.fiscal_years
        target = data.master.get(BRIEFING_TARGET_ID) or next(
            (hospital for hospital in data.master.hospitals if hospital.group == "core"), None
        )
        if not years or target is None:
            return None
        report = hospital_report.build_report(data, target, BRIEFING_PEER_KIND, max(years))
    except Exception:
        return None
    briefing = report.briefing
    return target.short_name, briefing.fiscal_year, briefing.peer_count, briefing_line(briefing)


@st.cache_data(show_spinner=False)
def _load_medtech_ending(stamp: tuple[int | None, ...], today_iso: str) -> tuple[int, tuple[tuple[str, str], ...]] | None:
    """(90일 안에 고시 기간이 끝나는 기술 수, 빨리 끝나는 순서의 (종료일 글, 기술 이름)) — None when the notices cannot be read.
    ``stamp`` (the data files' change marks) only keys the cache, so a monthly update shows up."""

    del stamp
    try:
        # the 신의료기술 고시 screen's own date shape
        from purchase_price.ui.medtech_notices_view import date_dots

        soon = medtech.ending_soon(medtech.load_catalog(), date.fromisoformat(today_iso), days=ENDING_SOON_DAYS)
        return len(soon), tuple((date_dots(card.item.end), card.item.title) for card in soon[:HOME_LINES])
    except Exception:
        return None


def _page_link(path: str, label: str, icon: str) -> None:
    """Link to a sibling page; when this file runs on its own (startup smoke) just say so."""

    try:
        st.page_link(path, label=label, icon=icon, width="stretch")
    except StreamlitPageNotFoundError:
        st.caption(f"{label} (홈 화면에서 열 수 있습니다)")


def _open_price_page(query: str, *, quote_text: str = "", period_label: str = "") -> None:
    """Leave for the 가격 조사 page on ``query``. The quote and period wait in the session (not the address)."""

    target = recent_reviews.stage_open(st.session_state, query, quote_text=quote_text, period_label=period_label)
    st.switch_page(PRICE_PAGE, query_params={"q": target})


def _news_cell() -> BoardCell:
    news_store = _news_store()
    if news_store is not None:
        # Auto-collected list (H1): the same 주요 이슈 the 병원 뉴스 page shows at the top.
        overview = _load_news_overview(news_store.describe())
        if overview is None:
            return BoardCell(
                "병원 뉴스",
                "확인 안 됨",
                "최근 3일 주요 이슈",
                note="자동 수집 자료를 불러오지 못했습니다. 병원 뉴스 화면에서 다시 확인해 주세요.",
            )
        if overview == ():
            return BoardCell(
                "병원 뉴스",
                "0건",
                "최근 3일 주요 이슈",
                note="아직 자동 수집 자료가 없습니다. 다음 자동 확인 뒤 표시됩니다.",
            )
        issue_count, today_count, last_checked, top = overview
        widest = max((count for _, count in top), default=0) or 1
        return BoardCell(
            "병원 뉴스",
            f"{issue_count}건",
            "최근 3일 주요 이슈",
            # 기사 제목은 원문 그대로(네이버 검색 이용약관). 긴 제목은 CSS 말줄임만 쓴다.
            body_html=rank_html([RankRow(title, count / widest * 100, f"{count}곳") for title, count in top]),
            note=f"기사 2건 이상 묶인 이슈 · 오늘 기사 {today_count}건 · 자동 확인 {seoul_time_text(last_checked)}",
        )
    # No stored list (no R2 and no local file): fall back to what this session checked by hand.
    radar_state = st.session_state.get(NEWS_STATE_KEY)
    if not isinstance(radar_state, NewsRadarState):
        radar_state = NewsRadarState()
    if radar_state.last_scan_at is None:
        news_sub = (
            "이 세션에서 아직 기사를 확인하지 않았습니다."
            if get_settings().naver_configured
            else "뉴스 검색 연결 설정이 아직 없습니다."
        )
    else:
        news_sub = f"마지막 확인 {seoul_time_text(radar_state.last_scan_at)}"
    return BoardCell("병원 뉴스", f"{summarize(radar_state.entries.values()).unread}건", "새 관심기사", note=news_sub)


def _medtech_cell(today: date) -> BoardCell:
    ending = _load_medtech_ending(medtech_map.data_stamp(medtech.DEFAULT_DATA_DIR), today.isoformat())
    if ending is None:
        return BoardCell(
            "신의료기술 고시",
            "확인 안 됨",
            note="고시 자료를 읽지 못했습니다. 신의료기술 고시 화면에서 다시 확인해 주세요.",
        )
    count, first = ending
    if not count:
        return BoardCell(
            "신의료기술 고시", "0건", "곧 끝나는 기술 없음", note=f"{ENDING_SOON_DAYS}일 안에 고시 기간이 끝나는 기술이 없습니다."
        )
    return BoardCell(
        "신의료기술 고시",
        f"{count}건",
        "곧 끝나는 기술",
        body_html='<ul class="pc-list">'
        + "".join(f"<li><b>{esc(end)}</b><span>{esc(title)}</span></li>" for end, title in first)
        + "</ul>",
        note=f"{ENDING_SOON_DAYS}일 안에 고시 기간이 끝나는 순서",
    )


def _management_cell() -> BoardCell:
    latest = _latest_briefing()
    if latest is None:
        return BoardCell("병원 경영 비교", "자료 없음", note="회계공시 자료가 아직 올라와 있지 않습니다.")
    target_name, fiscal_year, peer_count, line = latest
    return BoardCell(
        "병원 경영 비교",
        f"{fiscal_year}년 공시 기준",
        f"{target_name} 브리핑",
        note=f"{PEER_GROUP_LABELS.get(BRIEFING_PEER_KIND, BRIEFING_PEER_KIND)} {peer_count}곳 · {line}",
    )


def _render_start_box() -> None:
    """머리글 바로 아래 한 상자: 가격 조사 시작(왼쪽)과 견적서 올리기(오른쪽)."""

    with theme.sheet("home_start"):
        with st.container():
            st.markdown('<div class="pc-home-h">가격 조사</div>', unsafe_allow_html=True)
            with st.form("today_price_search", border=False):
                query_col, quote_col, go_col = st.columns([6, 2.2, 1.2], gap="small", vertical_alignment="bottom")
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
        note_col, upload_col = st.columns([8.2, 1.2], gap="small", vertical_alignment="center")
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
    """참고 소식: 칸마다 제목 · 큰 글자 · 한 줄 설명. 그 화면으로 가는 링크는 칸 바로 아래(HTML 링크는 세션을 지운다)."""

    st.markdown('<div class="pc-home-sec">참고 소식</div>', unsafe_allow_html=True)
    cells = [(_news_cell(), "pages/20_병원_News_Radar.py", "병원 뉴스 열기", ":material/newspaper:")]
    if medtech_map.enabled():
        cells.append((_medtech_cell(today), "pages/23_의료기술_지도.py", "신의료기술 고시 열기", ":material/science:"))
    cells.append((_management_cell(), "pages/21_병원_경영_Benchmark.py", "병원 경영 비교 열기", ":material/bar_chart:"))
    board = board_html([cell for cell, *_ in cells])
    st.markdown(board if len(cells) == 3 else f'<div class="pc-home-ref-2">{board}</div>', unsafe_allow_html=True)
    for column, (_, path, label, icon) in zip(st.columns(len(cells)), cells, strict=True):
        with column:
            _page_link(path, label, icon)


st.markdown(HOME_CSS, unsafe_allow_html=True)
_today = medtech_map.today_kst()
st.markdown(
    f'<div class="pc-home-head">{page_header_html(APP_NAME)}<div class="pc-home-date">{esc(today_text(_today))}</div></div>',
    unsafe_allow_html=True,
)
_render_start_box()
_render_recent()
_render_reference(_today)
st.caption(
    "자료 안내 · 병원 뉴스는 자동 수집한 목록, 신의료기술 고시와 병원 경영 비교는 저장소에 담은 공개 자료입니다. "
    "최근 검토는 이 브라우저 창에만 남습니다."
)
