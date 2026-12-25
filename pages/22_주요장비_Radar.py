"""주요장비 레이더 (plan 2026-12-03 R2): 대학병원 사전규격·입찰·낙찰 feed from the R2 snapshot the daily
Equipment Radar Collect job publishes. Read-only; no 외부 AI, no price judgement."""

# ruff: noqa: E402  (imports follow the stale-module refresh below)
from __future__ import annotations

import importlib
import statistics
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import streamlit as st
from streamlit.errors import StreamlitPageNotFoundError

# 재시작 없는 배포: Home.py 가 옛 ui.equipment_radar 를 먼저 읽어 두므로, 표식이 없는 옛 모듈은 의존 순서대로 다시 읽는다.
_RUNTIME_MARKERS = (
    ("purchase_price.services.equipment_trends", "HOLDINGS_V1"),
    ("purchase_price.ui.model_links", "MODEL_LINKS_V1"),
    ("purchase_price.ui.equipment_radar", "with_bid_detail_names"),
)
for _name, _marker in _RUNTIME_MARKERS:
    _stale = sys.modules.get(_name)
    if _stale is not None and not hasattr(_stale, _marker):
        try:
            importlib.invalidate_caches()
            importlib.reload(_stale)
        except Exception:
            pass

from purchase_price.config import get_settings
from purchase_price.services import equipment_radar as radar
from purchase_price.services import equipment_trends as trends
from purchase_price.ui import equipment_radar as view
from purchase_price.ui import model_links, theme
from purchase_price.ui.runtime_secrets import hydrate_streamlit_runtime_secrets

hydrate_streamlit_runtime_secrets()
_CACHE_DIR = Path(tempfile.gettempdir()) / "price-check-equipment-radar"


@st.cache_data(ttl=600, show_spinner="공고 자료를 불러오는 중…")
def _load() -> tuple[list[dict], dict[str, str]] | None:
    found = radar.download_current(get_settings(), _CACHE_DIR)
    if found is None:
        return None
    rows, meta = radar.read_sqlite(found[0])
    return rows, meta


st.title(view.INSIGHT_TITLE)

if not view.enabled():
    st.info(f"{view.INSIGHT_TITLE}가 꺼져 있습니다.")
    st.stop()

for _column, (_path, _label) in zip(st.columns([1.6, 1.6, 4.4]), view.INSIGHT_TABS):
    try:
        _column.page_link(_path, label=_label)
    except StreamlitPageNotFoundError:  # 이 화면만 따로 실행될 때(시작 시험): 글자로만
        _column.caption(_label)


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
    st.dataframe(
        view.with_price_links(table),
        hide_index=True,
        column_config={
            model_links.LINK_COLUMN: st.column_config.LinkColumn(model_links.LINK_COLUMN, display_text=model_links.LINK_TEXT, width=110)
        },
    )
    st.caption(view.trend_caption(meta))


@st.cache_data(ttl=3600, show_spinner=False)
def _holding_institutions(path: str) -> list[dict]:
    return trends.holding_institutions(Path(path))


@st.cache_data(ttl=3600, show_spinner=False)
def _holding_rows(path: str, kind: str) -> list[dict]:
    return trends.holding_rows(Path(path), kind)


def _render_holdings(path: Path) -> None:
    institutions = _holding_institutions(str(path))
    if not institutions:  # holdings 표가 없는 옛 스냅샷
        st.info("병원별 보유 자료가 아직 없습니다. 새 도입 추세 자료를 올리면 보입니다.")
        return
    left, right = st.columns([4, 1.5])
    pick = left.selectbox(
        "병원",
        institutions,
        index=None,
        format_func=lambda i: f"{i['inst']} ({i['kind']} · {i['sido']} {i['sigungu']})",
        placeholder="병원 이름을 입력해 고르세요 (상급종합·종합·병원)",
    )
    same_sido = right.checkbox("같은 시도만 비교")
    if pick is None:
        return
    table, peers = trends.compare_holdings(_holding_rows(str(path), pick["kind"]), pick["inst_id"], same_sido=same_sido)
    beds = f"병상 {pick['beds']:,}개" if pick["beds"] else "병상 수 미확인"
    st.markdown(f"**{pick['inst']}** · {beds} · 비교 병원 {peers:,}곳 ({pick['kind']}{' · ' + pick['sido'] if same_sido else ''})")
    if not peers:
        st.info("견줄 병원이 없습니다. 「같은 시도만 비교」를 끄면 전국의 같은 종별 병원과 견줍니다.")
    st.dataframe(table, hide_index=True)
    st.caption(view.holdings_caption(trends.meta(path)))


feed_tab, trend_tab, holdings_tab = st.tabs(["공고 피드", "도입 추세", "보유 비교"])
try:
    trends_path = _trends_path()
    trends_error = None
except Exception as exc:  # optional tabs: never break the feed
    trends_path, trends_error = None, exc
for _tab, _render, _name in ((trend_tab, _render_trends, "도입 추세"), (holdings_tab, _render_holdings, "보유 비교")):
    with _tab:
        if trends_error is not None:
            st.warning(f"{_name} 자료를 불러오지 못했습니다 ({type(trends_error).__name__}).")
        elif trends_path is None:
            st.info(f"{_name} 자료를 준비하는 중입니다.")
        else:
            try:
                _render(Path(trends_path))
            except Exception as exc:  # broken cache or table: say so; the feed tab still renders
                st.warning(f"{_name} 표를 만들지 못했습니다 ({type(exc).__name__}). 잠시 뒤 다시 열어 주세요.")


def _render_feed() -> None:
    st.caption(view.CAPTION)

    try:
        loaded = _load()
    except Exception as exc:  # R2 missing or unreadable: say so, never break other pages
        st.warning(f"공고 자료를 불러오지 못했습니다 ({type(exc).__name__}). 잠시 뒤 다시 열어 주세요.")
        return
    if loaded is None:
        st.info("공고 자료를 준비하는 중입니다. 첫 수집이 끝나면 여기에 공고가 보입니다.")
        return

    rows, meta = loaded
    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    st.caption(f"자료 기준일 {meta.get('data_as_of', '미확인')} · 공고 {len(rows):,}건")

    board_slot = st.container()  # 답 칸은 탭 바로 아래, 조건은 그 밑(값은 조건을 읽은 뒤에 채운다)
    left, middle, right, where = st.columns([1.4, 2.2, 1, 1.6])
    categories = left.multiselect(
        "구분", list(view.CATEGORY_LABELS), default=["equipment"], format_func=view.CATEGORY_LABELS.get
    )
    kinds = middle.multiselect("단계", list(view.KIND_LABELS), default=list(view.KIND_LABELS), format_func=view.KIND_LABELS.get)
    periods = view.period_options(rows)  # 구분·단계를 바꿔도 선택지가 사라지지 않게 전체 공고로 만든다
    period = right.selectbox("기간", periods, index=periods.index(view.default_period(periods, today)), format_func=view.period_label)
    since, until = view.period_range(period)
    institutions = where.multiselect("기관", sorted({r["institution"] for r in rows}), placeholder="전체 기관")
    text = st.text_input("공고명·세부품명 검색", placeholder="예: 초음파, MRI, 인공호흡기")

    soon = view.closing_soon(view.filter_rows(rows, categories=categories, kinds=['prespec'], institutions=institutions, text=text), today=today)
    shown = view.filter_rows(
        rows,
        categories=categories,
        kinds=kinds,
        institutions=institutions,
        since=since,
        until=until,
        text=text,
    )
    # 단계 선택과 상관없이, 같은 구분·기관·기간·검색어의 낙찰만 센다
    awards = view.filter_rows(
        rows, categories=categories, kinds=["award"], institutions=institutions, since=since, until=until, text=text
    )
    pairs = view.award_budget_ratios(awards, rows)

    board_slot.markdown(theme.board_html(view.feed_board_cells(view.with_bid_detail_names(awards, rows), pairs, soon)), unsafe_allow_html=True)
    st.markdown(f"**{len(shown):,}건**")
    st.dataframe(
        view.table_rows(shown),
        hide_index=True,
        column_config={"규격서": st.column_config.LinkColumn("규격서", display_text="열기")},
    )

    if pairs:
        overall = statistics.median(ratio for _, ratio in pairs)
        with st.expander(f"예산 대비 낙찰액 비율 · {len(pairs):,}건 · 가운데 값 {overall:.1%}"):
            st.caption(view.AWARD_BUDGET_CAPTION)
            st.dataframe(view.award_budget_table(pairs), hide_index=True)
    elif awards:
        st.caption("예산 대비 낙찰액 비율: 이 조건의 낙찰 중 배정예산과 이어지는 공고가 없습니다.")

    if soon:  # 공고 표 아래: 사전규격 마감은 맨 위에 둘 만큼 중요하지 않다(소유자 결정 2026-12-23)
        with theme.sheet("prespec"):
            st.markdown(f"**사전규격 의견 마감 임박 (7일 이내) · {len(soon)}건**")
            st.dataframe(
                view.table_rows(soon),
                hide_index=True,
                column_config={"규격서": st.column_config.LinkColumn("규격서", display_text="열기")},
            )


with feed_tab:
    _render_feed()
