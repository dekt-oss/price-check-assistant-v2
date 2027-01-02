"""의료장비 최신동향 「병원 비교」 탭: 고른 병원의 장비 대수를 비교 병원들의 평균이나 실제 대수와 견준다.

계산은 services/bed_comparison.py 가 맡고(정의: docs/metrics/price.md 11절), 이 모듈은 그림·표·화면만 그린다.
사실만 보여 주고 많다·적다를 판정하지 않는다.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import altair as alt
import pandas as pd
import streamlit as st

from purchase_price.services import bed_comparison as beds
from purchase_price.services import equipment_trends as trends
from purchase_price.ui import equipment_compare as compare
from purchase_price.ui import theme
from purchase_price.ui.number_columns import number_column_config

BED_COMPARE_VIEW_V7 = True

PICKED = "병원 직접 고르기"
DEFAULT_HOSPITAL = "인제대학교부산백병원"
MAX_PICKED = 4
FEW_TEXT = f"비교 병원 {beds.MIN_HOSPITALS}곳 미만"
PER_HOSPITAL = "병원당 평균"
DEFAULT_ROWS = 15
RATIO_LIMIT = 200  # 그림의 오른쪽 끝 = 평균의 2배
SAME_DIFF = 0.05  # 차이가 이보다 작으면 「같음」
TREND_TAB = "도입 추세"  # pages/22 의 탭 이름
NARROW = 640  # 그림 폭이 이보다 좁으면 이름을 윗줄에 두고 숫자를 두 줄로 쌓는다(네 칸을 나란히 두면 눈금 자리가 없다)
_ROUND = "compare_round"
_HEAD = 26  # 그림 맨 위 눈금·칸 제목 줄 높이
_ROW = 34
_TALL = 56  # 좁은 폭의 비교 그림 한 줄: 이름, 그림·우리·평균, 차이·보유 병원
_SPREAD = 56  # 상세 창 분포 그림의 높이(눈금 제외): 위는 평균 글자, 아래는 점


def count_text(value: float | None) -> str:
    """평균 대수 글자. 0 은 아니지만 0.0 으로 보일 값은 「0.1대 미만」."""

    if value is None:
        return "—"
    if value == 0:
        return "0대"
    return "0.1대 미만" if value < 0.05 else f"{value:,.1f}대"


def mine_text(devices: int) -> str:
    return f"{devices:,}대" if devices else "없음"


def diff_text(devices: int, average: float | None) -> str:
    if average is None:
        return "—"
    difference = devices - average
    if abs(difference) < SAME_DIFF:
        return "같음"
    return f"{'+' if difference > 0 else '−'}{abs(difference):,.1f}대"


def default_hospital(index: beds.BedIndex) -> str | None:
    return next(
        (key for key, h in index.hospitals.items() if h["inst"].replace(" ", "") == DEFAULT_HOSPITAL), None
    )


def targets(hospital: Mapping[str, Any] | None) -> list[str]:
    names = [beds.SAME_KIND, beds.SIMILAR, beds.SAME_SIDO, beds.ALL, PICKED]
    if hospital and not hospital["beds"]:  # 병상을 모르면 비슷한 규모를 정할 수 없다
        names.remove(beds.SIMILAR)
    return names


def ratio_rows(items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """비교 그림의 줄. 점 위치 = 우리 ÷ 평균 × 100, 막대는 평균(100)에서 점까지. 2배를 넘으면 오른쪽 끝까지와 화살표,
    평균이 0인데 우리가 가졌으면 화살표만."""

    rows = []
    for item in items:
        average, devices = item["average"], item["devices"]
        ratio = devices / average * 100 if average else None
        over = (ratio is not None and ratio > RATIO_LIMIT) or (average == 0 and devices > 0)
        rows.append({
            "major_code": item["major_code"],
            "major": item["major"],
            "dot": None if over else ratio,
            "bar": None if ratio is None else min(ratio, RATIO_LIMIT),
            "over": "▶" if over else "",
            "mine_text": mine_text(devices),
            "average_text": count_text(average),
            "diff_text": diff_text(devices, average),
            "holders_text": f"{item['holders']:,}/{item['hospitals']:,}곳",
        })
    return rows


def _at(narrow: int, wide: int, limit: int = 480) -> alt.ExprRef:
    return alt.ExprRef(f"width < {limit} ? width - {narrow} : width - {wide}")


def _by_width(narrow: object, wide: object) -> alt.ExprRef:
    return alt.ExprRef(f"width < {NARROW} ? {narrow} : {wide}")


def _chart_parts(
    frame: pd.DataFrame,
    key: str,
    name: str,
    domain_max: float,
    heads: Sequence[tuple[Any, Any, Any]],
    *,
    left: tuple[int, int],
    end: alt.ExprRef,
    limit: int = 480,
    tall: int = _ROW,
    name_dy: Any = 0,
    name_limit: alt.ExprRef | None = None,
) -> dict[str, Any]:
    """두 그림이 같이 쓰는 틀: 왼쪽 이름, 가운데 눈금, 오른쪽 숫자 칸, 줄 전체를 덮는 투명 막대.

    ``heads`` 는 (칸 제목, 오른쪽 끝 x, 세로 밀기), ``left`` 는 (좁은 폭, 넓은 폭)의 눈금 시작점,
    ``limit`` 은 좁은 폭의 경계, ``tall`` 은 좁은 폭의 줄 높이."""

    frame = frame.assign(_start=0.0, _end=float(domain_max))
    bottom = _HEAD + len(frame) * _ROW
    stretched = alt.ExprRef(f"width < {limit} ? {_HEAD + len(frame) * tall} : {bottom}")
    x_scale = alt.Scale(
        domain=[0, domain_max], nice=False, range=[alt.ExprRef(f"width < {limit} ? {left[0]} : {left[1]}"), end]
    )
    y_scale = alt.Scale(range=[_HEAD, stretched])
    y = alt.Y(f"{key}:N", sort=list(frame[key]), title=None, axis=None, scale=y_scale)
    line = alt.Y(f"{key}:N", sort=list(frame[key]), title=None, axis=None, scale=y_scale, bandPosition=1)
    base = alt.Chart(frame).encode(y=y)

    def text(field: str, x: Any, align: str = "right", **mark: Any) -> alt.Chart:
        style = {"fontSize": 13, "color": theme.TEXT, **mark}
        return base.mark_text(align=align, **style).encode(x=x, text=f"{field}:N")

    head = [
        alt.Chart(pd.DataFrame([{"_": 0}]))
        .mark_text(text=title, align="right", dy=dy, fontSize=13, fontWeight=600, color=theme.TEXT)
        .encode(x=alt.value(at), y=alt.value(12))
        for title, at, dy in heads
    ]
    def label(**mark: Any) -> alt.Chart:
        return text(
            name, alt.value(0), "left", fontWeight=600, dy=name_dy,
            limit=name_limit or alt.ExprRef(f"width < {limit} ? {left[0] - 6} : {left[1] - 6}"), **mark,
        )

    return {
        "label": label,
        "x_scale": x_scale,
        "base": base,
        "bottom": bottom,
        "end": stretched,
        "row": alt.ExprRef(f"width < {limit} ? {tall} : {_ROW}"),
        "text": text,
        "back": [
            alt.Chart(frame).mark_rule(color=theme.BORDER).encode(y=line, x=alt.value(0), x2=alt.value("width")),
            *head,
            label(),
        ],
    }


def _finish(layers: Sequence[alt.Chart], parts: Mapping[str, Any], key: str, tooltip: Sequence[Any]) -> alt.LayerChart:
    hit = (
        parts["base"]
        .mark_bar(size=parts["row"], opacity=0, cursor="pointer")
        .encode(x=alt.value(0), x2=alt.value("width"), tooltip=list(tooltip))
        .add_params(alt.selection_point(name="pick", fields=[key], on="click", empty=False, toggle=False))
    )
    # fit-x: 높이는 넓은 폭 기준이고, 좁은 폭에서 줄이 늘어나면 그림이 그만큼 아래로 자란다.
    return (
        alt.layer(*layers, hit)
        .properties(height=parts["bottom"] + 4, autosize=alt.AutoSizeParams(type="fit-x", contains="padding"))
        .configure_view(stroke=None)
    )


def _ticks(values: Sequence[tuple[float, str]], x_scale: alt.Scale) -> alt.Chart:
    return (
        alt.Chart(pd.DataFrame(values, columns=["v", "t"]))
        .mark_text(fontSize=13, color=theme.TEXT)
        .encode(x=alt.X("v:Q", scale=x_scale, title=None, axis=None), y=alt.value(10), text="t:N")
    )


def ratio_chart(rows: Sequence[Mapping[str, Any]], size: int | None) -> alt.LayerChart:
    """평균을 가운데 점선으로 놓은 비교 그림. ``size`` 는 고른 병원 병상 수(모르면 None)."""

    average = _by_width("'환산 평균'", f"'{size:,}병상 환산 평균'") if size else PER_HOSPITAL
    # 좁은 폭: 「우리」 아래에 차이, 「환산 평균」 아래에 보유 병원.
    at_mine, at_diff = _at(82, 290, NARROW), _at(82, 88, NARROW)
    at_average, at_holders = _at(14, 164, NARROW), _at(14, 14, NARROW)
    head_up, head_down = _by_width(-7, 0), _by_width(7, 0)
    first, second = _by_width(0, 0), _by_width(17, 0)
    faded = {"fontSize": _by_width(12, 13), "color": _by_width(f"'{theme.MUTED}'", f"'{theme.TEXT}'")}
    parts = _chart_parts(
        pd.DataFrame(rows), "major_code", "major", RATIO_LIMIT,
        (("우리", at_mine, head_up), ("차이", at_diff, head_down), (average, at_average, head_up),
         ("보유 병원", at_holders, head_down)),
        left=(8, 196), end=_at(152, 350, NARROW), limit=NARROW, tall=_TALL,
        name_dy=_by_width(-18, 0), name_limit=_by_width("width - 14", 190),
    )
    base, text, x_scale = parts["base"], parts["text"], parts["x_scale"]
    edge = alt.X("_end:Q", scale=x_scale, title=None, axis=None)
    reference = (
        alt.Chart(pd.DataFrame([{"v": 100}]))
        .mark_rule(color=theme.PRIMARY, strokeDash=[3, 3])
        .encode(x=alt.X("v:Q", scale=x_scale, title=None, axis=None), y=alt.value(_HEAD), y2=alt.value(parts["end"]))
    )
    layers = [
        *parts["back"][:-1],  # 이름은 점선보다 위에 그린다: 좁은 폭에서는 점선이 이름 줄을 지난다
        _ticks([(0, "0"), (100, "평균"), (RATIO_LIMIT, "2배")], x_scale),
        base.mark_rule(color=compare.PEER_COLOR).encode(x=alt.X("_start:Q", scale=x_scale, title=None, axis=None), x2="_end:Q"),
        reference,
        parts["label"](stroke=theme.SURFACE, strokeWidth=5),
        parts["back"][-1],
        base.transform_filter("isValid(datum.bar)")
        .mark_bar(size=8, color=theme.PRIMARY, opacity=0.55)
        .encode(x=alt.X("bar:Q", scale=x_scale, title=None, axis=None), x2=alt.X2Datum(100)),
        base.transform_filter("isValid(datum.dot)")
        .mark_point(size=110, filled=True, color=theme.PRIMARY, opacity=1)
        .encode(x=alt.X("dot:Q", scale=x_scale, title=None, axis=None)),
        base.mark_text(align="right", fontSize=13, fontWeight=700, color=theme.PRIMARY).encode(x=edge, text="over:N"),
        text("mine_text", alt.value(at_mine), fontWeight=700, dy=first),
        text("average_text", alt.value(at_average), dy=first),
        text("diff_text", alt.value(at_diff), dy=second, **faded),
        text("holders_text", alt.value(at_holders), dy=second, **faded),
        base.mark_text(text="›", align="right", fontSize=18, color=theme.MUTED).encode(x=alt.value(alt.ExprRef("width"))),
    ]
    return _finish(layers, parts, "major_code", [
        alt.Tooltip("major:N", title="장비"),
        alt.Tooltip("mine_text:N", title="우리"),
        alt.Tooltip("average_text:N", title=f"{size:,}병상 환산 평균" if size else PER_HOSPITAL),
        alt.Tooltip("diff_text:N", title="차이"),
        alt.Tooltip("holders_text:N", title="보유 병원"),
    ])


def spread_chart(ranked: Sequence[Mapping[str, Any]], size: int | None, mean: float | None) -> alt.LayerChart:
    """병원마다 점 하나(우리는 큰 초록 점)인 한 줄 분포. 우리 병상을 알면 100병상당 대수, 모르면 대수."""

    field = "per_100_beds" if size else "devices"
    frame = pd.DataFrame(
        [
            {"value": r[field], "병원": r["inst"], "대수": f"{r['devices']:,}대", "mine": r["is_me"]}
            for r in ranked
            if r[field] is not None
        ]
    )
    x = alt.X("value:Q", scale=alt.Scale(domainMin=0), title=None, axis=alt.Axis(grid=False, labelFontSize=13, tickCount=6))
    base = alt.Chart(frame).encode(x=x, y=alt.value(_SPREAD - 16), tooltip=["병원:N", "대수:N"])
    layers = [
        base.transform_filter("!datum.mine").mark_circle(size=80, color=compare.MEDIAN_COLOR, opacity=0.35),
        base.transform_filter("datum.mine").mark_circle(size=220, color=theme.PRIMARY, opacity=1),
    ]
    if mean is not None:  # 점 위에 얹는다: 점이 몰린 자리에서도 선이 보여야 한다
        label = f"{'평균' if size else PER_HOSPITAL} {mean:,.{1 if mean >= 1 else 2}f}"
        at = alt.Chart(pd.DataFrame([{"value": mean, "글자": label}]))
        layers += [
            at.mark_rule(color=theme.TEXT, strokeDash=[4, 3], strokeWidth=2).encode(
                x="value:Q", y=alt.value(18), y2=alt.value(_SPREAD)
            ),
            at.mark_text(fontSize=13, fontWeight=600, color=theme.TEXT).encode(x="value:Q", y=alt.value(8), text="글자:N"),
        ]
    return (
        alt.layer(*layers)
        .properties(height=_SPREAD, autosize=alt.AutoSizeParams(type="fit-x", contains="padding"))
        .configure_view(stroke=None)
    )


def average_rows(stats: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """막대 그림의 줄. 병원이 5곳 미만인 묶음은 막대 대신 글자를 쓴다."""

    return [
        {
            "group": s["group"],
            "value": s["average"],
            "note": FEW_TEXT if s["average"] is None else "",
            "value_text": count_text(s["average"]),
            "hospitals_text": f"{s['hospitals']:,}곳",
            "mine": False,
        }
        for s in stats
    ]


def average_chart(rows: Sequence[Mapping[str, Any]], value_title: str) -> alt.LayerChart:
    """묶음별 평균 대수 가로 막대(0부터). 우리 병원 줄만 초록."""

    frame = pd.DataFrame(rows)
    frame["value"] = frame["value"].astype(float)
    top = max((r["value"] or 0 for r in rows), default=0) or 1
    at_value, at_hospitals = _at(66, 66), _at(4, 4)
    parts = _chart_parts(
        frame, "group", "group", top, ((value_title, at_value, 0), ("병원 수", at_hospitals, 0)),
        left=(112, 176), end=_at(150, 170),
    )
    base, text, x_scale = parts["base"], parts["text"], parts["x_scale"]
    layers = [
        *parts["back"],
        base.transform_filter("isValid(datum.value)")
        .mark_bar(size=14)
        .encode(
            x=alt.X("value:Q", scale=x_scale, title=None, axis=None),
            x2="_start:Q",
            color=alt.Color(
                "mine:N",
                scale=alt.Scale(domain=[True, False], range=[theme.PRIMARY, compare.MEDIAN_COLOR]),
                legend=None,
            ),
        ),
        text("note", alt.X("_start:Q", scale=x_scale, title=None, axis=None), "left"),
        text("value_text", alt.value(at_value)),
        text("hospitals_text", alt.value(at_hospitals)),
    ]
    return _finish(layers, parts, "group", [
        alt.Tooltip("group:N", title="묶음"),
        alt.Tooltip("value_text:N", title=value_title),
        alt.Tooltip("hospitals_text:N", title="병원 수"),
    ])


def item_table(items: Sequence[Mapping[str, Any]], size: int | None) -> list[dict[str, Any]]:
    label = "환산 평균" if size else PER_HOSPITAL
    rows = []
    for item in items:
        average = item["average"]
        row = {
            "장비": item["major"],
            "우리": item["devices"],
            label: None if average is None else round(average, 2),
            "차이": None if average is None else round(item["devices"] - average, 1),
        }
        if size:
            per_100 = item["per_100_average"]
            row["100병상당(우리)"] = round(item["per_100_beds"], 2)
            row["100병상당(비교)"] = None if per_100 is None else round(per_100, 2)
        rows.append({**row, "보유 병원": f"{item['holders']:,}/{item['hospitals']:,}곳"})
    return rows


def hospital_table(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """ranked_hospitals 결과의 표. 순위가 하나도 없으면(우리 병상 미상) 순위 칸을 뺀다."""

    ranked = any(r["rank"] for r in rows)
    return [
        {
            **({"순위": row["rank"]} if ranked else {}),
            "병원": f"● {row['inst']} (우리)" if row["is_me"] else row["inst"],
            "병상": row["beds"],
            "대수": row["devices"],
            "100병상당": None if row["per_100_beds"] is None else round(row["per_100_beds"], 2),
        }
        for row in rows
    ]


@st.cache_resource(ttl=3600, max_entries=1, show_spinner="병원별 보유 자료를 불러오는 중…")
def _index(path: str) -> beds.BedIndex | None:
    return beds.load_index(Path(path))


@st.cache_resource(ttl=3600, max_entries=1, show_spinner=False)
def _trend_majors(path: str) -> set[str]:
    return set(trends.majors(Path(path)))  # 상세 창을 열 때마다 읽으면 0.15초 이상 걸린다


def _next_round() -> None:
    """그림·표의 key 를 바꿔 선택을 비운다: 닫은 창이 다시 열리지 않고 같은 줄을 다시 누를 수 있다."""

    st.session_state[_ROUND] = st.session_state.get(_ROUND, 0) + 1


def _key(*parts: object) -> str:
    return "::".join(map(str, ("compare", *parts, st.session_state.get(_ROUND, 0))))


def _table(rows: list[dict[str, Any]], widths: Mapping[str, int], **kwargs: Any) -> Any:
    config = number_column_config(rows)
    for name in rows[0]:
        column = config.get(name) or st.column_config.Column(name)
        if name.startswith("100병상당"):
            column = st.column_config.NumberColumn(name, format="%.2f")
        elif name in ("환산 평균", PER_HOSPITAL, "차이"):
            column = st.column_config.NumberColumn(name, format="%.1f")
        config[name] = {**column, "width": widths.get(name, 100)}
    return st.dataframe(
        rows, hide_index=True, placeholder="—", row_height=36,
        height=36 * (min(len(rows), DEFAULT_ROWS) + 1) + 2, column_config=config, **kwargs,
    )


def _row_table(
    rows: list[dict[str, Any]], items: Sequence[Mapping[str, Any]], *key: object, widths: Mapping[str, int] | None = None
) -> str | None:
    """줄을 누를 수 있는 표. 고른 줄의 장비 코드를 돌려준다."""

    event = _table(rows, {"장비": 230, **(widths or {})}, width="stretch", on_select="rerun", selection_mode="single-row", key=_key("table", *key))
    row = compare.selected_row_index(event)
    return items[row]["major_code"] if row is not None and row < len(items) else None


def _go_trends(major_code: str) -> None:
    """도입 추세 탭을 이 장비로 연다. 그림·표의 선택도 비워 돌아왔을 때 상세 창이 다시 열리지 않게 한다."""

    st.session_state["radar_tab"] = TREND_TAB
    st.session_state["trends_major"] = major_code
    _next_round()


def _open_detail(
    index: beds.BedIndex, major_code: str, inst_id: str, target: str, others: Sequence[str], year: str,
    has_trend: bool, show_purchases: Callable[[str], None] | None = None,
) -> None:
    """장비 상세 창."""

    @st.dialog(index.majors[major_code], width="large", on_dismiss=_next_round)
    def _show() -> None:
        me = index.hospitals[inst_id]
        size = me["beds"]
        members = others if target == PICKED else beds.groups(index, inst_id)[target]
        ranked = beds.ranked_hospitals(index, major_code, inst_id, members)
        mine = ranked[0]
        if not mine["devices"]:
            place = " · **미보유**"
        elif mine["rank"]:
            known = sum(r["per_100_beds"] is not None for r in ranked)
            place = f" · 비교 병원과 우리 {known:,}곳 중 **{mine['rank']:,}위**"
        else:
            place = ""
        st.markdown(
            f"**{me['inst']}** {mine_text(mine['devices'])} · {_size_text(size)} · {year}년 신고{place}"
        )
        mean = None
        if target != PICKED:  # 직접 고른 병원은 4곳까지라 평균이 없다
            items = beds.hospital_comparison(index, inst_id, target)["items"]
            item = next(i for i in items if i["major_code"] == major_code)
            mean = item["per_100_average" if size else "average"]
        spread = "100병상당 대수" if size else "대수"
        line = "" if mean is None else f" · 점선: {'평균' if size else PER_HOSPITAL}"
        st.markdown(f"**병원별 {spread}** · 회색: 비교 병원 · 초록: 우리{line}")
        st.altair_chart(spread_chart(ranked, size, mean), width="stretch")
        if has_trend and st.button("이 장비 도입 추세 보기", on_click=_go_trends, args=(major_code,), key="cmp_to_trends"):
            st.rerun()  # 창(조각)만 다시 도는 것을 화면 전체로 바꾼다
        value_title = "환산 대수" if size else PER_HOSPITAL
        ours = {
            "group": "우리", "value": mine["devices"], "note": "", "value_text": mine_text(mine["devices"]),
            "hospitals_text": "1곳", "mine": True,
        }
        st.altair_chart(
            average_chart([ours, *average_rows(beds.equipment_comparison(index, major_code, inst_id))], value_title),
            width="stretch",
        )
        if show_purchases is not None:
            show_purchases(major_code)
        st.markdown(f"**{'고른 병원' if target == PICKED else target} 병원별 대수** · {len(members):,}곳")
        _table(hospital_table(ranked), {"순위": 64, "병원": 250, "병상": 76, "대수": 70, "100병상당": 96}, width="stretch")
        sido = st.expander("시도별 평균", on_change="rerun", key=_key("sido", inst_id, major_code))
        if sido.open:
            with sido:
                st.altair_chart(
                    average_chart(average_rows(beds.sido_comparison(index, major_code, inst_id)), value_title),
                    width="stretch",
                )

    _show()


def _size_text(size: int | None) -> str:
    return f"{size:,}병상" if size else "병상 수 미확인"


def _found(items: Sequence[Mapping[str, Any]], text: str, field: str) -> list[Mapping[str, Any]]:
    return [
        i for i in items
        if text in compare.searchable_name(i["major"]).replace(" ", "").casefold()
        and field in (beds.ALL_FIELDS, beds.field_of(i["major_code"]))
    ]


def _view_control(counts: Mapping[str, int], key: str) -> str:
    """종수를 붙인 「보기」. 값은 종수 없는 이름이라 종수가 바뀌어도 고른 보기가 남는다."""

    st.session_state.setdefault(key, next(iter(counts)))
    chosen = st.segmented_control("보기", list(counts), format_func=lambda v: f"{v} {counts[v]:,}", key=key)
    return chosen or next(iter(counts))


def _render_picked(
    index: beds.BedIndex, inst_id: str, others: Sequence[str], text: str, field: str
) -> str | None:
    if not others:
        st.write("비교할 병원을 고르세요")
        return None
    items = _found(beds.picked_comparison(index, inst_id, others), text, field)
    st.markdown(f"고른 병원 {len(others):,}곳 · 실제 신고 대수이고, 적정 대수가 아닙니다 · 줄을 누르면 자세히")
    view = _view_control({v: len(beds.picked_view(items, v)) for v in beds.PICKED_VIEWS}, "cmp_picked_view")
    found = beds.picked_view(items, view)
    if not found:
        st.write("찾는 장비가 없습니다." if text else "해당하는 장비가 없습니다.")
        return None
    heads: list[str] = []
    for key in (inst_id, *others):
        hospital = index.hospitals[key]
        head = f"{'우리' if key == inst_id else hospital['inst']} ({_size_text(hospital['beds'])})"
        heads.append(head if head not in heads else f"{head} · {hospital['sido']} {hospital['sigungu']}")
    rows = [{"장비": i["major"], **dict(zip(heads, i["counts"], strict=True))} for i in found]
    # 고른 병원 칸은 「양산부산대학교병원 (1,200병상)」이 다 보이는 폭, 장비·우리 칸은 좁은 화면에서도 같이 보이는 폭. 넘치면 표 안에서 옆으로 민다.
    widths = {"장비": 150, heads[0]: 120, **dict.fromkeys(heads[1:], 230)}
    return _row_table(rows, found, inst_id, *others, text, field, view, widths=widths)


def _render_average(index: beds.BedIndex, inst_id: str, target: str, text: str, field: str) -> str | None:
    hospital = beds.hospital_comparison(index, inst_id, target)
    size, members = hospital["beds"], hospital["hospitals"]
    enough = members >= beds.MIN_HOSPITALS
    if not enough:
        st.markdown(f"{target}: {FEW_TEXT}({members:,}곳)이라 평균을 내지 않습니다 · 줄을 누르면 자세히")
    elif size:
        st.markdown(f"비교 병원 {members:,}곳 · 평균은 {size:,}병상 크기로 바꾼 대수이고, 적정 대수가 아닙니다")
    else:
        st.markdown(f"비교 병원 {members:,}곳 · 병상 수를 몰라 환산하지 못하고 병원당 평균 대수와 견줍니다. 적정 대수가 아닙니다")
    items = _found(hospital["items"], text, field)
    searched = bool(text)
    if not enough:
        found = beds.arrange(items, sort=beds.BY_OWNED, searched=searched)
        if not found:
            st.write("찾는 장비가 없습니다." if searched else "해당하는 장비가 없습니다.")
            return None
        rows = [
            {"장비": i["major"], "우리": i["devices"], "보유 병원": f"{i['holders']:,}/{i['hospitals']:,}곳"} for i in found
        ]
        return _row_table(rows, found, inst_id, target, text, field)

    rare = bool(st.session_state.get("cmp_rare"))
    counts = {v: len(beds.arrange(items, v, searched=searched, rare=rare)) for v in beds.VIEWS}
    c_view, c_order = st.columns([3.4, 1.3], vertical_alignment="bottom")
    with c_view:
        view = _view_control(counts, "cmp_view")
    order = beds.BY_GAP
    if view == beds.SHOW_MISSING:
        if not searched:  # 찾을 때는 절반 규칙 없이 모두 보인다
            hidden = len(beds.arrange(items, view, rare=True)) - len(beds.arrange(items, view))
            st.markdown("비교 병원 절반 이상이 가진 장비부터 보입니다 · 보유 병원이 많은 순")
            if hidden:
                st.toggle(f"절반 미만이 가진 {hidden:,}종도 보기", key="cmp_rare")
    else:
        st.session_state.setdefault("cmp_order", beds.BY_GAP)
        order = c_order.selectbox("정렬", beds.SORTS, key="cmp_order")
    found = beds.arrange(items, view, order, searched=searched, rare=rare)
    if not found:
        st.write("찾는 장비가 없습니다." if searched else "해당하는 장비가 없습니다.")
        return None
    show_all = bool(st.session_state.get("cmp_show_all"))
    visible = found if show_all else found[:DEFAULT_ROWS]
    c_count, c_all = st.columns([3, 1.2], vertical_alignment="center")
    c_count.markdown(f"{len(found):,}종 중 {len(visible):,}종")
    if len(found) > DEFAULT_ROWS:
        c_all.toggle("모두 보기", key="cmp_show_all")
    line = "평균" if size else PER_HOSPITAL
    st.caption(
        f"● 우리 · 점선: {line} · 막대: {line}과의 차이 · 왼쪽 끝 0대 · 오른쪽 끝 {line}의 2배(▶ 는 그보다 많음) · 줄을 누르면 자세히"
    )
    event = st.altair_chart(
        ratio_chart(ratio_rows(visible), size), on_select="rerun", selection_mode="pick", width="stretch",
        key=_key("chart", inst_id, target, field, view, order, rare, text, show_all),
    )
    numbers = st.expander("수치 표", on_change="rerun", key="compare_numbers")
    if numbers.open:
        with numbers:
            _table(item_table(found, size), {"장비": 210, "우리": 60, "보유 병원": 110}, width="stretch")
    return compare.selected_value(event, "pick", "major_code")


def basis_text(index: beds.BedIndex, meta: Mapping[str, str], per_hospital: bool = False) -> str:
    unknown = sum(not h["beds"] for h in index.hospitals.values())
    average = PER_HOSPITAL if per_hospital else "환산 평균"
    converted = (
        f"고른 병원의 병상 수를 모르면 {PER_HOSPITAL} 대수와 견줍니다."
        if per_hospital
        else "환산 평균은 여기에 고른 병원의 병상 수를 곱한 값입니다."
    )
    fields = " · ".join(f"{name}({'·'.join(codes)})" for name, codes in beds.FIELDS.items())
    return (
        "- 평균은 비교 병원의 전체 대수 ÷ 전체 병상입니다. 그 장비가 없는 병원의 병상도 넣고, 고른 병원 자신은 뺍니다. "
        f"{converted}\n"
        f"- 병원 {len(index.hospitals):,}곳 가운데 병상 수를 확인하지 못한 {unknown:,}곳은 평균의 대수·병상·병원 수에서 뺐습니다.\n"
        f"- 비슷한 규모는 고른 병원 병상 수의 ±{beds.SIMILAR_PERCENT}% 병원(종별 무관)입니다.\n"
        f"- 비교 병원이 {beds.MIN_HOSPITALS}곳 미만이면 평균을 내지 않습니다.\n"
        f"- 평균보다 적음·평균과 비슷·평균보다 많음은 우리가 1대 이상 가진 장비만 셉니다. 우리와 {average}의 차이가 {beds.NEAR}대 미만이면 "
        "「평균과 비슷」입니다.\n"
        f"- 비율 차이 큰 순은 |우리 − {average}| ÷ {average}이 큰 순이고, {average} {beds.RATIO_MIN_AVERAGE}대 미만인 장비는 뒤에 놓습니다.\n"
        "- 우리가 0대인 장비는 비교 병원 절반 이상이 가진 것만 보입니다. 장비를 찾으면 모두 보입니다. "
        "「우리가 없는 장비」 보기에서는 절반 미만이 가진 것도 켜서 볼 수 있습니다.\n"
        f"- 장비 분야는 장비 대분류 코드의 앞글자로 나눕니다: {fields}.\n"
        "- 순위는 1대 이상 가진 병원만 100병상당 대수가 많은 순이고 같은 값은 공동 순위입니다.\n"
        f"- 장비: 건강보험심사평가원 의료장비 상세 현황 {meta.get('holdings_year', '')}년 신고 대수. "
        f"병상: {meta.get('holdings_beds_source', '전국 병의원 및 약국 현황 시설정보')}의 입원 병상. 두 자료의 시점이 다릅니다. "
        "보유 대수는 기관이 신고한 값이라 실제와 다를 수 있습니다."
    )


def _put_peers(ids: Sequence[str]) -> None:
    st.session_state["cmp_others"] = list(ids)


def render(path: Path, show_purchases: Callable[[str], None] | None = None) -> None:
    index = _index(str(path))
    if index is None or not index.hospitals:  # holdings 표가 없는 옛 스냅샷
        st.info("병원별 보유 자료가 아직 없습니다. 새 도입 추세 자료를 올리면 보입니다.")
        return
    meta = trends.meta(path)
    year = meta.get("holdings_year", "")

    def name(inst_id: str) -> str:
        h = index.hospitals[inst_id]
        return f"{h['inst']} ({h['kind']} · {h['sido']} {h['sigungu']})"

    ids = sorted(index.hospitals, key=lambda i: index.hospitals[i]["inst"])
    bar = theme.filter_bar("radar_compare")
    c_pick, c_target, c_field, c_find = bar.columns([3, 2, 1.7, 2])
    if st.session_state.get("cmp_inst") not in (None, *index.hospitals):  # 자료가 바뀌어 없어진 병원
        del st.session_state["cmp_inst"]
    st.session_state.setdefault("cmp_inst", default_hospital(index))
    inst_id = c_pick.selectbox(
        "병원", ids, index=None, format_func=name,
        placeholder="병원 이름을 입력해 고르세요 (상급종합·종합·병원)", key="cmp_inst",
    )
    names = targets(index.hospitals.get(inst_id))
    if st.session_state.get("cmp_target") not in names:
        st.session_state["cmp_target"] = names[0]
    target = c_target.selectbox("비교 대상", names, key="cmp_target")
    present = {beds.field_of(code) for code in index.devices}
    fields = [beds.ALL_FIELDS, *(f for f in beds.FIELDS if f in present)]
    if st.session_state.get("cmp_field") not in fields:
        st.session_state["cmp_field"] = beds.ALL_FIELDS
    field = c_field.selectbox("장비 분야", fields, key="cmp_field")
    others: list[str] = []
    if target == PICKED:
        st.session_state["cmp_others"] = [
            i for i in st.session_state.get("cmp_others", []) if i in index.hospitals and i != inst_id
        ]
        others = bar.multiselect(
            "비교할 병원", [i for i in ids if i != inst_id], format_func=name,
            max_selections=MAX_PICKED, placeholder=f"최대 {MAX_PICKED}곳", key="cmp_others",
        )
        peers = beds.nearby_peers(index, inst_id, MAX_PICKED) if inst_id else []
        if peers:
            me = index.hospitals[inst_id]
            bar.button(
                f"{beds.short_sido(me['sido'])} {me['kind']} 넣기",
                on_click=_put_peers, args=(peers,), key="cmp_peers",
            )
    text = c_find.text_input("장비 찾기", placeholder="예: 인공호흡기, MRI", key="cmp_find").replace(" ", "").casefold()

    if inst_id is None:
        st.write("병원을 고르면 장비마다 다른 병원과 비교합니다.")
    else:
        with theme.sheet("compare_hospital"):
            hospital = index.hospitals[inst_id]
            st.markdown(f"**{hospital['inst']}** · {hospital['kind']} · {_size_text(hospital['beds'])} · {year}년 신고")
            if target == PICKED:
                picked = _render_picked(index, inst_id, others, text, field)
            else:
                picked = _render_average(index, inst_id, target, text, field)
        if picked:
            has_trend = picked in _trend_majors(str(path))
            _open_detail(index, picked, inst_id, target, others, year, has_trend, show_purchases)
    with st.expander("집계 기준"):
        st.markdown(basis_text(index, meta, bool(inst_id) and not index.hospitals[inst_id]["beds"]))
