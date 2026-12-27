"""의료장비 최신동향 「도입 추세」「보유 비교」 그림·표·선택 도우미(Streamlit 호출 없음).

계산은 services/equipment_trends.py 가 맡고, 이 모듈은 Altair 그림·표·선택 상태 처리만 한다.
색은 theme.py 와 C안 팔레트 상수만 쓰고, 글자는 13px 이상을 지킨다.
"""

from __future__ import annotations

from collections.abc import Mapping, MutableMapping, Sequence
from functools import lru_cache
from typing import Any

import altair as alt
import pandas as pd

from purchase_price.services import equipment_trends as trends
from purchase_price.services import medtech
from purchase_price.services.matching import normalize_text
from purchase_price.ui import model_links, theme

EQUIPMENT_COMPARE_V3 = True

FONT_SIZE = 13
BAR_SIZE = 14
ROW_HEIGHT = 34
MODEL_NAME_WIDTH = 190
HOLDING_NAME_WIDTH = 222
PEER_COLOR = "#cfcfc7"
BAND_COLOR = "#e9e9e4"
MEDIAN_COLOR = "#4a524c"

HOLDINGS_BED_NOTE = "병상당 비교는 병동에서 쓰는 장비(감시장치·호흡기·보육기 등)에 맞습니다."
TRADE_UNAVAILABLE_MESSAGE = "조달 기록을 불러오지 못했습니다."
TRADE_COLUMN = "모델명 일치 거래"
TRADE_UNAVAILABLE_CELL = "확인 못함"


@lru_cache
def searchable_name(major: str) -> str:
    """장비 이름 뒤에 흔한 약칭을 붙인다(「자기공명영상진단기 (MRI)」). 약칭은 의료기술 지도와 같은 표를 쓴다."""

    name = normalize_text(major)
    short = {
        term
        for word, same in medtech.load_synonyms().items()
        if not word.isascii() and word in name
        for term in same
        if term.isascii() and term not in major
    }
    return f"{major} ({', '.join(sorted(short))})" if short else major


def selected_value(event: object, param: str, field: str) -> str | None:
    """Altair on_select 결과에서 선택한 필드의 문자열 값을 꺼낸다. 선택이 없으면 None."""

    selection = event.get("selection") if isinstance(event, Mapping) else getattr(event, "selection", None)
    if not isinstance(selection, Mapping):
        return None
    picked = selection.get(param)
    if isinstance(picked, list) and picked:
        first = picked[0]
        if isinstance(first, Mapping):
            value = first.get(field)
            return str(value) if value not in (None, "") else None
    if isinstance(picked, Mapping):
        value = picked.get(field)
        if isinstance(value, list) and value:
            return str(value[0]) if value[0] not in (None, "") else None
        return str(value) if value not in (None, "") else None
    return None


def selected_row_index(event: object) -> int | None:
    """st.dataframe on_select 결과에서 고른 행 번호를 꺼낸다. 선택이 없으면 None."""

    selection = event.get("selection") if isinstance(event, Mapping) else getattr(event, "selection", None)
    rows = selection.get("rows") if isinstance(selection, Mapping) else getattr(selection, "rows", None)
    picked = list(rows or [])
    return int(picked[0]) if picked else None


def next_dialog_target(
    state: MutableMapping[str, Any],
    slot: str,
    current: str | None,
) -> str | None:
    """직전에 연 선택값과 바뀐 경우에만 새 대상을 돌려준다(닫은 대화창이 다시 열리지 않게)."""

    previous = state.get(slot)
    if current == previous:
        return None
    state[slot] = current
    return current


def format_holding_value(value: float | None, unit: str) -> str:
    if value is None:
        return "—"
    if unit == "count":
        whole = round(value)
        return f"{int(whole):,}대" if abs(value - whole) < 1e-9 else f"{value:,.1f}대"
    if abs(value) < 1e-9:
        return "0"
    if abs(value) < 0.1:
        return f"{value:.2f}"
    return f"{value:.1f}"


def holding_display_name(item: trends.HoldingItem, *, unit: str) -> str:
    if unit == "per_100_beds" and item.count_recommended:
        return f"{item.major} · 대수로 보세요"
    return item.major


def holding_value_label(item: trends.HoldingItem, *, unit: str) -> str:
    return f"우리 {format_holding_value(item.my_value, unit)} · 가운데 {format_holding_value(item.peer_median, unit)}"


def holdings_popover_text(holdings_caption: str) -> str:
    return f"{HOLDINGS_BED_NOTE}\n\n{holdings_caption}"


def unnamed_delivery_table(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """모델명이 안 적힌 납품 표. 「식」·묶음이 섞여 금액을 1대 가격이라 부르지 않는다. 모델란은 원문 그대로."""

    return [
        {
            "날짜": row["date"] or "미확인",
            "병원": row["institution"],
            "기록 금액(원)": row["unit_price"],
            "수량": f"{row['quantity']:,}{row['unit']}",
            "모델란": row["model_name"] or "(빈칸)",
            "사업명": row["business_name"],
        }
        for row in rows
    ]


def purchase_notice_table(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """같은 장비 입찰·낙찰 공고 표."""

    return [
        {
            "날짜": row["posted"] or "미확인",
            "병원": row["institution"],
            "공고": row["title"],
            "낙찰금액(원)": row["award_amount"],
            "낙찰업체": (row["winner"] or "미기재") if row["awarded"] else "낙찰 기록 없음",
            "원문": row["url"] if str(row["url"] or "").startswith(("https://", "http://")) else None,
        }
        for row in rows
    ]


def holding_detail_table(hospitals: Sequence[Mapping[str, Any]], *, unit: str) -> list[dict[str, Any]]:
    """장비 상세 창의 전체 병원 표."""

    return [
        {
            "병원": f"{h['inst']} (우리)" if h["is_me"] else h["inst"],
            "병상": h["beds"],
            "보유(대)": h["devices"],
            **({"100병상당": round(h["value"], 2)} if unit == "per_100_beds" else {}),
        }
        for h in hospitals
    ]


def trend_table_with_trades(
    table: Sequence[Mapping[str, Any]],
    trade_counts: Mapping[str, int] | None,
) -> list[dict[str, Any]]:
    """전체 모델 표에 모델명 일치 거래 칸과 가격 조사 링크를 붙인다. 0건이면 링크를 비운다."""

    out: list[dict[str, Any]] = []
    for entry in table:
        model = str(entry["모델"])
        if model == trends.UNKNOWN_MODEL:
            url = None
            trade_cell: int | str | None = None
        else:
            trades = trends.lookup_model_trades(model, trade_counts)
            if trades is not None and trades == 0:
                url = None
            else:
                url = model_links.model_search_url(model) or None
            trade_cell = TRADE_UNAVAILABLE_CELL if trades is None else trades
        out.append({
            "모델": model,
            **{k: v for k, v in entry.items() if k not in ("모델", trends.COMPANY_COLUMN)},
            TRADE_COLUMN: trade_cell,
            model_links.LINK_COLUMN: url,
            **({trends.COMPANY_COLUMN: entry[trends.COMPANY_COLUMN]} if trends.COMPANY_COLUMN in entry else {}),
        })
    return out


def traded_major_table(items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """거래 0건 모델 상세 창에 보여 줄 같은 장비 대분류의 거래 모델 목록."""

    return [
        {
            "모델": str(item["model"]),
            "허가업체": str(item.get("registered_company") or ""),
            TRADE_COLUMN: int(item["trades"]),
            model_links.LINK_COLUMN: model_links.model_search_url(str(item["model"])) or None,
        }
        for item in items
    ]


def few_peers_table(
    items: Sequence[trends.HoldingItem],
    *,
    my_inst: str,
    peer_names: Sequence[str],
    unit: str,
) -> list[dict[str, Any]]:
    """비교 병원이 5곳 미만일 때 병원별 실제 값을 나란히 보여 주는 표."""

    unique_peers: list[str] = []
    seen: set[str] = set()
    for name in peer_names:
        if name not in seen:
            seen.add(name)
            unique_peers.append(name)
    my_col = f"{my_inst} (우리)"
    rows: list[dict[str, Any]] = []
    for item in items:
        by_peer = dict(item.peer_values)
        row: dict[str, Any] = {
            "장비": holding_display_name(item, unit=unit),
            my_col: format_holding_value(item.my_value, unit),
        }
        for peer in unique_peers:
            row[peer] = format_holding_value(by_peer.get(peer), unit)
        rows.append(row)
    return rows


def few_peers_summary_table(items: Sequence[trends.HoldingItem], *, unit: str) -> list[dict[str, Any]]:
    """전체 비교군은 5곳 이상이지만 특정 장비만 보유 병원이 5곳 미만일 때의 요약 표."""

    rows: list[dict[str, Any]] = []
    for item in items:
        peer_text = (
            ", ".join(f"{name} {format_holding_value(val, unit)}" for name, val in item.peer_values)
            if item.peer_values
            else "보유 비교 병원 없음"
        )
        rows.append({
            "장비": holding_display_name(item, unit=unit),
            "우리 병원": format_holding_value(item.my_value, unit),
            "비교 병원별 값": peer_text,
        })
    return rows


def missing_holdings_table(items: Sequence[trends.HoldingItem], *, unit: str) -> list[dict[str, Any]]:
    """우리 병원이 0대이고 비교 병원 절반 이상이 가진 장비 목록."""

    return [
        {
            "장비": holding_display_name(item, unit=unit),
            "상태": f"없음 · 비교 병원의 {item.holder_pct}%가 보유",
            "보유 병원 가운데 값": format_holding_value(item.peer_median, unit),
        }
        for item in items
    ]


def _row_y(field: str, order: Sequence[str]) -> alt.Y:
    """모든 레이어가 함께 쓰는 줄 위치. 막대와 점의 기본 축 종류가 달라 band 로 못 박아야 이름과 점의 높이가 맞는다."""

    return alt.Y(
        f"{field}:N",
        sort=list(order),
        title=None,
        axis=None,
        scale=alt.Scale(type="band", paddingInner=0.2, paddingOuter=0.1),
    )


def _row_names(frame: pd.DataFrame, y: alt.Y, field: str, width: int) -> alt.Chart:
    """축 글자는 눌러지지 않아 이름을 그림 안 왼쪽 자리에 그린다."""

    return (
        alt.Chart(frame)
        .mark_text(align="left", fontSize=FONT_SIZE, limit=width - 14, color=theme.TEXT)
        .encode(y=y, x=alt.value(0), text=f"{field}:N")
    )


def _row_hit(frame: pd.DataFrame, y: alt.Y, field: str, tooltip: list[alt.Tooltip]) -> alt.Chart:
    """이름 자리부터 오른쪽 끝까지 덮는 투명 누르기 막대."""

    return (
        alt.Chart(frame)
        .mark_bar(opacity=0, size=ROW_HEIGHT, cursor="pointer")
        .encode(y=y, x=alt.value(0), x2=alt.value("width"), tooltip=tooltip)
        .add_params(alt.selection_point(name="pick", fields=[field], on="click", empty=False, toggle=False))
    )


def trend_dumbbell_chart(
    rows: Sequence[Mapping[str, Any]],
    *,
    first_year: int,
    last_year: int,
) -> alt.LayerChart:
    """모델별 도입 추세 덤벨 그림(시작 연도 빈 원 → 최신 연도 찬 원, 투명 막대로 줄 전체 클릭)."""

    if not rows:
        raise ValueError("no data")
    multi_year = first_year != last_year
    max_val = max((max(int(r["start"]), int(r["end"])) for r in rows), default=1)
    data = [
        {
            "model": str(r["model"]),
            "registered_company": str(r.get("registered_company") or "미확인"),
            "start": int(r["start"]),
            "end": int(r["end"]),
            "delta": int(r["delta"]),
            "label": str(r["label"]),
            "label_x": max(int(r["start"]), int(r["end"])),
        }
        for r in rows
    ]
    frame = pd.DataFrame(data)
    order = [d["model"] for d in data]
    x_scale = alt.Scale(
        domain=[0, max(max_val, 5)], nice=False, range=[MODEL_NAME_WIDTH, alt.ExprRef("width - 100")]
    )
    x_axis = alt.Axis(
        labelFontSize=FONT_SIZE,
        labelColor=theme.MUTED,
        gridColor=theme.BORDER,
        gridOpacity=0.7,
        domain=False,
        ticks=False,
        tickCount=5,
        format=",.0f",
    )
    y = _row_y("model", order)
    tooltip = [
        alt.Tooltip("model:N", title="모델"),
        alt.Tooltip("registered_company:N", title="허가업체"),
    ]
    if multi_year:
        tooltip.extend([
            alt.Tooltip("start:Q", title=f"{first_year}년", format=",.0f"),
            alt.Tooltip("end:Q", title=f"{last_year}년", format=",.0f"),
            alt.Tooltip("delta:Q", title="증감", format="+,.0f"),
        ])
    else:
        tooltip.append(alt.Tooltip("end:Q", title=f"{last_year}년", format=",.0f"))

    layers: list[alt.Chart] = [_row_names(frame, y, "model", MODEL_NAME_WIDTH)]
    if multi_year:
        layers.append(
            alt.Chart(frame)
            .mark_rule(strokeWidth=2.5, color=PEER_COLOR)
            .encode(y=y, x=alt.X("start:Q", scale=x_scale, title=None), x2="end:Q")
        )
        layers.append(
            alt.Chart(frame)
            .mark_point(size=105, filled=True, fill=theme.SURFACE, stroke=theme.MUTED, strokeWidth=2)
            .encode(y=y, x=alt.X("start:Q", scale=x_scale, title=None))
        )
    layers.append(
        alt.Chart(frame)
        .mark_point(size=115, filled=True, color=theme.PRIMARY, opacity=1)
        .encode(y=y, x=alt.X("end:Q", scale=x_scale, title=None, axis=x_axis))
    )
    layers.append(
        alt.Chart(frame)
        .mark_text(align="left", dx=10, fontSize=FONT_SIZE, fontWeight=600, color=theme.TEXT)
        .encode(y=y, x=alt.X("label_x:Q", scale=x_scale, title=None), text="label:N")
    )
    layers.append(_row_hit(frame, y, "model", tooltip))

    height = max(120, len(data) * ROW_HEIGHT + 44)
    return (
        alt.layer(*layers)
        .resolve_scale(y="shared")
        .properties(height=height, padding={"left": 4, "right": 16, "top": 8, "bottom": 4})
        .configure_view(stroke=None)
    )


def model_yearly_chart(yearly: Sequence[Mapping[str, Any]]) -> alt.LayerChart:
    """모델 상세 창 연도별 신고 대수 작은 막대."""

    if not yearly:
        raise ValueError("no data")
    data = [{"year_label": f"{int(r['year'])}년", "devices": int(r["devices"])} for r in yearly]
    frame = pd.DataFrame(data)
    order = [d["year_label"] for d in data]
    max_val = max((d["devices"] for d in data), default=1)
    y_scale = alt.Scale(domain=[0, max(max_val * 1.22, 1.0)], nice=False)
    x = alt.X(
        "year_label:O",
        sort=order,
        title=None,
        axis=alt.Axis(labelAngle=0, labelFontSize=FONT_SIZE, labelColor=theme.TEXT, ticks=False, domainColor=theme.BORDER),
    )
    y = alt.Y(
        "devices:Q",
        title=None,
        scale=y_scale,
        axis=alt.Axis(
            labelFontSize=FONT_SIZE,
            labelColor=theme.MUTED,
            gridColor=theme.BORDER,
            gridOpacity=0.7,
            domain=False,
            ticks=False,
            tickCount=4,
            format=",.0f",
        ),
    )
    bars = (
        alt.Chart(frame)
        .mark_bar(size=BAR_SIZE, color=theme.PRIMARY, cornerRadiusTopLeft=3, cornerRadiusTopRight=3)
        .encode(x=x, y=y, tooltip=[alt.Tooltip("year_label:O", title="연도"), alt.Tooltip("devices:Q", title="대수", format=",.0f")])
    )
    labels = (
        alt.Chart(frame)
        .mark_text(dy=-8, fontSize=FONT_SIZE, fontWeight=600, color=theme.TEXT)
        .encode(x=x, y=alt.Y("devices:Q", scale=y_scale, title=None), text=alt.Text("devices:Q", format=",.0f"))
    )
    return alt.layer(bars, labels).properties(height=180).configure_view(stroke=None)


def holdings_position_chart(
    items: Sequence[trends.HoldingItem],
    *,
    unit: str,
) -> alt.LayerChart:
    """장비별 백분위 위치도(0~100, 가운데 50% 연한 띠, 가운데 값 세로선, 우리 병원 초록 점)."""

    if not items:
        raise ValueError("no data")
    data = []
    for item in items:
        if item.percentile is None:
            continue
        data.append({
            "major_code": item.major_code,
            "major": item.major,
            "display_name": holding_display_name(item, unit=unit),
            "percentile": float(item.percentile),
            "value_label": holding_value_label(item, unit=unit),
            "my_text": format_holding_value(item.my_value, unit),
            "median_text": format_holding_value(item.peer_median, unit),
            "position": item.position,
            "holder_text": f"{item.all_holder_count}/{item.peer_count}곳 ({item.holder_pct}%)",
            "_track_start": 0.0,
            "_track_end": 100.0,
            "_label_x": 100.0,
        })
    if not data:
        raise ValueError("no percentile data")
    frame = pd.DataFrame(data)
    order = [d["display_name"] for d in data]
    x_scale = alt.Scale(
        domain=[0.0, 100.0], nice=False, range=[HOLDING_NAME_WIDTH, alt.ExprRef("width - 170")]
    )
    x_axis = alt.Axis(
        values=[0, 50, 100],
        labelExpr="datum.value === 0 ? '적은 쪽' : datum.value === 50 ? '가운데' : '많은 쪽'",
        labelFontSize=FONT_SIZE,
        labelColor=theme.MUTED,
        gridColor=theme.BORDER,
        gridOpacity=0.6,
        domain=False,
        ticks=False,
    )
    y = _row_y("display_name", order)

    band = (
        alt.Chart(pd.DataFrame([{"b0": 25.0, "b1": 75.0}]))
        .mark_rect(color=BAND_COLOR, opacity=0.65)
        .encode(x=alt.X("b0:Q", scale=x_scale, title=None), x2="b1:Q")
    )
    mid_rule = (
        alt.Chart(pd.DataFrame([{"mid": 50.0}]))
        .mark_rule(color=MEDIAN_COLOR, strokeDash=[4, 3], strokeWidth=1.5)
        .encode(x=alt.X("mid:Q", scale=x_scale, title=None))
    )
    tracks = (
        alt.Chart(frame)
        .mark_rule(color=theme.BORDER, strokeWidth=2)
        .encode(y=y, x=alt.X("_track_start:Q", scale=x_scale, title=None), x2="_track_end:Q")
    )
    dots = (
        alt.Chart(frame)
        .mark_point(size=140, filled=True, color=theme.PRIMARY, opacity=1)
        .encode(y=y, x=alt.X("percentile:Q", scale=x_scale, title=None, axis=x_axis))
    )
    labels = (
        alt.Chart(frame)
        .mark_text(align="left", dx=14, fontSize=FONT_SIZE, fontWeight=600, color=theme.TEXT)
        .encode(y=y, x=alt.X("_label_x:Q", scale=x_scale, title=None), text="value_label:N")
    )
    tooltip = [
        alt.Tooltip("major:N", title="장비"),
        alt.Tooltip("my_text:N", title="우리 병원"),
        alt.Tooltip("median_text:N", title="보유 병원 가운데 값"),
        alt.Tooltip("percentile:Q", title="백분위", format=".1f"),
        alt.Tooltip("position:N", title="위치"),
        alt.Tooltip("holder_text:N", title="비교 병원 보유"),
    ]
    names = _row_names(frame, y, "display_name", HOLDING_NAME_WIDTH)
    hit = _row_hit(frame, y, "major_code", tooltip)

    height = max(120, len(data) * ROW_HEIGHT + 48)
    return (
        alt.layer(band, mid_rule, names, tracks, dots, labels, hit)
        .resolve_scale(y="shared")
        .properties(height=height, padding={"left": 4, "right": 12, "top": 8, "bottom": 4})
        .configure_view(stroke=None)
    )


def holding_detail_bar_chart(
    hospitals: Sequence[Mapping[str, Any]],
    *,
    unit: str,
    peer_median: float | None = None,
) -> alt.LayerChart:
    """장비 상세 창 병원별 가로 막대(비교 병원 회색 + 우리 병원 초록 강조)."""

    if not hospitals:
        raise ValueError("no data")
    seen_names: dict[str, int] = {}
    data = []
    for h in hospitals:
        base_name = f"{h['inst']} (우리)" if h["is_me"] else str(h["inst"])
        count = seen_names.get(base_name, 0) + 1
        seen_names[base_name] = count
        display = base_name if count == 1 else f"{base_name} #{count}"
        val = float(h["value"])
        data.append({
            "display": display,
            "inst": str(h["inst"]),
            "value": val,
            "devices": int(h["devices"]),
            "beds": int(h["beds"]) if h.get("beds") else None,
            "role": "우리 병원" if h["is_me"] else "비교 병원",
            "val_text": format_holding_value(val, unit),
        })
    frame = pd.DataFrame(data)
    order = [d["display"] for d in data]
    max_val = max((d["value"] for d in data), default=1.0)
    if peer_median is not None:
        max_val = max(max_val, float(peer_median))
    x_max = max(max_val * 1.2 + (0.5 if unit == "per_100_beds" else 1.0), 1.0)
    x_scale = alt.Scale(domain=[0.0, x_max], nice=False)
    x_axis = alt.Axis(
        labelFontSize=FONT_SIZE,
        labelColor=theme.MUTED,
        gridColor=theme.BORDER,
        gridOpacity=0.7,
        domain=False,
        ticks=False,
        tickCount=5,
        format=",.1f" if unit == "per_100_beds" else ",.0f",
    )
    y = alt.Y(
        "display:N",
        sort=order,
        title=None,
        axis=alt.Axis(
            labelFontSize=FONT_SIZE,
            labelColor=theme.TEXT,
            labelLimit=240,
            ticks=False,
            domain=False,
        ),
    )
    color = alt.Color(
        "role:N",
        scale=alt.Scale(domain=["우리 병원", "비교 병원"], range=[theme.PRIMARY, PEER_COLOR]),
        legend=None,
    )
    tooltip = [
        alt.Tooltip("inst:N", title="병원"),
        alt.Tooltip("val_text:N", title="100병상당" if unit == "per_100_beds" else "대수"),
        alt.Tooltip("devices:Q", title="보유 대수", format=",.0f"),
    ]
    if unit == "per_100_beds":
        tooltip.append(alt.Tooltip("beds:Q", title="병상 수", format=",.0f"))
    bars = (
        alt.Chart(frame)
        .mark_bar(size=BAR_SIZE, cornerRadiusEnd=3)
        .encode(x=alt.X("value:Q", scale=x_scale, title=None, axis=x_axis), y=y, color=color, tooltip=tooltip)
    )
    labels = (
        alt.Chart(frame)
        .mark_text(align="left", dx=6, fontSize=FONT_SIZE, color=theme.TEXT)
        .encode(x=alt.X("value:Q", scale=x_scale, title=None), y=y, text="val_text:N")
    )
    layers: list[alt.Chart] = [bars, labels]
    if peer_median is not None:
        layers.append(
            alt.Chart(pd.DataFrame([{"med": float(peer_median)}]))
            .mark_rule(color=MEDIAN_COLOR, strokeDash=[4, 3], strokeWidth=1.5)
            .encode(x=alt.X("med:Q", scale=x_scale, title=None))
        )
    height = max(160, len(data) * 26 + 44)
    return (
        alt.layer(*layers)
        .properties(height=height, padding={"left": 4, "right": 16, "top": 8, "bottom": 4})
        .configure_view(stroke=None)
    )
