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

BED_COMPARE_VIEW_V6 = True

PICKED = "병원 직접 고르기"
DEFAULT_HOSPITAL = "인제대학교부산백병원"
MAX_PICKED = 4
FEW_TEXT = f"비교 병원 {beds.MIN_HOSPITALS}곳 미만"
PER_HOSPITAL = "병원당 평균"
DEFAULT_ROWS = 15
RATIO_LIMIT = 200  # 그림의 오른쪽 끝 = 평균의 2배
_ROUND = "compare_round"
_HEAD = 26  # 그림 맨 위 눈금·칸 제목 줄 높이
_ROW = 34


def count_text(value: float | None) -> str:
    """평균 대수 글자. 0 은 아니지만 0.0 으로 보일 값은 「0.1대 미만」."""

    if value is None:
        return "—"
    if value == 0:
        return "0대"
    return "0.1대 미만" if value < 0.05 else f"{value:,.1f}대"


def mine_text(devices: int) -> str:
    return f"{devices:,}대" if devices else "없음"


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
    """점 그림의 줄. 점 위치 = 우리 ÷ 평균 × 100. 평균이 0이면 점이 없고, 2배를 넘으면 화살표."""

    rows = []
    for item in items:
        average = item["average"]
        ratio = item["devices"] / average * 100 if average else None
        over = ratio is not None and ratio > RATIO_LIMIT
        rows.append({
            "major_code": item["major_code"],
            "major": item["major"],
            "dot": None if over else ratio,
            "over": "▶" if over else "",
            "mine_text": mine_text(item["devices"]),
            "average_text": count_text(average),
            "holders_text": f"{item['holders']:,}/{item['hospitals']:,}곳",
        })
    return rows


def _at(narrow: int, wide: int) -> alt.ExprRef:
    return alt.ExprRef(f"width < 480 ? width - {narrow} : width - {wide}")


def _chart_parts(
    frame: pd.DataFrame,
    key: str,
    name: str,
    domain_max: float,
    heads: Sequence[tuple[Any, Any, Any]],
    *,
    left: tuple[int, int],
    end: alt.ExprRef,
) -> dict[str, Any]:
    """두 그림이 같이 쓰는 틀: 왼쪽 이름, 가운데 눈금, 오른쪽 숫자 칸, 줄 전체를 덮는 투명 막대.

    ``heads`` 는 (칸 제목, 오른쪽 끝 x, 세로 밀기), ``left`` 는 (좁은 폭, 넓은 폭)의 눈금 시작점."""

    frame = frame.assign(_start=0.0, _end=float(domain_max))
    bottom = _HEAD + len(frame) * _ROW
    x_scale = alt.Scale(
        domain=[0, domain_max], nice=False, range=[alt.ExprRef(f"width < 480 ? {left[0]} : {left[1]}"), end]
    )
    y_scale = alt.Scale(range=[_HEAD, bottom])
    y = alt.Y(f"{key}:N", sort=list(frame[key]), title=None, axis=None, scale=y_scale)
    line = alt.Y(f"{key}:N", sort=list(frame[key]), title=None, axis=None, scale=y_scale, bandPosition=1)
    base = alt.Chart(frame).encode(y=y)

    def text(field: str, x: Any, align: str = "right", **mark: Any) -> alt.Chart:
        return base.mark_text(align=align, fontSize=13, color=theme.TEXT, **mark).encode(x=x, text=f"{field}:N")

    head = [
        alt.Chart(pd.DataFrame([{"_": 0}]))
        .mark_text(text=title, align="right", dy=dy, fontSize=13, fontWeight=600, color=theme.TEXT)
        .encode(x=alt.value(at), y=alt.value(12))
        for title, at, dy in heads
    ]
    return {
        "x_scale": x_scale,
        "base": base,
        "bottom": bottom,
        "text": text,
        "back": [
            alt.Chart(frame).mark_rule(color=theme.BORDER).encode(y=line, x=alt.value(0), x2=alt.value("width")),
            *head,
            text(name, alt.value(0), "left", fontWeight=600, limit=alt.ExprRef(f"width < 480 ? {left[0] - 6} : {left[1] - 6}")),
        ],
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


def ratio_chart(rows: Sequence[Mapping[str, Any]], size: int | None) -> alt.LayerChart:
    """평균을 가운데 점선으로 놓은 점 그림. ``size`` 는 고른 병원 병상 수(모르면 None)."""

    average = (
        alt.ExprRef(f"width < 480 ? '환산 평균' : '{size:,}병상 환산 평균'") if size else PER_HOSPITAL
    )
    # 좁은 폭에서는 환산 평균과 보유 병원을 한 칸에 두 줄로 쌓는다. 세 칸을 나란히 두면 점 눈금 자리가 남지 않는다.
    at_mine, at_average, at_holders = _at(92, 224), _at(4, 96), _at(4, 4)
    upper, lower = alt.ExprRef("width < 480 ? -7 : 0"), alt.ExprRef("width < 480 ? 7 : 0")
    parts = _chart_parts(
        pd.DataFrame(rows), "major_code", "major", RATIO_LIMIT,
        (("우리", at_mine, 0), (average, at_average, upper), ("보유 병원", at_holders, lower)),
        left=(98, 176), end=_at(140, 280),
    )
    base, text, x_scale = parts["base"], parts["text"], parts["x_scale"]
    edge = alt.X("_end:Q", scale=x_scale, title=None, axis=None)
    reference = (
        alt.Chart(pd.DataFrame([{"v": 100}]))
        .mark_rule(color=theme.PRIMARY, strokeDash=[3, 3])
        .encode(x=alt.X("v:Q", scale=x_scale, title=None, axis=None), y=alt.value(_HEAD), y2=alt.value(parts["bottom"]))
    )
    layers = [
        *parts["back"],
        _ticks([(0, "0"), (100, "평균"), (RATIO_LIMIT, "2배")], x_scale),
        base.mark_rule(color=compare.PEER_COLOR).encode(x=alt.X("_start:Q", scale=x_scale, title=None, axis=None), x2="_end:Q"),
        reference,
        base.transform_filter("isValid(datum.dot)")
        .mark_point(size=110, filled=True, color=theme.PRIMARY, opacity=1)
        .encode(x=alt.X("dot:Q", scale=x_scale, title=None, axis=None)),
        base.mark_text(align="right", fontSize=13, fontWeight=700, color=theme.PRIMARY).encode(x=edge, text="over:N"),
        text("mine_text", alt.value(at_mine), fontWeight=700),
        text("average_text", alt.value(at_average), dy=upper),
        text("holders_text", alt.value(at_holders), dy=lower),
    ]
    return _finish(layers, parts, "major_code", [
        alt.Tooltip("major:N", title="장비"),
        alt.Tooltip("mine_text:N", title="우리"),
        alt.Tooltip("average_text:N", title=f"{size:,}병상 환산 평균" if size else PER_HOSPITAL),
        alt.Tooltip("holders_text:N", title="보유 병원"),
    ])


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


def _open_detail(
    index: beds.BedIndex,
    major_code: str,
    inst_id: str,
    target: str,
    others: Sequence[str],
    year: str,
    show_purchases: Callable[[str], None] | None = None,
) -> None:
    """장비 상세 창."""

    @st.dialog(index.majors[major_code], width="large", on_dismiss=_next_round)
    def _show() -> None:
        me = index.hospitals[inst_id]
        size = me["beds"]
        members = others if target == PICKED else beds.groups(index, inst_id)[target]
        ranked = beds.ranked_hospitals(index, major_code, inst_id, members)
        mine = ranked[0]
        place = f" · 비교 병원과 우리 {sum(r['rank'] is not None for r in ranked):,}곳 중 **{mine['rank']:,}위**" if mine["rank"] else ""
        st.markdown(
            f"**{me['inst']}** {mine_text(mine['devices'])} · {_size_text(size)} · {year}년 신고{place}"
        )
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


def _found(items: Sequence[Mapping[str, Any]], text: str) -> list[Mapping[str, Any]]:
    return [i for i in items if text in compare.searchable_name(i["major"]).replace(" ", "").casefold()]


def _render_picked(index: beds.BedIndex, inst_id: str, others: Sequence[str], text: str) -> str | None:
    if not others:
        st.write("비교할 병원을 고르세요")
        return None
    found = _found(beds.picked_comparison(index, inst_id, others), text)
    st.markdown(f"고른 병원 {len(others):,}곳 · 실제 신고 대수이고, 적정 대수가 아닙니다 · 줄을 누르면 자세히")
    if not found:
        st.write("찾는 장비가 없습니다.")
        return None
    heads: list[str] = []
    for key in (inst_id, *others):
        hospital = index.hospitals[key]
        head = f"{'우리' if key == inst_id else hospital['inst']} ({_size_text(hospital['beds'])})"
        heads.append(head if head not in heads else f"{head} · {hospital['sido']} {hospital['sigungu']}")
    rows = [{"장비": i["major"], **dict(zip(heads, i["counts"], strict=True))} for i in found]
    # 고른 병원 칸은 「양산부산대학교병원 (1,200병상)」이 다 보이는 폭, 장비·우리 칸은 좁은 화면에서도 같이 보이는 폭. 넘치면 표 안에서 옆으로 민다.
    widths = {"장비": 150, heads[0]: 120, **dict.fromkeys(heads[1:], 230)}
    return _row_table(rows, found, inst_id, *others, text, widths=widths)


def _render_average(index: beds.BedIndex, inst_id: str, target: str, text: str) -> str | None:
    hospital = beds.hospital_comparison(index, inst_id, target)
    size, members = hospital["beds"], hospital["hospitals"]
    enough = members >= beds.MIN_HOSPITALS
    if not enough:
        st.markdown(f"{target}: {FEW_TEXT}({members:,}곳)이라 평균을 내지 않습니다 · 줄을 누르면 자세히")
    elif size:
        st.markdown(f"비교 병원 {members:,}곳 · 평균은 {size:,}병상 크기로 바꾼 대수이고, 적정 대수가 아닙니다")
    else:
        st.markdown(f"비교 병원 {members:,}곳 · 병상 수를 몰라 환산하지 못하고 병원당 평균 대수와 견줍니다. 적정 대수가 아닙니다")
    view = beds.BY_OWNED
    if enough:
        c_view, c_all = st.columns([3, 1.2], vertical_alignment="bottom")
        st.session_state.setdefault("cmp_sort", beds.BY_GAP)
        view = c_view.segmented_control("보기", [beds.BY_GAP, beds.BY_MISSING, beds.BY_OWNED], key="cmp_sort") or beds.BY_GAP
    found = beds.arrange(_found(hospital["items"], text), view, searched=bool(text))
    show_all = enough and c_all.toggle("모두 보기", disabled=len(found) <= DEFAULT_ROWS, key="cmp_show_all")
    if not found:
        st.write("찾는 장비가 없습니다.")
        return None
    if not enough:
        rows = [
            {"장비": i["major"], "우리": i["devices"], "보유 병원": f"{i['holders']:,}/{i['hospitals']:,}곳"} for i in found
        ]
        return _row_table(rows, found, inst_id, target, text)
    st.caption("● 우리 · 점선: 평균 · 왼쪽 끝 0대 · 오른쪽 끝 평균의 2배(▶ 는 그보다 많음) · 줄을 누르면 자세히")
    visible = found if show_all else found[:DEFAULT_ROWS]
    event = st.altair_chart(
        ratio_chart(ratio_rows(visible), size), on_select="rerun", selection_mode="pick", width="stretch",
        key=_key("chart", inst_id, target, view, text, show_all),
    )
    numbers = st.expander("수치 표", on_change="rerun", key="compare_numbers")
    if numbers.open:
        with numbers:
            _table(item_table(found, size), {"장비": 210, "우리": 60, "보유 병원": 110}, width="stretch")
    return compare.selected_value(event, "pick", "major_code")


def basis_text(index: beds.BedIndex, meta: Mapping[str, str]) -> str:
    unknown = sum(not h["beds"] for h in index.hospitals.values())
    return (
        "- 평균은 비교 병원의 전체 대수 ÷ 전체 병상입니다. 그 장비가 없는 병원의 병상도 넣고, 고른 병원 자신은 뺍니다. "
        "환산 평균은 여기에 고른 병원의 병상 수를 곱한 값입니다.\n"
        f"- 병원 {len(index.hospitals):,}곳 가운데 병상 수를 확인하지 못한 {unknown:,}곳은 평균의 대수·병상·병원 수에서 뺐습니다.\n"
        f"- 비슷한 규모는 고른 병원 병상 수의 ±{beds.SIMILAR_PERCENT}% 병원(종별 무관)입니다.\n"
        f"- 비교 병원이 {beds.MIN_HOSPITALS}곳 미만이면 평균을 내지 않습니다.\n"
        "- 우리가 0대인 장비는 비교 병원 절반 이상이 가진 것만 보입니다. 장비를 찾으면 모두 보입니다.\n"
        "- 순위는 100병상당 대수가 많은 순이고 같은 값은 공동 순위입니다.\n"
        f"- 장비: 건강보험심사평가원 의료장비 상세 현황 {meta.get('holdings_year', '')}년 신고 대수. "
        f"병상: {meta.get('holdings_beds_source', '전국 병의원 및 약국 현황 시설정보')}의 입원 병상. 두 자료의 시점이 다릅니다. "
        "보유 대수는 기관이 신고한 값이라 실제와 다를 수 있습니다."
    )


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
    c_pick, c_target, c_find = bar.columns([3, 2, 2])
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
    others: list[str] = []
    if target == PICKED:
        st.session_state["cmp_others"] = [
            i for i in st.session_state.get("cmp_others", []) if i in index.hospitals and i != inst_id
        ]
        others = bar.multiselect(
            "비교할 병원", [i for i in ids if i != inst_id], format_func=name,
            max_selections=MAX_PICKED, placeholder=f"최대 {MAX_PICKED}곳", key="cmp_others",
        )
    text = c_find.text_input("장비 찾기", placeholder="예: 인공호흡기, MRI", key="cmp_find").replace(" ", "").casefold()

    if inst_id is None:
        st.write("병원을 고르면 장비마다 다른 병원과 비교합니다.")
    else:
        with theme.sheet("compare_hospital"):
            hospital = index.hospitals[inst_id]
            st.markdown(f"**{hospital['inst']}** · {hospital['kind']} · {_size_text(hospital['beds'])} · {year}년 신고")
            if target == PICKED:
                picked = _render_picked(index, inst_id, others, text)
            else:
                picked = _render_average(index, inst_id, target, text)
        if picked:
            _open_detail(index, picked, inst_id, target, others, year, show_purchases)
    with st.expander("집계 기준"):
        st.markdown(basis_text(index, meta))
