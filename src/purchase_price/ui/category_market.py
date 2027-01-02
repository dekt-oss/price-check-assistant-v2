"""같은 품목 시장 screen block: other models, the category's price level, who bought, who sells.

Shown as the main body when the searched model has no same-model 나라장터 trade, as a section
below the result when it has, and inside the 품목 overview (``?q=가스마취기``). The numbers come
from services.category_market; this module only words and lays them out. Sizes follow
DESIGN_DECISIONS.md (GPT mockup): cards 99px high, 22px values, 12px tables. Class prefix ``cm-``.

New module, so a Streamlit process that keeps older modules after a deploy never mixes it up.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from contextlib import nullcontext
from decimal import Decimal
from typing import Any

import streamlit as st

from purchase_price.services.award_history import index_notices, match_notice
from purchase_price.services.category_market import (
    KIND_ENTRY_ERROR,
    KIND_EQUIPMENT,
    KIND_OTHER_UNIT,
    KIND_PRICE_GAP,
    MACHINE_UNIT,
    MACHINE_UNIT_LABEL,
    RULE_NOTE,
    CategoryMarket,
    CategoryModel,
    CategoryTrade,
    ClassifiedTrade,
    TopModel,
    UpperTier,
    model_stats,
    searched_model_key,
    searched_model_stats,
    top_models,
    upper_tier,
)
from purchase_price.services.g2b_delivery_record import g2b_url_for_source_record
from purchase_price.services.supplier_names import normalize_supplier_name
from purchase_price.ui import supplier_contact as contact_ui
from purchase_price.ui import table_actions
from purchase_price.ui.model_links import LINK_COLUMN, LINK_TEXT
from purchase_price.ui.number_columns import NUMBER_FORMAT, number, number_column_config
from purchase_price.ui.theme import (
    TONE_INFO,
    TONE_MUTED,
    TONE_OK,
    esc,
    metric_card_html,
    notice_html,
)

QUOTE_TOP_V1 = True
SUPPLIER_CONTACT_V1 = True
CLOSED_BADGE_V2 = True
CATEGORY_REFERENCE_V1 = True
REFERENCE_BANNER_V2 = True
# Runtime marker (2026-12-28): 계산에서 뺀 거래 and the models without a price are folded lines.
CATEGORY_MARKET_FOLDED_V1 = True
CATEGORY_MARKET_V1 = True
# Runtime marker: the block names the 거래 기간 it was limited to (2026-10-10).
CATEGORY_MARKET_PERIOD_V1 = True
# Runtime marker: the 계산에서 뺀 거래 box lists 1대 가격 아님 lines with their reason.
CATEGORY_MARKET_ENTRY_ERRORS_V1 = True
# Runtime marker (2026-10-10): identical recent purchases from separate delivery requests are
# shown once with their count.
CATEGORY_MARKET_RECENT_GROUPED_V1 = True
# Runtime marker: the block fits a 390px phone (stacked, wrapping, tables scroll inside their card).
CATEGORY_MARKET_NARROW_V1 = True
# 억 단위 가격(MRI)이 카드에서 잘리지 않는다.
CATEGORY_MARKET_LONG_PRICE_V1 = True
# Runtime marker (P3b): two short rankings (거래 건수 / 납품 기관) above a collapsed full model list.
CATEGORY_MARKET_TOP_MODELS_V1 = True
# Runtime marker (UX v1.2 Q1): the model, buyer, supplier and company tables hold numbers
# (None when missing) with the unit in the header, so a header click sorts by value.
NUMERIC_TABLES_V1 = True
# Runtime marker (UX v1.2 Q2): other models open in a new tab (top lists are links, the full model
# table is shown directly with a 가격 조사 link column and no row selection).
CATEGORY_MARKET_NEW_TAB_V1 = True
# Runtime marker (UX v1.2 Q3): a 도입 기관 row reopens its trade window on every pick, and a
# 납품업체 row shows only that supplier's trades in 도입 기관.
CATEGORY_MARKET_REOPEN_V1 = True
# Priced models in their own table (empty cells sort first on an ascending click).
CATEGORY_MARKET_PRICED_SPLIT_V1 = True
# Runtime marker (2026-11): one-line 같은 품목 summary under a product with its own trades.
CATEGORY_MARKET_COMPACT_V1 = True
# Runtime marker (2026-11): 보급형 / 고가형 lines and the searched product's market.
CATEGORY_MARKET_TIERS_V1 = True
# Runtime marker (2026-11): the model tables show 품목명(식약처) after 모델.
CATEGORY_MARKET_PRODUCT_NAME_V1 = True
# Runtime marker (2026-12): one-line no-trade headline/subtext, topic_particle, folded 계산 기준.
CATEGORY_MARKET_COMPACT_TEXT_V1 = True
STATUS_TO_CHECK_V1 = True  # 「상태 확인 필요」(취소일 없는 코드 6)
SECTION_TITLE = "같은 품목 시장"
MODELS_TAB = "같은 품목의 다른 모델"
BUYERS_TAB = "도입 기관"
SUPPLIERS_TAB = "구할 수 있는 곳"
BUYER_ROW_LIMIT = 300

CSS = """
<style>
.cm-cq {container-type:inline-size;}
.cm-head {padding:22px 24px !important; margin:0 0 13px 0;}
.cm-eyebrow {display:flex; align-items:center; gap:6px; color:#4a524c; font-weight:800; font-size:12px;
  margin-bottom:10px;}
.cm-eyebrow::before {content:''; width:8px; height:8px; border-radius:50%; background:currentColor;}
.cm-headline {font-size:22px; font-weight:800; line-height:1.45; letter-spacing:-0.6px; color:var(--pc-navy);
  margin:0 0 8px 0; word-break:keep-all;}
.cm-headline.cm-small {font-size:19px;}
.cm-basis {font-size:12.5px; color:#667069; line-height:1.6; word-break:keep-all;}
.cm-basis-fold {margin-top:8px;}
.cm-basis-fold > summary {width:fit-content; cursor:pointer; font-size:13px; font-weight:600; color:var(--pc-muted);}
.cm-basis-fold[open] > summary {margin-bottom:4px;}
.cm-cq .pc-metrics {margin:0 0 13px 0;}
.cm-cq .pc-metric .pc-value {font-size:clamp(16px,2.2cqw,22px); overflow-wrap:anywhere;}
.cm-grid {display:grid; grid-template-columns:minmax(0,1.5fr) minmax(0,1fr); gap:13px; margin:0 0 6px 0;}
.cm-grid > .pc-card {padding:18px 20px; min-width:0; overflow-x:auto;}
.cm-grid > .pc-card:only-child {grid-column:1/-1;}
.cm-card-title {font-size:15px; font-weight:800; color:var(--pc-navy); margin:0 0 10px 0; letter-spacing:-0.3px;}
.cm-card-title span {font-size:12px; font-weight:400; color:var(--pc-muted); margin-left:6px;}
.cm-grid .pc-table td, .cm-grid .pc-table th {padding:7px 6px; white-space:nowrap;}
.cm-grid .pc-table td:first-child {font-weight:700; color:#4a524c;}
.cm-empty {font-size:12px; color:#667069; line-height:1.6; margin:8px 0 0 0;}
.cm-recent-row {display:flex; flex-wrap:wrap; gap:1px 10px; align-items:baseline; font-size:12px; color:#4a524c;
  line-height:1.5; padding:7px 0; border-top:1px solid #e3e3dd;}
.cm-recent-row .cm-date {color:#667069; flex:none; width:78px; font-variant-numeric:tabular-nums;}
.cm-recent-row .cm-who {order:3; flex:1 1 100%; overflow-wrap:anywhere;}
.cm-seller {display:block; font-size:11px; color:#667069;}
.cm-spec {order:4; margin-left:auto; font-size:11px;}
.cm-recent-row .cm-price {flex:none; margin-left:auto; font-weight:700; color:var(--pc-navy); font-variant-numeric:tabular-nums;}
.cm-excluded {margin:0 0 6px 0;}
.cm-excluded > summary {width:fit-content; cursor:pointer; font-size:13px; font-weight:600; color:var(--pc-muted);}
.cm-excluded[open] > summary {margin-bottom:8px;}
.cm-excluded ul {list-style:none; margin:0; padding:0;}
.cm-excluded li {position:relative; font-size:12.5px; color:var(--pc-text); line-height:1.55; padding:0 0 0 14px; margin:0 0 7px 0;
  word-break:keep-all;}
.cm-excluded li::before {content:''; position:absolute; left:0; top:7px; width:6px; height:6px; border-radius:50%;
  background:#9a5b00;}
.cm-excluded li span {font-size:11.5px;}
.cm-rule {font-size:11.5px; color:var(--pc-text); line-height:1.6; margin:10px 0 0 0; padding-top:10px;
  border-top:1px solid var(--pc-border); word-break:keep-all;}

.cm-top {padding:16px 20px !important; margin:0 0 12px 0;}
.cm-top-caption {font-size:12px; color:#667069; line-height:1.6; margin:0 0 10px 0; overflow-wrap:anywhere;}
.cm-top-table {width:100%; table-layout:fixed; border-collapse:collapse; font-size:13px; color:var(--pc-text);}
.cm-top-table th, .cm-top-table td {padding:10px 6px; text-align:left; vertical-align:top;
  border-bottom:1px solid var(--pc-border); overflow-wrap:anywhere;}
.cm-top-table th:first-child {width:32%;}
.cm-top-table th:last-child {width:28%;}
.cm-top-table .pc-pill {font-size:10px; margin:2px 0;}
.cm-top-bar {display:block; height:3px; margin-top:5px; background:#e3e3dd; border-radius:3px;}
.cm-top-bar span {display:block; height:100%; background:#0b6b55; border-radius:3px;}
.cm-top-table + .cm-top-caption {margin:10px 0 0;}
.cm-top-title {font-size:14px; font-weight:800; color:var(--pc-navy); margin:0 0 6px 0; letter-spacing:-0.3px;}
.cm-top-list {list-style:none; margin:0; padding:0;}
.cm-top-row {display:flex; gap:9px; align-items:flex-start; padding:7px 8px; border-radius:8px; margin:0 0 2px 0;}
.cm-top-rank {flex:none; width:18px; font-size:12px; font-weight:800; color:#667069; font-variant-numeric:tabular-nums;}
.cm-top-main {min-width:0; flex:1 1 auto;}
.cm-top-name {font-size:13px; font-weight:700; color:#4a524c; line-height:1.45; overflow-wrap:anywhere;}
.cm-top-sub {font-size:12px; color:#667069; line-height:1.5; overflow-wrap:anywhere;}
.cm-top-me {background:#e7f2ee;}
.cm-top-link {color:inherit; text-decoration:underline; text-underline-offset:2px;}
.cm-top-link:hover {color:var(--pc-teal);}
.cm-top-me .cm-top-name {color:var(--pc-teal);}
.cm-compact-line {font-size:17px; font-weight:800; color:var(--pc-navy); line-height:1.5; letter-spacing:-0.4px;
  margin:0 0 6px 0; overflow-wrap:anywhere;}
.cm-compact-mine {color:var(--pc-teal);}
.cm-tier {display:inline-block; min-width:46px; margin-right:8px; font-size:12px; font-weight:800; color:#667069;}
.cm-tier-me {display:inline-block; margin-left:8px; padding:1px 7px; border-radius:999px; font-size:11px;
  font-weight:800; color:#0b6b55; background:#e7f2ee;}
.cm-compact-more {display:inline-block; margin:10px 0 0 0; font-size:13px; font-weight:700; color:#0b6b55;}
.cm-top-self {font-size:12.5px; color:#4a524c; line-height:1.55; margin:8px 0 0 0; padding:8px 10px; border-radius:8px;
  background:#e7f2ee; overflow-wrap:anywhere;}
.st-key-cm_block [data-baseweb="tab-list"] {gap:20px;}
.st-key-cm_block [data-baseweb="tab"] p {font-size:13px;}
.st-key-cm_block [data-baseweb="tab"][aria-selected="true"] p {font-weight:800;}
.st-key-cm_block [data-baseweb="tab-highlight"] {height:3px;}
.st-key-cm_block h4 {font-size:17px; font-weight:700; color:var(--pc-navy); letter-spacing:-0.4px; padding:0;
  margin-top:18px;}
.cm-excluded li, .cm-excluded li span, .cm-basis, .cm-headline, .cm-rule {overflow-wrap:anywhere;}
@container (max-width: 760px) {
  .cm-grid {grid-template-columns:minmax(0,1fr);}
  .cm-cq .pc-metrics {grid-template-columns:repeat(2,minmax(0,1fr));}
}
@container (max-width: 520px) {
  .cm-top {padding:14px 14px !important;}
  .cm-top-table, .cm-top-table tbody {display:block;}
  .cm-top-table thead {position:absolute; width:1px; height:1px; overflow:hidden; clip-path:inset(50%);}
  .cm-top-table tr {display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr) minmax(0,1.5fr);
    gap:8px; padding:10px 0; border-bottom:1px solid var(--pc-border);}
  .cm-top-table td {min-width:0; padding:0; border:0;}
  .cm-top-table td:first-child {grid-column:1/-1;}
  .cm-top-table td[data-label]::before {content:attr(data-label); display:block; font-size:11px; color:var(--pc-muted);}
  .cm-head {padding:18px 16px !important;}
  .cm-headline {font-size:19px;}
  .cm-headline.cm-small {font-size:17px;}
  .cm-grid > .pc-card {padding:16px 14px;}
  .cm-card-title span {display:block; margin:2px 0 0 0;}
  .cm-grid .pc-table td, .cm-grid .pc-table th {white-space:nowrap; padding:9px 7px;}
}
@container (max-width: 420px) {
  .cm-cq .pc-metrics {grid-template-columns:1fr;}
  .cm-cq .pc-metric .pc-value {white-space:normal;}
}
</style>
"""


# ── Words ──


def won(value: Decimal | None) -> str:
    return f"{value:,.0f}원" if value is not None else "—"


def unit_text(unit: str | None) -> str:
    """'1대' for the machine group (대·세트·식), '1 box' otherwise; '1단위' when unknown."""

    if not unit:
        return "1단위"
    if unit == MACHINE_UNIT:
        return "1대"
    return f"1{unit}" if len(unit) <= 2 and not unit.isascii() else f"1 {unit}"


def product_label(market: CategoryMarket) -> str:
    return market.product_name or market.code_names or "같은 품목"


def period_text(market: CategoryMarket) -> str:
    """'최근 3년(2023-10-10 이후)' / '전체' / '' when the market was not limited."""

    if not market.period_label:
        return ""
    if not market.period_start:
        return "전체"
    return f"{market.period_label}({market.period_start} 이후)"


def _empty_in_period(market: CategoryMarket, product: str) -> str:
    """No equipment purchase: say whether a wider 거래 기간 has some."""

    if market.outside_period and market.period_start:
        return (
            f"같은 품목({product})의 나라장터 장비 구매는 {period_text(market)} 안에 없습니다 · "
            f"거래 기간을 넓히면 {market.outside_period:,}건이 있습니다"
        )
    return f"같은 품목({product})의 나라장터 장비 구매는 수집한 자료에 아직 없습니다"


def headline_text(market: CategoryMarket, *, searched_model: str = "", has_direct: bool = False) -> str:
    product = product_label(market)
    count = len(market.equipment)
    if not count:
        return _empty_in_period(market, product)
    if searched_model and not has_direct:
        return f"{searched_model}의 나라장터 거래는 없지만, 같은 품목({product}) 장비 구매가 {count:,}건 있습니다"
    if searched_model:
        return f"같은 품목({product})의 다른 모델까지 보면 장비 구매가 {count:,}건 있습니다"
    return f"{product} 장비 구매가 나라장터에 {count:,}건 있습니다"


def basis_text(market: CategoryMarket) -> str:
    parts: list[str] = []
    period = period_text(market)
    if period:
        parts.append(f"거래 기간 {period}")
    codes = " · ".join(f"{code.name}({code.code})" if code.name else code.code for code in market.codes)
    if codes:
        excluded = len(market.trades) - len(market.equipment)
        text = f"나라장터 세부품명 {codes} 거래 {len(market.trades):,}건"
        if excluded:
            text += f" 중 부품·수리·동물용 {excluded:,}건을 뺀 수"
        parts.append(text)
    level = market.level
    if level.first_date and level.latest_date:
        parts.append(f"{level.first_date} ~ {level.latest_date} 거래")
    if market.data_as_of:
        parts.append(f"나라장터 {market.data_as_of} 수집분")
    if market.truncated:
        parts.append("거래가 많아 최근 거래부터 일부만 셈")
    return " · ".join(parts)


def topic_particle(word: str) -> str:
    """'은' or '는' matching the final sound of ``word`` (Korean, digits, Latin letters)."""

    for ch in reversed(str(word or "").strip()):
        if "가" <= ch <= "힣":
            return "은" if (ord(ch) - ord("가")) % 28 else "는"
        if ch.isdigit():
            # 0(영/십/백/천/만), 1(일), 3(삼), 6(육), 7(칠), 8(팔) end with a final consonant.
            return "은" if ch in "013678" else "는"
        if ch.isascii() and ch.isalpha():
            # L(엘), M(엠), N(엔), R(알) end with a final consonant when read as model codes.
            return "은" if ch.casefold() in "lmnr" else "는"
    return "은"


def basis_details_html(market: CategoryMarket) -> str:
    """Fold the long calculation basis under <details><summary>계산 기준</summary>…</details>."""

    text = basis_text(market)
    if not text:
        return ""
    return (
        '<details class="cm-basis-fold rl-keep">'
        "<summary>계산 기준</summary>"
        f'<div class="cm-basis">{esc(text)}</div>'
        "</details>"
    )


def headline_html(market: CategoryMarket, *, searched_model: str = "", has_direct: bool = False) -> str:
    small = " cm-small" if has_direct else ""
    eyebrow = "다른 모델까지 본 시장" if has_direct else SECTION_TITLE
    if market.period_label:
        eyebrow += f" · {market.period_label}"
    return (
        '<div class="pc-card cm-head" id="category-market-head-v1">'
        f'<div class="cm-eyebrow">{esc(eyebrow)} · 참고 시세</div>'
        f'<div class="cm-headline{small}">{esc(headline_text(market, searched_model=searched_model, has_direct=has_direct))}</div>'
        f"{basis_details_html(market)}</div>"
    )


def metric_cards_html(market: CategoryMarket, *, other_models: bool = False) -> str:
    level = market.level
    per = unit_text(level.unit)
    if level.median is not None:
        note = f"장비 구매 {level.count:,}건 기준 · {won(level.low)} ~ {won(level.high)}"
        if level.count < 3:
            note = f"장비 구매 {level.count}건뿐이라 참고만 · {won(level.low)} ~ {won(level.high)}"
        price = metric_card_html(f"다른 모델 {per} 가운데 값" if other_models else f"{per} 가운데 값 (참고 시세)", won(level.median), note, tone=TONE_INFO)
    else:
        price = metric_card_html("참고 시세", "계산 안 됨", "가격을 셀 장비 구매가 없습니다", tone=TONE_MUTED)
    equipment = market.equipment
    latest = level.latest_date
    buyers = metric_card_html(
        f"장비 구매 · {market.period_label}" if market.period_label else "장비 구매",
        f"{len(equipment):,}건",
        f"구매 기관 {market.institutions:,}곳" + (f" · 최근 {latest}" if latest else ""),
        tone=TONE_OK if equipment else TONE_MUTED,
    )
    models = metric_card_html(
        "식약처 등록 모델",
        f"{len(market.models):,}개",
        f"그중 나라장터 거래가 있는 모델 {market.traded_models:,}개",
        tone=TONE_OK if market.traded_models else TONE_MUTED,
    )
    suppliers = metric_card_html(
        "납품업체 (나라장터)",
        f"{len(market.suppliers):,}곳",
        f"식약처 제조·수입업체 {len(market.companies):,}곳",
        tone=TONE_OK if market.suppliers else TONE_MUTED,
    )
    return f'<div class="cm-cq"><div class="pc-metrics" id="category-market-cards-v1">{price}{buyers}{models}{suppliers}</div></div>'


def year_table_html(market: CategoryMarket) -> str:
    per = unit_text(market.level.unit)
    period = f" · {market.period_label}" if market.period_label else ""
    title = f'<div class="cm-card-title">연도별 시세<span>장비 구매 · {esc(per)} 가격{esc(period)}</span></div>'
    if not market.years:
        empty = "가격을 셀 장비 구매가 없습니다."
        if market.outside_period and market.period_start:
            empty = f"{period_text(market)} 안에는 가격을 셀 장비 구매가 없습니다. 위 거래 기간을 넓혀 보세요."
        return f'<div class="pc-card">{title}<p class="cm-empty">{esc(empty)}</p></div>'
    rows = "".join(
        f'<tr><td>{esc(year.year)}년</td><td class="pc-num">{year.count:,}건</td>'
        f'<td class="pc-num">{esc(won(year.median))}</td>'
        f'<td class="pc-num">{esc(won(year.low))} ~ {esc(won(year.high))}</td></tr>'
        for year in market.years
    )
    unit_note = ""
    if market.level.unit == MACHINE_UNIT:
        unit_note = f'<div class="cm-empty">{MACHINE_UNIT_LABEL}로 적힌 거래를 장비 1대로 보고 함께 셌습니다.</div>'
    return (
        f'<div class="pc-card">{title}<table class="pc-table"><thead><tr><th>연도</th><th class="pc-num">건수</th>'
        f'<th class="pc-num">가운데 값</th><th class="pc-num">최저 ~ 최고</th></tr></thead>'
        f"<tbody>{rows}</tbody></table>{unit_note}</div>"
    )


RECENT_SHOWN = 3


def recent_groups(market: CategoryMarket, *, limit: int = RECENT_SHOWN) -> list[tuple[Any, int]]:
    """Newest equipment purchases, one entry per (date, 기관, 모델, 1단위 가격) with its count.

    Separate delivery requests can look identical (화성시문화관광재단 bought three HR-701PLUS on
    2026-10-01 in three requests, each change order 00); they are real purchases, so they are
    counted, not dropped, and shown once with "납품요구 3건".
    """

    groups: dict[tuple[str, str, str, str], list[Any]] = {}
    for row in market.trades:
        if row.kind != KIND_EQUIPMENT:
            continue
        trade = row.trade
        key = (trade.transaction_date, trade.institution, trade.model_label, str(trade.unit_price))
        if key not in groups and len(groups) >= limit:
            break
        groups.setdefault(key, []).append(trade)
    return [(trades[0], len(trades)) for trades in groups.values()]


def recent_html(
    market: CategoryMarket,
    *,
    limit: int = RECENT_SHOWN,
    notices=(),
    contacts: Mapping[str, Any] | None = None,
) -> str:
    """Newest purchases with the supplier and an unambiguous public notice link."""
    from purchase_price.ui.model_trace import safe_url

    groups = recent_groups(market, limit=limit)
    if not groups:
        return ""
    index = notices if isinstance(notices, Mapping) else index_notices(notices)
    perf_by_norm = {
        normalize_supplier_name(item.name): f"{item.count:,}건 · 구매 기관 {item.institutions:,}곳 · 최근 {item.latest}"
        for item in market.suppliers
        if item.name
    }
    lines = []
    linked = 0
    for trade, count in groups:
        notice = match_notice(trade.institution, trade.supplier, trade.business_name, trade.transaction_date, index)
        spec = safe_url(notice.get("spec_url")) if notice else ""
        url = spec or (safe_url(notice.get("url")) if notice else "")
        link = ""
        if url:
            linked += 1
            label = "규격서 열기" if spec else "입찰 공고 열기"
            link = f'<a class="cm-spec" href="{esc(url)}" target="_blank" rel="noopener">{label}</a>'
        if trade.supplier and contacts is not None:
            norm = normalize_supplier_name(trade.supplier)
            seller = contact_ui.recent_seller_html(
                trade.supplier,
                contact_ui.get_contact(contacts, trade.supplier),
                performance=perf_by_norm.get(norm, ""),
            )
        else:
            seller = f'<small class="cm-seller">판매사 {esc(trade.supplier)}</small>' if trade.supplier else ""
        lines.append(
            f'<div class="cm-recent-row"><span class="cm-date">{esc(trade.transaction_date)}</span>'
            f'<span class="cm-who">{esc(trade.institution)} · {esc(trade.model_label)}'
            + (f" · 납품요구 {count}건" if count > 1 else "")
            + f'{seller}</span><span class="cm-price">{esc(won(trade.unit_price))}</span>{link}</div>'
        )
    note = '<p class="cm-empty">규격서는 입찰로 산 거래만 연결됩니다.</p>' if linked < len(groups) else ""
    css = contact_ui.CONTACT_CSS if contacts is not None else ""
    return (
        css
        + '<div class="pc-card"><div class="cm-card-title">최근 장비 구매<span>전체는 아래 ‘도입 기관’</span></div>'
        + "".join(lines) + note + "</div>"
    )


def exclusion_box_html(market: CategoryMarket) -> str:
    items = []
    for exclusion in market.exclusions:
        where = "시세에서만 뺌" if exclusion.kind in {KIND_OTHER_UNIT, KIND_PRICE_GAP} else "시세·도입 기관에서 뺌"
        if exclusion.kind == KIND_ENTRY_ERROR:
            # The reason itself is the example: it names the typed 단가·수량 and says to check the 원문.
            example = f"<br><span>{esc(exclusion.examples[0])}</span>" if exclusion.examples else ""
        else:
            example = f"<br><span>예: 「{esc(exclusion.examples[0])}」</span>" if exclusion.examples else ""
        items.append(f"<li><b>{esc(exclusion.label)} {exclusion.count:,}건</b> · {where}{example}</li>")
    body = "<ul>" + "".join(items) + "</ul>" if items else '<p class="cm-empty">뺀 거래가 없습니다.</p>'
    count = sum(exclusion.count for exclusion in market.exclusions)
    return (
        '<details class="cm-excluded" id="category-market-rules-v1">'
        f'<summary>계산에서 뺀 거래 {count:,}건 · 제외 기준</summary>'
        f'{body}<div class="cm-rule">{esc(RULE_NOTE)}</div></details>'
    )


def no_trade_headline(market: CategoryMarket, searched_model: str) -> str:
    """One-line conclusion headline when the searched model has no direct 나라장터 trade."""

    del market
    name = " ".join(str(searched_model or "").split()) or "이 모델"
    return f"{name}{topic_particle(name)} 모델명이 적힌 나라장터 거래가 없습니다"


def no_trade_basis(market: CategoryMarket) -> str:
    """One-line subtext under the no-trade headline; detailed basis lives in basis_details_html."""

    product = product_label(market)
    count = len(market.equipment)
    if count:
        return "이 모델의 가격은 확인되지 않았습니다. 아래 금액은 같은 품목 다른 모델의 참고 시세입니다."
    if market.outside_period and market.period_start:
        return (
            f"같은 품목 {product} 장비 구매도 {market.period_label} 안에는 없습니다. "
            f"거래 기간을 넓히면 {market.outside_period:,}건이 있습니다."
        )
    return f"이 모델의 가격은 확인되지 않았습니다. 같은 품목 {product}의 장비 구매도 없습니다."


_STRIP_TONES = {"ok": TONE_OK, "warn": "warn", "danger": "danger", "neutral": TONE_MUTED}


def status_strip_html(cards: Sequence[object]) -> str:
    """식약처 허가 · 안전·회수 as one small line (label, word); the details are in the 허가·회수 확인 tab."""

    items = []
    for card in cards:
        tone = _STRIP_TONES.get(str(getattr(card, "tone", "")), TONE_MUTED)
        items.append(
            f'{esc(getattr(card, "label", ""))} '
            f'<span class="pc-pill pc-{tone}">{esc(getattr(card, "value", ""))}</span>'
        )
    return f'<div class="pc-basis" id="category-market-status-v1">{" · ".join(items)}</div>'


def summary_html(
    market: CategoryMarket,
    *,
    searched_model: str = "",
    has_direct: bool = False,
    show_headline: bool = True,
    notices=(),
    contacts: Mapping[str, Any] | None = None,
) -> str:
    head = headline_html(market, searched_model=searched_model, has_direct=has_direct) if show_headline else ""
    return (
        CSS
        + f'<div class="cm-cq" id="category-market-v1">{head}</div>'
        + metric_cards_html(market, other_models=not has_direct and not show_headline)
        + f'<div class="cm-cq"><div class="cm-grid">{year_table_html(market)}{recent_html(market, notices=notices, contacts=contacts)}</div>'
        + f'{exclusion_box_html(market)}</div>'
    )


# ── Top models (P3b) ──

TOP_MODELS_DOM_ID = "category-top-models-v1"
TOP_MODELS_NOTE = "많이 거래된 순서일 뿐 품질이나 권장 순위가 아닙니다."
TOP_MODELS_LINK_NOTE = "모델 이름을 누르면 그 모델의 가격 조사가 새 탭에서 열립니다."


def top_model_line(model: TopModel) -> str:
    text = f"{model.trade_count:,}건 · 납품 기관 {model.institution_count:,}곳"
    if model.median is not None:
        text += f" · {unit_text(model.unit)}당 가운데 값 {won(model.median)}"
    return text


# (model name, the MFDS registration when known) -> absolute new-tab URL ('' = no link).
ModelUrl = Callable[[str, CategoryModel | None], str]


def _registration_for(market: CategoryMarket, model_name: str) -> CategoryModel | None:
    """The one registration of the market whose model name equals ``model_name``; None when 0 or 2+."""

    key = searched_model_key(model_name)
    found = [item for item in market.models if key and searched_model_key(item.model) == key]
    return found[0] if len(found) == 1 else None


def _top_name_html(label: str, url: str) -> str:
    if not url:
        return esc(label)
    return f'<a class="cm-top-link" href="{esc(url)}" target="_blank" rel="noopener">{esc(label)}</a>'


def _top_list_html(
    title: str,
    models: Sequence[TopModel],
    searched_model: str,
    urls: Mapping[str, str] | None = None,
) -> str:
    rows = []
    for rank, model in enumerate(models, start=1):
        mine = model.matches(searched_model)
        label = f"▶ {model.label}" if mine else model.label
        url = "" if mine else (urls or {}).get(model.label, "")
        rows.append(
            f'<li class="cm-top-row{" cm-top-me" if mine else ""}"><span class="cm-top-rank">{rank}</span>'
            f'<div class="cm-top-main"><div class="cm-top-name">{_top_name_html(label, url)}</div>'
            f'<div class="cm-top-sub">{esc(top_model_line(model))}</div></div></li>'
        )
    return f'<div><div class="cm-top-title">{esc(title)}</div><ol class="cm-top-list">{"".join(rows)}</ol></div>'


def top_models_caption(market: CategoryMarket) -> str:
    period = period_text(market)
    scope = f"{period} " if period else ""
    truncated = ""
    if market.truncated:
        first = market.level.first_date
        truncated = (
            f" 거래가 많아 최근 거래부터 일부({first} 이후)만 셉니다. 위 결론의 같은 제품 거래 수와 다를 수 있습니다."
            if first
            else " 거래가 많아 최근 거래부터 일부만 셉니다. 위 결론의 같은 제품 거래 수와 다를 수 있습니다."
        )
    return (
        f"{scope}같은 품목의 장비 구매 줄만 셉니다(부품·수리, 동물용, 1대 가격이 아닌 거래는 뺌).{truncated} {TOP_MODELS_NOTE}"
    )


def top_models_html(market: CategoryMarket, *, searched_model: str = "", model_url: ModelUrl | None = None) -> str:
    """One table merging both rankings; '' when no equipment line states a model.

    With ``model_url`` every model name except the searched one is a new-tab link."""

    by_trades = top_models(market, by="trades")
    if not by_trades:
        return ""
    by_institutions = top_models(market, by="institutions")
    models = list(dict.fromkeys((*by_trades, *by_institutions)))
    max_trades = max(item.trade_count for item in models)
    max_institutions = max(item.institution_count for item in models)
    urls: dict[str, str] = {}
    if model_url is not None:
        for item in models:
            urls[item.label] = model_url(item.model_name, _registration_for(market, item.model_name)) or ""
    caption = top_models_caption(market) + (f" {TOP_MODELS_LINK_NOTE}" if any(urls.values()) else "")
    rows = []
    for item in models:
        mine = item.matches(searched_model)
        name = _top_name_html(f"▶ {item.label}" if mine else item.label, "" if mine else urls.get(item.label, ""))
        cells = []
        for count, maximum, unit, label, badge in (
            (item.trade_count, max_trades, "건", "거래", "거래 최다"),
            (item.institution_count, max_institutions, "곳", "기관", "기관 최다"),
        ):
            mark = f'<span class="pc-pill pc-info">{badge}</span>' if count == maximum and maximum > 1 else ""
            ratio = count / maximum * 100 if maximum else 0
            cells.append(
                f'<td data-label="{label}">{count:,}{unit} {mark}'
                f'<span class="cm-top-bar" aria-hidden="true"><span style="width:{ratio:.2f}%"></span></span></td>'
            )
        price = f"{unit_text(item.unit)}당 {won(item.median)}" if item.median is not None else "—"
        row_class = ' class="cm-top-me"' if mine else ""
        rows.append(
            f'<tr{row_class}><td class="cm-top-name">{name}</td>'
            + "".join(cells) + f'<td data-label="가운데 값">{esc(price)}</td></tr>'
        )
    body = (
        f'<div class="cm-top-title">많이 거래된 모델{esc(" · " + market.period_label) if market.period_label else ""}</div>'
        '<table class="cm-top-table"><thead><tr><th scope="col">모델</th><th scope="col">거래</th>'
        '<th scope="col">납품 기관</th><th scope="col">가운데 값</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table>'
        f'<div class="cm-top-caption">{esc(caption)}</div>'
    )
    if searched_model.strip() and not any(item.matches(searched_model) for item in (*by_trades, *by_institutions)):
        own = searched_model_stats(market, searched_model)
        if own is not None:
            body += f'<div class="cm-top-self">{esc("▶ 검색한 모델: " + own.label + " · " + top_model_line(own))}</div>'
    return f'<div class="cm-cq"><div class="pc-card cm-top" id="{TOP_MODELS_DOM_ID}">{body}</div></div>'


COMPACT_DOM_ID = "category-market-compact-v1"
COMPACT_TOP = 5


def compact_line(market: CategoryMarket) -> str:
    """'1대 가운데 값 1,650,000원 · 장비 구매 3,470건 · 거래 있는 모델 55개' (the 품목 in one line)."""

    level = market.level
    parts: list[str] = []
    if level.median is not None:
        parts.append(f"{unit_text(level.unit)} 가운데 값 {won(level.median)}")
        parts.append(f"장비 구매 {level.count:,}건")
    elif market.equipment:
        parts.append(f"장비 구매 {len(market.equipment):,}건")
    if market.traded_models:
        parts.append(f"거래 있는 모델 {market.traded_models:,}개")
    return " · ".join(parts)


BASE_TIER = "보급형"
UPPER_TIER = "고가형"
TIER_NOTE = "고가형은 품목 가운데 값보다 3배 넘게 비싼 거래가 대부분인 모델만 따로 묶은 시세입니다."


def upper_line(tier: UpperTier) -> str:
    level = tier.level
    return (
        f"{unit_text(level.unit)} 가운데 값 {won(level.median)} · {level.count:,}건 · 모델 {len(tier.models):,}개"
    )


def tier_lines(market: CategoryMarket, *, searched_model: str = "") -> list[tuple[str, str, bool]]:
    """[(label, line, is the searched product's market)]: one unlabelled line without a 고가형,
    else 보급형 and 고가형, the searched model's own market marked."""

    tier = upper_tier(market)
    if tier is None:
        base = compact_line(market)
        return [("", base, False)] if base else []
    # 보급형 counts only its own models (the 품목-wide traded_models would include 고가형 ones).
    upper_keys = {searched_model_key(item.model_name) for item in tier.models}
    base_models = [item for item in model_stats(market) if searched_model_key(item.model_name) not in upper_keys]
    level = market.level
    base = " · ".join(
        part
        for part in (
            f"{unit_text(level.unit)} 가운데 값 {won(level.median)}" if level.median is not None else "",
            f"장비 구매 {level.count:,}건",
            f"모델 {len(base_models):,}개",
        )
        if part
    )
    in_upper = bool(searched_model) and tier.has_model(searched_model)
    # 보급형 is marked only for a model that has its own lines there (not for one cut off or absent).
    in_base = not in_upper and bool(searched_model) and searched_model_stats(market, searched_model) is not None
    return [(BASE_TIER, base, in_base), (UPPER_TIER, upper_line(tier), in_upper)]


def compact_html(
    market: CategoryMarket,
    *,
    searched_model: str = "",
    model_url: ModelUrl | None = None,
    item_url: str = "",
    show_top: bool = True,
) -> str:
    """같은 품목 under a product that has its own trades: one summary line, the five most traded
    models, and a link to the 품목 page that holds the full market (years, buyers, all models)."""

    product = product_label(market)
    period = f" · {market.period_label}" if market.period_label else ""
    lines = tier_lines(market, searched_model=searched_model)
    rows = "".join(
        f'<div class="cm-compact-line{" cm-compact-mine" if mine else ""}">'
        + (f'<span class="cm-tier">{esc(label)}</span>' if label else "")
        + esc(line)
        + ('<span class="cm-tier-me">이 제품</span>' if mine else "")
        + "</div>"
        for label, line, mine in lines
    ) or '<div class="cm-compact-line">가격을 셀 장비 구매가 없습니다.</div>'
    head = f'<div class="cm-eyebrow">같은 품목 · {esc(product)}{esc(period)} · 참고 시세</div>{rows}'
    tier = upper_tier(market)
    in_upper = tier is not None and bool(searched_model) and tier.has_model(searched_model)
    top = (tier.models if in_upper else top_models(market, by="trades"))[:COMPACT_TOP]
    urls = (
        {item.label: model_url(item.model_name, _registration_for(market, item.model_name)) or "" for item in top}
        if model_url is not None
        else {}
    )
    title = f"{UPPER_TIER} 중 거래가 많은 모델" if in_upper else ("보급형 중 거래가 많은 모델" if tier is not None else "거래가 많은 다른 모델")
    body = _top_list_html(title, top, searched_model, urls) if top and show_top else ""
    more = (
        f'<a class="cm-top-link cm-compact-more" href="{esc(item_url)}" target="_blank" rel="noopener">'
        f"{esc(product)} 전체 보기 (연도별 시세 · 도입 기관 · 모델 {len(market.models):,}개) ›</a>"
        if item_url
        else ""
    )
    tier_note = f" {TIER_NOTE}" if tier is not None else ""
    note = f'<div class="cm-top-caption">{esc(TOP_MODELS_NOTE)} 다른 모델의 가격은 이 제품의 가격이 아닙니다.{esc(tier_note)}</div>'
    return (
        CSS
        + f'<div class="cm-cq"><div class="pc-card cm-top" id="{COMPACT_DOM_ID}">{head}{note}{body}{more}</div></div>'
    )


# ── Tables ──


def _status_word(status: str) -> str:
    words = {
        "국내 정상": "판매 가능",
        "국내 정상(품목)": "판매 가능(허가 기준)",
        "취소·취하": "취소됨",
        "취소·취하(품목)": "취소됨(허가 기준)",
        "상태 확인 필요(품목)": "상태 확인 필요(허가 기준)",
        "수출용": "수출 전용",
        "수출용(품목)": "수출 전용(허가 기준)",
    }
    return words.get(status, status) or "확인 전"


def model_rows(models: Sequence[CategoryModel], *, model_url: ModelUrl | None = None) -> list[dict[str, object]]:
    """One row per registration; with ``model_url`` the first column is its new-tab link."""

    rows = []
    for model in models:
        if model.trade_count is None:
            trade_status = "조회 불가"
        elif model.trade_count:
            trade_status = ""
        else:
            trade_status = "나라장터 거래 없음"
        notes = []
        if model.veterinary_count:
            notes.append(f"동물용 구매 {model.veterinary_count}건 포함")
        if model.parts_count:
            notes.append(f"부품·수리 {model.parts_count}건 포함")
        link: dict[str, object] = {}
        if model_url is not None:
            link[LINK_COLUMN] = None if model.current else (model_url(model.model, model) or None)
        rows.append(
            {
                **link,
                "모델": f"▶ {model.model}" if model.current else model.model,
                "품목명(식약처)": getattr(model, "product_name", ""),  # a model from a not-yet-reloaded service
                "제조·수입업체": model.company or "확인 안 됨",
                # A number (None = 조회 불가); the status words have their own column.
                "같은 제품 거래": model.trade_count,
                "거래 자료 상태": trade_status,
                "가운데 값(원)": number(model.median),
                "최저(원)": number(model.low),
                "최고(원)": number(model.high) if model.low is not None else None,
                "최근 거래": model.latest,
                "참고": " · ".join(notes),
                "허가번호": model.permit_number,
                "허가 상태": _status_word(model.status),
                "등급": f"{model.grade}등급" if model.grade else "",
            }
        )
    return rows


_KIND_NOTES = {
    KIND_EQUIPMENT: "",
    KIND_OTHER_UNIT: "다른 단위 · 시세에서 뺌",
    KIND_PRICE_GAP: "가격이 크게 다름 · 시세에서 뺌",
}


def buyer_rows(
    rows: Sequence[ClassifiedTrade],
    *,
    include_excluded: bool = False,
    limit: int = BUYER_ROW_LIMIT,
    notices=(),
) -> tuple[list[dict[str, object]], list[ClassifiedTrade]]:
    """(table rows, the trades in the same order) for 도입 기관; equipment only unless asked."""

    from purchase_price.ui.model_trace import safe_url

    index = notices if isinstance(notices, Mapping) else index_notices(notices)
    picked = [row for row in rows if include_excluded or row.is_equipment][:limit]
    table = []
    for row in picked:
        trade = row.trade
        notice = match_notice(trade.institution, trade.supplier, trade.business_name, trade.transaction_date, index)
        spec = safe_url(notice.get("spec_url")) if notice else None
        note = _KIND_NOTES.get(row.kind)
        if note is None:
            note = f"{_KIND_LABEL.get(row.kind, row.kind)} · {row.reason}".strip(" ·")
        table.append(
            {
                "날짜": trade.transaction_date,
                "구매 기관": trade.institution,
                "모델": trade.model_label,
                "수량": number(trade.quantity),
                "단위": trade.unit or "",
                "1단위 가격(원)": number(trade.unit_price),
                "납품업체": trade.supplier,
                "사업명": trade.business_name,
                "구분": note,
                "규격서": spec or None,
                "나라장터": g2b_url_for_source_record(trade.source_record_id),
            }
        )
    if not any(row["규격서"] for row in table):
        for row in table:
            del row["규격서"]
    return table, picked


_KIND_LABEL = {"parts": "부품·수리", "veterinary": "동물용", KIND_ENTRY_ERROR: "1대 가격 아님"}


def supplier_rows(
    market: CategoryMarket,
    *,
    contacts: Mapping[str, Any] | None = None,
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for item in market.suppliers:
        row: dict[str, object] = {"납품업체": item.name}
        if contacts is not None:
            contact = contact_ui.get_contact(contacts, item.name)
            if status := contact_ui.biz_status(contact):  # st.dataframe 은 HTML 딱지를 못 그린다
                row["납품업체"] = f"{item.name} ({status})"
            row["대표전화"] = contact_ui.tel_summary_text(contact)
        row.update({
            "납품 건수": item.count,
            "최근 납품": item.latest,
            "구매 기관 수": item.institutions,
            "납품한 모델": " / ".join(item.models[:4]) + (f" 외 {len(item.models) - 4}개" if len(item.models) > 4 else ""),
        })
        rows.append(row)
    return rows


def company_rows(market: CategoryMarket) -> list[dict[str, object]]:
    return [
        {
            "제조·수입업체 (식약처)": item.name,
            "등록 모델 수": item.model_count,
            "나라장터 거래가 있는 모델 수": item.traded_model_count,
            "대표 모델": " / ".join(item.models),
            "최근 허가일": item.latest_permit,
        }
        for item in market.companies
    ]


def trade_dialog_row(trade: CategoryTrade) -> dict[str, object]:
    """The keys the dashboard's trade dialog reads (same as a 거래 전체 row)."""

    return {
        "원천기록": trade.source_record_id,
        "원문근거키": trade.raw_object_key,
        "총액": won(trade.total_amount) if trade.total_amount is not None else "미확인",
        "수량": format(trade.quantity.normalize(), "f") if trade.quantity is not None else "",
        "단위": trade.unit or "미확인",
        "가격": won(trade.unit_price),
        "거래일": trade.transaction_date or "미확인",
        "구매처": trade.institution or "미확인",
        "사업명": trade.business_name,
    }


def tab_labels(market: CategoryMarket) -> tuple[str, str, str]:
    return (
        f"{MODELS_TAB} {len(market.models):,}개",
        f"{BUYERS_TAB} {len(market.equipment):,}건",
        f"{SUPPLIERS_TAB} {len(market.suppliers):,}곳",
    )


# ── Streamlit ──

FIVE_SECTIONS_V1 = True
ONE_MARKET_PRICE_V1 = True
ACCELERATOR_PARTS_V1 = True  # 표식: 새 RULE_NOTE

AUTO_HEIGHT_ROWS = 10


def _table_height(rows: int, cap: int) -> int | str:
    """Short tables size to their rows (no empty filler row); long ones scroll inside ``cap`` px."""

    return "auto" if rows <= AUTO_HEIGHT_ROWS else cap


def render_category_market(
    market: CategoryMarket,
    *,
    key: str,
    searched_model: str = "",
    has_direct: bool = False,
    section_heading: bool = False,
    show_headline: bool = True,
    model_url: ModelUrl,
    on_open_trade: Callable[[Mapping[str, object]], None],
    render_company_lookup: Callable[[str, str], None] | None = None,
    model_count_note: str = "",
    notices=(),
) -> None:
    notices = index_notices(notices)
    reference = not has_direct and not show_headline
    with st.container(key="cm_block"):
        if section_heading:
            st.markdown(f"#### {SECTION_TITLE}" + (f" · {market.period_label}" if market.period_label else ""))
        with st.container(key="cm_reference_price") if reference else nullcontext():
            if reference:
                st.markdown('<div id="cm-reference-price"></div>', unsafe_allow_html=True)
            st.markdown(
                summary_html(market, searched_model=searched_model, has_direct=has_direct, show_headline=show_headline, notices=notices),
                unsafe_allow_html=True,
            )
        with st.container(key="cm_reference_models") if reference else nullcontext():
            if reference:
                st.markdown('<div id="cm-reference-models"></div>', unsafe_allow_html=True)
            labels = list(tab_labels(market))
            tabs_key = f"cm_tabs::{key}"
            table_actions.remember_tab_target(filter_result_key(key), tabs_key, labels[1])
            models_tab, buyers_tab, suppliers_tab = table_actions.result_tabs(
                labels, result_key=filter_result_key(key), tabs_key=tabs_key
            )
            with models_tab:
                _render_models(
                    market, key=key, model_url=model_url, count_note=model_count_note, searched_model=searched_model
                )
            with buyers_tab:
                _render_buyers(market, key=key, on_open_trade=on_open_trade, notices=notices)
            with suppliers_tab:
                _render_suppliers(market, key=key, render_company_lookup=render_company_lookup)


def render_result_section(
    market: CategoryMarket, *, part: str, key: str, model_url: ModelUrl,
    on_open_trade: Callable[[Mapping[str, object]], None],
    render_company_lookup: Callable[[str, str], None] | None = None,
    searched_model: str = "", model_count_note: str = "", notices=(),
) -> None:
    """Place existing market tables in the five result tabs without inner tabs."""
    st.markdown(CSS, unsafe_allow_html=True)
    if part == "prices":
        recent_sellers = [trade.supplier for trade, _ in recent_groups(market) if trade.supplier]
        recent_contacts = contact_ui.lookup_contacts_if_available(recent_sellers)
        recent = recent_html(market, notices=notices, contacts=recent_contacts).replace('최근 장비 구매', '최근 구매').replace(
            '전체는 아래 ‘도입 기관’', f'{len(recent_groups(market))}건',
        )
        st.markdown(
            f'<div class="cm-cq"><div class="cm-grid">{year_table_html(market)}'
            f'{recent}</div></div>'
            + exclusion_box_html(market) + basis_details_html(market), unsafe_allow_html=True,
        )
        if not market.equipment:
            st.caption(_empty_in_period(market, product_label(market)))
    elif part == "models":
        st.caption(f"등록 모델 {len(market.models):,}개 · 거래가 있는 모델 {market.traded_models:,}개")
        _render_models(market, key=key, model_url=model_url, count_note=model_count_note,
                       searched_model=searched_model)
    elif part == "buyers":
        st.markdown(f"##### 구매 기관 <small>{market.institutions:,}곳 · {len(market.equipment):,}건</small>", unsafe_allow_html=True)
        _render_buyers(market, key=key, on_open_trade=on_open_trade, notices=notices)
        _render_suppliers(market, key=key, render_company_lookup=render_company_lookup, result_screen=True)


def _render_models(
    market: CategoryMarket,
    *,
    key: str,
    model_url: ModelUrl,
    count_note: str = "",
    searched_model: str = "",
) -> None:
    top_html = top_models_html(market, searched_model=searched_model, model_url=model_url)
    if top_html:
        st.markdown(top_html, unsafe_allow_html=True)
    if not market.models:
        st.info("식약처에 같은 품목으로 등록된 모델을 찾지 못했습니다.")
        return
    # Shown directly (no folded box); each row's first cell opens that model in a new tab.
    # Models with a trade price get their own table: Streamlit's grid sorts empty cells first on an
    # ascending click, so one table of 302 rows with 4 prices showed 298 blanks on top (2026-10-15).
    st.markdown(f"##### 같은 품목 모델 전체 {len(market.models):,}개")
    rows = model_rows(market.models, model_url=model_url)
    priced, unpriced = split_priced_rows(rows)
    if priced:
        st.markdown(f"**나라장터 거래 가격이 있는 모델 {len(priced):,}개** · 전체 기간")
        _model_table(priced, key=f"cm_models::{key}")
    if unpriced:
        with st.expander(f"거래 가격이 없는 모델 {len(unpriced):,}개 (나라장터 거래 없음·조회 불가)"):
            _model_table(
                [{name: value for name, value in row.items() if name not in PRICE_COLUMNS} for row in unpriced],
                key=f"cm_models_rest::{key}",
            )
    st.caption(models_table_caption(market, count_note))


PRICE_COLUMNS = ("가운데 값(원)", "최저(원)", "최고(원)")


def split_priced_rows(
    rows: Sequence[Mapping[str, object]],
) -> tuple[list[Mapping[str, object]], list[Mapping[str, object]]]:
    """Rows with a 가운데 값 first (sortable without blanks), the rest separately."""

    priced = [row for row in rows if row.get("가운데 값(원)") is not None]
    unpriced = [row for row in rows if row.get("가운데 값(원)") is None]
    return priced, unpriced


def _model_table(rows: Sequence[Mapping[str, object]], *, key: str) -> None:
    columns = {
        LINK_COLUMN: st.column_config.LinkColumn(LINK_COLUMN, display_text=LINK_TEXT, width=110),
        "모델": st.column_config.TextColumn("모델", width="medium"),
        "같은 제품 거래": st.column_config.NumberColumn("같은 제품 거래", format=NUMBER_FORMAT),
        "참고": st.column_config.TextColumn("참고", width=150),
    }
    if any("가운데 값(원)" in row for row in rows):
        columns["가운데 값(원)"] = st.column_config.NumberColumn("가운데 값(원)", format=NUMBER_FORMAT, width=110)
    priced = "가운데 값(원)" in columns
    shown = [LINK_COLUMN, "모델", "제조·수입업체"]
    shown += (
        ["같은 제품 거래", *PRICE_COLUMNS] if priced else ["거래 자료 상태", "최근 거래"]
    )
    # 경고·상태는 알릴 것이 있을 때는 숨기지 않는다. 나머지 열은 표의 눈 모양 메뉴로 다시 켠다.
    if any(row.get("참고") for row in rows):
        shown.append("참고")
    if any(not str(row.get("허가 상태", "")).startswith("판매 가능") for row in rows):
        shown.append("허가 상태")
    st.dataframe(
        list(rows),
        column_order=[name for name in shown if any(name in row for row in rows)],
        row_height=36,
        placeholder="—",
        use_container_width=True,
        hide_index=True,
        key=key,
        height=_table_height(len(rows), 430),
        column_config=number_column_config(rows, columns),
    )


def models_table_caption(market: CategoryMarket, count_note: str = "") -> str:
    as_of = f"({market.data_as_of})" if market.data_as_of else ""
    return (
        f"▶는 검색한 모델입니다. 거래 건수는 전체 기간 수집분{as_of} 기준이며, 성능·호환 여부는 판단하지 않습니다."
        + (f" {count_note}" if count_note else "")
    )


def filter_result_key(key: str) -> str:
    """Session key of this block's supplier filter (cleared by a new search like 거래 전체's)."""

    return f"cm::{key}"


def filter_by_supplier(rows: Sequence[ClassifiedTrade], supplier: str) -> list[ClassifiedTrade]:
    wanted = " ".join(supplier.split())
    return [row for row in rows if not wanted or " ".join(str(row.trade.supplier or "").split()) == wanted]


def _render_buyers(
    market: CategoryMarket,
    *,
    key: str,
    on_open_trade: Callable[[Mapping[str, object]], None],
    notices=(),
) -> None:
    excluded = len(market.trades) - len(market.equipment)
    include = False
    if excluded:
        include = st.checkbox(
            f"부품·수리·동물용·1대 가격 아님 거래 {excluded}건도 보기",
            value=False,
            key=f"cm_buyers_all::{key}",
        )
    result_key = filter_result_key(key)
    supplier = table_actions.get_filter(result_key).supplier
    trades = filter_by_supplier(market.trades, supplier) if supplier else list(market.trades)
    rows, picked_rows = buyer_rows(trades, include_excluded=include, notices=notices)
    if supplier:
        line_col, clear_col = st.columns([5, 1.1], vertical_alignment="center")
        line_col.markdown(
            notice_html(
                esc(table_actions.filter_line(table_actions.TradeFilter(supplier=supplier), len(rows))),
                tone=TONE_INFO,
                icon="i",
            ),
            unsafe_allow_html=True,
        )
        if clear_col.button(table_actions.CLEAR_LABEL, key=f"cm_buyers_clear::{key}", use_container_width=True):
            table_actions.clear_filter(result_key)
            st.rerun()
    if not rows:
        st.info("같은 품목의 나라장터 장비 구매가 없습니다.")
        return
    # The key changes after every pick, so the same row opens its window again (Q3).
    base = f"cm_buyers::{key}::{int(include)}"

    def picked(index: int) -> None:
        if 0 <= index < len(picked_rows):
            table_actions.queue_dialog(base, trade_dialog_row(picked_rows[index].trade))

    st.dataframe(
        rows,
        row_height=36,
        placeholder="—",
        use_container_width=True,
        hide_index=True,
        on_select=table_actions.pick_callback(base, picked),
        selection_mode="single-row",
        key=table_actions.table_key(base),
        height=_table_height(len(rows), 430),
        column_config=number_column_config(
            rows, {
                **({"규격서": st.column_config.LinkColumn("규격서", display_text="열기")} if "규격서" in rows[0] else {}),
                "나라장터": st.column_config.LinkColumn("나라장터", display_text="열기"),
            }
        ),
    )
    pending = table_actions.take_dialog(base)
    if pending is not None:
        on_open_trade(pending)
    shown_limit = len(rows) >= BUYER_ROW_LIMIT
    st.caption(
        "행을 누르면 조달청 공개 원문이 열립니다."
        + (f" 최근 {BUYER_ROW_LIMIT}건까지 표시합니다." if shown_limit else "")
    )


def _render_suppliers(
    market: CategoryMarket,
    *,
    key: str,
    render_company_lookup: Callable[[str, str], None] | None,
    result_screen: bool = False,
) -> None:
    st.markdown("##### 납품업체" if result_screen else "##### 나라장터에 납품한 업체")
    contacts = contact_ui.lookup_contacts_if_available(item.name for item in market.suppliers)
    suppliers = supplier_rows(market, contacts=contacts)
    if suppliers:
        result_key = filter_result_key(key)
        base = f"cm_suppliers::{key}"
        names = [str(item.name or "") for item in market.suppliers]  # 칸 글자에는 (폐업)이 붙을 수 있다

        def picked(index: int) -> None:
            if 0 <= index < len(names) and names[index]:
                table_actions.set_filter(result_key, supplier=names[index])
                table_actions.show_trade_tab(result_key)

        st.dataframe(
            suppliers,
            row_height=36,
            placeholder="—",
            use_container_width=True,
            hide_index=True,
            on_select=table_actions.pick_callback(base, picked),
            selection_mode="single-row",
            key=table_actions.table_key(base),
            height=_table_height(len(suppliers), 360),
            column_config=number_column_config(suppliers),
        )
        chosen = table_actions.get_filter(result_key).supplier
        if chosen and contacts is not None:
            matched_item = next(
                (item for item in market.suppliers if normalize_supplier_name(item.name) == normalize_supplier_name(chosen)),
                None,
            )
            perf = (
                f"{matched_item.count:,}건 · 구매 기관 {matched_item.institutions:,}곳 · 최근 {matched_item.latest}"
                if matched_item is not None
                else ""
            )
            st.markdown(
                contact_ui.CONTACT_CSS
                + contact_ui.contact_card_html(
                    chosen,
                    contact_ui.get_contact(contacts, chosen),
                    performance=perf,
                    note="위 구매 기관 표에 이 업체 거래만 표시 중",
                ),
                unsafe_allow_html=True,
            )
        st.caption(
            ("업체를 누르면 위 구매 기관 표에 그 업체 거래만 보입니다. 납품 실적은 공식 총판 여부와 무관합니다."
             if result_screen else f"업체를 누르면 '{BUYERS_TAB}' 탭에 그 업체 거래만 보입니다. 납품 실적은 공식 총판 여부와 무관합니다.")
            + (f" 지금 {chosen}만 표시 중." if chosen else "")
        )
    else:
        st.caption("같은 품목 장비를 납품한 업체가 없습니다.")
    st.markdown("##### 제조·수입업체" if result_screen else "##### 식약처에 등록한 제조·수입업체")
    companies = company_rows(market)
    if not companies:
        st.caption("식약처에 같은 품목으로 등록한 업체를 찾지 못했습니다.")
        return
    st.dataframe(
        companies,
        row_height=36,
        placeholder="—",
        use_container_width=True,
        hide_index=True,
        height=_table_height(len(companies), 360),
        column_config=number_column_config(companies),
    )
    st.caption("식약처 제조·수입업체는 위 납품업체와 다릅니다(전화번호 미공개).")
    if render_company_lookup is not None:
        selected = st.selectbox(
            "업체 하나 주소 확인",
            options=[item.name for item in market.companies],
            key=f"cm_company::{key}",
        )
        if selected:
            render_company_lookup(selected, f"cm::{key}")
