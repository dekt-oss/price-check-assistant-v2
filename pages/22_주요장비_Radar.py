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
from purchase_price.services import equipment_trends as trends
from purchase_price.ui import equipment_radar as view
from purchase_price.ui.runtime_secrets import hydrate_streamlit_runtime_secrets

hydrate_streamlit_runtime_secrets()
_CACHE_DIR = Path(tempfile.gettempdir()) / "price-check-equipment-radar"


@st.cache_data(ttl=3600, max_entries=20, show_spinner="보관본을 불러오는 중…")
def _spec_file(key: str) -> bytes:
    return radar.load_spec_file(get_settings(), key)


@st.cache_data(ttl=600, show_spinner="레이더 자료를 불러오는 중…")
def _load() -> tuple[list[dict], dict[str, str]] | None:
    found = radar.download_current(get_settings(), _CACHE_DIR)
    if found is None:
        return None
    rows, meta = radar.read_sqlite(found[0])
    return rows, meta


st.title("주요장비 레이더")

if not view.enabled():
    st.info("주요장비 레이더가 꺼져 있습니다.")
    st.stop()


@st.cache_data(ttl=3600, show_spinner="도입 추세 자료를 불러오는 중…")
def _trends_path() -> str | None:
    path = trends.download_current(get_settings(), _CACHE_DIR)
    return str(path) if path else None


def _render_trends(path: Path) -> None:
    major_names = trends.majors(path)
    codes = list(major_names)
    left, right = st.columns([2, 2])
    major = left.selectbox("장비", codes, format_func=major_names.get, index=codes.index("B301") if "B301" in codes else 0)
    kinds = right.multiselect("요양기관 종별", view.TREND_KINDS, default=["상급종합병원", "종합병원"])
    minor_names = trends.minors(path, major)
    minor = st.selectbox("세분류(급)", ["전체", *minor_names]) if len(minor_names) > 1 else "전체"
    meta = trends.meta(path)
    years = [int(y) for y in meta.get("years", "").split(",") if y]
    table = trends.model_table(
        trends.rows_for(path, major), major_code=major, kinds=kinds, minor=None if minor == "전체" else minor, years=years
    )
    st.dataframe(table, hide_index=True)
    st.caption(view.trend_caption(meta))


feed_tab, trend_tab = st.tabs(["공고 피드", "도입 추세"])
with trend_tab:
    try:
        trends_path = _trends_path()
    except Exception as exc:  # optional tab: never breaks the feed
        trends_path = None
        st.warning(f"도입 추세 자료를 불러오지 못했습니다 ({type(exc).__name__}).")
    if trends_path is None:
        st.info("도입 추세 자료를 준비하는 중입니다.")
    else:
        try:
            _render_trends(Path(trends_path))
        except Exception as exc:  # broken cache or table: say so; the feed tab still renders
            st.warning(f"도입 추세 표를 만들지 못했습니다 ({type(exc).__name__}). 잠시 뒤 다시 열어 주세요.")


def _render_feed() -> None:
    st.caption(view.CAPTION)

    try:
        loaded = _load()
    except Exception as exc:  # R2 missing or unreadable: say so, never break other pages
        st.warning(f"레이더 자료를 불러오지 못했습니다 ({type(exc).__name__}). 잠시 뒤 다시 열어 주세요.")
        return
    if loaded is None:
        st.info("레이더 자료를 준비하는 중입니다. 첫 수집이 끝나면 여기에 공고가 보입니다.")
        return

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
    archived = view.archived_files(shown)
    if archived:
        with st.expander(f"보관된 규격서 내려받기 · {len(archived)}개"):
            label = st.selectbox("파일", [label for label, _ in archived], index=None, placeholder="파일을 고르세요")
            if label:
                file = dict(archived)[label]
                try:
                    data = _spec_file(file["key"])
                except Exception as exc:  # archived copy unreadable: the 나라장터 link above still works
                    st.warning(f"보관본을 불러오지 못했습니다 ({type(exc).__name__}). 표의 규격서 링크를 이용해 주세요.")
                else:
                    st.download_button("내려받기", data=data, file_name=file["name"], key="radar_spec_download")


with feed_tab:
    _render_feed()
