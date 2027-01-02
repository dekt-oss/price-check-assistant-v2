"""병원 News Radar.

NAVER 뉴스 검색 결과는 '새 기사가 있는지'를 확인하고 제목·시간·링크를 그대로 보여 주는 데만 쓴다.
검색 결과를 AI 요약·분석에 넘기지 않는다 (2026-09-07 네이버 검색 API 이용약관).

Phase 2: a GitHub Actions job collects every 30 minutes into R2 (news/v1/index.json.gz) and this
page reads it (cached 5 minutes). NEWS_RADAR_INDEX_PATH points the page at a local file instead.
Reading statuses are kept in the visitor's browser for 30 days (ui.news_marks). Without R2 or a local file the page behaves as in Phase 1.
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
from purchase_price.ui import news_board, news_marks, theme
from purchase_price.ui.runtime_secrets import hydrate_streamlit_runtime_secrets

hydrate_streamlit_runtime_secrets()


def _reload_retained_modules() -> None:
    """Streamlit Cloud keeps imported modules across a redeploy; reload the news services when the
    retained copy predates title relevance (2026-10-09) so the page never runs on an old object."""

    import importlib
    import sys

    if getattr(radar, "MODULES_REVISION", "") == "2027-01-03-busanpaik-first":
        return
    for name in (
        "purchase_price.clients.naver_news",
        "purchase_price.services.news_radar",
        "purchase_price.services.news_radar_index",
        "purchase_price.services.news_alerts",
        "purchase_price.ui.news_board",
    ):
        module = sys.modules.get(name)
        if module is not None:
            importlib.reload(module)


_reload_retained_modules()

NEWS_PAGE_REVISION = "2027-01-03-busanpaik-first"
NEWS_STATE_KEY = "news_radar_state"
GROUP_TOGGLE_PREFIX = "news_radar_group::"
TOPIC_KEY = "news_radar_topic"
QUERY_KEY = "news_radar_query"
BODY_ONLY_KEY = "news_radar_body_only"
VIEW_KEY = "news_radar_view"  # (주제, 찾는 말): 바뀌면 처음 30건으로
PAGE_SIZE_KEY = "news_radar_page_size"
HOME_VIEW = "한눈에"
STARRED_VIEW = "담은 기사"
TOPIC_NAMES = tuple(topic for topic, _ in radar.TOPIC_GROUPS)
BOX_SIZE = 5
PAGE_SIZE = 30
SESSION_STATUSES_KEY = "news_radar_session_statuses"
CLICKED_STATUSES_KEY = "news_radar_clicked_statuses"  # 직접 누른 것만 브라우저에 쓴다(불러온 값은 안 쓴다)
MARKS_READY_KEY = "news_marks_ready"  # 브라우저 값을 받은 뒤에만 브라우저에 쓴다
INDEX_CACHE_SECONDS = 300
SCAN_COOLDOWN = timedelta(minutes=5)
STALE_AFTER = timedelta(hours=10)  # 2-hour runs, paused 00:00~06:00 KST (8 h gap)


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


def _session_statuses() -> dict[str, str]:
    return st.session_state.setdefault(SESSION_STATUSES_KEY, {})


def _group_enabled(group: radar.KeywordGroup) -> bool:
    return bool(st.session_state.get(GROUP_TOGGLE_PREFIX + group.key, group.enabled))


def _toggle_star(entry_id: str) -> None:
    current = _state().entries[entry_id].status
    status = radar.STATUS_NEW if current == radar.STATUS_IMPORTANT else radar.STATUS_IMPORTANT
    _state().set_status(entry_id, status)
    _session_statuses()[entry_id] = status
    st.session_state.setdefault(CLICKED_STATUSES_KEY, {})[entry_id] = status


def _open_topic(topic: str) -> None:
    st.session_state[TOPIC_KEY] = topic


def _load_marks() -> None:
    """브라우저에 남은 표시를 가져온다. 이번 세션에서 이미 고른 것은 그대로 둔다."""

    chosen = _session_statuses()
    for entry_id, status in news_marks.loaded().items():
        if entry_id not in chosen:
            chosen[entry_id] = status
    st.session_state[MARKS_READY_KEY] = True


groups = radar.load_keyword_groups()
state = _state()
credentials = _naver_credentials()
store = _store()
stored_index, index_failed = _load_index(store.describe()) if store is not None else (None, False)
nri.seed_state(state, stored_index, _session_statuses())

subscriber_store = _subscriber_store()
_handle_subscription_links(subscriber_store)

# 「새 기사 확인」과 확인 시각은 제목 오른쪽.
title_col, action_col = st.columns([2.4, 3], vertical_alignment="top")
title_col.markdown(theme.page_header_html("병원 뉴스"), unsafe_allow_html=True)

enabled_overrides = {group.key: _group_enabled(group) for group in groups}
keywords = radar.active_keywords(groups, enabled_overrides)
active_groups = [group.name for group in groups if enabled_overrides[group.key]]
last_run = stored_index.last_run if stored_index is not None else None
checked = [
    radar.to_seoul(value)
    for value in (last_run.finished_at if last_run is not None else None, state.last_scan_at)
    if value is not None
]
last_checked_text = radar.seoul_time_text(max(checked)) if checked else "확인 전"

with action_col, st.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center"):
    st.caption(f"마지막 확인 {last_checked_text}", width="content")
    if credentials is None:
        st.button("새 기사 확인", type="primary", disabled=True)
        run_scan = False
    else:
        run_scan = st.button("새 기사 확인", disabled=not keywords)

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

# 자동 수집 실패·멈춤 경고는 접기 밖에서 보인다.
if store is not None:
    if index_failed:
        st.warning("자동으로 모아 둔 기사를 불러오지 못했습니다. 잠시 뒤 다시 열거나 새 기사 확인 버튼을 눌러 주세요.")
    elif last_run is not None and datetime.now(UTC) - last_run.finished_at > STALE_AFTER:
        st.warning(f"자동 확인이 {int(STALE_AFTER.total_seconds() // 3600)}시간 넘게 멈춰 있습니다. 새 기사 확인 버튼으로 직접 확인할 수 있습니다.")
    if not index_failed and last_run is not None and last_run.failed_keywords:
        st.warning("자동 확인에서 확인 못 한 키워드: " + ", ".join(last_run.failed_keywords))

failed_logs = [log for log in state.logs if not log.ok and log.scanned_at == state.last_scan_at]
if failed_logs:
    st.warning(
        "일부 키워드는 확인하지 못했습니다. 확인된 기사만 표시합니다: "
        + ", ".join(log.keyword for log in failed_logs)
    )

# 찾는 말과 「키워드 없는 결과도 보기」는 아래에서 그리는 부품이라 세션 값을 먼저 읽는다.
query = str(st.session_state.get(QUERY_KEY, "")).strip()
show_body_only = bool(st.session_state.get(BODY_ONLY_KEY, False))
needle = "".join(query.split()).casefold()


def _found(entry: radar.NewsEntry) -> bool:
    return not needle or any(needle in "".join(text.split()).casefold() for text in (entry.title, radar.press_name(entry.source_domain), entry.source_domain))


# 예전에 저장된 읽음·관심없음 값 때문에 기사가 사라지지 않게 모두 담는다.
ranked = radar.rank_entries(state.entries.values(), keywords, include_ignored=True)
keyword_of = {keyword.text: keyword for keyword in keywords}
topic_by_id = {r.entry.article_id: radar.topic_of(keyword_of[text] for text in r.matched_keywords) for r in ranked}
shown = [r for r in ranked if (r.relevant or show_body_only) and _found(r.entry)]
starred = [r for r in ranked if r.entry.status == radar.STATUS_IMPORTANT and _found(r.entry)]
topic_names = (*TOPIC_NAMES, radar.OTHER_TOPIC) if show_body_only else TOPIC_NAMES
by_topic = {topic: [r for r in shown if topic_by_id[r.entry.article_id] == topic] for topic in topic_names}
options = (HOME_VIEW, *topic_names, STARRED_VIEW)
if st.session_state.get(TOPIC_KEY) not in options:  # 처음, 선택을 푼 때, 「기타」가 사라진 때
    st.session_state[TOPIC_KEY] = HOME_VIEW


def _option_text(option: str) -> str:
    if option == HOME_VIEW:
        return option
    if option == STARRED_VIEW:
        return f"★ {option} {len(starred)}"
    return f"{option} {len(by_topic[option])}"


pick_col, search_col = st.columns([3, 1], vertical_alignment="center")
picked = pick_col.pills("주제", options, key=TOPIC_KEY, format_func=_option_text, label_visibility="collapsed")
search_col.text_input("찾기", key=QUERY_KEY, placeholder="기사 제목·언론사", label_visibility="collapsed")
view = picked or HOME_VIEW
if st.session_state.get(VIEW_KEY) != (view, query):
    st.session_state[VIEW_KEY] = (view, query)
    st.session_state[PAGE_SIZE_KEY] = PAGE_SIZE

today = datetime.now(radar.SEOUL).date()


def _row_html(item: radar.RankedEntry, *, topic: bool = False, compact: bool = False) -> str:
    return news_board.article_row_html(
        item.entry,
        today=today,
        topic=topic_by_id[item.entry.article_id] if topic else None,
        unmatched=not item.relevant,
        compact=compact,
    )


def _topic_box(topic: str) -> None:
    items = by_topic[topic]
    with theme.sheet(f"news_box_{TOPIC_NAMES.index(topic)}"):
        rows = "".join(_row_html(item, compact=True) for item in items[:BOX_SIZE])
        st.markdown(
            theme.section_title_html(topic) + (f'<div class="nb-list">{rows}</div>' if rows else ""),
            unsafe_allow_html=True,
        )
        if items:
            st.button(f"{len(items)}건 모두 보기", key=f"news_radar_all_{topic}", on_click=_open_topic, args=(topic,))
        else:
            st.write("최근 3주 기사가 없습니다.")


st.markdown(news_board.NEWS_LIST_CSS, unsafe_allow_html=True)
if not keywords:
    st.info("활성화된 관심 키워드가 없습니다. 키워드·수집 설정에서 한 개 이상 켜 주세요.")
if not state.entries:
    st.write("아직 확인된 기사가 없습니다. 뉴스 검색 연결 뒤 새 기사 확인을 누르거나 다음 자동 확인을 기다려 주세요.")

if view == HOME_VIEW and not needle:
    _topic_box(TOPIC_NAMES[0])
    for left in range(1, len(TOPIC_NAMES), 2):
        pair = TOPIC_NAMES[left : left + 2]
        if len(pair) == 1:  # 홀수로 남는 마지막 상자는 전체 폭
            _topic_box(pair[0])
            continue
        for column, topic in zip(st.columns(2), pair, strict=True):
            with column:
                _topic_box(topic)
else:
    items = shown if view == HOME_VIEW else starred if view == STARRED_VIEW else by_topic[view]
    mixed = view in (HOME_VIEW, STARRED_VIEW)
    page_size = st.session_state[PAGE_SIZE_KEY]
    with theme.sheet("news_list"):
        if not items:
            if needle:
                st.write("선택한 조건에 맞는 기사가 없습니다. 찾는 말을 확인해 주세요.")
            else:
                st.write("담은 기사가 없습니다." if view == STARRED_VIEW else "최근 3주 기사가 없습니다.")
        for index, item in enumerate(items[:page_size]):
            with st.container(key=f"news_row_{index}", horizontal=True, vertical_alignment="center"):
                st.markdown(_row_html(item, topic=mixed), unsafe_allow_html=True)
                on = item.entry.status == radar.STATUS_IMPORTANT
                st.button(
                    "★" if on else "☆",
                    key=f"news_star_{item.entry.article_id}",
                    type="tertiary",
                    help="담기 취소" if on else "담아 두기",
                    on_click=_toggle_star,
                    args=(item.entry.article_id,),
                )
    if len(items) > page_size:
        st.button(
            f"{PAGE_SIZE}건 더 보기",
            on_click=lambda: st.session_state.update({PAGE_SIZE_KEY: page_size + PAGE_SIZE}),
        )

with st.expander("키워드·수집 설정", expanded=False):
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
    st.checkbox(
        "제목에 키워드가 없는 검색 결과도 보기",
        key=BODY_ONLY_KEY,
        help="검색 결과에는 포함됐지만 제목이 관심 키워드 조건과 맞지 않는 기사입니다. 기본으로 숨깁니다.",
    )
    st.caption("별표는 이 브라우저에만 30일 동안 저장됩니다. 기사는 3주까지만 보관됩니다.")
    st.caption("네이버 뉴스 검색 결과를 나온 시간 순서대로 보여 줍니다.")

if subscriber_store is not None:
    with st.expander("이메일 알림 받기", expanded=False):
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

# 맨 끝에서 조건 없이 단다. 브라우저 값을 받기 전에는 None 을 보내 덮어쓰지 않는다.
news_marks.sync(st.session_state.get(CLICKED_STATUSES_KEY, {}) if st.session_state.get(MARKS_READY_KEY) else None, _load_marks)
