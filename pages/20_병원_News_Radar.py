"""병원 News Radar.

NAVER 뉴스 검색 결과는 '새 기사가 있는지'를 확인하고 제목·시간·링크를 그대로 보여 주는 데만 쓴다.
검색 결과를 AI 요약·분석에 넘기지 않는다 (2026-09-07 네이버 검색 API 이용약관).

Phase 2: a GitHub Actions job collects every 30 minutes into R2 (news/v1/index.json.gz) and this
page reads it (cached 5 minutes). NEWS_RADAR_INDEX_PATH points the page at a local file instead.
Reading statuses are saved to news/v1/status.json when the credentials allow writing; otherwise
they stay in this session. Without R2 or a local file the page behaves as in Phase 1.
"""

# ruff: noqa: E402  (imports follow the stale-theme refresh below)

from __future__ import annotations

import importlib
import os
import sys
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

# 재시작 없는 배포: 답 칸 부품(BoardCell·RankRow)이 없던 옛 ui.theme 이 남아 있으면 먼저 다시 읽는다.
_stale_theme = sys.modules.get("purchase_price.ui.theme")
if _stale_theme is not None and not hasattr(_stale_theme, "THEME_FILTER_BAR_V1"):
    try:
        importlib.invalidate_caches()
        importlib.reload(_stale_theme)
    except Exception:
        pass

from purchase_price.clients.naver_news import NaverNewsClient, NaverNewsClientError
from purchase_price.config import get_settings
from purchase_price.services import news_radar as radar
from purchase_price.services import news_radar_index as nri
from purchase_price.services import news_subscriptions as subs
from purchase_price.ui import news_board, theme
from purchase_price.ui.runtime_secrets import hydrate_streamlit_runtime_secrets

hydrate_streamlit_runtime_secrets()


def _reload_retained_modules() -> None:
    """Streamlit Cloud keeps imported modules across a redeploy; reload the news services when the
    retained copy predates title relevance (2026-10-09) so the page never runs on an old object."""

    import importlib
    import sys

    if getattr(radar, "MODULES_REVISION", "") == "2026-12-27-all-keywords":
        return
    for name in (
        "purchase_price.clients.naver_news",
        "purchase_price.services.news_radar",
        "purchase_price.services.news_radar_index",
        "purchase_price.services.news_alerts",
    ):
        module = sys.modules.get(name)
        if module is not None:
            importlib.reload(module)


_reload_retained_modules()

NEWS_PAGE_REVISION = "2026-12-27-all-keywords"
NEWS_STATE_KEY = "news_radar_state"
GROUP_TOGGLE_PREFIX = "news_radar_group::"
STATUS_WIDGET_PREFIX = "news_radar_status::"
STATUS_OPTIONS = tuple(radar.STATUS_LABELS)
PAGE_SIZE = 50
SESSION_STATUSES_KEY = "news_radar_session_statuses"
SAVED_STATUSES_KEY = "news_radar_saved_statuses"
STATUS_SESSION_ONLY_KEY = "news_radar_status_session_only"
INDEX_CACHE_SECONDS = 300
SCAN_COOLDOWN = timedelta(minutes=5)
STALE_AFTER = timedelta(hours=10)  # 2-hour runs, paused 00:00~06:00 KST (8 h gap)
SORT_EXPLANATIONS = {
    "중요도순": "중요도순: 제목에 키워드가 있는 기사, 우리병원·경쟁병원 기사, 의학·병원 전문지 기사를 앞에 둡니다.",
    "최신순": "최신순: 기사가 나온 시간이 최근인 것부터 보여 줍니다.",
}


def _secret(name: str) -> str | None:
    value = os.getenv(name)
    if value and value.strip():
        return value.strip()
    try:
        root: Mapping[str, object] = st.secrets
        candidate = root.get(name)
        if candidate is None:
            table = root.get("naver")
            if isinstance(table, Mapping):
                candidate = table.get(name.removeprefix("NAVER_").lower())
    except (FileNotFoundError, KeyError, StreamlitSecretNotFoundError):
        return None
    return str(candidate).strip() if candidate else None


SUBSCRIBER_ENV_NAMES = (
    "SUBSCRIBER_R2_BUCKET",
    "SUBSCRIBER_R2_ACCESS_KEY_ID",
    "SUBSCRIBER_R2_SECRET_ACCESS_KEY",
    "R2_ENDPOINT_URL",
    "R2_ACCOUNT_ID",
)


def _subscriber_store() -> subs.SubscriberStore | None:
    local = _secret("SUBSCRIBER_STORE_PATH")
    if local:
        return subs.LocalSubscriberStore(local)
    env = {name: value for name in SUBSCRIBER_ENV_NAMES if (value := _secret(name))}
    try:
        return subs.R2SubscriberStore.from_env(env)
    except Exception:  # noqa: BLE001 - a broken store must not break the news page
        return None


def _handle_subscription_links(store: subs.SubscriberStore | None) -> None:
    """``?confirm=`` and ``?unsubscribe=`` links from the emails.

    Opening a link only shows a button: mail scanners and link previews open links on their own.
    """

    params = st.query_params
    for name, label in (("confirm", "알림 받기 확인"), ("unsubscribe", "알림 그만 받기")):
        token = params.get(name)
        if not token:
            continue
        if store is None:
            st.warning("이메일 알림 저장소가 아직 연결되지 않아 처리하지 못했습니다. 관리자에게 알려 주세요.")
        elif not st.button(label, type="primary", key=f"news_subscription_{name}"):
            continue
        else:
            try:
                if name == "confirm":
                    person = subs.confirm(store, token)
                    chosen = ", ".join(subs.PREF_LABELS[p] for p in person.prefs)
                    st.success(f"{person.email} 주소로 알림을 보내 드립니다: {chosen}")
                else:
                    st.success(subs.unsubscribe(store, token))
            except subs.SubscriptionError as exc:
                st.warning(str(exc))
        del st.query_params[name]


@st.cache_resource
def _last_direct_scan() -> dict[str, datetime]:
    """Shared by every visitor (``state.last_scan_at`` is one session's only).

    shortcut: process memory, resets on restart; move to R2 if the app ever runs on several servers.
    """

    return {}


def _naver_credentials() -> tuple[str, str] | None:
    settings = get_settings()
    client_id = settings.naver_client_id or _secret("NAVER_CLIENT_ID")
    client_secret = settings.naver_client_secret or _secret("NAVER_CLIENT_SECRET")
    if client_id and client_secret:
        return client_id, client_secret
    return None


def _state() -> radar.NewsRadarState:
    state = st.session_state.get(NEWS_STATE_KEY)
    if not isinstance(state, radar.NewsRadarState):
        state = radar.NewsRadarState()
        st.session_state[NEWS_STATE_KEY] = state
    return state


def _store() -> nri.NewsRadarStore | None:
    try:
        return nri.resolve_store(get_settings())
    except Exception:  # broken settings must not take the page down
        return None


@st.cache_data(ttl=INDEX_CACHE_SECONDS, show_spinner=False)
def _load_index(source: str) -> tuple[nri.NewsRadarIndex | None, bool]:
    """(stored list or None, read failed). ``source`` only keys the cache."""

    del source
    store = _store()
    if store is None:
        return None, False
    try:
        return store.read_index(), False
    except Exception:
        return None, True


def _saved_statuses(store: nri.NewsRadarStore | None) -> dict[str, dict]:
    if SAVED_STATUSES_KEY not in st.session_state:
        loaded: dict[str, dict] = {}
        if store is not None:
            try:
                loaded = store.read_statuses()
            except Exception:
                loaded = {}
        st.session_state[SAVED_STATUSES_KEY] = loaded
    return st.session_state[SAVED_STATUSES_KEY]


def _session_statuses() -> dict[str, str]:
    return st.session_state.setdefault(SESSION_STATUSES_KEY, {})


def _save_status(entry_id: str, status: str) -> None:
    """Read-modify-write the small status object; any failure means statuses stay in this session."""

    store = _store()
    if store is None or st.session_state.get(STATUS_SESSION_ONLY_KEY):
        return
    index, _ = _load_index(store.describe())
    valid = {entry_id, *(index.items if index is not None else ())}
    now = datetime.now(UTC)
    try:
        statuses = nri.prune_statuses(store.read_statuses(), valid)
        nri.set_status(statuses, entry_id, status, now=now)
        store.write_statuses(statuses, now=now)
    except Exception:
        st.session_state[STATUS_SESSION_ONLY_KEY] = True
        return
    st.session_state[SAVED_STATUSES_KEY] = statuses


def _group_enabled(group: radar.KeywordGroup) -> bool:
    return bool(st.session_state.get(GROUP_TOGGLE_PREFIX + group.key, group.enabled))


def _apply_status(entry_id: str) -> None:
    status = st.session_state[STATUS_WIDGET_PREFIX + entry_id]
    _state().set_status(entry_id, status)
    _session_statuses()[entry_id] = status
    _save_status(entry_id, status)


def _time_text(value: datetime | None) -> str:
    return radar.seoul_time_text(value)


groups = radar.load_keyword_groups()
state = _state()
credentials = _naver_credentials()
store = _store()
stored_index, index_failed = _load_index(store.describe()) if store is not None else (None, False)
nri.seed_state(
    state, stored_index, _saved_statuses(store), session_statuses=_session_statuses()
)

subscriber_store = _subscriber_store()
_handle_subscription_links(subscriber_store)

# 「새 기사 확인」과 확인 시각은 제목 오른쪽이라, 칸을 먼저 잡고 키워드를 읽은 뒤 채운다.
title_col, action_col = st.columns([2.4, 3], vertical_alignment="top")
title_col.markdown(theme.page_header_html("병원 뉴스"), unsafe_allow_html=True)

# Counts cover articles whose title matches a keyword; other search results are not counted.
_all_keywords = [k for g in groups for k in g.keywords]
summary = radar.summarize(
    r.entry for r in radar.rank_entries(state.entries.values(), _all_keywords, include_ignored=True) if r.relevant
)
enabled_overrides = {group.key: _group_enabled(group) for group in groups}
keywords = radar.active_keywords(groups, enabled_overrides)
active_groups = [group.name for group in groups if enabled_overrides[group.key]]
last_run = stored_index.last_run if stored_index is not None else None
last_checked_at = last_run.finished_at if last_run is not None else state.last_scan_at
last_checked_text = _time_text(last_checked_at) if last_checked_at is not None else "확인 전"

active_group_keys = {group.key for group in groups if enabled_overrides[group.key]}
issues_available = bool(keywords) and not index_failed and stored_index is not None
recent_issues = (
    [
        issue
        for issue in radar.recent_news_issues(stored_index.issues, now=datetime.now(UTC))
        if active_group_keys.intersection(issue.group_keys)
    ]
    if issues_available
    else []
)
with action_col, st.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center"):
    if credentials is None:
        st.caption(f"현재 {len(keywords)}개 키워드 · 뉴스 검색 연결 후 직접 확인할 수 있습니다.", width="content")
        st.button("새 기사 확인", type="primary", disabled=True)
        run_scan = False
    else:
        st.caption(f"현재 {len(keywords)}개 키워드 확인 · 마지막 직접 확인 {_time_text(state.last_scan_at)}", width="content")
        run_scan = st.button("새 기사 확인", disabled=not keywords)

st.markdown(
    theme.board_html(
        news_board.board_cells(
            recent_issues if issues_available else None,
            stored_index.items if stored_index is not None else {},
            (r.entry for r in radar.rank_entries(state.entries.values(), _all_keywords, include_ignored=True) if r.relevant),
            unread=summary.unread,
            last_checked_text=last_checked_text,
            today=datetime.now(radar.SEOUL).date(),
            keywords=_all_keywords,
        )
    ),
    unsafe_allow_html=True,
)

if credentials is None:
    st.info(
        "뉴스 검색 연결 설정이 없습니다. NAVER API HUB에서 뉴스 검색 API를 켠 Application의 "
        "NAVER_CLIENT_ID 와 NAVER_CLIENT_SECRET 을 운영 설정에 넣으면 바로 새 기사 확인을 "
        "시작할 수 있습니다. 키워드 관리는 지금도 가능합니다."
    )
elif run_scan and (
    (last := _last_direct_scan().get("at")) is not None
    and (elapsed := datetime.now(UTC) - radar.to_seoul(last)) < SCAN_COOLDOWN
):
    st.info(f"{max(1, int(elapsed.total_seconds() // 60))}분 전에 확인했습니다. 잠시 뒤 다시 눌러 주세요.")
elif run_scan:
    _last_direct_scan()["at"] = datetime.now(UTC)  # before the call, so parallel clicks wait too
    client_id, client_secret = credentials
    settings = get_settings()
    with st.spinner("키워드별로 새 기사를 확인하는 중입니다."):
        try:
            with NaverNewsClient(
                client_id,
                client_secret,
                api_style=settings.naver_api_style,
                base_url=settings.naver_news_base_url,
                timeout_seconds=settings.naver_request_timeout_seconds,
            ) as client:
                new_count = radar.scan_keywords(
                    state,
                    keywords,
                    lambda text, display: client.search(text, display=display),
                )
        except NaverNewsClientError as exc:
            st.error(f"뉴스 검색에 실패했습니다: {exc}")
        else:
            latest_logs = [log for log in state.logs if log.scanned_at == state.last_scan_at]
            if latest_logs and all(not log.ok for log in latest_logs):
                st.warning("뉴스를 확인하지 못했습니다. 기존에 모은 기사는 그대로 표시합니다. 잠시 뒤 다시 확인해 주세요.")
            else:
                st.success(f"새 기사 {new_count}건을 찾았습니다.")
            st.rerun()

if subscriber_store is not None:
    st.caption("문자 알림 준비 중 · 이메일 알림은 화면 아래에서 신청할 수 있습니다.")

# 자동 수집 실패·멈춤 경고는 접기 밖에서 보인다.
if store is not None:
    if index_failed:
        st.warning("자동으로 모아 둔 기사를 불러오지 못했습니다. 잠시 뒤 다시 열거나 새 기사 확인 버튼을 눌러 주세요.")
    elif last_run is not None and datetime.now(UTC) - last_run.finished_at > STALE_AFTER:
        st.warning(f"자동 확인이 {int(STALE_AFTER.total_seconds() // 3600)}시간 넘게 멈춰 있습니다. 새 기사 확인 버튼으로 직접 확인할 수 있습니다.")
    if not index_failed and last_run is not None and last_run.failed_keywords:
        st.warning("자동 확인에서 확인 못 한 키워드: " + ", ".join(last_run.failed_keywords))

with theme.sheet("news_issues"):
    st.markdown(
        news_board.NEWS_LIST_CSS + theme.section_title_html("최근 3일 주요 이슈"), unsafe_allow_html=True
    )
    ISSUE_PREVIEW = 5
    show_all_issues = st.session_state.get("news_radar_show_all_issues", False)
    stored_issues = recent_issues if show_all_issues else recent_issues[:ISSUE_PREVIEW]
    if not keywords:
        st.info("활성화된 관심 키워드가 없습니다. 관심 키워드 설정에서 한 개 이상 켜 주세요.")
    elif index_failed:
        st.warning("주요 이슈를 불러오지 못했습니다. 잠시 뒤 다시 열거나 새 기사 확인 버튼을 눌러 주세요.")
    elif stored_index is None:
        st.info("아직 자동 수집 자료가 없습니다. 뉴스 검색을 연결하면 다음 자동 확인 뒤 주요 이슈가 표시됩니다.")
    elif not stored_issues:
        st.info("최근 3일에 묶어서 보여 줄 주요 이슈가 없습니다. 다음 자동 확인 뒤 다시 확인해 주세요.")
    else:
        st.markdown(
            news_board.issues_table_html(stored_issues, stored_index.items, _all_keywords),
            unsafe_allow_html=True,
        )
        if len(recent_issues) > ISSUE_PREVIEW and not show_all_issues:
            if st.button(f"나머지 이슈 {len(recent_issues) - ISSUE_PREVIEW}건 보기"):
                st.session_state["news_radar_show_all_issues"] = True
                st.rerun()

failed_logs = [log for log in state.logs if not log.ok and log.scanned_at == state.last_scan_at]
if failed_logs:
    st.warning(
        "일부 키워드는 확인하지 못했습니다. 확인된 기사만 표시합니다: "
        + ", ".join(log.keyword for log in failed_logs)
    )

keyword_col, filter_box = st.columns(2)
with keyword_col.expander("관심 키워드 설정", expanded=False):
    st.caption(
        f"관심 키워드 {len(keywords)}개"
        + (f" · 활성 그룹: {', '.join(active_groups)}" if active_groups else " · 활성 그룹 없음")
    )
    st.caption("그룹을 켜거나 끄면 이 화면에서 확인할 뉴스 범위가 바로 바뀝니다.")
    for group in groups:
        toggle_col, list_col = st.columns([1, 3])
        with toggle_col:
            st.toggle(group.name, value=group.enabled, key=GROUP_TOGGLE_PREFIX + group.key)
        with list_col:
            st.write(" · ".join(keyword.text for keyword in group.keywords))

with filter_box.expander("상세 필터", expanded=False):
    if store is not None:
        if not index_failed and last_run is None:
            st.caption("자동 수집 상태: 아직 자동으로 모은 기사가 없습니다. 첫 자동 확인이 끝나면 여기에 쌓입니다.")
        elif not index_failed:
            same_day = radar.to_seoul(last_run.finished_at).date() == radar.to_seoul(datetime.now(UTC)).date()
            last_text = radar.seoul_time_text(last_run.finished_at, "%H:%M" if same_day else "%m-%d %H:%M")
            status_text = (
                f"자동 수집 상태: 마지막 자동 확인 {last_text} · 키워드 {last_run.keyword_count}개 중 "
                f"{last_run.ok_count}개 확인 · 새 기사 {last_run.new_count}건 · 06~22시 2시간마다 자동 확인(밤 12시~아침 6시 쉼)"
            )
            st.caption(status_text)
        if st.session_state.get(STATUS_SESSION_ONLY_KEY):
            st.caption("읽음·중요 표시는 이 화면을 연 동안만 유지됩니다 (저장 권한이 없는 연결).")
        else:
            st.caption("읽음·중요 표시의 저장 연결 상태는 표시를 처음 바꿀 때 확인됩니다.")
    else:
        st.caption("읽음·중요 표시는 이 화면을 연 동안만 유지됩니다.")

    filter_col, sort_col = st.columns([2, 1])
    with filter_col:
        keyword_filter = st.multiselect(
            "키워드로 좁혀 보기", [keyword.text for keyword in keywords], placeholder="전체 키워드"
        )
    with sort_col:
        sort_mode = st.radio("정렬", ["중요도순", "최신순"], horizontal=True)
    body_col_opt, ignored_col = st.columns(2)
    with body_col_opt:
        show_body_only = st.checkbox(
            "제목에 키워드가 없는 검색 결과도 보기",
            value=False,
            help="검색 결과에는 포함됐지만 제목이 관심 키워드 조건과 맞지 않는 기사입니다. 기본으로 숨깁니다.",
        )
    with ignored_col:
        show_ignored = st.checkbox("관심없음으로 표시한 기사도 보기", value=False)

tiers = radar.load_source_tiers()
ranked = radar.rank_entries(state.entries.values(), keywords, tiers, include_ignored=show_ignored)
hidden_body_only = sum(1 for r in ranked if not r.relevant)
if not show_body_only:
    ranked = [r for r in ranked if r.relevant]
if keyword_filter:
    wanted = set(keyword_filter)
    ranked = [r for r in ranked if wanted & set(r.matched_keywords or r.entry.keywords)]
if sort_mode == "중요도순":
    ranked = radar.by_priority(ranked)
entries = [r.entry for r in ranked]
rank_by_id = {r.entry.article_id: r for r in ranked}

# Hundreds of cards make the page sluggish; show the first batch and let the reader extend it.
page_size = st.session_state.setdefault("news_radar_page_size", PAGE_SIZE)
visible_entries = entries[:page_size]

caption = SORT_EXPLANATIONS.get(sort_mode, "") + (
    f" 제목에 키워드가 없는 검색 결과 {hidden_body_only}건은 숨겼습니다." if not show_body_only and hidden_body_only else ""
)
if len(entries) > len(visible_entries):
    caption += f" {len(visible_entries)}건을 보여 줍니다 (전체 {len(entries)}건)."
with theme.sheet("news_list"):
    st.markdown(
        news_board.NEWS_LIST_CSS + theme.section_title_html("최신 기사"), unsafe_allow_html=True
    )
    st.caption(caption)
    if not entries:
        if state.entries:
            st.write("선택한 조건에 맞는 기사가 없습니다. 키워드 필터를 확인해 주세요.")
        else:
            st.write("아직 확인된 기사가 없습니다. 뉴스 검색 연결 뒤 새 기사 확인을 누르거나 다음 자동 확인을 기다려 주세요.")

    for entry in visible_entries:
        body_col, status_col = st.columns([6, 1.2])
        body_col.markdown(
            news_board.article_row_html(entry, rank_by_id.get(entry.article_id), keywords),
            unsafe_allow_html=True,
        )
        widget_key = STATUS_WIDGET_PREFIX + entry.article_id
        if widget_key not in st.session_state:
            st.session_state[widget_key] = entry.status
        status_col.selectbox(
            "상태",
            STATUS_OPTIONS,
            key=widget_key,
            format_func=lambda value: radar.STATUS_LABELS[value],
            on_change=_apply_status,
            args=(entry.article_id,),
            label_visibility="collapsed",
        )

if len(entries) > len(visible_entries):
    if st.button(f"기사 {PAGE_SIZE}건 더 보기"):
        st.session_state["news_radar_page_size"] = page_size + PAGE_SIZE
        st.rerun()

if subscriber_store is not None:
    st.divider()
    st.markdown(theme.section_title_html("이메일 알림"), unsafe_allow_html=True)
    st.caption(
        "우리병원 기사가 제목에 나오면 빠르게 알려 드리고, 매일 아침에는 병원 전체 동향을 모아 보냅니다."
    )
    with st.form("news_subscribe", clear_on_submit=True):
        email = st.text_input("이메일 주소", placeholder="name@example.com")
        want_immediate = st.checkbox(subs.PREF_LABELS[subs.PREF_IMMEDIATE], value=True)
        want_daily = st.checkbox(subs.PREF_LABELS[subs.PREF_DAILY], value=False)
        st.caption(
            "입력한 주소로 확인 메일을 먼저 보내고, 메일 속 링크를 열어 확인 단추를 눌러야 알림이 시작됩니다. 주소는 알림 발송에만 "
            "쓰고, 확인하지 않은 신청은 24시간 뒤, 수신 거부하면 즉시 지웁니다. 모든 알림 메일에 수신 거부 링크가 있습니다."
        )
        submitted = st.form_submit_button("알림 신청")
    if submitted:
        prefs = [p for p, on in ((subs.PREF_IMMEDIATE, want_immediate), (subs.PREF_DAILY, want_daily)) if on]
        try:
            subs.request_subscription(subscriber_store, email, prefs)
        except subs.SubscriptionError as exc:
            st.warning(str(exc))
        else:
            st.success("신청을 받았습니다. 확인 메일은 2시간마다 보냅니다(밤 10시 뒤 신청은 다음 날 아침 6시쯤). 메일 속 링크를 눌러 주세요.")
