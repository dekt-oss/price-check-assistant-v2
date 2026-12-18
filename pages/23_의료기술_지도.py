"""신의료기술 고시: 고시에 실린 최신 신의료기술과 해당 업체·제품을 표 한 장으로 본다 (plan 2026-12-17 Run 4).

저장소 안의 data/medtech/ 만 읽는다. 스위치 PRICE_CHECK_MEDTECH_MAP 값이 0 이면 꺼지고(기본은 켬) 안내 글만 나온다.
첫 화면은 표다(`?q=낱말` 로 들어오면 검색칸이 채워진다). 줄의 「›」를 누르면 `?tech=` 주소의 상세 화면이 열리고, 「← 목록으로」로 돌아온다.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import streamlit as st

from purchase_price.services import medtech
from purchase_price.ui import medtech_map as view
from purchase_price.ui import medtech_notices_view as nv
from purchase_price.ui.runtime_secrets import hydrate_streamlit_runtime_secrets
from purchase_price.ui.theme import page_header_html

hydrate_streamlit_runtime_secrets()

if not view.enabled():
    st.info(view.OFF_TEXT)
    st.stop()

_QUERY_KEY = "medtech_query"
_ENDED_KEY = "medtech_ended"
_KEEP_KEY = "medtech_keep"
_COLUMN_WIDTHS = [1.3, 4, 2.4, 3.2, 0.7]


@st.cache_data(show_spinner=False)
def _load(
    data_dir: str, stamp: tuple[int | None, ...], makers_stamp: int | None
) -> tuple[
    tuple[medtech.TechCard, ...],
    dict[str, tuple[str, ...]],
    dict[str, nv.Maker],
    tuple[nv.NoticeMeta, ...],
]:
    """stamp(세 파일)와 makers_stamp(makers.csv)는 캐시 열쇠다. 매달 바꾼 자료가 옛 값으로 남지 않는다."""
    path = Path(data_dir)
    cards = medtech.load_catalog(path)
    if not cards:
        raise medtech.MedtechDataError("고시 항목이 하나도 없습니다")
    return cards, medtech.load_synonyms(path), nv.load_makers(path), nv.load_notice_meta(path)


def _go(**params: str) -> None:
    """주소를 params 하나로 바꾼다. 값이 없으면 첫 화면."""
    st.query_params.clear()
    st.query_params.update(params)


def _markdown(html_text: str) -> None:
    st.markdown(html_text, unsafe_allow_html=True)


def _open(tech_id: str) -> None:
    """상세를 열기 전에 검색어와 체크 상태를 적어 둔다(상세 화면에서는 입력칸이 없어져 값이 사라진다)."""
    st.session_state[_KEEP_KEY] = (st.session_state.get(_QUERY_KEY, ""), bool(st.session_state.get(_ENDED_KEY)))
    _go(tech=tech_id)


def _back() -> None:
    query, ended = st.session_state.pop(_KEEP_KEY, ("", False))
    st.session_state[_QUERY_KEY] = query
    st.session_state[_ENDED_KEY] = ended
    _go()


def _render_tech(
    cards: tuple[medtech.TechCard, ...], tech_id: str, today: date, makers: dict[str, nv.Maker]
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
    _markdown(view.card_period_html(card, today))
    _markdown(view.card_institution_html(card))
    _markdown(view.card_source_html(card))


def _render_list(
    cards: tuple[medtech.TechCard, ...],
    synonyms: dict[str, tuple[str, ...]],
    makers: dict[str, nv.Maker],
    metas: tuple[nv.NoticeMeta, ...],
    today: date,
) -> None:
    _markdown(nv.source_html(metas))
    if _QUERY_KEY not in st.session_state:  # 주소로 바로 들어온 ?q=낱말 은 검색칸을 미리 채운다
        st.session_state[_QUERY_KEY] = (st.query_params.get("q", "") or "").strip()
    query = st.text_input(
        "검색어", key=_QUERY_KEY, placeholder=nv.SEARCH_PLACEHOLDER, label_visibility="collapsed"
    ).strip()
    left, right = st.columns([3, 2])
    include_ended = left.checkbox(nv.SHOW_ENDED_LABEL, key=_ENDED_KEY)
    found = nv.search_cards(cards, query, synonyms, makers, today=today)
    rows = nv.table_rows(found, makers, today, include_ended=include_ended)
    right.download_button(
        nv.DOWNLOAD_LABEL, data=nv.csv_bytes(rows), file_name=nv.DOWNLOAD_FILE_NAME, mime="text/csv"
    )
    st.caption(nv.count_text(rows, include_ended=include_ended, query=query))
    if rows:
        _render_table(rows)
    else:
        _markdown(nv.empty_html(query))
    if query:
        _markdown(view.price_search_link_html(query))


def _render_table(rows: list[nv.TableRow]) -> None:
    for column, title in zip(st.columns(_COLUMN_WIDTHS), (*nv.COLUMN_TITLES, "")):
        column.caption(title)
    for row in rows:
        cells = st.columns(_COLUMN_WIDTHS)
        cells[0].markdown(nv.start_cell_html(row), unsafe_allow_html=True)
        cells[1].markdown(nv.tech_cell_html(row), unsafe_allow_html=True)
        cells[2].markdown(nv.plain_cell_html(row.company), unsafe_allow_html=True)
        cells[3].markdown(nv.plain_cell_html(row.product), unsafe_allow_html=True)
        cells[4].button(nv.OPEN_BUTTON, key=f"open::list::{row.tech_id}", on_click=_open, args=(row.tech_id,))


_markdown(page_header_html(nv.TITLE, nv.SUBTITLE, nv.EYEBROW))

try:
    _data_dir = medtech.DEFAULT_DATA_DIR
    _cards, _synonyms, _makers, _metas = _load(
        str(_data_dir), view.data_stamp(_data_dir), nv.makers_stamp(_data_dir)
    )
except Exception as exc:  # 자료가 없거나 깨짐: 0건으로 보이지 않게 오류로 멈춘다
    _markdown(view.load_error_html(type(exc).__name__))
    st.stop()

_today = view.today_kst()
_as_of = max(c.data_as_of for c in _cards)
_tech = (st.query_params.get("tech", "") or "").strip()

if _tech:
    _render_tech(_cards, _tech, _today, _makers)
else:
    _render_list(_cards, _synonyms, _makers, _metas, _today)

_markdown(view.footer_html(_as_of))
