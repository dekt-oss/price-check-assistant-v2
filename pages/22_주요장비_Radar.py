"""의료장비 최신동향: 전국 병원의 나라장터 구매 공고(services/purchase_notices), 도입 추세, 보유 비교.
R2 스냅샷을 읽기만 한다. 외부 AI 없음, 가격 판정 없음."""

# ruff: noqa: E402  (imports follow the stale-module refresh below)
from __future__ import annotations

import importlib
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
    ("purchase_price.ui.equipment_radar", "PURCHASE_BOARD_V1"),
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
from purchase_price.services import purchase_notices
from purchase_price.ui import award_history as award_history_view
from purchase_price.ui import equipment_radar as view
from purchase_price.ui import model_links, theme
from purchase_price.ui.number_columns import number_column_config
from purchase_price.ui.runtime_secrets import hydrate_streamlit_runtime_secrets

hydrate_streamlit_runtime_secrets()
_CACHE_DIR = Path(tempfile.gettempdir()) / "price-check-equipment-radar"


@st.cache_resource(ttl=600, max_entries=1, show_spinner="병원 구매 자료를 불러오는 중…")
def _load() -> tuple[list[dict], str, list[str]]:
    """(구매 목록, 자료 기준일 문장, 못 읽은 자료 이름). 두 자료는 따로 읽어 한쪽이 없어도 화면이 뜬다."""

    history: list[dict] = []
    radar_rows: list[dict] = []
    as_of, failed = [], []
    try:
        path = award_history_view.snapshot_path() if award_history_view.enabled() else None
        if path:
            history = purchase_notices.read_history(path)
            as_of.append(f"전국 병원 {max((r['posted'] or '' for r in history if r['kind'] == 'bid'), default='미확인')}까지")
    except Exception as exc:  # noqa: BLE001 - 대학병원 자료만으로도 보여 준다
        failed.append(f"전국 병원 자료({type(exc).__name__})")
    try:
        found = radar.download_current(get_settings(), _CACHE_DIR)
        if found:
            radar_rows, meta = radar.read_sqlite(found[0])
            as_of.append(f"대학병원 {meta.get('data_as_of', '미확인')}까지")
    except Exception as exc:  # noqa: BLE001 - 전국 자료만으로도 보여 준다
        failed.append(f"대학병원 자료({type(exc).__name__})")
    return purchase_notices.purchases(history, radar_rows), " · ".join(as_of), failed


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


feed_tab, trend_tab, holdings_tab = st.tabs(["병원 구매 현황", "도입 추세", "보유 비교"])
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
    rows, as_of, failed = _load()
    if failed:
        _load.clear()  # 실패는 10분 동안 붙잡아 두지 않는다
        st.warning(f"불러오지 못한 자료가 있습니다: {', '.join(failed)}. 잠시 뒤 다시 열어 주세요.")
    if not rows:
        if not failed:
            st.info("병원 구매 자료를 준비하는 중입니다. 첫 수집이 끝나면 여기에 보입니다.")
        return

    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    st.caption(f"자료 기준 · {as_of}")

    board_slot = st.container()  # 답 칸은 탭 바로 아래, 조건은 그 밑(값은 조건을 읽은 뒤에 채운다)
    text = st.text_input("품목·병원·공고 이름으로 찾기", placeholder="예: 초음파, 인공호흡기, 의료원")
    left, right, where, only = st.columns([1.6, 1.1, 2, 1.1], vertical_alignment="bottom")
    categories = left.multiselect(
        "구분", list(view.CATEGORY_LABELS), default=["equipment"], format_func=view.CATEGORY_LABELS.get
    )
    periods = view.period_options(rows)
    period = right.selectbox("기간", periods, index=periods.index(view.default_period(periods, today)), format_func=view.period_label)
    since, until = view.period_range(period)
    institutions = where.multiselect("병원", sorted({r["institution"] for r in rows}), placeholder="전체 병원")
    awarded_only = only.checkbox("낙찰된 것만")

    shown = view.filter_rows(
        rows, categories=categories, institutions=institutions, awarded_only=awarded_only, since=since, until=until, text=text
    )
    items = purchase_notices.by_item(shown)
    board_slot.markdown(theme.board_html(view.purchase_board_cells(shown, items)), unsafe_allow_html=True)

    if items:
        st.markdown("**품목별 평균 구매가**")
        table = view.item_table(items)
        st.dataframe(table, hide_index=True, height=300, column_config=number_column_config(table))
        st.caption(view.AVERAGE_CAPTION)
    hospitals = len({r["institution"] for r in shown})
    st.markdown(f"**병원 구매 목록 · {len(shown):,}건 · 병원 {hospitals:,}곳**")
    st.caption("낙찰 금액이 나온 구매를 먼저, 그다음 최신순으로 보여 줍니다. 칸 이름을 누르면 다시 정렬됩니다.")
    table = view.table_rows(sorted(shown, key=lambda row: not row["award_amount"]))
    links = {
        "공고": st.column_config.LinkColumn("공고", display_text="열기"),
        "규격서": st.column_config.LinkColumn("규격서", display_text="열기"),
    }
    st.dataframe(table, hide_index=True, column_config=number_column_config(table, links))


with feed_tab:
    _render_feed()
