"""Trend charts for the Benchmark screen.

The earlier ``st.line_chart`` started every axis at 0, so a 47% vs 50% gap was a flat band.
These charts zoom the y-axis to the data, draw the chosen hospital as the one colored line, the
비교군 평균 as a dark dashed line (computed by ``hospital_metrics.peer_average``), and every other
comparison hospital as a thin gray line that names itself on hover. With up to ~30 size peers
that is the only readable way: color for the two lines that matter, gray context for the rest.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal

import altair as alt
import pandas as pd

from purchase_price.services import hospital_metrics as metrics
from purchase_price.ui.theme import PRIMARY, BoardCell, RankRow, rank_html

TARGET_COLOR = PRIMARY  # theme accent; gray series below stay distinct
AVERAGE_COLOR = "#52514e"  # secondary ink, dashed: identity by line style, not hue
PEER_COLOR = "#c3c2b7"  # baseline ink: context lines recede
LABEL_COLOR = "#0b0b0b"
MUTED = "#898781"
GRID = "#e1e0d9"

ROLE_TARGET = "기준 병원"
ROLE_AVERAGE = "비교군 평균"
ROLE_PEER = "비교 병원"


def trend_frame(
    table: Mapping[str, Mapping[int, Decimal | None]],
    target_name: str,
    scale: Decimal = Decimal(1),
) -> pd.DataFrame:
    """Long table (연도, 병원, 값, 구분) with a computed 비교군 평균 row per year.

    Missing years stay missing (no interpolation); the average uses only peers with a value
    that year and records how many it used.
    """

    rows: list[dict[str, object]] = []
    years = sorted({y for values in table.values() for y in values})
    for name, values in table.items():
        role = ROLE_TARGET if name == target_name else ROLE_PEER
        for year in years:
            value = values.get(year)
            if value is not None:
                rows.append({"연도": str(year), "병원": name, "값": float(value / scale), "구분": role, "평균 병원 수": None})
    for year in years:
        peer_values = [values.get(year) for name, values in table.items() if name != target_name]
        average = metrics.peer_average(peer_values)
        if average is not None:
            rows.append(
                {
                    "연도": str(year),
                    "병원": ROLE_AVERAGE,
                    "값": float(average / scale),
                    "구분": ROLE_AVERAGE,
                    "평균 병원 수": sum(1 for v in peer_values if v is not None),
                }
            )
    return pd.DataFrame(rows, columns=["연도", "병원", "값", "구분", "평균 병원 수"])


def y_domain(frame: pd.DataFrame) -> list[float]:
    """Fit the axis to what the reader compares: the chosen hospital, the average, and the middle
    80% of comparison hospitals. A few extreme peers would otherwise flatten the blue line again;
    their gray lines are clipped at the chart edge (values stay in the tooltip and table)."""

    focus = frame[frame["구분"] != ROLE_PEER]["값"]
    peers = frame[frame["구분"] == ROLE_PEER]["값"]
    parts = [focus]
    if len(peers) >= 5:
        parts.append(peers[(peers >= peers.quantile(0.1)) & (peers <= peers.quantile(0.9))])
    else:
        parts.append(peers)
    values = pd.concat(parts)
    low, high = float(values.min()), float(values.max())
    span = (high - low) or abs(high) or 1.0
    return [low - span * 0.15, high + span * 0.15]


def trend_chart(frame: pd.DataFrame, *, unit_label: str, value_format: str = ",.0f", height: int = 260) -> alt.LayerChart:
    if frame.empty:
        raise ValueError("no data")
    domain = y_domain(frame)
    y = alt.Y(
        "값:Q",
        title=None,
        scale=alt.Scale(domain=domain, zero=False, nice=False),
        axis=alt.Axis(format=value_format, labelColor=MUTED, gridColor=GRID, domain=False, ticks=False, tickCount=5),
    )
    x = alt.X(
        "연도:O",
        title=None,
        axis=alt.Axis(labelAngle=0, labelColor=MUTED, domainColor="#c3c2b7", ticks=False),
    )
    tooltip = [
        alt.Tooltip("병원:N"),
        alt.Tooltip("연도:O"),
        alt.Tooltip("값:Q", title=unit_label, format=value_format),
    ]
    base = alt.Chart(frame).encode(x=x, y=y)

    hover = alt.selection_point(fields=["연도"], nearest=True, on="pointerover", empty=False)
    peers = (
        base.transform_filter(alt.datum["구분"] == ROLE_PEER)
        .mark_line(strokeWidth=1, color=PEER_COLOR, clip=True)
        .encode(detail="병원:N", tooltip=tooltip)
    )
    peer_points = (
        base.transform_filter(alt.datum["구분"] == ROLE_PEER)
        .mark_point(size=60, opacity=0, clip=True)  # invisible, larger hit target for the gray lines
        .encode(tooltip=tooltip)
    )
    average = (
        base.transform_filter(alt.datum["구분"] == ROLE_AVERAGE)
        .mark_line(strokeWidth=2, strokeDash=[6, 4], color=AVERAGE_COLOR, point=alt.OverlayMarkDef(size=36, color=AVERAGE_COLOR))
        .encode(tooltip=[*tooltip, alt.Tooltip("평균 병원 수:Q", title="평균에 쓴 병원 수")])
    )
    target = (
        base.transform_filter(alt.datum["구분"] == ROLE_TARGET)
        .mark_line(strokeWidth=3, color=TARGET_COLOR, point=alt.OverlayMarkDef(size=64, filled=True, color=TARGET_COLOR))
        .encode(tooltip=tooltip)
    )
    target_labels = (
        base.transform_filter(alt.datum["구분"] == ROLE_TARGET)
        .mark_text(dy=-12, fontSize=11, color=LABEL_COLOR)
        .encode(text=alt.Text("값:Q", format=value_format))
    )
    last_year = frame["연도"].max()
    end_labels = (
        base.transform_filter((alt.datum["연도"] == last_year) & (alt.datum["구분"] != ROLE_PEER))
        .mark_text(align="left", dx=10, fontSize=11, fontWeight="bold", color=LABEL_COLOR)
        .encode(text="병원:N")
    )
    rule = (
        alt.Chart(frame)
        .mark_rule(color="#c3c2b7", strokeWidth=1)
        .encode(x=x, opacity=alt.condition(hover, alt.value(1), alt.value(0)))
        .add_params(hover)
    )
    return (
        alt.layer(peers, peer_points, average, target, target_labels, end_labels, rule)
        .properties(height=height, padding={"left": 4, "right": 110, "top": 8, "bottom": 4})
        .configure_view(stroke=None)
        .configure_axis(labelFontSize=11)
    )


def wide_table(frame: pd.DataFrame, value_format: str = "{:,.0f}", *, unit: str = "") -> pd.DataFrame:
    """Table view of the same numbers (병원 × 연도) for readers who need exact values.

    Year columns carry the unit ("2024 (%)") so the unit stays visible when the table is copied.
    """

    if frame.empty:
        return frame
    order = [ROLE_TARGET, ROLE_AVERAGE, ROLE_PEER]
    pivot = frame.pivot_table(index=["구분", "병원"], columns="연도", values="값", aggfunc="first")
    pivot = pivot.reset_index()
    pivot["_o"] = pivot["구분"].map({k: i for i, k in enumerate(order)})
    pivot = pivot.sort_values(["_o", "병원"]).drop(columns=["_o", "구분"])
    for column in pivot.columns[1:]:
        pivot[column] = pivot[column].map(lambda v: "-" if pd.isna(v) else value_format.format(v))
    if unit:
        pivot = pivot.rename(columns={c: f"{c} ({unit})" for c in pivot.columns[1:]})
    return pivot


NO_PEERS_NOTE = "비교 병원이 없어 평균과 비교하지 않습니다"
_COST_KEYS = ("material_ratio", "labor_ratio", "admin_ratio")  # 재료비율을 맨 앞(강조)에


def _signed(value: Decimal, suffix: str) -> str:
    text = f"{value:+.1f}{suffix}"
    return text.replace("-0.0", "+0.0") if text.startswith("-0.0") else text


def _gap(row: metrics.ComparisonRow | None) -> str | None:
    if row is None or row.value is None or row.peer_average is None:
        return None
    return _signed(row.value - row.peer_average, "%p")


def answer_board_cells(
    rows: list[metrics.ComparisonRow], medical_revenue: Decimal | None, fiscal_year: int
) -> list[BoardCell]:
    """병원 경영 비교 화면 위쪽 답 세 칸. 화면이 계산해 둔 비교 행의 값만 쓰고 새로 계산하지 않는다."""

    by_key = {row.metric_key: row for row in rows}
    growth = by_key.get("revenue_growth")
    margin = by_key.get("medical_margin")
    material = by_key.get("material_ratio")
    no_peers = all(r.peer_average is None for r in rows)

    has_growth = growth is not None and growth.value is not None
    growth_text = (
        f"1년 전보다 {_signed(growth.value, '%')}"
        if has_growth
        else ("1년 전 자료 없음" if medical_revenue is not None else "")
    )
    earned_note = (
        [f"비교군 평균은 1년 전보다 {_signed(growth.peer_average, '%')}"]
        if medical_revenue is not None and has_growth and growth.peer_average is not None
        else []
    )
    earned = BoardCell(
        "얼마나 벌었나 · 의료수익",
        # shortcut: 1억원 미만·10조원 이상이면 큰 글자가 11자, 그런 병원 자료가 생기면 표기 규칙을 정한다
        metrics.format_metric(medical_revenue, "원"),
        growth_text,
        note=" · ".join([*earned_note, f"{fiscal_year}년 공시"]),
    )

    margin_value = margin.value if margin is not None else None
    margin_avg = margin.peer_average if margin is not None else None
    margin_gap = _gap(margin)  # 값이 None 이면 None
    if margin_value is None:
        margin_avg = None
    kept = BoardCell(
        "얼마나 남겼나 · 의료이익률",
        metrics.format_metric(margin_value, "%"),
        f"비교군 평균 {metrics.format_metric(margin_avg, '%')}"
        if margin_avg is not None
        else ("비교군 평균 없음" if margin_value is not None else ""),
        note=NO_PEERS_NOTE
        if no_peers
        else " · ".join(
            [
                *([f"비교군 평균과의 차이 {margin_gap}"] if margin_gap else []),
                f"비교 병원 {margin.peer_count if margin is not None else 0}곳",
            ]
        ),
    )

    material_gap = _gap(material)
    rank = []
    for key in _COST_KEYS:
        row = by_key.get(key)
        value = row.value if row is not None else None
        rank.append(
            RankRow(
                label=row.label if row is not None else key,
                width=float(value) if value is not None else 0.0,
                value=metrics.format_metric(value, "%"),
                delta=_gap(row) or "",
                highlight=key == "material_ratio",
            )
        )
    spent_note = "의료수익에 대한 비율이라 합이 100%가 아님 · 오른쪽은 비교군 평균과의 차이"
    spent = BoardCell(
        "어디에 썼나 · 의료수익 대비 비용",
        metrics.format_metric(material.value if material is not None else None, "%"),
        f"재료비율 · 비교군 평균보다 {material_gap}" if material_gap else "재료비율",
        body_html=rank_html(rank),
        note=f"{spent_note} · {NO_PEERS_NOTE}" if no_peers else spent_note,
    )
    return [earned, kept, spent]
