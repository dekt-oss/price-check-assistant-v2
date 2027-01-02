"""의료장비 최신동향 「도입 추세」 그림·표와 선택 도우미(Streamlit 호출 없음).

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

EQUIPMENT_COMPARE_V5 = True

FONT_SIZE = 13
BAR_SIZE = 14
ROW_HEIGHT = 34
MODEL_NAME_WIDTH = 190
NARROW = 480  # 그림 폭이 이보다 좁으면 이름을 줄 윗단에 전체 폭으로 두고 점·숫자를 아랫단에 그린다
NARROW_ROW = 50
_AXIS_HEIGHT = 29  # Streamlit 테마에서 눈금 숫자가 차지하는 높이: fit-x 는 height 에 눈금을 넣지 않아 미리 뺀다
PEER_COLOR = "#cfcfc7"
MEDIAN_COLOR = "#4a524c"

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


def _row_y(field: str, order: Sequence[str], *, y_range: list) -> alt.Y:
    """모든 레이어가 함께 쓰는 줄 위치. 막대와 점의 기본 축 종류가 달라 band 로 못 박아야 이름과 점의 높이가 맞는다."""

    return alt.Y(
        f"{field}:N",
        sort=list(order),
        title=None,
        axis=None,
        scale=alt.Scale(type="band", paddingInner=0.2, paddingOuter=0.1, range=y_range),
    )


def _narrow(narrow: object, wide: object) -> alt.ExprRef:
    return alt.ExprRef(f"width < {NARROW} ? {narrow} : {wide}")


def _row_names(frame: pd.DataFrame, y: alt.Y, field: str, width: int) -> alt.Chart:
    """축 글자는 눌러지지 않아 이름을 그림 안 왼쪽 자리에 그린다."""

    return (
        alt.Chart(frame)
        .mark_text(
            align="left", fontSize=FONT_SIZE, limit=_narrow("width", width - 14), dy=_narrow(-14, 0), color=theme.TEXT
        )
        .encode(y=y, x=alt.value(0), text=f"{field}:N")
    )


def _row_hit(frame: pd.DataFrame, y: alt.Y, field: str, tooltip: list[alt.Tooltip]) -> alt.Chart:
    """이름 자리부터 오른쪽 끝까지 덮는 투명 누르기 막대."""

    return (
        alt.Chart(frame)
        .mark_bar(opacity=0, size=_narrow(NARROW_ROW, ROW_HEIGHT), cursor="pointer")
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
    domain_max = max(max_val, 5)
    x_scale = alt.Scale(
        domain=[0, domain_max], nice=False, range=[_narrow(10, MODEL_NAME_WIDTH), alt.ExprRef("width - 100")]
    )
    # 좁은 폭의 눈금 숫자는 3개까지: 첫 두 자리가 6.0~6.3 이면 2 를 달라고 해도 4개가 나온다.
    lead = domain_max / 10 ** (len(str(domain_max)) - 1)
    narrow_ticks = 1 if 6 <= lead < 40**0.5 else 2
    height = max(120, len(data) * ROW_HEIGHT + 44)
    plot_height = height - 12 - _AXIS_HEIGHT  # 12 = 위아래 padding
    narrow_height = len(data) * NARROW_ROW
    x_axis = alt.Axis(
        labelFontSize=FONT_SIZE,
        labelColor=theme.MUTED,
        gridColor=theme.BORDER,
        gridOpacity=_narrow(0, 0.7),  # 좁은 폭은 눈금을 아래로 내리므로 격자선이 줄과 어긋난다
        domain=False,
        ticks=False,
        tickCount=_narrow(narrow_ticks, 5),
        offset=_narrow(f"{narrow_height} - height", 0),
        format=",.0f",
    )
    y = _row_y("model", order, y_range=[0, _narrow(narrow_height, "height")])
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

    return (
        alt.layer(*layers)
        .resolve_scale(y="shared")
        # fit-x: 좁은 폭에서 줄이 늘어나면 그림이 그만큼 아래로 자란다.
        .properties(
            height=plot_height,
            padding={"left": 4, "right": 16, "top": 8, "bottom": 4},
            autosize=alt.AutoSizeParams(type="fit-x", contains="padding"),
        )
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
