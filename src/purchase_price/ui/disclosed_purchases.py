"""「가격정보」 탭 맨 아래의 병원 공시 구매. 분류·조회는 services/disclosed_purchases.py 가 한다."""

from __future__ import annotations

import json
import logging
import re
import statistics
from collections.abc import Iterable, Sequence
from typing import Any

import streamlit as st

from purchase_price.services import disclosed_purchases as service
from purchase_price.services.maintenance_cost import company_names
from purchase_price.ui import maintenance_cost as maintenance_ui
from purchase_price.ui import table_actions
from purchase_price.ui.theme import esc

DISCLOSED_PURCHASES_V1 = True
TAB_COUNTS_V1 = True  # 표식: 탭 제목용 has_rows()
PURCHASE_DETAIL_V1 = True
PURCHASE_DETAIL_V2 = True  # known models first; one line per detail item
PURCHASE_DETAIL_V3 = True  # only 계약명 opens a contract; a trade hides a purchase within 45 days
PURCHASE_DETAIL_V4 = True  # a known model always shows; 모델 opens a contract too
CAPTION = ("공공병원이 알리오에 공개한 수의계약입니다. 위 시세 계산에는 넣지 않았습니다. "
           "계약명에 대수가 없으면 1대 가격을 비웁니다. 계약명이나 모델을 누르면 세부내용이 열립니다.")
# Pixels; eight columns fit the 1,030px table at 1440px.
_WIDTHS = {"계약일": 90, "병원": 140, "모델": 120, "계약명": 240, "대수": 80, "1대 가격(원)": 110, "계약금액(원)": 110, "업체": 140}
_DETAIL_CSS = """<style>
.dp-row {display:flex; gap:12px; padding:8px 0; border-top:1px solid var(--pc-border); font-size:14.5px;}
.dp-row:first-of-type {border-top:0;}
.dp-label {flex:0 0 110px; color:var(--pc-muted);}
.dp-value {flex:1; min-width:0; color:var(--pc-text); word-break:keep-all; overflow-wrap:anywhere;}
.dp-value small {color:var(--pc-muted);}
@media (max-width:600px) {.dp-row {flex-direction:column; gap:2px;} .dp-label {flex-basis:auto;}}
</style>"""


def _unit_price(row: dict) -> int | None:
    return round(row["amount"] / row["units"]) if row.get("units") else None


def _shown_above(row: dict, trades: Sequence[Any]) -> bool:
    """The same purchase as a 나라장터 trade: same amount, one institution name inside the other, 45 days."""
    org = re.sub(r"\s", "", row.get("org") or "")
    for item in trades:
        trade = item.trade
        amount = trade.total_amount or (trade.unit_price * trade.quantity if trade.quantity else trade.unit_price)
        other = re.sub(r"\s", "", trade.institution or "")
        gap = service._days(row.get("signed"), str(trade.transaction_date or ""))
        if amount == row["amount"] and org and other and (org in other or other in org) \
                and gap is not None and abs(gap) <= 45:
            return True
    return False


def price_line(rows: Sequence[dict]) -> str:
    """1대 가격 of the rows that state a count, as HTML; empty below 3 of them."""
    values = sorted(price for row in rows if (price := _unit_price(row)) is not None)
    n = len(values)
    if n < 3:
        return ""
    span = f"{values[0]:,}원 ~ {values[-1]:,}원"
    # A middle value means nothing when the middle half alone spans more than four times.
    if values[n * 3 // 4] <= 4 * values[n // 4]:
        return (f"1대 가격 가운데 값 <b>{round(statistics.median(values)):,}원</b> · 최저 ~ 최고 {esc(span)} "
                f"(대수가 적힌 {n:,}건)")
    return f"1대 가격 최저 ~ 최고 {span} (대수가 적힌 {n:,}건) <small>기종 차이가 커서 가운데 값은 내지 않습니다</small>"


def table_rows(rows: Sequence[dict]) -> list[dict[str, Any]]:
    return [{
        "계약일": row.get("signed") or None,
        "병원": maintenance_ui.hospital_name(row.get("org") or "") or None,
        "모델": row.get("model") or None,
        "계약명": row.get("name") or None,
        "대수": "여러 품목" if row.get("bundle") else str(row["units"]) if row.get("units") else None,
        "1대 가격(원)": _unit_price(row),
        "계약금액(원)": row.get("amount"),
        "업체": ", ".join(company_names(row.get("vendor"))) or None,
    } for row in rows]


def _pairs(value, size: int) -> list[list]:
    """The stored JSON list of lists; empty for an older snapshot or a broken value."""
    try:
        found = json.loads(value or "[]")
    except (ValueError, TypeError):
        return []
    return [row for row in found if isinstance(row, list) and len(row) == size] if isinstance(found, list) else []


def _link(url, label) -> str:
    url = maintenance_ui.safe_url(url)
    return f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(label)}</a>' if url else ""


def detail_html(row: dict) -> str:
    """Only the values the contract has; every text is escaped and every link checked."""
    def line(label: str, body: str) -> str:
        return (f'<div class="dp-row"><div class="dp-label">{esc(label)}</div><div class="dp-value">{body}</div></div>'
                if body else "")

    def text(label: str, value) -> str:
        return line(label, esc(value) if value else "")

    if row.get("model"):
        source = "나라장터 계약에서 확인" if row.get("model_source") == "나라장터" else "계약명에 적힘"
        maker = f' ({esc(row["maker"])})' if row.get("maker") else ""
        model = line("모델", f'<b>{esc(row["model"])}</b>{maker} <small>{source}</small>')
    else:
        model = line("모델", "공시에 적혀 있지 않습니다")
    specs = "".join(f"<div>{link}</div>" for name, url in _pairs(row.get("specs"), 2) if (link := _link(url, name)))
    if specs:
        specs += "<small>규격서에서 모델·사양을 확인할 수 있습니다</small>"
    org = row.get("org") or ""
    if org and row.get("dept"):
        org = f'{org} ({row["dept"]})'
    amount, units = row.get("amount"), row.get("units")
    count = "여러 품목" if row.get("bundle") else f"{units:,}대" if units else ""
    unit = "" if row.get("bundle") or not units else f"{_unit_price(row):,}원"
    bidders = "".join(
        f'<div>{esc(f"{rank}위" if rank else "순위 없음")} · {esc(company)}'
        f'{esc(f" · {price:,}원") if isinstance(price, int) else ""}</div>'
        for rank, company, price in _pairs(row.get("bidders"), 3))
    links = " · ".join(filter(None, (_link(row.get("notice_url"), "나라장터 공고"),
                                     _link(row.get("org_page"), "알리오 병원 공시"))))
    return "".join((
        model,
        text("병원", org),
        text("계약일", row.get("signed")),
        text("계약기간", row.get("period")),
        text("업체", ", ".join(company_names(row.get("vendor")))),
        text("계약금액", f"{amount:,}원" if amount else ""),
        text("대수", count),
        text("1대 가격", unit),
        text("예정가격", f'{row["estimate"]:,}원' if row.get("estimate") else ""),
        text("계약내용", row.get("content")),
        text("수의계약 사유", row.get("why")),
        line("참여업체", bidders),
        line("파일", specs),
        line("링크", links),
    ))


def _name_pick(base: str, on_pick, state=None):
    """pick_callback for a cell of 계약명 or 모델 only (모델 is on screen on a phone): any other cell (a header click sorts) leaves the table as it is."""
    open_pick = table_actions.pick_callback(base, on_pick, state)

    def callback() -> None:
        current = st.session_state if state is None else state
        value = current.get(table_actions.table_key(base, current)) or {}
        if any(column in ("계약명", "모델") for _, column in value.get("selection", {}).get("cells", [])):
            open_pick()

    return callback


def _open_detail(row: dict) -> None:
    # The dialog title is markdown; a contract name is shown as written.
    title = re.sub(r"([\\`*_\[\]<>~$:#|])", r"\\\1", row.get("name") or "계약 세부내용")
    st.dialog(title, width="medium")(lambda: st.markdown(_DETAIL_CSS + detail_html(row), unsafe_allow_html=True))()


def render(*, item_names: Iterable[str | None], model: str | None, trades: Sequence[Any], key: str) -> None:
    """Draws nothing without purchases; a failure leaves the rest of the tab alone."""

    try:
        _render(list(item_names), model, trades, key)
    except Exception as exc:  # noqa: BLE001 - never breaks the result
        logging.getLogger(__name__).warning("%s", type(exc).__name__)


def has_rows(*, item_names: Iterable[str | None], model: str | None, trades: Sequence[Any]) -> bool:
    """Whether render() would draw purchases; the tab title must not say (0) then."""

    try:
        return _select(list(item_names), model, trades) is not None
    except Exception as exc:  # noqa: BLE001 - never breaks the result
        logging.getLogger(__name__).warning("%s", type(exc).__name__)
        return False


def _select(item_names: list, model: str | None, trades: Sequence[Any]) -> tuple | None:
    """(model, kind, scope, rows) to draw, or None."""

    if model and not re.search(r"\d", model) and service.item_kind(model):
        # "MRI" typed as a model is the kind of device itself.
        item_names, model = [*item_names, model], None
    kind = next((found for name in item_names if (found := service.item_kind(name))), None)
    if not (kind or model):
        return None
    path = maintenance_ui.snapshot_path()
    if not path:
        return None
    found = service.lookup(path, kind=kind, model=model)
    for scope in ("model", "kind"):
        # The trade above often states no model, so a purchase with a known one stays.
        rows = [row for row in found[f"{scope}_rows"] if row.get("model") or not _shown_above(row, trades)]
        if rows:
            return model, kind, scope, rows
    return None


def _render(item_names: list, model: str | None, trades: Sequence[Any], key: str) -> None:
    selected = _select(item_names, model, trades)
    if selected is None:
        return
    model, kind, scope, rows = selected
    known = sum(1 for row in rows if row.get("model"))
    if scope == "kind":
        rows = sorted(rows, key=lambda row: not row.get("model"))  # stable: newest first within each group
    st.markdown(f"##### 병원 공시 구매 · {model if scope == 'model' else kind} {len(rows):,}건")
    line = price_line(rows)
    if line:
        maintenance_ui._html(f'<div class="mc-line">{line}</div>')
    first = f" 모델이 확인된 {known:,}건을 먼저 보입니다." if scope == "kind" and known else ""
    stays = " 모델을 아는 계약은 위 거래와 겹쳐도 보입니다." if known else ""
    st.caption(("같은 종류 장비입니다. " if scope == "kind" and model else "") + CAPTION + first + stays)
    columns = {name: st.column_config.NumberColumn(name, format="localized", width=width) if name.endswith("(원)")
               else st.column_config.TextColumn(name, width=width) for name, width in _WIDTHS.items()}
    # The key changes after every pick, so the same row opens again and a rerun opens nothing.
    base = f"disclosed_purchases::{key}"

    def picked(index: int) -> None:
        if 0 <= index < len(rows):
            table_actions.queue_dialog(base, rows[index])

    st.dataframe(table_rows(rows), hide_index=True, row_height=36, placeholder="—", column_config=columns,
                 on_select=_name_pick(base, picked), selection_mode="single-cell",
                 key=table_actions.table_key(base))
    pending = table_actions.take_dialog(base)
    if pending is not None:
        _open_detail(pending)
    st.markdown(f'<span id="disclosed-purchases-v1" data-scope="{scope}" data-rows="{len(rows)}" '
                'style="display:none"></span>', unsafe_allow_html=True)
