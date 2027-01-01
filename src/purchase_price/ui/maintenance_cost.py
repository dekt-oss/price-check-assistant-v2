"""「유지보수」 탭 (가격 조사 결과). 계산은 services/maintenance_cost.py 가 하고 여기서는 그리기만 한다."""

from __future__ import annotations

import logging
import re
import statistics
import tempfile
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import streamlit as st

from purchase_price.config import get_settings
from purchase_price.services import maintenance_cost as service
from purchase_price.ui.model_trace import safe_url
from purchase_price.ui.theme import esc, pill_html

MAINTENANCE_CONDITIONS_V1 = True
MAINTENANCE_ALL_KINDS_V1 = True
TAB_COUNTS_V1 = True  # 표식: 탭 제목용 count()
NO_DATA = "자료가 없습니다."
LOAD_FAILED = "지금은 유지보수 자료를 불러오지 못했습니다."
FEW = "계약이 적어 참고만 하세요"
NOTE = (
    "나라장터 계약과 병원 공시 기준 · 부품비 포함 여부는 계약마다 달라 원문 확인이 필요합니다. "
    "병원 공시는 계약기간이 없어 1년 비용 계산에 넣지 않았습니다. 견적 판정에는 쓰지 않습니다. "
    "조건 파일은 입찰·수의시담 공고에 첨부된 것만 있습니다. 공고 없이 맺은 수의계약에는 파일이 없습니다."
)
# Pixels; the eleven columns fit the 1,030px table at 1440px.
_WIDTHS = {"계약일": 90, "병원": 130, "계약명": 195, "조건 파일": 70, "대수": 50, "기간": 55, "계약금액(원)": 100,
           "업체": 120, "출처": 65, "원문": 50}
_NOTICE_WIDTHS = {"공고일": 90, "병원": 170, "공고명": 440, "과업지시서": 80, "계약조건": 80, "내역서": 70, "공고": 50}
_NOTICE_LINKS = {"과업지시서": "work_url", "계약조건": "terms_url", "내역서": "detail_url", "공고": "url"}
# Condition comparison of the notices; each list of widths fits the 1,030px table. Other kinds have no part columns.
_PARTS = {**dict.fromkeys(("CT", "엑스선촬영장치", "유방촬영장치", "혈관조영장치", "감마카메라·PET"),
                          {"튜브": "tube", "디텍터": "detector"}),
          "MRI": {"마그넷": "magnet", "헬륨": "helium"}}
_COMPARE_WIDTHS = {"공고일": 95, "병원": 120, "공고명": 180, "튜브": 70, "디텍터": 70, "마그넷": 70, "헬륨": 70,
                   "가동률": 80, "수리 착수": 85, "정기점검": 75, "1대 1년(원)": 100, "1년(원)": 100, "과업지시서": 80, "계약조건": 70}
_COMPARE_FORMATS = {"가동률": ("uptime", "{}% 이상"), "수리 착수": ("response_hours", "{}시간 이내"),
                    "정기점검": ("visits", "연 {}회")}
_COMPARE_CAPTION = "공고에 첨부된 파일에서 자동으로 읽은 값입니다. —는 파일에서 찾지 못한 것이니 계약 전 원문을 확인하세요."
_CORPORATION = re.compile(r"^.*?공단\s*([가-힣]{2,}.*?(?:병원|의료원).*)$")
_CACHE_DIR = Path(tempfile.gettempdir()) / "price-check-maintenance-cost"
_CSS = """<style>
.mc-nums {display:flex; flex-wrap:wrap; gap:12px 24px; align-items:flex-end; border-bottom:1px solid var(--pc-border); padding-bottom:16px; word-break:keep-all; overflow-wrap:anywhere;}
.mc-nums > div + div {border-left:1px solid var(--pc-border); padding-left:24px;}
.mc-label {font-size:13px; color:var(--pc-muted);}
.mc-value {font-size:18px; color:var(--pc-text);}
.mc-main {flex:1 1 220px;}
.mc-main .mc-value {font-size:30px; font-weight:800; letter-spacing:-.5px;}
.mc-line:last-child {padding-bottom:16px;}
.mc-line {padding-top:12px; font-size:14.5px; word-break:keep-all; overflow-wrap:anywhere;}
.mc-line small {font-size:12.5px; color:var(--pc-muted);}
.mc-items {display:flex; flex-wrap:wrap; gap:4px 24px;}
@media (max-width:600px) {.mc-main {flex-basis:100%;} .mc-nums > div + div {border-left:0; padding-left:0;}}
</style>"""


@st.cache_data(ttl=3600, show_spinner="유지보수 자료를 불러오는 중입니다...")
def snapshot_path() -> str | None:
    """Local snapshot file; the pointer is re-read hourly. A failure raises and is not cached."""

    found = service.download_current(get_settings(), _CACHE_DIR)
    return str(found[0]) if found else None


def _won(value: int | None) -> str:
    return f"{value:,}원" if value is not None else "—"


def _period(days: int | None) -> str | None:
    if not days:
        return None
    months = max(1, round(days / 30.4))
    return f"{months // 12}년" if months % 12 == 0 else f"{months}개월"


def hospital_name(org: str) -> str:
    """"…공단 일산병원" shows as "일산병원"; the stored name is unchanged."""
    found = _CORPORATION.match(org)
    return found[1] if found else org


def table_rows(rows: Sequence[Mapping[str, Any]], *, per: str, repair: bool = False) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        yearly = {} if repair else {
            "대수": row.get("units"), "기간": _period(row.get("days")),
        }
        out.append({
            "계약일": row.get("signed") or None,
            "병원": hospital_name(row.get("org") or "") or None,
            "계약명": row.get("name") or None,
            **({} if repair else {"조건 파일": safe_url(row.get("doc_url"))}),
            **yearly,
            "계약금액(원)": row.get("amount"),
            **({} if repair else {per: row.get("yearly")}),
            "업체": ", ".join(service.company_names(row.get("vendor"))) or None,
            "출처": row.get("source") or None,
            "원문": safe_url(row.get("url")),
        })
    return out


def _table(rows, *, per: str, repair: bool = False) -> None:
    table = table_rows(rows, per=per, repair=repair)
    columns = {}
    for name, width in {**_WIDTHS, per: 100}.items():
        if name in ("대수", "계약금액(원)", per):
            columns[name] = st.column_config.NumberColumn(name, format="localized", width=width)
        elif name in ("조건 파일", "원문"):
            columns[name] = st.column_config.LinkColumn(name, display_text="열기", width=width)
        else:
            columns[name] = st.column_config.TextColumn(name, width=width)
    st.dataframe(table, hide_index=True, row_height=36, placeholder="—", column_config=columns)


def _notices(rows: Sequence[Mapping[str, Any]], *, caption: str) -> None:
    st.markdown(f"##### 세부조건 파일 {len(rows):,}건")
    st.caption(caption)
    table = [{"공고일": row.get("posted") or None, "병원": hospital_name(row.get("org") or "") or None,
              "공고명": row.get("name") or None,
              **{name: safe_url(row.get(column)) for name, column in _NOTICE_LINKS.items()}} for row in rows]
    columns = {name: st.column_config.LinkColumn(name, display_text="열기", width=width) if name in _NOTICE_LINKS
               else st.column_config.TextColumn(name, width=width) for name, width in _NOTICE_WIDTHS.items()}
    st.dataframe(table, hide_index=True, row_height=36, placeholder="—", column_config=columns)


def _compared(notices: Sequence[Mapping[str, Any]], kind: str | None) -> list[dict[str, Any]]:
    """The comparison lines the tab shows instead of the notice files; empty when no notice has conditions."""
    if kind and any(row.get("conditions") for row in notices):
        return comparison_rows(notices, kind)
    return []


def comparison_rows(rows: Sequence[Mapping[str, Any]], kind: str) -> list[dict[str, Any]]:
    """One line per notice; a repeated notice of the same conditions is left out."""
    out = []
    for row in rows:
        if row.get("repeat"):
            continue
        values = row.get("conditions") or {}
        cells = {name: values.get(item) for name, item in _PARTS.get(kind, {}).items()}
        for name, (item, form) in _COMPARE_FORMATS.items():
            value = values.get(item)
            cells[name] = form.format(value) if isinstance(value, int) else value
        out.append({
            "공고일": row.get("posted") or None,
            "병원": hospital_name(row.get("org") or "") or None,
            "공고명": row.get("name") or None,
            **cells,
            "1년(원)" if kind == "PACS" else "1대 1년(원)": row.get("yearly"),
            "과업지시서": safe_url(row.get("work_url")) or safe_url(row.get("detail_url")),
            "계약조건": safe_url(row.get("terms_url")),
        })
    return out


def tube_cost_line(table: Sequence[Mapping[str, Any]]) -> str:
    """Median 1대 1년 cost by 튜브 포함/제외 as HTML; empty unless both sides have 3 priced rows."""
    sides = []
    for side in ("포함", "제외"):
        values = [r["1대 1년(원)"] for r in table if r.get("튜브") == side and r["1대 1년(원)"] is not None]
        if len(values) < 3:
            return ""
        sides.append(f"튜브 {side} <b>{_won(round(statistics.median(values)))}</b>({len(values):,}건)")
    return (f"1대 1년 비용: {' · '.join(sides)} "
            "<small>기종·병원이 달라 차이가 전부 튜브 때문은 아닙니다</small>")


def comparison_summary(table: Sequence[Mapping[str, Any]], kind: str) -> list[str]:
    """The items above the comparison, counted from its rows; an item without any value is left out."""
    parts = []
    for name in _PARTS.get(kind, {}):
        count = Counter(row[name] for row in table)
        if count["포함"] or count["제외"]:
            parts.append(f"{name} 포함 {count['포함']:,}건 · 제외 {count['제외']:,}건")
    rates = [int(row["가동률"].split("%")[0]) for row in table if (row["가동률"] or "").endswith("이상")]
    levels = [f"{level}% 이상 {count:,}건" for level in (95, 90) if (count := sum(r >= level for r in rates))]
    if levels:
        parts.append("가동률 " + ", ".join(levels))
    for name, topic in (("수리 착수", "수리 착수는"), ("정기점검", "정기점검은")):
        common = Counter(row[name] for row in table if row[name] not in (None, "원문 확인")).most_common(1)
        if common:
            parts.append(f"{topic} {common[0][0]}가 가장 많음({common[0][1]:,}건)")
    return parts


def _comparison(table: Sequence[Mapping[str, Any]], kind: str, *, own: bool) -> None:
    st.markdown(f"##### {kind} 유지보수 조건 비교 {len(table):,}건")
    cost = tube_cost_line(table) if "튜브" in _PARTS.get(kind, {}) else ""
    body = f'<div class="mc-line">{cost}</div>' if cost else ""
    parts = comparison_summary(table, kind)
    if parts:
        spans = "".join(f"<span>{esc(part)}</span>" for part in parts)
        body += f'<div class="mc-line mc-items">{spans}</div>'
    if body:
        _html(body)
    st.caption(("검색한 모델의 공고입니다. " if own else "") + _COMPARE_CAPTION)
    columns = {}
    for name in table[0]:
        width = _COMPARE_WIDTHS[name]
        if name.endswith("1년(원)"):
            columns[name] = st.column_config.NumberColumn(name, format="localized", width=width)
        elif name in ("과업지시서", "계약조건"):
            columns[name] = st.column_config.LinkColumn(name, display_text="열기", width=width)
        else:
            columns[name] = st.column_config.TextColumn(name, width=width)
    st.dataframe(table, hide_index=True, row_height=36, placeholder="—", column_config=columns)


def _numbers(label: str, stats: Mapping[str, Any], *, spread: Sequence[tuple[str, str]]) -> str:
    cells = [f'<div class="mc-main"><div class="mc-label">{esc(label)}</div>'
             f'<div class="mc-value">{esc(_won(stats["median"]))}</div></div>']
    cells += [f'<div><div class="mc-label">{esc(name)}</div><div class="mc-value">{esc(value)}</div></div>'
              for name, value in (*spread, ("계약", f"{stats['count']:,}건 · 병원 {stats['hospitals']:,}곳"))]
    few = f'<div class="mc-line"><small>{FEW}</small></div>' if stats["count"] < 3 else ""
    return f'<div class="mc-nums">{"".join(cells)}</div>{few}'


def _html(body: str) -> None:
    st.markdown(_CSS + body, unsafe_allow_html=True)


def _marker(scope: str, contracts: int, files: int = 0, conditions: int = 0) -> None:
    st.markdown(f'<span id="maintenance-cost-v1" data-scope="{scope}" data-contracts="{contracts}" '
                f'data-files="{files}" data-conditions="{conditions}" style="display:none"></span>', unsafe_allow_html=True)


def render(*, item_names: Iterable[str | None], model: str | None = None, key: str) -> None:
    """The tab body. A missing or unreadable snapshot says so and leaves the rest of the page alone."""

    try:
        with st.container(key=f"mc_{key}"):
            _render(item_names, model)
    except Exception as exc:  # noqa: BLE001 - never breaks the result
        logging.getLogger(__name__).warning("%s", type(exc).__name__)
        st.caption(LOAD_FAILED)
        _marker("none", 0)


def count(*, item_names: Iterable[str | None], model: str | None = None) -> int | None:
    """What the tab lists, for its title: contracts, or notices when there is no contract. None if unreadable."""

    try:
        _, kind, _, _, _, shown, repairs, notices = _select(item_names, model)
        return len(shown) + len(repairs) or len(_compared(notices, kind) or notices)
    except Exception as exc:  # noqa: BLE001 - never breaks the result
        logging.getLogger(__name__).warning("%s", type(exc).__name__)
        return None


def _select(item_names: Iterable[str | None], model: str | None) -> tuple:
    """(model, kind, found, maintenance, scope, shown contracts, shown repairs, notices) of the tab."""

    if model and not re.search(r"\d", model) and service.item_kind(model):
        # "PACS" typed as a model is the kind of device itself.
        item_names, model = [*item_names, model], None
    kind = next((found for name in item_names if (found := service.item_kind(name))), None)
    path = snapshot_path()
    found = service.lookup(path, kind=kind, model=model) if path else {"model_rows": [], "kind_rows": []}
    maintenance = {scope: [r for r in found[f"{scope}_rows"] if r["sort"] == "유지보수"] for scope in ("model", "kind")}
    repairs = {scope: [r for r in found[f"{scope}_rows"] if r["sort"] == "수리·부품"] for scope in ("model", "kind")}
    scope = "model" if maintenance["model"] else "kind" if maintenance["kind"] else "none"
    shown = maintenance.get(scope, [])
    notices = found.get("model_notices") or found.get("kind_notices") or []
    return model, kind, found, maintenance, scope, shown, repairs["model"] or repairs["kind"], notices


def _render(item_names: Iterable[str | None], model: str | None) -> None:
    model, kind, found, maintenance, scope, shown, repairs, notices = _select(item_names, model)
    priced = scope != "none" or bool(repairs)  # any contract at all
    if not priced and not notices:
        st.caption(NO_DATA)
        _marker(scope, 0)
        return

    # PACS is a system without a unit count.
    unit = "" if kind == "PACS" else "1대 "
    label = "1년 유지보수비" + ("" if kind == "PACS" else " · 1대")
    per = f"{unit}1년(원)"
    own = service.summary(maintenance["model"])
    whole = service.summary(maintenance["kind"])

    def half() -> tuple[tuple[str, str]]:
        return (("절반 구간", f"{_won(whole['q1'])} ~ {_won(whole['q3'])}"),)

    if not priced:
        pass  # only notices: no cost block to explain
    elif own["count"]:
        body = _numbers(label, own, spread=(("최저", _won(own["low"])), ("최고", _won(own["high"]))))
        if whole["count"]:
            body += (f'<div class="mc-line">{esc(kind)} 전체 1년 유지보수비 <b>{_won(whole["median"])}</b> '
                     f'<small>{whole["count"]:,}건, 절반이 {_won(whole["q1"])} ~ {_won(whole["q3"])}</small></div>')
        _html(body)
    else:
        if scope == "model":
            notice = f"{model} 계약에는 1년 비용을 계산할 정보가 없습니다. 아래 숫자는 같은 종류 장비 기준입니다."
        elif model and kind:
            notice = f"같은 종류 장비({kind}) 기준입니다. {model} 이름이 적힌 유지보수 계약은 찾지 못했습니다."
        elif kind:
            notice = f"{kind} 전체 기준입니다."
        else:
            notice = ""
        body = f'<div class="mc-line"><b>{esc(notice)}</b></div>' if notice else ""
        if whole["count"]:
            body += _numbers(f"{label} (같은 종류 장비 기준)", whole, spread=half())
        elif kind:
            body += '<div class="mc-line">1년 비용을 계산할 수 있는 계약이 없습니다.</div>'
        if body:
            _html(body)

    if shown:
        title = "유지보수 계약" if scope == "model" else "같은 종류 장비 유지보수 계약"
        st.markdown(f"##### {title} {len(shown):,}건")
        _table(shown, per=per)

    compared = _compared(notices, kind)
    if compared:
        _comparison(compared, kind, own=bool(found.get("model_notices")))
    elif notices:
        _notices(notices, caption="검색한 모델의 공고입니다" if found.get("model_notices") else
                 f"같은 종류 장비({kind}) 공고입니다. 부품 포함 여부, 수리 착수 시간, 가동률 같은 조건을 확인할 수 있습니다.")

    if repairs:
        st.markdown(f"##### 수리·부품 교체 사례 {len(repairs):,}건")
        st.caption("검색한 모델 기준" if any(r["sort"] == "수리·부품" for r in found["model_rows"]) else f"{kind} 전체 기준")
        _table(repairs, per=per, repair=True)

    vendors = service.top_vendors(maintenance["kind"])
    if vendors:
        st.markdown(f"##### {kind} 유지보수를 많이 맡은 업체")
        _html('<div class="pc-chips">' + "".join(pill_html(f"{name} {count:,}건") for name, count in vendors) + "</div>")

    st.caption(NOTE)
    _marker(scope, len(shown), len(notices), len(compared))
