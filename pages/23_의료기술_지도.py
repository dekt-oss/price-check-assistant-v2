"""신의료기술 고시: 고시에 실린 최신 신의료기술과 해당 업체·제품을 표 한 장으로 본다 (plan 2026-12-17 Run 4·5).

저장소 안의 data/medtech/ 만 읽는다. 스위치 PRICE_CHECK_MEDTECH_MAP 값이 0 이면 꺼지고(기본은 켬) 안내 글만 나온다.
첫 화면은 표다(`?q=낱말` 로 들어오면 검색칸이 채워진다). 표 위에 두 제도 설명(접는 칸), 제도·종류·분야·기간 체크와 정렬이 있다.
표의 「도입 병원」과 고시에 제품이 없는 기술의 업체·제품은 data/medtech/adopters.csv(언론 보도 조사, 줄마다 출처)에서 온다. 줄의 「›」를 누르면 `?tech=` 주소의 상세 화면이 열리고, 「← 목록으로」로 돌아온다.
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

if getattr(nv, "VIEW_VERSION", 0) < 11:  # 재시작 없이 배포되면 옛 모듈이 남는다: 새로 읽는다
    importlib.invalidate_caches()
    nv = importlib.reload(nv)

hydrate_streamlit_runtime_secrets()

if not view.enabled():
    st.info(view.OFF_TEXT)
    st.stop()

_QUERY_KEY = "medtech_query"
_SORT_KEY = "medtech_sort"
_KEEP_KEY = "medtech_keep"
_STATE_KEYS = (_QUERY_KEY, _SORT_KEY, *(f"medtech_f_{key}" for key in nv.FILTER_KEYS))  # 상세에 다녀와도 남길 값
_COLUMN_WIDTHS = [1.2, 3.6, 2.2, 2.8, 2.0, 0.9]  # 마지막 칸이 좁으면 › 글자가 잘린다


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


def _open(tech_id: str) -> None:
    """상세를 열기 전에 검색어·체크·정렬 상태를 적어 둔다(상세 화면에서는 입력칸이 없어져 값이 사라진다)."""
    st.session_state[_KEEP_KEY] = {k: st.session_state[k] for k in _STATE_KEYS if k in st.session_state}
    _go(tech=tech_id)


def _back() -> None:
    for key, value in st.session_state.pop(_KEEP_KEY, {}).items():
        st.session_state[key] = value
    st.session_state.setdefault(_QUERY_KEY, "")  # 적어 둔 것이 없어도 ?q= 가 다시 채우지 않게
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
    _markdown(view.card_use_html(card))
    _markdown(view.card_products_title_html())
    if not card.item.products:
        _markdown(view.no_product_html())
    for index, product in enumerate(card.item.products):
        _markdown(view.product_html(product))
        _markdown(nv.maker_html(product, makers))
        button_col, note_col = st.columns([2, 3])
        if button_col.button("의료기기 화면에서 허가·회수 조회", key=f"handoff::{tech_id}::{index}"):
            view.stage_handoff(st.session_state, view.product_handoff(product))
            st.switch_page("pages/4_의료기기_조회.py")
        note_col.markdown(view.handoff_note_html(product), unsafe_allow_html=True)
    _markdown(nv.adopters_html(tech_id, adopters))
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
    _markdown(nv.source_html(metas))
    _markdown(theme.board_html(nv.answer_board_cells(cards, today)))
    with st.expander(nv.TRACK_HELP_TITLE):
        _markdown(nv.track_help_html())
    if _QUERY_KEY not in st.session_state:  # 주소로 바로 들어온 ?q=낱말 은 검색칸을 미리 채운다
        st.session_state[_QUERY_KEY] = (st.query_params.get("q", "") or "").strip()
    query = st.text_input(
        "검색어", key=_QUERY_KEY, placeholder=nv.SEARCH_PLACEHOLDER, label_visibility="collapsed"
    ).strip()

    groups = nv.filter_groups(cards, today)
    defaults = nv.default_selection(groups)
    selection: dict[str, list[str]] = {}
    with theme.sheet("medtech_filters"):
        plain = [group for group in groups if group.key != "area"]
        # 제도 · 종류 · 기간 · 정렬은 한 줄에, 항목이 많은 분야는 그 아래 접어 둔다.
        columns = dict(zip([group.key for group in plain], st.columns([1.15, 1.75, 1.15]), strict=True))
        area_col, sort_col = st.columns([3, 1], vertical_alignment="bottom")
        for group in groups:
            key = f"medtech_f_{group.key}"
            st.session_state[key] = [c for c in st.session_state.get(key, defaults[group.key]) if c in group.codes]
            with area_col.expander(nv.AREA_EXPANDER) if group.key == "area" else columns[group.key]:
                selection[group.key] = st.pills(
                    group.title, group.codes, selection_mode="multi", format_func=group.labels.__getitem__, key=key
                ) or []
        sort = sort_col.selectbox(
            nv.SORT_LABEL, list(nv.SORT_LABELS), format_func=nv.SORT_LABELS.__getitem__, key=_SORT_KEY
        )

    found = nv.search_cards(cards, query, synonyms, makers, today=today, adopters=adopters)
    rows = nv.select_rows(found, makers, today, groups, selection, sort, adopters)
    left, right = st.columns(2)
    left.button(nv.RESET_LABEL, key="medtech_reset", on_click=_reset, args=(defaults,))
    right.download_button(
        nv.DOWNLOAD_LABEL, data=nv.csv_bytes(rows), file_name=nv.DOWNLOAD_FILE_NAME, mime="text/csv"
    )
    st.caption(nv.count_text(len(rows), len(cards), query))
    if rows:
        _render_table(rows)
    else:
        _markdown(nv.empty_html(query))
    if query:
        _markdown(view.price_search_link_html(query))


def _render_table(rows: list[nv.TableRow]) -> None:
    _markdown(nv.table_head_html(_COLUMN_WIDTHS))
    for row in rows:
        cells = st.columns(_COLUMN_WIDTHS)
        cells[0].markdown(nv.start_cell_html(row), unsafe_allow_html=True)
        cells[1].markdown(nv.tech_cell_html(row), unsafe_allow_html=True)
        cells[2].markdown(nv.company_cell_html(row, nv.COLUMN_TITLES[2]), unsafe_allow_html=True)
        cells[3].markdown(nv.list_cell_html(row.product, row.product_list, nv.COLUMN_TITLES[3]), unsafe_allow_html=True)
        cells[4].markdown(nv.list_cell_html(row.hospitals, row.hospital_list, nv.COLUMN_TITLES[4]), unsafe_allow_html=True)
        cells[5].button(nv.OPEN_BUTTON, key=f"open::list::{row.tech_id}", on_click=_open, args=(row.tech_id,))


_markdown(page_header_html(nv.TITLE, nv.SUBTITLE, nv.EYEBROW))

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
