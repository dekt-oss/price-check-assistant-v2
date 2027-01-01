"""의료장비 최신동향: 전국 병원의 나라장터 구매 공고(services/purchase_notices), 도입 추세, 보유 비교.
R2 스냅샷을 읽기만 한다. 외부 AI 없음, 가격 판정 없음."""

# ruff: noqa: E402  (imports follow the stale-module refresh below)
from __future__ import annotations

import importlib
import sys
import tempfile
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import streamlit as st

# 재시작 없는 배포: Home.py 가 옛 ui.equipment_radar 를 먼저 읽어 두므로, 표식이 없는 옛 모듈은 의존 순서대로 다시 읽는다.
_RUNTIME_MARKERS = (
    ("purchase_price.services.equipment_radar", "EMPTY_POINTER_IS_ERROR_V1"),
    ("purchase_price.services.track_b_hospital_index", "HOSPITAL_INDEX_VERSION"),
    ("purchase_price.services.equipment_trends", "HOLDINGS_V1"),
    ("purchase_price.services.equipment_trends", "TRENDS_COMPARE_V2"),
    ("purchase_price.services.equipment_classify", "SYRINGE_IS_SUPPLY_V1"),
    ("purchase_price.services.purchase_notices", "COUNT_UNIT"),
    ("purchase_price.services.purchase_deliveries", "PERIOD_UNIT"),
    ("purchase_price.services.purchase_deliveries", "UNNAMED_DELIVERIES_V1"),
    ("purchase_price.services.purchase_deliveries", "HOSPITAL_SNAPSHOT_V1"),
    ("purchase_price.ui.model_links", "MODEL_LINKS_V1"),
    ("purchase_price.ui.equipment_radar", "PURCHASE_FEED_V4"),
    ("purchase_price.ui.equipment_compare", "EQUIPMENT_COMPARE_V3"),
    ("purchase_price.services.bed_comparison", "BED_COMPARISON_V1"),
    ("purchase_price.ui.bed_compare_view", "BED_COMPARE_VIEW_V4"),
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
from purchase_price.services import (
    purchase_deliveries,
    purchase_notices,
    track_b_hospital_index,
    track_b_model_stats,
)
from purchase_price.ui import award_history as award_history_view
from purchase_price.ui import bed_compare_view, model_links, theme
from purchase_price.ui import equipment_compare as compare
from purchase_price.ui import equipment_radar as view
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


@st.cache_data(ttl=600, show_spinner="납품 자료를 불러오는 중…")
def _hospital_snapshot() -> tuple[str | None, dict | None]:
    """병원 납품 사본의 (경로, 포인터). 납품 기록·거래 통계·모델 미기재 납품이 모두 이 한 곳만 거친다. 실패는 캐시되지 않는다."""

    path, pointer = track_b_hospital_index.hospital_snapshot(get_settings(), _CACHE_DIR)
    return (str(path) if path else None), pointer


def _hospital_index() -> tuple[Path | None, dict | None]:
    path, pointer = _hospital_snapshot()
    return (Path(path) if path else None), pointer


@st.cache_resource(ttl=3600, max_entries=1, show_spinner="납품 자료를 불러오는 중…")
def _load_deliveries() -> tuple[list[dict], str, str | None]:
    """(병원 장비 납품 목록, 자료 기준일, 실패 이름). 실패해도 입찰·낙찰 자료만으로 화면이 뜬다."""

    try:
        rows, as_of = purchase_deliveries.load_deliveries(get_settings(), snapshot=_hospital_index)
        return rows, as_of, None
    except Exception as exc:  # noqa: BLE001 - 납품 자료가 없어도 첫 탭은 뜬다
        return [], "", f"납품 자료({type(exc).__name__})"


st.markdown(theme.page_header_html(view.INSIGHT_TITLE), unsafe_allow_html=True)

if not view.enabled():
    st.info(f"{view.INSIGHT_TITLE}가 꺼져 있습니다.")
    st.stop()

theme.switch_links(view.INSIGHT_TABS, "pages/22_주요장비_Radar.py")


@st.cache_data(ttl=3600, show_spinner="도입 추세 자료를 불러오는 중…")
def _trends_path() -> str | None:
    path = trends.download_current(get_settings(), _CACHE_DIR)
    return str(path) if path else None


@st.cache_resource(ttl=3600, max_entries=1, show_spinner=False)
def _cached_trade_stats(path: str, trends_path: str) -> tuple[dict[str, int] | None, dict[str, dict]]:
    """({모델: 거래 수} 또는 통계가 없으면 None, {장비 대분류: 나라장터 세부품명})."""

    stats = track_b_model_stats.read_model_stats(Path(path), expected_rows=None)
    return trends.model_trade_counts(stats), purchase_deliveries.equipment_codes(Path(trends_path), stats)


def _trade_stats(trends_path: Path) -> tuple[dict[str, int] | None, dict[str, dict], Path | None]:
    try:
        path = _hospital_index()[0]
        if path is None:
            return None, {}, None
        counts, codes = _cached_trade_stats(str(path), str(trends_path))
        if counts is None:
            _cached_trade_stats.clear()
        return counts, codes, path
    except Exception:  # noqa: BLE001 - 거래 통계를 못 읽어도 도입 추세는 열린다
        return None, {}, None


def _feed_columns(table: list[dict], widths: dict[str, int], links: dict[str, Any] | None = None) -> dict[str, Any]:
    config = number_column_config(table, links)
    return {
        **config,
        **{name: {**config.get(name, st.column_config.Column()), "width": width} for name, width in widths.items()},
    }


def _next_round(slot: str) -> None:
    """그림·표의 key 를 바꿔 선택을 비운다: 닫은 창이 다시 열리지 않고 같은 줄을 다시 누를 수 있다."""

    st.session_state[slot] = st.session_state.get(slot, 0) + 1


def _list_height(rows: list) -> int:
    return 36 * (min(len(rows), 5) + 1) + 2


def _show_same_equipment_records(detail: dict, detail_code: str, index_path: Path) -> None:
    """모델명이 안 적힌 같은 공급사 납품과 같은 장비 공고. 어느 모델인지는 자료로 알 수 없다."""

    company = detail["registered_company"]
    try:
        unnamed = purchase_deliveries.unnamed_deliveries(index_path, detail_code, company)
    except Exception as exc:  # noqa: BLE001 - 공고 표는 따로 보여 준다
        st.warning(f"모델 미기재 납품을 불러오지 못했습니다 ({type(exc).__name__}).")
    else:
        same = [row for row in unnamed if row["same_company"]]
        count = f"{len(same):,}건" if company else "공급사 일치 여부 미확인"
        st.markdown(f"**같은 장비·공급사의 모델 미기재 납품 {count}** (공급사를 가리지 않으면 {len(unnamed):,}건)")
        if same:
            st.write(f"이 기록만으로 {detail['model']} 납품인지는 알 수 없습니다")
            table = compare.unnamed_delivery_table(same)
            st.dataframe(
                table,
                hide_index=True,
                placeholder="—",
                width="stretch",
                row_height=36,
                height=_list_height(table),
                column_config=_feed_columns(
                    table, {"날짜": 90, "병원": 140, "기록 금액(원)": 112, "수량": 52, "모델란": 108, "사업명": 180}
                ),
            )

    purchases, _as_of, failed = _load()
    notices = purchase_notices.for_detail_code(purchases, detail_code)
    st.markdown(f"**같은 장비 입찰·낙찰 공고 {len(notices):,}건**" if purchases else "**같은 장비 입찰·낙찰 공고**")
    if failed or not purchases:
        st.warning("입찰·낙찰 공고를 모두 불러오지 못했습니다.")
    if notices:
        table = compare.purchase_notice_table(notices)
        st.dataframe(
            table,
            hide_index=True,
            placeholder="—",
            width="stretch",
            row_height=36,
            height=_list_height(table),
            column_config=_feed_columns(
                table,
                {"날짜": 90, "병원": 120, "공고": 180, "낙찰금액(원)": 112, "낙찰업체": 120, "원문": 52},
                {"원문": st.column_config.LinkColumn("원문", display_text="열기")},
            ),
        )


def _open_model_dialog(
    detail: dict,
    *,
    major_name: str,
    trades: int | None,
    traded_peers: list[dict],
    detail_code: str | None,
    index_path: Path | None,
) -> None:
    @st.dialog(detail["model"], width="large", on_dismiss=lambda: _next_round("trends_round"))
    def _show() -> None:
        kinds = detail["institutions_by_kind"]
        year_note = f" ({detail['years'][-1]}년 신고)" if detail["years"] else ""
        st.markdown(
            f"{major_name} · 전국 **{detail['latest_devices']:,}대** · 보유 기관 **{detail['total_institutions']:,}곳**{year_note}"
            f" · 허가업체 {detail['registered_company'] or '미확인'}"
        )
        if kinds:
            st.markdown(" · ".join(f"{item['kind']} **{item['institutions']:,}곳**" for item in kinds))

        if trades is None:
            st.warning(compare.TRADE_UNAVAILABLE_MESSAGE)
        else:
            st.markdown(f"**모델명이 일치하는 조달 기록 {trades:,}건**")
        url = model_links.model_search_url(detail["model"])
        if url and trades != 0:
            st.link_button("가격 보기", url)

        if detail_code and index_path:
            _show_same_equipment_records(detail, detail_code, index_path)

        with st.expander("연도별 보유 보기"):
            left, right = st.columns([1.2, 1])
            with left:
                st.markdown("**연도별 신고 대수**")
                st.altair_chart(compare.model_yearly_chart(detail["yearly"]), width="stretch")
            with right:
                st.markdown("**종별 보유 기관 수**")
                kind_rows = [
                    {"병원 종류": item["kind"], "기관 수": item["institutions"], "대수": item["devices"]}
                    for item in kinds
                ]
                if kind_rows:
                    st.dataframe(kind_rows, hide_index=True, placeholder="—", row_height=36, column_config=number_column_config(kind_rows))
                else:
                    st.write("최신 연도 보유 기관이 없습니다.")

        if traded_peers:
            with st.expander("모델명이 적힌 거래가 있는 같은 장비 모델"):
                peer_table = compare.traded_major_table(traded_peers)
                st.dataframe(
                    peer_table,
                    hide_index=True,
                    placeholder="—",
                    row_height=36,
                    column_config=number_column_config(
                        peer_table,
                        {
                            model_links.LINK_COLUMN: st.column_config.LinkColumn(
                                model_links.LINK_COLUMN, display_text="가격 보기", width=100
                            )
                        },
                    ),
                )

    _show()


def _open_holding_dialog(detail: dict) -> None:
    @st.dialog(detail["major"], width="large", on_dismiss=lambda: _next_round("holdings_round"))
    def _show() -> None:
        unit = detail["unit"]
        per_bed = unit == "per_100_beds"
        if detail["my_devices"] == 0:
            summary_parts = ["우리 병원 **미보유 (0대)**"]
        else:
            own = f"우리 병원 **{detail['my_devices']:,}대**"
            if per_bed:
                own += (
                    f" (100병상당 **{compare.format_holding_value(detail['my_value'], unit)}**)"
                    if detail["my_value"] is not None
                    else " (병상 수 미확인)"
                )
            summary_parts = [own]
        if detail["rank"] is not None:
            summary_parts.append(f"우리 포함 **{detail['ranked_total']:,}곳 중 {detail['rank']:,}번째**")
        summary_parts.append(f"가운데 값 **{compare.format_holding_value(detail['peer_median'], unit)}**")
        if detail["middle_half"]:
            low, high = (compare.format_holding_value(value, unit) for value in detail["middle_half"])
            summary_parts.append(f"비교군 가운데 50% **{low}–{high}**")
        if detail["peer_count"]:
            summary_parts.append(
                f"비교 병원 {detail['peer_count']:,}곳 중 **{detail['peer_holder_count']:,}곳 보유 ({detail['holder_pct']}%)**"
            )
        st.markdown(" · ".join(summary_parts))

        if not detail["hospitals"]:
            st.write("이 기준으로 비교할 병원이 없습니다.")
            return
        caption_parts = ["100병상당 대수" if per_bed else "대수", "초록 막대: 우리 병원", "세로 점선: 보유 병원 가운데 값"]
        if detail["truncated"]:
            caption_parts.append(f"그림은 많은 순 40곳과 우리 병원 (전체 {detail['ranked_total']:,}곳은 아래 표)")
        if detail["excluded_no_beds"]:
            caption_parts.append(f"병상 미확인 {detail['excluded_no_beds']:,}곳 제외")
        st.caption(" · ".join(caption_parts))
        st.altair_chart(
            compare.holding_detail_bar_chart(detail["hospitals"], unit=unit, peer_median=detail["peer_median"]),
            width="stretch",
        )
        table = compare.holding_detail_table(detail["all_hospitals"], unit=unit)
        st.dataframe(
            table,
            hide_index=True,
            placeholder="—",
            width="stretch",
            row_height=36,
            column_config=_feed_columns(table, {"병원": 220, "병상": 78, "보유(대)": 78, "100병상당": 112}),
        )

    _show()


def _render_trends(path: Path) -> None:
    major_names = trends.majors(path)
    codes = list(major_names)
    if not codes:
        st.write("도입 추세 자료가 없습니다.")
        return
    default_major = codes.index("B301") if "B301" in codes else 0
    if st.session_state.get("trends_major") not in major_names:
        st.session_state["trends_major"] = codes[default_major]
    chosen_major = st.session_state["trends_major"]
    st.session_state.setdefault("trends_kinds", ["상급종합병원", "종합병원"])
    st.session_state.setdefault("trends_sort", "많이 늘어난 순")
    minor_names = trends.minors(path, chosen_major)
    bar = theme.filter_bar("radar_trend")
    if len(minor_names) > 1:
        c_major, c_kind, c_minor, c_sort = bar.columns([2.3, 2.7, 1.8, 2], vertical_alignment="bottom")
    else:
        c_major, c_kind, c_sort = bar.columns([2.3, 3.4, 2], vertical_alignment="bottom")
        c_minor = None
    major = c_major.selectbox(
        "장비", codes, format_func=lambda code: compare.searchable_name(major_names[code]), key="trends_major"
    )
    if major != chosen_major:
        minor_names = trends.minors(path, major)
    kinds = c_kind.multiselect("병원 종류", view.TREND_KINDS, key="trends_kinds")
    minor = (
        c_minor.selectbox("세분류", ["전체", *minor_names], key=f"trends_minor::{major}")
        if c_minor is not None and len(minor_names) > 1
        else "전체"
    )
    sort_label = (
        c_sort.segmented_control("보기", ["많이 늘어난 순", "많이 가진 순"], key="trends_sort") or "많이 늘어난 순"
    )
    sort_by = "growth" if sort_label == "많이 늘어난 순" else "total"

    with theme.sheet("radar_trend"):
        meta = trends.meta(path)
        years = [int(y) for y in meta.get("years", "").split(",") if y]
        if not kinds:
            st.write("병원 종류를 하나 이상 고르세요.")
            with st.popover("자료 설명"):
                st.write(view.trend_caption(meta))
            return

        rows = trends.rows_for(path, major)
        minor_filter = None if minor == "전체" else minor
        dumbbell, all_years = trends.trend_models(
            rows, major_code=major, kinds=kinds, minor=minor_filter, years=years, sort_by=sort_by, limit=12
        )
        trade_counts, equipment_codes, index_path = _trade_stats(path)

        if dumbbell and all_years:
            first_year, last_year = all_years[0], all_years[-1]
            basis_text = "같은 기관 기준" if dumbbell[0]["basis"] == "cohort" else "전체 신고 대수"
            if first_year != last_year:
                st.caption(f"○ {first_year}년 → ● {last_year}년 · {basis_text} · 줄을 누르면 자세히 봅니다")
            else:
                st.caption(f"● {last_year}년 · {basis_text} · 줄을 누르면 자세히 봅니다")
            event = st.altair_chart(
                compare.trend_dumbbell_chart(dumbbell, first_year=first_year, last_year=last_year),
                on_select="rerun",
                selection_mode="pick",
                width="stretch",
                key=f"trends_dumbbell::{major}::{sort_by}::{st.session_state.get('trends_round', 0)}",
            )
            picked_model = compare.selected_value(event, "pick", "model")
            open_model = compare.next_dialog_target(st.session_state, "trends_last_pick", picked_model)
            if open_model and not _dialog_opened[0]:
                _dialog_opened[0] = True
                # 창은 고른 종별과 상관없이 전국을 센다.
                detail = trends.model_detail(
                    rows, major_code=major, model=open_model, kinds={row["kind"] for row in rows}, years=all_years
                )
                trades = trends.lookup_model_trades(open_model, trade_counts)
                traded_peers = (
                    trends.traded_models_for_major(
                        rows, major_code=major, trade_counts=trade_counts, exclude_model=open_model
                    )
                    if trades == 0
                    else []
                )
                _open_model_dialog(
                    detail,
                    major_name=major_names[major],
                    trades=trades,
                    traded_peers=traded_peers,
                    detail_code=equipment_codes.get(major_names[major], {}).get("detail_code"),
                    index_path=index_path,
                )
        else:
            st.write("이 조건에 맞는 모델이 없습니다.")

        full_models = st.expander("전체 모델 보기", on_change="rerun", key="trends_full_models")
        if full_models.open:  # 접혀 있으면 전체 표를 만들지 않는다
            full_table = trends.model_table(
                rows, major_code=major, kinds=kinds, minor=minor_filter, limit=None, years=years
            )
            enriched = compare.trend_table_with_trades(full_table, trade_counts)
            with full_models:
                if enriched:
                    st.dataframe(
                        enriched,
                        hide_index=True,
                        placeholder="—",
                        width="stretch",
                        row_height=36,
                        column_config=_feed_columns(
                            enriched,
                            {
                                "모델": 170,
                                **{name: 62 for name in enriched[0] if name.endswith("년")},
                                compare.TRADE_COLUMN: 104,
                                model_links.LINK_COLUMN: 80,
                            },
                            {
                                **{
                                    name: st.column_config.NumberColumn("증감(같은 기관)", help=name, format="localized", width=108)
                                    for name in enriched[0]
                                    if name.startswith("증감")
                                },
                                model_links.LINK_COLUMN: st.column_config.LinkColumn(
                                    model_links.LINK_COLUMN, display_text="가격 보기"
                                ),
                            },
                        ),
                    )
                else:
                    st.write("표시할 모델이 없습니다.")
        with st.popover("자료 설명"):
            st.write(view.trend_caption(meta))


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
    bar = theme.filter_bar("radar_holdings")
    c_pick, c_unit, c_sido = bar.columns([3.2, 1.6, 1.1], vertical_alignment="bottom")
    pick = c_pick.selectbox(
        "병원",
        institutions,
        index=None,
        format_func=lambda i: f"{i['inst']} ({i['kind']} · {i['sido']} {i['sigungu']})",
        placeholder="병원 이름을 입력해 고르세요 (상급종합·종합·병원)",
        key="holdings_inst",
    )
    beds_known = pick is None or bool(pick["beds"])  # 병상을 모르면 대수로 연다
    default_unit = "100병상당" if beds_known else "대수"
    st.session_state.setdefault(f"holdings_unit::{int(beds_known)}", default_unit)
    unit_label = c_unit.segmented_control("보기", ["100병상당", "대수"], key=f"holdings_unit::{int(beds_known)}") or default_unit
    same_sido = c_sido.checkbox("같은 시도만", key="holdings_same_sido")
    unit = "per_100_beds" if unit_label == "100병상당" else "count"
    if pick is None:
        st.write("병원을 고르면 같은 종별 병원과 보유 장비를 비교합니다.")
        return
    with theme.sheet("radar_holdings"):
        _render_holding_result(path, pick, unit, same_sido)


def _render_holding_result(path: Path, pick: dict, unit: str, same_sido: bool) -> None:

    rows = _holding_rows(str(path), pick["kind"])
    sort_label = st.session_state.get("holdings_sort") or "차이 큰 순"
    sort_by = "count" if sort_label == "많은 순" else "gap"
    comp = trends.holding_comparison(rows, pick["inst_id"], unit=unit, same_sido=same_sido, sort_by=sort_by)
    if comp is None:
        st.write("이 병원의 보유 자료가 없습니다.")
        return

    beds = f"병상 {pick['beds']:,}개" if pick["beds"] else "병상 수 미확인"
    scope = f"{pick['kind']} · {pick['sido']}" if same_sido else pick["kind"]
    st.markdown(f"**{pick['inst']}** · {beds} · 비교 병원 {comp.peer_count:,}곳 ({scope})")

    picked_code: str | None = None
    round_key = f"{pick['inst_id']}::{unit}::{int(same_sido)}::{st.session_state.get('holdings_round', 0)}"
    if comp.peer_count == 0:
        st.write("비교할 병원이 없습니다. 「같은 시도만」을 끄면 전국의 같은 종별 병원과 비교합니다.")
        if comp.few_peer_items:
            own_table = compare.few_peers_table(
                comp.few_peer_items, my_inst=pick["inst"], peer_names=(), unit=unit
            )
            st.dataframe(own_table, hide_index=True, placeholder="—", row_height=36)
    elif comp.my_beds_missing:
        st.write("우리 병원의 병상 수가 확인되지 않아 100병상당 비교를 계산할 수 없습니다. 「대수」로 바꿔 보세요.")
    elif comp.chart_items:
        c_sort, c_all = st.columns([3.0, 1.4], vertical_alignment="bottom")
        st.session_state.setdefault("holdings_sort", "차이 큰 순")
        sort_label = c_sort.segmented_control("정렬", ["차이 큰 순", "많은 순"], key="holdings_sort") or "차이 큰 순"
        new_sort_by = "count" if sort_label == "많은 순" else "gap"
        if new_sort_by != sort_by:
            comp = trends.holding_comparison(
                rows, pick["inst_id"], unit=unit, same_sido=same_sido, sort_by=new_sort_by
            ) or comp
        show_all = c_all.toggle(
            "모두 보기", value=False, disabled=len(comp.chart_items) <= 15, key="holdings_show_all"
        )
        visible = comp.chart_items if show_all else comp.chart_items[:15]
        st.caption("● 우리 병원 · 연한 띠: 비교군 가운데 50% · 세로선: 가운데 값 · 줄을 누르면 병원별 비교")
        chart_event = st.altair_chart(
            compare.holdings_position_chart(visible, unit=unit),
            on_select="rerun",
            selection_mode="pick",
            width="stretch",
            key=f"holdings_position::{round_key}",
        )
        chart_pick = compare.selected_value(chart_event, "pick", "major_code")
        picked_code = compare.next_dialog_target(st.session_state, "holdings_last_chart_pick", chart_pick)

    if comp.few_peer_items and comp.peer_count > 0 and not comp.my_beds_missing:
        if not comp.chart_items:
            st.markdown(
                f"**비교 병원 적음** · 보유 병원이 {trends.MIN_PERCENTILE_PEERS}곳 미만이라 병원별 실제 값을 보여 줍니다."
            )
            few_table = compare.few_peers_table(
                comp.few_peer_items, my_inst=pick["inst"], peer_names=comp.peer_names, unit=unit
            )
            few_event = st.dataframe(
                few_table,
                hide_index=True,
                placeholder="—",
                row_height=36,
                on_select="rerun",
                selection_mode="single-row",
                key=f"holdings_few_table::{round_key}",
            )
            few_idx = compare.selected_row_index(few_event)
            few_pick = (
                comp.few_peer_items[few_idx].major_code
                if few_idx is not None and few_idx < len(comp.few_peer_items)
                else None
            )
            few_target = compare.next_dialog_target(st.session_state, "holdings_last_few_pick", few_pick)
            picked_code = picked_code or few_target
        else:
            with st.expander(f"비교 병원 적음 ({len(comp.few_peer_items)}개 장비)"):
                few_summary = compare.few_peers_summary_table(comp.few_peer_items, unit=unit)
                few_event = st.dataframe(
                    few_summary,
                    hide_index=True,
                    placeholder="—",
                    row_height=36,
                    on_select="rerun",
                    selection_mode="single-row",
                    key=f"holdings_few_summary::{round_key}",
                )
                few_idx = compare.selected_row_index(few_event)
                few_pick = (
                    comp.few_peer_items[few_idx].major_code
                    if few_idx is not None and few_idx < len(comp.few_peer_items)
                    else None
                )
                few_target = compare.next_dialog_target(st.session_state, "holdings_last_few_pick", few_pick)
                picked_code = picked_code or few_target

    if comp.missing_items:
        st.markdown("**우리 병원에 없지만 비교 병원 절반 이상이 가진 장비**")
        missing_table = compare.missing_holdings_table(comp.missing_items, unit=unit)
        missing_event = st.dataframe(
            missing_table,
            hide_index=True,
            placeholder="—",
            row_height=36,
            on_select="rerun",
            selection_mode="single-row",
            key=f"holdings_missing::{round_key}",
        )
        miss_idx = compare.selected_row_index(missing_event)
        miss_pick = (
            comp.missing_items[miss_idx].major_code
            if miss_idx is not None and miss_idx < len(comp.missing_items)
            else None
        )
        miss_target = compare.next_dialog_target(st.session_state, "holdings_last_miss_pick", miss_pick)
        picked_code = picked_code or miss_target

    if picked_code and not _dialog_opened[0]:
        detail = trends.equipment_holding_detail(
            rows, pick["inst_id"], picked_code, unit=unit, same_sido=same_sido, limit=40
        )
        if detail is not None:
            _dialog_opened[0] = True
            _open_holding_dialog(detail)

    with st.popover("자료 설명"):
        st.write(compare.holdings_popover_text(view.holdings_caption(trends.meta(path))))


_dialog_opened = [False]  # 한 번의 실행에서 st.dialog 는 하나만 연다


# Streamlit 은 이번 실행에서 그리지 않은 위젯의 값을 지우고, 다시 그려도 브라우저는 옛 값(빈 값)으로 보여 준다.
# 탭마다 고른 값을 실행마다 다시 넣어 두면 값이 남고 브라우저도 그 값으로 돌아온다(기본값은 위젯 인자가 아니라 setdefault 로 둔다).
# 그림·표의 선택 키(*_dumbbell·*_position·radar_* 등)는 넣지 않는다: 넣으면 닫은 상세 창이 탭을 오간 뒤 저절로 열린다.
_TAB_VALUES = (
    "feed_period", "feed_text", "feed_awarded", "feed_categories", "feed_institutions",
    "trends_major", "trends_kinds", "trends_sort",
    "holdings_inst", "holdings_same_sido", "holdings_sort", "holdings_show_all",
    "bed_mode", "bed_major", "bed_split", "bed_inst", "bed_find", "bed_show_all",
)
_TAB_VALUE_PREFIXES = ("trends_minor::", "holdings_unit::", "bed_group::")


def _keep_tab_values() -> None:
    for key in [k for k in st.session_state if isinstance(k, str) and (k in _TAB_VALUES or k.startswith(_TAB_VALUE_PREFIXES))]:
        st.session_state[key] = st.session_state[key]


_tabs = st.tabs(["병원 구매 현황", "도입 추세", "보유 비교", "병상당 비교"], on_change="rerun", key="radar_tab")
feed_tab, trend_tab, holdings_tab, bed_tab = _tabs
_keep_tab_values()
trends_path, trends_error = None, None
if trend_tab.open or holdings_tab.open or bed_tab.open:  # 열린 탭만 자료를 읽는다
    try:
        trends_path = _trends_path()
    except Exception as exc:  # optional tabs: never break the feed
        trends_error = exc
for _tab, _render, _name in (
    (trend_tab, _render_trends, "도입 추세"),
    (holdings_tab, _render_holdings, "보유 비교"),
    (bed_tab, bed_compare_view.render, "병상당 비교"),
):
    if not _tab.open:
        continue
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


def _close_item_dialog() -> None:
    """그림·표의 key 를 바꿔 선택을 비운다: 닫은 창이 다시 열리지 않고 같은 줄을 다시 누를 수 있다."""

    st.session_state["radar_feed_round"] = st.session_state.get("radar_feed_round", 0) + 1


def _open_item_dialog(
    item_name: str,
    *,
    item_summary: Mapping[str, Any] | None,
    notice_rows: list[Mapping[str, Any]],
    delivery_rows: list[Mapping[str, Any]],
    record: Mapping[str, Any] | None = None,
    delivery_error: str | None = None,
) -> None:
    highlight_model = record.get("model_name") if record else None
    models = purchase_deliveries.by_model(delivery_rows)

    @st.dialog(item_name, width="large", on_dismiss=_close_item_dialog)
    def _show() -> None:
        if record:
            mixed = any(m["mixed"] for m in models if m["model_name"] == highlight_model)
            st.markdown(view.record_detail_html(record, mixed=mixed), unsafe_allow_html=True)
            source, url = view.record_source(record)
            with st.popover("원문 정보"):
                st.text(source)
                if url:
                    st.link_button("나라장터 공고 열기", url)
        st.markdown(
            view.item_dialog_header_html(
                item_summary,
                notice_count=len(notice_rows),
                highlight_model=highlight_model,
            ),
            unsafe_allow_html=True,
        )

        st.markdown("**모델별 1대 가격**")
        if delivery_error:
            st.warning(f"납품 자료를 불러오지 못했습니다 ({delivery_error}).")
        else:
            if models:
                model_tbl = view.model_summary_table(models, highlight_model=highlight_model)
                model_links_cfg = {
                    model_links.LINK_COLUMN: st.column_config.LinkColumn(
                        model_links.LINK_COLUMN,
                        display_text="가격 보기",
                    )
                }
                st.dataframe(
                    model_tbl,
                    hide_index=True,
                    placeholder="—",
                    row_height=36,
                    width="stretch",
                    column_config=_feed_columns(
                        model_tbl,
                        {"모델": 156, "가격 확인": 84, "가운데 값(원)": 106, "가격 범위": 230, model_links.LINK_COLUMN: 80},
                        model_links_cfg,
                    ),
                )
            else:
                st.write(view.NO_DELIVERY_TEXT)

        st.markdown("**어느 병원이 얼마에 샀나**")
        st.markdown("**납품 기록**")
        if delivery_error:
            st.warning(f"납품 자료를 불러오지 못했습니다 ({delivery_error}).")
        elif delivery_rows:
            deliv_tbl = view.delivery_detail_table(delivery_rows, highlight_model=highlight_model)
            st.dataframe(
                deliv_tbl,
                hide_index=True,
                placeholder="—",
                row_height=36,
                width="stretch",
                column_config=number_column_config(deliv_tbl),
            )
        else:
            st.write(view.NO_DELIVERY_TEXT)

        st.markdown("**입찰·낙찰 기록**")
        if notice_rows:
            notice_tbl = view.notice_detail_table(notice_rows)
            notice_links = {"공고": st.column_config.LinkColumn("공고", display_text="열기")}
            st.dataframe(
                notice_tbl,
                hide_index=True,
                placeholder="—",
                row_height=36,
                width="stretch",
                column_config=number_column_config(notice_tbl, notice_links),
            )
        else:
            st.write("이 조건의 입찰·낙찰 기록이 없습니다.")

    _show()


def _render_feed() -> None:
    rows, as_of, failed = _load()
    if failed:
        _load.clear()  # 실패는 10분 동안 붙잡아 두지 않는다
        st.warning(f"불러오지 못한 자료가 있습니다: {', '.join(failed)}. 잠시 뒤 다시 열어 주세요.")
    if not rows:
        if not failed:
            st.info("병원 구매 자료를 준비하는 중입니다. 첫 수집이 끝나면 여기에 보입니다.")
        return

    deliveries, delivery_as_of, delivery_error = _load_deliveries()
    if delivery_error:
        _load_deliveries.clear()

    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    periods = view.period_options(rows)
    col_period, col_search, col_awarded, col_more = theme.filter_bar("radar_feed").columns(
        [1.15, 2.8, 1.05, 0.9], vertical_alignment="bottom"
    )
    if st.session_state.get("feed_period") not in periods:  # 처음이거나 자료가 바뀌어 고른 기간이 없어졌으면 기본값으로
        st.session_state["feed_period"] = view.default_period(periods, today)
    period = col_period.selectbox("기간", periods, format_func=view.period_label, key="feed_period")
    since, until = view.period_range(period)
    text = col_search.text_input(
        "품목·병원·모델 찾기", placeholder="예: 초음파, 서울대병원, Voluson", key="feed_text"
    )
    awarded_only = col_awarded.checkbox("낙찰된 것만", key="feed_awarded")
    all_hospitals = sorted({r["institution"] for r in rows} | {d["institution"] for d in deliveries})
    st.session_state["feed_institutions"] = [h for h in st.session_state.get("feed_institutions", ()) if h in all_hospitals]
    st.session_state.setdefault("feed_categories", ["equipment"])
    with col_more.popover("조건 더"):
        categories = st.multiselect(
            "구분",
            list(view.CATEGORY_LABELS),
            format_func=view.CATEGORY_LABELS.get,
            key="feed_categories",
        )
        institutions = st.multiselect("병원", all_hospitals, placeholder="전체 병원", key="feed_institutions")

    # 상세 창은 기간·구분·병원 조건만 걸어 모델 검색으로 열어도 같은 품목 전체와 비교할 수 있게 한다.
    scoped_rows = view.filter_rows(
        rows,
        categories=categories,
        institutions=institutions,
        awarded_only=awarded_only,
        since=since,
        until=until,
    )
    scoped_deliveries = view.filter_deliveries(
        deliveries,
        categories=categories,
        institutions=institutions,
        since=since,
        until=until,
    )
    shown = view.filter_rows(scoped_rows, categories=categories, text=text) if text.strip() else scoped_rows
    shown_deliveries = (
        view.filter_deliveries(scoped_deliveries, categories=categories, text=text)
        if text.strip()
        else scoped_deliveries
    )

    items = purchase_notices.by_item(shown)
    feed_round = st.session_state.get("radar_feed_round", 0)
    chart_event = None
    chart = view.top_items_chart(items)
    with theme.sheet("radar_top"):
        st.markdown(theme.section_title_html("많이 산 품목", "구매 공고 건수와 1대 평균 낙찰가"), unsafe_allow_html=True)
        if chart is not None:
            chart_event = st.altair_chart(
                chart,
                on_select="rerun",
                key=f"radar_top_items_chart::{feed_round}",
                width="stretch",
            )
        else:
            st.info("이 조건의 구매 공고가 없습니다.")

    recent_slice = shown_deliveries[: view.RECENT_DELIVERIES_LIMIT]
    recent_event = None
    with theme.sheet("radar_recent"):
        st.markdown(theme.section_title_html("최근 산 병원"), unsafe_allow_html=True)
        if delivery_error:
            st.warning(f"납품 자료를 불러오지 못했습니다 ({delivery_error}).")
        elif recent_slice:
            recent_table = view.recent_delivery_rows(recent_slice)
            recent_event = st.dataframe(
                recent_table,
                hide_index=True,
                placeholder="—",
                selection_mode="single-row",
                on_select="rerun",
                key=f"radar_recent_deliveries::{feed_round}",
                width="stretch",
                row_height=36,
                column_config=_feed_columns(
                    recent_table, {"날짜": 90, "병원": 112, "품목": 104, "모델": 154, "1대 가격(원)": 122}
                ),
            )
        else:
            st.write(view.NO_DELIVERY_TEXT)

    hospitals = len({r["institution"] for r in shown})
    sorted_shown = sorted(shown, key=lambda row: not row["award_amount"])
    listing_event = None
    # 접혀 있어도 안의 표는 그려지므로 줄을 누르면 상세 창이 그대로 열린다.
    with st.expander(f"병원 구매 목록 · {len(shown):,}건 · 병원 {hospitals:,}곳"):
        if sorted_shown:
            table = view.table_rows(sorted_shown)
            listing_event = st.dataframe(
                table,
                hide_index=True,
                placeholder="—",
                selection_mode="single-row",
                on_select="rerun",
                key=f"radar_purchase_listing::{feed_round}",
                width="stretch",
                row_height=36,
                height=36 * (min(len(table), 15) + 1) + 2,
                column_config=_feed_columns(
                    table, {"날짜": 90, "병원": 126, "품목": 122, "공고 종류": 82, "낙찰금액(원)": 128}
                ),
            )
        else:
            st.info("이 조건의 구매 공고가 없습니다.")

    if items:
        with st.expander(f"품목별 평균 구매가 ({len(items):,}개 품목)", expanded=False):
            avg_table = view.item_table(items)
            st.dataframe(
                avg_table,
                hide_index=True,
                placeholder="—",
                width="stretch",
                row_height=36,
                column_config=number_column_config(avg_table),
            )

    with st.popover("자료 설명"):
        st.markdown(view.data_notes_markdown(as_of, delivery_as_of))

    filter_key = (period, tuple(sorted(categories)), tuple(sorted(institutions)), awarded_only, text)
    picked = view.resolve_dialog_trigger(
        st.session_state,
        chart_item=view.selected_chart_item(chart_event),
        recent_index=view.selected_table_row(recent_event),
        recent_rows=recent_slice,
        listing_index=view.selected_table_row(listing_event),
        listing_rows=sorted_shown,
        filter_key=filter_key,
    )
    if picked is not None and not _dialog_opened[0]:
        _dialog_opened[0] = True
        item_name, record = picked
        dialog_notices = sorted(
            (r for r in scoped_rows if r["detail_name"] == item_name),
            key=lambda row: not row["award_amount"],
        )
        dialog_items = {it["name"]: it for it in purchase_notices.by_item(dialog_notices)}
        dialog_deliveries = purchase_deliveries.for_item(scoped_deliveries, item_name)
        _open_item_dialog(
            item_name,
            item_summary=dialog_items.get(item_name),
            notice_rows=dialog_notices,
            delivery_rows=dialog_deliveries,
            record=record,
            delivery_error=delivery_error,
        )


if feed_tab.open:
    with feed_tab:
        _render_feed()
