"""의료기술 지도: 고시에 실린 신의료기술을 분야나 검색으로 찾아 한 장으로 본다 (plan 2026-12-17 Run 2).

저장소 안의 data/medtech/ 만 읽는다. 스위치 PRICE_CHECK_MEDTECH_MAP 값이 0 이면 꺼지고(기본은 켬) 안내 글만 나온다.
화면은 주소로 나뉜다: ?tech= > ?q= > ?area= > 첫 화면. 화면 안 이동은 단추로 하고 다른 값은 비운다.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import streamlit as st

from purchase_price.services import medtech
from purchase_price.ui import medtech_map as view
from purchase_price.ui.runtime_secrets import hydrate_streamlit_runtime_secrets
from purchase_price.ui.theme import esc, metric_card_html, page_header_html

hydrate_streamlit_runtime_secrets()

if not view.enabled():
    st.info(view.OFF_TEXT)
    st.stop()


@st.cache_data(show_spinner=False)
def _load(
    data_dir: str, stamp: tuple[int | None, ...]
) -> tuple[tuple[medtech.TechCard, ...], dict[str, tuple[str, ...]]]:
    """stamp(세 파일의 수정 시각)는 캐시 열쇠다. 매달 바꾼 자료가 옛 값으로 남지 않는다."""
    path = Path(data_dir)
    cards = medtech.load_catalog(path)
    if not cards:
        raise medtech.MedtechDataError("고시 항목이 하나도 없습니다")
    return cards, medtech.load_synonyms(path)


def _go(**params: str) -> None:
    """주소를 params 하나로 바꾼다. 값이 없으면 첫 화면."""
    st.query_params.clear()
    st.query_params.update(params)


def _markdown(html_text: str) -> None:
    st.markdown(html_text, unsafe_allow_html=True)


def _section_title(text: str) -> None:
    _markdown(f'<div class="pc-section-title">{esc(text)}</div>')


def _back_button(key: str) -> None:
    st.button("← 지도로 돌아가기", key=key, on_click=_go)


def _search_box(current: str) -> None:
    with st.form("medtech-search"):
        text = st.text_input(
            "검색어",
            value=current,
            placeholder="AI, 기술, 제품, 업체 이름으로 찾기",
            label_visibility="collapsed",
        )
        submitted = st.form_submit_button("찾기")
    if submitted:
        _go(**({"q": text.strip()} if text.strip() else {}))
        st.rerun()


def _kind_filter() -> str | None:
    """종류 거르기. 「전체」는 None."""
    labels = {view.ALL_KINDS: None, **{label: key for key, label in medtech.KIND_LABELS.items()}}
    choice = st.radio("종류", list(labels), horizontal=True, key="medtech_kind")
    return labels[choice]


def _rows(entries: list[tuple[medtech.TechCard, str]], context: str, today: date) -> None:
    for card, matched_on in entries:
        with st.container(border=True):
            left, right = st.columns([6, 1])
            left.markdown(view.row_html(card, today, matched_on), unsafe_allow_html=True)
            right.button(
                "자세히 보기",
                key=f"open::{context}::{card.item.tech_id}",
                on_click=_go,
                kwargs={"tech": card.item.tech_id},
            )


def _plain(cards: list[medtech.TechCard]) -> list[tuple[medtech.TechCard, str]]:
    return [(card, "") for card in cards]


def _render_tech(cards: tuple[medtech.TechCard, ...], tech_id: str, today: date) -> None:
    card = next((c for c in cards if c.item.tech_id == tech_id), None)
    _back_button("back-top")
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
        button_col, note_col = st.columns([2, 3])
        if button_col.button("의료기기 화면에서 허가·회수 조회", key=f"handoff::{tech_id}::{index}"):
            view.stage_handoff(st.session_state, view.product_handoff(product))
            st.switch_page("pages/4_의료기기_조회.py")
        note_col.markdown(view.handoff_note_html(product), unsafe_allow_html=True)
    _markdown(view.card_period_html(card, today))
    _markdown(view.card_institution_html(card))
    _markdown(view.card_source_html(card))


def _render_search(
    cards: tuple[medtech.TechCard, ...],
    synonyms: dict[str, tuple[str, ...]],
    query: str,
    kind: str | None,
    today: date,
    as_of: date,
) -> None:
    _back_button("back-search")
    hits = view.filter_hits(medtech.search(cards, query, synonyms, today=today), kind)
    if hits:
        st.caption(f"'{query}' 검색 결과 {len(hits)}건")
        _rows([(hit.card, hit.matched_on) for hit in hits], "search", today)
    else:
        _markdown(view.not_found_html(query, as_of))
    _markdown(view.price_search_link_html(query))


def _render_area(visible: list[medtech.TechCard], area: str, today: date) -> None:
    _back_button("back-area")
    count = medtech.area_counts(visible, today)[area]
    _section_title(f"{medtech.AREA_LABELS[area]} · 고시 기간 중 {count}건")
    rows = view.area_cards(visible, area, today)
    if rows:
        _rows(_plain(rows), f"area-{area}", today)
    else:
        st.info("보여 드릴 기술이 아직 없습니다. 이름과 분야를 확인하는 중이거나 종류 거르기에 맞는 기술이 없습니다.")


def _unclassified_block(visible: list[medtech.TechCard], today: date) -> None:
    rows = view.unclassified(visible, today)
    if not rows:
        return
    title = f"{view.UNCLASSIFIED} ({len(rows)}건)"
    note = "이름과 분야를 아직 확인하지 못한 기술입니다. 고시 기술명 그대로 보여 드립니다."
    if len(rows) > 8:  # 길면 접어 둔다
        with st.expander(title):
            st.caption(note)
            _rows(_plain(rows), "unclassified", today)
    else:
        _section_title(title)
        st.caption(note)
        _rows(_plain(rows), "unclassified", today)


def _soon_blocks(visible: list[medtech.TechCard], today: date) -> None:
    for title, rows, context in (
        ("최근 시작된 기술", medtech.recently_started(visible, today), "recent"),
        ("곧 기간이 끝나는 기술", medtech.ending_soon(visible, today), "ending"),
    ):
        _section_title(title)
        if rows:
            _rows(_plain(list(rows)), context, today)
        else:
            st.caption("해당하는 기술이 없습니다.")


def _render_home(visible: list[medtech.TechCard], today: date, as_of: date) -> None:
    active = sum(1 for c in visible if medtech.period_status(c.item, today) == "active")
    _markdown(
        metric_card_html(
            "고시 기간 중인 기술", f"{active}건", f"{view.date_text(as_of)} 기준 · 고시에 실린 기술 기준"
        )
    )
    counts = medtech.area_counts(visible, today)
    confirmed = sum(counts.values()) > 0
    if confirmed:
        st.caption("분야별 고시 기간 중인 기술 수입니다. 두 분야에 걸친 기술은 양쪽에서 세므로 중복 포함입니다.")
        columns = st.columns(4)
        for index, area in enumerate(view.area_order(counts)):
            columns[index % 4].button(
                view.area_button_label(area, counts[area]),
                key=f"area::{area}",
                on_click=_go,
                kwargs={"area": area},
            )
        _unclassified_block(visible, today)
        _soon_blocks(visible, today)
    else:
        _markdown(view.confirming_html())
        _soon_blocks(visible, today)
        _unclassified_block(visible, today)


_markdown(page_header_html("의료기술 지도", "고시에 실린 신의료기술을 분야나 검색으로 찾아 한 장으로 봅니다.", "탐색"))

try:
    _data_dir = medtech.DEFAULT_DATA_DIR
    _cards, _synonyms = _load(str(_data_dir), view.data_stamp(_data_dir))
except Exception as exc:  # 자료가 없거나 깨짐: 0건으로 보이지 않게 오류로 멈춘다
    _markdown(view.load_error_html(type(exc).__name__))
    st.stop()

_today = view.today_kst()
_as_of = max(c.data_as_of for c in _cards)
_screen = view.screen_state({key: st.query_params.get(key, "") for key in ("tech", "q", "area")})

if _screen.kind == "tech":
    _render_tech(_cards, _screen.value, _today)
else:
    _search_box(_screen.value if _screen.kind == "search" else "")
    _kind = _kind_filter()
    _visible = view.filter_kind(_cards, _kind)
    if _screen.kind == "search":
        _render_search(_cards, _synonyms, _screen.value, _kind, _today, _as_of)
    elif _screen.kind == "area":
        _render_area(_visible, _screen.value, _today)
    else:
        _render_home(_visible, _today, _as_of)

_markdown(view.footer_html(_as_of))
