"""신의료기술 고시: 최근 시작한 신의료기술 기간 그림과 고시 목록 표를 한 화면에서 본다.

저장소 안의 data/medtech/ 만 읽는다. 스위치 PRICE_CHECK_MEDTECH_MAP 값이 0 이면 꺼지고(기본은 켬) 안내 글만 나온다.
첫 화면 위쪽은 최근 시작 12건 기간 그림(간트), 아래는 검색·접힌 조건·정렬·엑셀 받기·목록 표다(`?q=낱말` 로 들어오면 검색칸이 채워진다).
표의 「도입 병원」과 고시에 제품이 없는 기술의 업체·제품은 data/medtech/adopters.csv(언론 보도 조사, 줄마다 출처)에서 온다.
그림의 이름·막대나 표의 줄을 누르면 `?tech=` 주소의 상세 화면이 열리고, 「← 목록으로」로 돌아온다.
"""

from __future__ import annotations

import importlib
from datetime import date
from pathlib import Path

import streamlit as st

from purchase_price.services import medtech
from purchase_price.ui import medtech_map as view
from purchase_price.ui import medtech_notices_view as nv
from purchase_price.ui import theme
from purchase_price.ui.runtime_secrets import hydrate_streamlit_runtime_secrets
from purchase_price.ui.theme import page_header_html

if getattr(nv, "VIEW_VERSION", 0) < 14:  # 재시작 없이 배포되면 옛 모듈이 남는다: 새로 읽는다
    importlib.invalidate_caches()
    nv = importlib.reload(nv)
if not hasattr(view, "MEDTECH_MAP_DETAIL_V2"):
    importlib.invalidate_caches()
    view = importlib.reload(view)

hydrate_streamlit_runtime_secrets()

if not view.enabled():
    st.info(view.OFF_TEXT)
    st.stop()

_QUERY_KEY = "medtech_query"
_SORT_KEY = "medtech_sort"
_KEEP_KEY = "medtech_keep"
_PICK_VER_KEY = "medtech_pick_ver"
_STATE_KEYS = (_QUERY_KEY, _SORT_KEY, *(f"medtech_f_{key}" for key in nv.FILTER_KEYS))  # 상세에 다녀와도 남길 값


@st.cache_data(show_spinner=False)
def _load(
    data_dir: str,
    stamp: tuple[int | None, ...],
    makers_stamp: int | None,
    adopters_stamp: int | None,
    version: int,
) -> tuple[
    tuple[medtech.TechCard, ...],
    dict[str, tuple[str, ...]],
    dict[str, nv.Maker],
    dict[str, tuple[nv.Adopter, ...]],
    tuple[nv.NoticeMeta, ...],
    tuple[str, ...],
]:
    """stamp(세 파일)·makers_stamp·adopters_stamp 는 캐시 열쇠다. 매달 바꾼 자료가 옛 값으로 남지 않는다."""
    path = Path(data_dir)
    cards = medtech.load_catalog(path)
    if not cards:
        raise medtech.MedtechDataError("고시 항목이 하나도 없습니다")
    makers, warning = nv.load_makers_safe(path)  # makers.csv 만 깨졌으면 경고하고 계속(st.* 는 캐시 밖에서)
    adopters, adopters_warning = nv.load_adopters_safe(path)
    warnings = tuple(w for w in (warning, adopters_warning) if w)
    return cards, medtech.load_synonyms(path), makers, adopters, nv.load_notice_meta(path), warnings


def _go(**params: str) -> None:
    """주소를 params 하나로 바꾼다. 값이 없으면 첫 화면."""
    st.query_params.clear()
    st.query_params.update(params)


def _markdown(html_text: str) -> None:
    st.markdown(html_text, unsafe_allow_html=True)


def _bump_pick_version() -> None:
    """그림·표 위젯 key 의 번호를 올려, 돌아왔을 때 옛 선택 때문에 상세가 다시 열리지 않게 한다."""
    st.session_state[_PICK_VER_KEY] = int(st.session_state.get(_PICK_VER_KEY, 0)) + 1


def _open(tech_id: str) -> None:
    """상세를 열기 전에 검색어·체크·정렬 상태를 적어 둔다(상세 화면에서는 입력칸이 없어져 값이 사라진다)."""
    st.session_state[_KEEP_KEY] = {k: st.session_state[k] for k in _STATE_KEYS if k in st.session_state}
    _bump_pick_version()
    _go(tech=tech_id)


def _back() -> None:
    for key, value in st.session_state.pop(_KEEP_KEY, {}).items():
        st.session_state[key] = value
    st.session_state.setdefault(_QUERY_KEY, "")  # 적어 둔 것이 없어도 ?q= 가 다시 채우지 않게
    _bump_pick_version()
    _go()


def _reset(defaults: dict[str, list[str]]) -> None:
    """검색어를 비우고 체크·정렬을 처음 상태로."""
    st.session_state[_QUERY_KEY] = ""
    st.session_state[_SORT_KEY] = nv.DEFAULT_SORT
    for key, codes in defaults.items():
        st.session_state[f"medtech_f_{key}"] = list(codes)


def _render_tech(
    cards: tuple[medtech.TechCard, ...],
    tech_id: str,
    today: date,
    makers: dict[str, nv.Maker],
    adopters: dict[str, tuple[nv.Adopter, ...]],
) -> None:
    card = next((c for c in cards if c.item.tech_id == tech_id), None)
    st.button(nv.BACK_TEXT, key="back-top", on_click=_back)
    if card is None:
        _markdown(view.unknown_tech_html(tech_id))
        return
    _markdown(view.card_head_html(card))
    _markdown(nv.detail_summary_html(card, makers, today, adopters))
    _markdown(view.card_products_title_html())
    if not card.item.products:
        _markdown(view.no_product_html())
    for index, product in enumerate(card.item.products):
        _markdown(view.product_html(product))
        if maker := nv.maker_html(product, makers):
            _markdown(maker)
        if st.button("의료기기 화면에서 허가·회수 조회", key=f"handoff::{tech_id}::{index}"):
            view.stage_handoff(st.session_state, view.product_handoff(product))
            st.switch_page("pages/4_의료기기_조회.py")
    if any(not nv.maker_html(product, makers) for product in card.item.products):
        st.caption(nv.MAKER_MISSING_TEXT)
    _markdown(nv.adopters_html(tech_id, adopters))
    with st.expander(nv.NOTICE_ORIGINAL_TITLE):
        _markdown(view.card_use_html(card))
        _markdown(view.card_period_html(card, today))
        _markdown(view.card_institution_html(card))
        _markdown(view.card_source_html(card))


def _render_list(
    cards: tuple[medtech.TechCard, ...],
    synonyms: dict[str, tuple[str, ...]],
    makers: dict[str, nv.Maker],
    adopters: dict[str, tuple[nv.Adopter, ...]],
    metas: tuple[nv.NoticeMeta, ...],
    today: date,
) -> None:
    if _QUERY_KEY not in st.session_state:  # 주소로 바로 들어온 ?q=낱말 은 검색칸을 미리 채운다
        st.session_state[_QUERY_KEY] = (st.query_params.get("q", "") or "").strip()

    pick_ver = int(st.session_state.get(_PICK_VER_KEY, 0))
    chart = nv.timeline_chart(cards, makers, today, adopters)
    with theme.sheet("medtech_timeline"):
        _markdown(nv.timeline_header_html(cards, today))
        if chart is not None:
            chart_event = st.altair_chart(
                chart,
                width="stretch",
                on_select="rerun",
                key=f"medtech_timeline::{pick_ver}",
            )
            picked_tech = nv.selected_chart_tech_id(chart_event)
            if picked_tech:
                _open(picked_tech)
                st.rerun()

    bar = theme.filter_bar("medtech")
    query_col, sort_col, reset_col, download_col = bar.columns([3, 2, 1, 1], vertical_alignment="bottom")
    query = query_col.text_input(
        "검색어", key=_QUERY_KEY, placeholder=nv.SEARCH_PLACEHOLDER, label_visibility="collapsed"
    ).strip()

    groups = nv.filter_groups(cards, today)
    defaults = nv.default_selection(groups)
    selection: dict[str, list[str]] = {}
    with bar.expander(nv.FILTER_EXPANDER):
        plain = [group for group in groups if group.key != "area"]
        columns = dict(zip([group.key for group in plain], st.columns([1.15, 1.75, 1.15]), strict=True))
        for group in groups:
            key = f"medtech_f_{group.key}"
            st.session_state[key] = [c for c in st.session_state.get(key, defaults[group.key]) if c in group.codes]
            target = st.container() if group.key == "area" else columns[group.key]
            selection[group.key] = (
                target.pills(
                    group.title,
                    group.codes,
                    selection_mode="multi",
                    format_func=group.labels.__getitem__,
                    key=key,
                )
                or []
            )

    sort = sort_col.selectbox(
        nv.SORT_LABEL, list(nv.SORT_LABELS), format_func=nv.SORT_LABELS.__getitem__, key=_SORT_KEY
    )
    found = nv.search_cards(cards, query, synonyms, makers, today=today, adopters=adopters)
    rows = nv.select_rows(found, makers, today, groups, selection, sort, adopters)
    reset_col.button(nv.RESET_LABEL, key="medtech_reset", on_click=_reset, args=(defaults,))
    download_col.download_button(
        nv.DOWNLOAD_LABEL, data=nv.csv_bytes(rows), file_name=nv.DOWNLOAD_FILE_NAME, mime="text/csv"
    )
    with theme.sheet("medtech_table"):
        st.caption(nv.count_text(len(rows), len(cards), query))
        if rows:
            _render_table(rows, pick_ver)
        else:
            _markdown(nv.empty_html())
    if query:
        _markdown(view.price_search_link_html(query))

    with st.expander(nv.HELP_AND_SOURCE_TITLE):
        _markdown(nv.source_html(metas))
        _markdown(nv.track_help_html())


def _render_table(rows: list[nv.TableRow], pick_ver: int) -> None:
    frame = nv.table_frame(rows)
    event = st.dataframe(
        frame,
        hide_index=True,
        width="stretch",
        height=36 * (min(len(rows), 12) + 1) + 2,  # 열두 줄까지, 나머지는 표 안에서 내려 본다
        row_height=36,
        placeholder="—",
        on_select="rerun",
        selection_mode="single-row",
        key=f"medtech_table::{pick_ver}",
        column_config={
            "기술": st.column_config.TextColumn(width=280),
            "상태": st.column_config.TextColumn(width=62),
            "시작": st.column_config.TextColumn(width=92),
            "종료": st.column_config.TextColumn(width=92),
            "업체": st.column_config.TextColumn(width=130),
        },
    )
    picked_idx = nv.selected_table_row(event)
    if picked_idx is not None and 0 <= picked_idx < len(rows):
        _open(rows[picked_idx].tech_id)
        st.rerun()


_markdown(page_header_html(nv.TITLE))

try:
    _data_dir = medtech.DEFAULT_DATA_DIR
    _cards, _synonyms, _makers, _adopters, _metas, _warnings = _load(
        str(_data_dir),
        view.data_stamp(_data_dir),
        nv.makers_stamp(_data_dir),
        nv.adopters_stamp(_data_dir),
        nv.VIEW_VERSION,
    )
except Exception as exc:  # 자료가 없거나 깨짐: 0건으로 보이지 않게 오류로 멈춘다
    _markdown(view.load_error_html(type(exc).__name__))
    st.stop()

for _warning in _warnings:
    st.warning(_warning)

_today = view.today_kst()
_as_of = max(c.data_as_of for c in _cards)
_tech = (st.query_params.get("tech", "") or "").strip()

if _tech:
    _render_tech(_cards, _tech, _today, _makers, _adopters)
else:
    _render_list(_cards, _synonyms, _makers, _adopters, _metas, _today)

_markdown(view.footer_html(_as_of))
