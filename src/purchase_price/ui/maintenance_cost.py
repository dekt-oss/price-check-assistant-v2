"""「유지보수」 탭 (가격 조사 결과). 계산은 services/maintenance_cost.py 가 하고 여기서는 그리기만 한다."""

from __future__ import annotations

import logging
import re
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import streamlit as st

from purchase_price.config import get_settings
from purchase_price.services import maintenance_cost as service
from purchase_price.ui.model_trace import safe_url
from purchase_price.ui.theme import esc, pill_html

MAINTENANCE_DOCS_V1 = True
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


def _numbers(label: str, stats: Mapping[str, Any], *, spread: Sequence[tuple[str, str]]) -> str:
    cells = [f'<div class="mc-main"><div class="mc-label">{esc(label)}</div>'
             f'<div class="mc-value">{esc(_won(stats["median"]))}</div></div>']
    cells += [f'<div><div class="mc-label">{esc(name)}</div><div class="mc-value">{esc(value)}</div></div>'
              for name, value in (*spread, ("계약", f"{stats['count']:,}건 · 병원 {stats['hospitals']:,}곳"))]
    few = f'<div class="mc-line"><small>{FEW}</small></div>' if stats["count"] < 3 else ""
    return f'<div class="mc-nums">{"".join(cells)}</div>{few}'


def _html(body: str) -> None:
    st.markdown(_CSS + body, unsafe_allow_html=True)


def _marker(scope: str, contracts: int, files: int = 0) -> None:
    st.markdown(f'<span id="maintenance-cost-v1" data-scope="{scope}" data-contracts="{contracts}" '
                f'data-files="{files}" style="display:none"></span>', unsafe_allow_html=True)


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
        *_, shown, repairs, notices = _select(item_names, model)
        return len(shown) + len(repairs) or len(notices)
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

    if notices:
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
    _marker(scope, len(shown), len(notices))
