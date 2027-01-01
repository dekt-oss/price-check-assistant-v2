"""의료장비 최신동향 「병상당 비교」 탭: 병상 100개당 장비 대수를 병원 묶음 평균과 견준다.

계산은 services/bed_comparison.py 가 맡고(정의: docs/metrics/price.md 11절), 이 모듈은 그림·표·화면만 그린다.
사실만 보여 주고 많다·적다를 판정하지 않는다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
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

BED_COMPARE_VIEW_V4 = True

BY_HOSPITAL = "병원 기준"
BY_EQUIPMENT = "장비 기준"
BY_KIND = "전국·종별"
BY_SIDO = "시도별"
TOP_LABEL = "상급종합"
SAME_SIDO = "같은 시도"
FEW_TEXT = f"비교 병원 {beds.MIN_HOSPITALS}곳 미만"
ZERO_AVERAGE_TEXT = "평균 0 · 지수 없음"
DEFAULT_ROWS = 15
INDEX_LIMIT = 200
DEFAULT_MAJOR = "B301"  # 자기공명영상진단기(MRI)
_ROUND = "bed_compare_round"
_HEAD = 26  # 그림 맨 위 눈금·칸 제목 줄 높이
_ROW = 34


def group_label(name: str) -> str:
    return TOP_LABEL if name == beds.TOP_KIND else name


def group_names(hospital: Mapping[str, Any]) -> dict[str, str]:
    """{버튼 글자: 계산 쪽 묶음 이름}. 병상 수를 모르는 병원은 동종 규모를 정할 수 없어 뺀다."""

    names = {beds.ALL: beds.ALL, TOP_LABEL: beds.TOP_KIND, beds.SIMILAR: beds.SIMILAR, SAME_SIDO: hospital["sido"]}
    if not hospital["beds"]:
        del names[beds.SIMILAR]
    return names


def default_group(hospital: Mapping[str, Any]) -> str:
    if hospital["kind"] == beds.TOP_KIND:
        return TOP_LABEL
    return beds.SIMILAR if hospital["beds"] else beds.ALL


def _per_100(value: float | None) -> str:
    return "—" if value is None else f"{value:,.2f}"


def index_rows(items: Sequence[Mapping[str, Any]], group: str) -> list[dict[str, Any]]:
    """병원 기준 그림의 줄. 지수 = 우리 100병상당 ÷ 고른 평균 × 100, 평균이 0이면 지수가 없다."""

    rows = []
    for item in items:
        average = item["groups"][group]["average"]
        index = item["per_100_beds"] / average * 100 if average else None
        over = index is not None and index > INDEX_LIMIT
        rows.append({
            "major_code": item["major_code"],
            "major": item["major"],
            "dot": None if over else index,
            "note": ZERO_AVERAGE_TEXT if index is None else "",
            "over": f"{index:,.0f} ▶" if over else "",
            "index_text": ZERO_AVERAGE_TEXT if index is None else f"{index:,.0f}",
            "average_text": _per_100(average),
            "per_100_text": _per_100(item["per_100_beds"]),
            "devices_text": f"{item['devices']:,}대",
        })
    return rows


def _chart_parts(frame: pd.DataFrame, key: str, name: str, domain_max: float, heads: Sequence[str]) -> dict[str, Any]:
    """두 그림이 같이 쓰는 틀: 왼쪽 이름, 가운데 눈금, 오른쪽 숫자 두 칸, 줄 전체를 덮는 투명 막대."""

    frame = frame.assign(_start=0.0, _end=float(domain_max))
    bottom = _HEAD + len(frame) * _ROW
    x_scale = alt.Scale(
        domain=[0, domain_max],
        nice=False,
        range=[alt.ExprRef("width < 480 ? 112 : 176"), alt.ExprRef("width < 480 ? width - 130 : width - 156")],
    )
    y_scale = alt.Scale(range=[_HEAD, bottom])
    y = alt.Y(f"{key}:N", sort=list(frame[key]), title=None, axis=None, scale=y_scale)
    line = alt.Y(f"{key}:N", sort=list(frame[key]), title=None, axis=None, scale=y_scale, bandPosition=1)
    base = alt.Chart(frame).encode(y=y)
    right = (alt.ExprRef("width - 66"), alt.ExprRef("width - 4"))

    def text(field: str, x: Any, align: str = "right", **mark: Any) -> alt.Chart:
        return base.mark_text(align=align, fontSize=13, color=theme.TEXT, **mark).encode(x=x, text=f"{field}:N")

    head = [
        alt.Chart(pd.DataFrame([{"t": title}]))
        .mark_text(align="right", fontSize=13, fontWeight=600, color=theme.TEXT)
        .encode(x=alt.value(at), y=alt.value(10), text="t:N")
        for title, at in zip(heads, right, strict=True)
    ]
    return {
        "x_scale": x_scale,
        "base": base,
        "bottom": bottom,
        "text": text,
        "back": [
            alt.Chart(frame).mark_rule(color=theme.BORDER).encode(y=line, x=alt.value(0), x2=alt.value("width")),
            *head,
            text(name, alt.value(0), "left", fontWeight=600, limit=alt.ExprRef("width < 480 ? 106 : 170")),
        ],
        "right": right,
    }


def _finish(layers: Sequence[alt.Chart], parts: Mapping[str, Any], key: str, tooltip: Sequence[Any]) -> alt.LayerChart:
    hit = (
        parts["base"]
        .mark_bar(size=_ROW, opacity=0, cursor="pointer")
        .encode(x=alt.value(0), x2=alt.value("width"), tooltip=list(tooltip))
        .add_params(alt.selection_point(name="pick", fields=[key], on="click", empty=False, toggle=False))
    )
    return alt.layer(*layers, hit).properties(height=parts["bottom"] + 4).configure_view(stroke=None)


def _ticks(values: Sequence[tuple[float, str]], x_scale: alt.Scale) -> alt.Chart:
    return (
        alt.Chart(pd.DataFrame(values, columns=["v", "t"]))
        .mark_text(fontSize=13, color=theme.TEXT)
        .encode(x=alt.X("v:Q", scale=x_scale, title=None, axis=None), y=alt.value(10), text="t:N")
    )


def index_chart(rows: Sequence[Mapping[str, Any]], group: str) -> alt.LayerChart:
    """고른 평균을 100으로 놓은 점 그림. 200을 넘으면 오른쪽 끝에 실제 지수와 화살표."""

    parts = _chart_parts(pd.DataFrame(rows), "major_code", "major", INDEX_LIMIT, ("100병상당", "보유"))
    base, text, x_scale = parts["base"], parts["text"], parts["x_scale"]
    dot_x = alt.X("dot:Q", scale=x_scale, title=None, axis=None)
    edge = alt.X("_end:Q", scale=x_scale, title=None, axis=None)
    reference = (
        alt.Chart(pd.DataFrame([{"v": 100}]))
        .mark_rule(color=theme.PRIMARY, strokeDash=[3, 3])
        .encode(x=alt.X("v:Q", scale=x_scale, title=None, axis=None), y=alt.value(_HEAD), y2=alt.value(parts["bottom"]))
    )
    layers = [
        *parts["back"],
        _ticks([(0, "0"), (100, "100"), (INDEX_LIMIT, str(INDEX_LIMIT))], x_scale),
        base.mark_rule(color=compare.PEER_COLOR).encode(x=alt.X("_start:Q", scale=x_scale, title=None, axis=None), x2="_end:Q"),
        reference,
        base.transform_filter("isValid(datum.dot)").mark_point(size=110, filled=True, color=theme.PRIMARY, opacity=1).encode(x=dot_x),
        # 흰 테두리 글자를 먼저 깔아 가로줄이 숫자를 지나가지 않게 한다.
        text("over", edge, stroke=theme.SURFACE, strokeWidth=6),
        base.mark_text(align="right", fontSize=13, fontWeight=700, color=theme.PRIMARY).encode(x=edge, text="over:N"),
        text("note", edge, stroke=theme.SURFACE, strokeWidth=6),
        text("note", edge),
        text("per_100_text", alt.value(parts["right"][0])),
        text("devices_text", alt.value(parts["right"][1])),
    ]
    return _finish(layers, parts, "major_code", [
        alt.Tooltip("major:N", title="장비"),
        alt.Tooltip("index_text:N", title=f"지수({group} 평균 = 100)"),
        alt.Tooltip("per_100_text:N", title="우리 100병상당"),
        alt.Tooltip("average_text:N", title=f"{group} 평균"),
        alt.Tooltip("devices_text:N", title="보유"),
    ])


def average_rows(stats: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """막대 그림의 줄. 병원이 5곳 미만인 묶음은 막대 대신 글자를 쓴다."""

    return [
        {
            "group": s["group"],
            "label": group_label(s["group"]),
            "value": s["average"],
            "note": FEW_TEXT if s["average"] is None else "",
            "value_text": _per_100(s["average"]),
            "hospitals_text": f"{s['hospitals']:,}곳",
            "mine": False,
        }
        for s in stats
    ]


def average_chart(rows: Sequence[Mapping[str, Any]]) -> alt.LayerChart:
    """묶음별 100병상당 대수 가로 막대(0부터). 우리 병원 줄이 있으면 그 줄만, 없으면 「전국」 기준 줄만 빼고 초록."""

    frame = pd.DataFrame(rows)
    frame["value"] = frame["value"].astype(float)
    top = max((r["value"] or 0 for r in rows), default=0) or 1
    has_mine = bool(frame["mine"].any())
    frame["green"] = frame["mine"] if has_mine else frame["group"] != beds.ALL
    parts = _chart_parts(frame, "group", "label", top, ("100병상당", "병원 수"))
    base, text, x_scale = parts["base"], parts["text"], parts["x_scale"]
    layers = [
        *parts["back"],
        base.transform_filter("isValid(datum.value)")
        .mark_bar(size=14)
        .encode(
            x=alt.X("value:Q", scale=x_scale, title=None, axis=None),
            x2="_start:Q",
            color=alt.Color(
                "green:N",
                scale=alt.Scale(domain=[True, False], range=[theme.PRIMARY, compare.MEDIAN_COLOR]),
                legend=None,
            ),
        ),
        text("note", alt.X("_start:Q", scale=x_scale, title=None, axis=None), "left"),
        text("value_text", alt.value(parts["right"][0])),
        text("hospitals_text", alt.value(parts["right"][1])),
    ]
    return _finish(layers, parts, "group", [
        alt.Tooltip("label:N", title="묶음"),
        alt.Tooltip("value_text:N", title="100병상당 대수"),
        alt.Tooltip("hospitals_text:N", title="병원 수"),
    ])


def converted_text(group: str, stat: Mapping[str, Any], devices: int) -> tuple[str, str] | None:
    """고른 묶음 평균을 우리 병상에 적용한 대수와 차이. 차이는 화면에 보인 환산 대수로 뺀다."""

    raw = stat["devices_at_average"]
    if raw is None:
        return None
    digits = 0 if raw >= 10 else 1  # 작은 병원에서 0.4대가 0대로 보이지 않게
    shown = round(raw, digits)
    gap = f"{devices - shown:+,.{digits}f}".replace("-", "−")
    if float(devices) == shown:
        gap = "0"
    return (
        f"{group} 평균을 우리 병상에 적용하면 약 {shown:,.{digits}f}대",
        f"우리 병원 {devices:,}대 · 환산값과 {gap}대",
    )


def item_table(items: Sequence[Mapping[str, Any]], group: str, label: str) -> list[dict[str, Any]]:
    rows = []
    for item in items:
        average, mine = item["groups"][group]["average"], item["per_100_beds"]
        rows.append({
            "장비": item["major"],
            "보유(대)": item["devices"],
            "100병상당": None if mine is None else round(mine, 2),
            f"{label} 평균": None if average is None else round(average, 2),
            "지수": round(mine / average * 100) if average and mine is not None else None,
        })
    return rows


def hospital_table(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """묶음 안 병원 목록. 우리 병원은 제 순위를 단 채 맨 위에 둔다(긴 목록에서도 바로 보이게)."""

    first_at: dict[float, int] = {}
    for position, row in enumerate(rows, 1):
        first_at.setdefault(row["per_100_beds"], position)
    return [
        {
            "순위": first_at[row["per_100_beds"]],
            "병원": f"● {row['inst']} (우리)" if row["is_me"] else row["inst"],
            "병상": row["beds"],
            "보유(대)": row["devices"],
            "100병상당": round(row["per_100_beds"], 2),
        }
        for row in sorted(rows, key=lambda r: not r["is_me"])
    ]


@st.cache_resource(ttl=3600, max_entries=1, show_spinner="병원별 보유 자료를 불러오는 중…")
def _index(path: str) -> beds.BedIndex | None:
    return beds.load_index(Path(path))


def _next_round() -> None:
    """그림·표의 key 를 바꿔 선택을 비운다: 닫은 창이 다시 열리지 않고 같은 줄을 다시 누를 수 있다."""

    st.session_state[_ROUND] = st.session_state.get(_ROUND, 0) + 1


def _key(*parts: object) -> str:
    return "::".join(map(str, ("bed_compare", *parts, st.session_state.get(_ROUND, 0))))


def _table(rows: list[dict[str, Any]], widths: Mapping[str, int], **kwargs: Any) -> Any:
    config = number_column_config(rows)
    for name in rows[0]:
        column = config.get(name) or st.column_config.Column(name)
        if name == "100병상당" or name.endswith(" 평균"):
            column = st.column_config.NumberColumn(name, format="%.2f")
        config[name] = {**column, "width": widths.get(name, 92)}
    return st.dataframe(
        rows, hide_index=True, placeholder="—", row_height=36,
        height=36 * (min(len(rows), DEFAULT_ROWS) + 1) + 2, column_config=config, **kwargs,
    )


def _pick_from_chart(chart: alt.LayerChart, field: str, *key: object) -> str | None:
    event = st.altair_chart(chart, on_select="rerun", selection_mode="pick", width="stretch", key=_key(*key))
    return compare.selected_value(event, "pick", field)


def _open_detail(
    index: beds.BedIndex, major_code: str, group: str, label: str, year: str, hospital: Mapping[str, Any] | None = None
) -> None:
    """장비 상세 창. ``hospital`` 은 hospital_comparison 결과이고, 장비 기준에서는 없다."""

    inst_id = hospital["inst_id"] if hospital else None

    @st.dialog(index.majors[major_code], width="large", on_dismiss=_next_round)
    def _show() -> None:
        if hospital:
            item = next(i for i in hospital["items"] if i["major_code"] == major_code)
            size = f"{hospital['beds']:,}병상" if hospital["beds"] else "병상 수 미확인"
            st.markdown(f"우리 병원 **{item['devices']:,}대** · {size} · 장비 {year}년")
            rows = average_rows([{"group": g, **item["groups"][g]} for g in group_names(hospital).values()])
            if hospital["beds"]:
                rows.insert(0, {
                    "group": "우리 병원", "label": "우리 병원", "value": item["per_100_beds"], "note": "",
                    "value_text": _per_100(item["per_100_beds"]), "hospitals_text": "1곳", "mine": True,
                })
            st.altair_chart(average_chart(rows), width="stretch")
            converted = converted_text(label, item["groups"][group], item["devices"])
            if converted:
                st.markdown(f"**{converted[0]}**  \n{converted[1]}")
        members = beds.group_hospitals(index, major_code, group, inst_id)
        table = hospital_table(members)
        mine = next((row for row, member in zip(table, sorted(members, key=lambda r: not r["is_me"]), strict=True) if member["is_me"]), None)
        place = f" · 우리 병원 {mine['순위']:,}번째(많은 순)" if mine else ""
        st.markdown(f"**{label} 병원별 100병상당 대수** · {len(members):,}곳{place}")
        if table:
            _table(table, {"순위": 64, "병원": 250, "병상": 76, "보유(대)": 82, "100병상당": 96}, width="stretch")

    _show()


def _render_equipment(index: beds.BedIndex, year: str, c_major: Any, c_view: Any) -> None:
    codes = sorted(index.majors, key=lambda code: (-sum(index.devices[code].values()), index.majors[code]))
    st.session_state.setdefault("bed_major", DEFAULT_MAJOR if DEFAULT_MAJOR in codes else codes[0])
    code = c_major.selectbox("장비 선택", codes, format_func=lambda c: compare.searchable_name(index.majors[c]), key="bed_major")
    st.session_state.setdefault("bed_split", BY_KIND)
    view = c_view.segmented_control("나누기", [BY_KIND, BY_SIDO], key="bed_split") or BY_KIND
    sheet = theme.sheet("bed_equipment")
    stats = beds.equipment_comparison(index, code)
    kinds = (beds.ALL, *trends.HOLDING_KINDS)
    if view == BY_KIND:
        stats = [s for s in stats if s["group"] in kinds]
    else:
        stats = sorted(
            (s for s in stats if s["group"] not in kinds),
            key=lambda s: (s["average"] is None, -(s["average"] or 0), s["group"]),
        )
    with sheet:
        st.markdown(theme.section_title_html(f"{index.majors[code]} 100병상당 대수", f"장비 {year}년 · 막대를 누르면 병원별 값"), unsafe_allow_html=True)
        picked = _pick_from_chart(average_chart(average_rows(stats)), "group", "equipment", code, view)
    if picked:
        _open_detail(index, code, picked, group_label(picked), year)


def _render_hospital(index: beds.BedIndex, year: str, c_pick: Any, c_other: Any) -> None:
    def name(inst_id: str) -> str:
        h = index.hospitals[inst_id]
        return f"{h['inst']} ({h['kind']} · {h['sido']} {h['sigungu']})"

    inst_id = c_pick.selectbox(
        "병원",
        sorted(index.hospitals, key=lambda i: index.hospitals[i]["inst"]),
        index=None,
        format_func=name,
        placeholder="병원 이름을 입력해 고르세요 (상급종합·종합·병원)",
        key="bed_inst",
    )
    if inst_id is None:
        st.write("병원을 고르면 장비마다 다른 병원 평균과 비교합니다.")
        return
    with theme.sheet("bed_hospital"):
        _render_hospital_result(index, year, inst_id)


def _render_hospital_result(index: beds.BedIndex, year: str, inst_id: str) -> None:
    hospital = beds.hospital_comparison(index, inst_id)
    size = f"{hospital['beds']:,}병상" if hospital["beds"] else "병상 수 미확인"
    st.markdown(f"**{hospital['inst']}** · {group_label(hospital['kind'])} · {size} · 장비 {year}년")

    names = group_names(hospital)
    fallback = default_group(hospital)
    st.session_state.setdefault(f"bed_group::{inst_id}", fallback)
    label = st.segmented_control("비교할 평균", list(names), key=f"bed_group::{inst_id}") or fallback
    group = names[label]
    shown_label = group if label == SAME_SIDO else label
    c_find, c_all = st.columns([3, 1.2], vertical_alignment="bottom")
    text = c_find.text_input("장비 찾기", placeholder="예: 인공호흡기, MRI", key="bed_find").replace(" ", "").casefold()
    found = [i for i in hospital["items"] if text in compare.searchable_name(i["major"]).replace(" ", "").casefold()]
    members = hospital["group_hospitals"][group]
    enough = members >= beds.MIN_HOSPITALS
    charted = hospital["beds"] and enough
    show_all = charted and c_all.toggle("모두 보기", disabled=len(found) <= DEFAULT_ROWS, key="bed_show_all")
    if not found:
        st.write("찾는 장비가 없습니다.")
        return
    widths = {"장비": 210, "보유(대)": 82, "지수": 70, f"{shown_label} 평균": 130}
    table = item_table(found, group, shown_label)
    picked = None
    if charted:
        st.markdown(f"**100 = {shown_label} 평균** · {members:,}곳 · 초록 점은 우리 병원 · 줄을 누르면 자세히")
        visible = found if show_all else found[:DEFAULT_ROWS]
        picked = _pick_from_chart(
            index_chart(index_rows(visible, group), shown_label), "major_code", "hospital", inst_id, group, text, show_all
        )
        with st.expander("수치 표"):
            _table(table, widths, width="stretch")
    else:
        # 우리 병상이나 평균이 없으면 지수를 못 내므로, 계산되는 칸만 표로 보인다.
        reason = f"{shown_label}: {FEW_TEXT}({members}곳)" if not enough else "병상 수를 몰라 우리 100병상당 값은 없습니다"
        st.markdown(f"{reason} · 줄을 누르면 자세히")
        table = [{k: v for k, v in row.items() if any(r[k] is not None for r in table)} for row in table]
        event = _table(
            table, widths, width="stretch", on_select="rerun", selection_mode="single-row",
            key=_key("table", inst_id, group, text),
        )
        row = compare.selected_row_index(event)
        picked = found[row]["major_code"] if row is not None and row < len(found) else None
    if picked:
        _open_detail(index, picked, group, shown_label, year, hospital)


def basis_text(index: beds.BedIndex, meta: Mapping[str, str]) -> str:
    unknown = sum(not h["beds"] for h in index.hospitals.values())
    return (
        f"- 평균은 묶음 안 병원의 전체 대수 ÷ 전체 병상 × 100 입니다. 그 장비가 없는 병원의 병상도 넣습니다.\n"
        f"- 병원 {len(index.hospitals):,}곳 가운데 병상 수를 확인하지 못한 {unknown:,}곳은 평균과 총대수에서 뺐습니다.\n"
        f"- 동종 규모는 우리 병상 수의 ±{beds.SIMILAR_PERCENT}% 병원(종별 무관)입니다. 우리 병원도 조건에 맞는 묶음에 들어갑니다.\n"
        f"- 병원이 {beds.MIN_HOSPITALS}곳 미만인 묶음은 평균을 내지 않습니다.\n"
        f"- 장비: 건강보험심사평가원 의료장비 상세 현황 {meta.get('holdings_year', '')}년 신고 대수. "
        f"병상: {meta.get('holdings_beds_source', '전국 병의원 및 약국 현황 시설정보')}의 입원 병상. 두 자료의 시점이 다릅니다."
    )


def render(path: Path) -> None:
    index = _index(str(path))
    if index is None or not index.hospitals:  # holdings 표가 없는 옛 스냅샷
        st.info("병원별 보유 자료가 아직 없습니다. 새 도입 추세 자료를 올리면 보입니다.")
        return
    for key in ("bed_inst", "bed_major"):  # 기준을 바꿔 잠시 안 그려도 고른 값을 지킨다
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]
    meta = trends.meta(path)
    year = meta.get("holdings_year", "")
    bar = theme.filter_bar("radar_bed")
    c_mode, c_pick, c_other = bar.columns([1.6, 3.4, 2], vertical_alignment="bottom")
    st.session_state.setdefault("bed_mode", BY_EQUIPMENT)
    mode = (
        c_mode.segmented_control(
            "비교 방식", [BY_HOSPITAL, BY_EQUIPMENT], key="bed_mode", label_visibility="collapsed"
        )
        or BY_EQUIPMENT
    )
    (_render_hospital if mode == BY_HOSPITAL else _render_equipment)(index, year, c_pick, c_other)
    with st.expander("집계 기준"):
        st.markdown(basis_text(index, meta))
