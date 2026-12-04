"""주요장비 레이더 (plan 2026-12-03 R2): 대학병원 사전규격·입찰·낙찰 feed from the R2 snapshot the daily
Equipment Radar Collect job publishes. Read-only; no 외부 AI, no price judgement."""

from __future__ import annotations

import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import streamlit as st

from purchase_price.config import get_settings
from purchase_price.services import equipment_radar as radar
from purchase_price.ui import equipment_radar as view
from purchase_price.ui.runtime_secrets import hydrate_streamlit_runtime_secrets

hydrate_streamlit_runtime_secrets()
_CACHE_DIR = Path(tempfile.gettempdir()) / "price-check-equipment-radar"


@st.cache_data(ttl=600, show_spinner="레이더 자료를 불러오는 중…")
def _load() -> tuple[list[dict], dict[str, str]] | None:
    found = radar.download_current(get_settings(), _CACHE_DIR)
    if found is None:
        return None
    rows, meta = radar.read_sqlite(found[0])
    return rows, meta


st.title("주요장비 레이더")
st.caption(view.CAPTION)

if not view.enabled():
    st.info("주요장비 레이더가 꺼져 있습니다.")
    st.stop()

try:
    loaded = _load()
except Exception as exc:  # R2 missing or unreadable: say so, never break other pages
    st.warning(f"레이더 자료를 불러오지 못했습니다 ({type(exc).__name__}). 잠시 뒤 다시 열어 주세요.")
    st.stop()
if loaded is None:
    st.info("레이더 자료를 준비하는 중입니다. 첫 수집이 끝나면 여기에 공고가 보입니다.")
    st.stop()

rows, meta = loaded
today = datetime.now(ZoneInfo("Asia/Seoul")).date()
st.caption(f"자료 기준일 {meta.get('data_as_of', '미확인')} · 공고 {len(rows):,}건")

left, middle, right = st.columns([2, 2, 1])
categories = left.multiselect(
    "구분", list(view.CATEGORY_LABELS), default=["equipment"], format_func=view.CATEGORY_LABELS.get
)
kinds = middle.multiselect("단계", list(view.KIND_LABELS), default=list(view.KIND_LABELS), format_func=view.KIND_LABELS.get)
period = right.selectbox("기간", (30, 90, 180, 0), format_func=lambda d: f"최근 {d}일" if d else "전체")
institutions = st.multiselect("기관", sorted({r["institution"] for r in rows}), placeholder="전체 기관")
text = st.text_input("공고명·세부품명 검색", placeholder="예: 초음파, MRI, 인공호흡기")

soon = view.closing_soon(view.filter_rows(rows, categories=categories, kinds=['prespec'], institutions=institutions, text=text), today=today)
if soon:
    with st.container(border=True):
        st.markdown(f"**사전규격 의견 마감 임박 (7일 이내) · {len(soon)}건**")
        st.dataframe(
            view.table_rows(soon),
            hide_index=True,
            column_config={"규격서": st.column_config.LinkColumn("규격서", display_text="열기")},
        )

shown = view.filter_rows(
    rows,
    categories=categories,
    kinds=kinds,
    institutions=institutions,
    since=today - timedelta(days=period) if period else None,
    text=text,
)
st.markdown(f"**{len(shown):,}건**")
st.dataframe(
    view.table_rows(shown),
    hide_index=True,
    column_config={"규격서": st.column_config.LinkColumn("규격서", display_text="열기")},
)
