"""견적서 검토 screen: item table, verdict rule and the selected-item card (design step 4).

Layout follows GPT's quote mockup (item table on the left, the selected item on the right with
이전/다음), the verdict follows Claude Design's three words. The verdict compares the quote with
the median of same-product trades as a percentage; it never says "outside min–max", because a
quote can sit under the highest trade and still be far above what most buyers paid.

Everything here except the two ``render_*`` helpers is pure so the wording and the rule are
unit-tested. New module, so a Production process that keeps older modules loaded never imports
half of it.
"""

from __future__ import annotations

import html
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from purchase_price.services import price_metrics
from purchase_price.services.safety_support import SafetyCheckStatus
from purchase_price.ui import result_board, result_summary
from purchase_price.ui.theme import TONE_MUTED, TONE_OK, TONE_WARN, pill_html
from purchase_price.ui.track_b_transactions import (
    category_reference_candidates,
    entry_error_candidates,
    reference_candidates,
    strict_comparison_candidates,
)

QUOTE_REVIEW_LAYOUT_V1 = True
QUOTE_REVIEW_ACCEPTANCE_V3 = True
# Runtime marker: the selected-item card shows 견적서에 적힌 값 / 확인된 제품 grids (2026-10-10).
QUOTE_REVIEW_IDENTITY_V1 = True
# Runtime marker: 1대 가격 아님 trades (unit price 0~10원, swapped 단가/수량) stay out of the median
# and are counted in the check points (2026-10-10).
QUOTE_REVIEW_ENTRY_ERRORS_V1 = True
# Summary-card sub lines wrap instead of ending in "…" (2026-10-10).
QUOTE_REVIEW_CARD_WRAP_V1 = True
# Runtime marker: same-product numbers and the verdict status come from services/price_metrics
# (UX v1.1 P1); the 판정 words are the contract's labels.
QUOTE_REVIEW_PRICE_CONTRACT_V1 = True
QUOTE_REVIEW_LOW_CHECK_V1 = True
# Review fix A-02: the rule sentence states the lower bound too.
QUOTE_REVIEW_RULE_BOTH_SIDES_V1 = True
# Runtime marker: 결론 문장 + 판정별 견적 금액 비중 띠 replace the four summary cards, the table gets
# 견적 금액 and 비교 보류 (2026-12-25). quote_market_research imports these names, so it reloads after this.
QUOTE_REVIEW_AMOUNT_SHARE_V1 = True
# Runtime marker: 판정으로 거르기 (the pure helpers below). quote_market_research imports them, so it reloads after this.
QUOTE_REVIEW_VERDICT_FILTER_V1 = True
# Runtime marker: the right-hand card shows 비교 보류, the 판정 기준 띠, a 납품업체 line (2026-12-25).
# quote_market_research imports detail_card_html, so it reloads after this module.
QUOTE_REVIEW_DETAIL_CARD_V2 = True

# A quote this many percent above the median of same-product trades is flagged for a check.
QUOTE_CHECK_THRESHOLD_PERCENT = Decimal("20")
# Below this many same-product trades the median is too thin to judge a quote against.
MIN_COMPARABLE_TRADES = 3

VERDICT_IN_RANGE = price_metrics.STATUS_LABELS[price_metrics.STATUS_IN_RANGE]
VERDICT_CHECK = price_metrics.STATUS_LABELS[price_metrics.STATUS_CHECK]
VERDICT_INSUFFICIENT = price_metrics.STATUS_LABELS[price_metrics.STATUS_INSUFFICIENT]
VERDICT_ORDER = (VERDICT_CHECK, VERDICT_INSUFFICIENT, VERDICT_IN_RANGE)
VERDICT_TONES = {
    VERDICT_CHECK: TONE_WARN,
    VERDICT_INSUFFICIENT: TONE_MUTED,
    VERDICT_IN_RANGE: TONE_OK,
}
# Background colours of the 판정 labels inside st.dataframe (same as the pc-pill colours).
VERDICT_TABLE_COLORS = {
    VERDICT_CHECK: "#fff6dd",
    VERDICT_INSUFFICIENT: "#e3e3dd",
    VERDICT_IN_RANGE: "#e8f4ee",
}


# Runtime marker: the 판정 기준 sentence was rewritten in plain words with an example (2026-12-21).
QUOTE_REVIEW_PLAIN_RULE_V1 = True


def rule_sentence(
    threshold: Decimal = QUOTE_CHECK_THRESHOLD_PERCENT,
    min_trades: int = MIN_COMPARABLE_TRADES,
) -> str:
    """The verdict rule in plain words, shown on the screen under the summary cards."""

    low, high = 100 - threshold, 100 + threshold
    return (
        "나라장터에서 같은 제품이 팔린 값들의 한가운데 값(중앙값)을 '보통 값'으로 잡고 견적 단가와 비교합니다. "
        f"보통 값보다 {threshold:g}% 넘게 비싸거나 {threshold:g}% 넘게 싸면 '{VERDICT_CHECK}', "
        f"그 사이면 '{VERDICT_IN_RANGE}'입니다 "
        f"(예: 보통 값이 100만 원이면 {low:g}만~{high:g}만 원은 범위 안, 그 밖은 확인 필요). "
        "너무 싼 것도 확인하는 까닭은 설치비·옵션이 빠졌거나 단위·수량·구성이 다를 때가 많아서입니다. "
        f"같은 제품 거래가 {min_trades}건 이상일 때만 판정하고, 그보다 적거나 견적 단가가 없으면 "
        f"'{VERDICT_INSUFFICIENT}'으로 둡니다. 어느 경우든 부가세·설치비 포함 여부와 구성이 같은지는 직접 확인해 주세요."
    )


@dataclass(frozen=True)
class QuoteVerdict:
    kind: str
    label: str
    reason: str

    @property
    def tone(self) -> str:
        return VERDICT_TONES.get(self.kind, TONE_MUTED)


def percent_difference(quote: Decimal, base: Decimal) -> Decimal:
    return price_metrics.percent_difference(quote, base)


def _verdict_summary(median_price: Decimal | None, comparable_count: int) -> price_metrics.SameModelSummary:
    """The two numbers the status rule reads, as a contract summary."""

    return price_metrics.SameModelSummary(
        cutoff=None,
        main_unit=None,
        unit_changed=False,
        confirmed_count=comparable_count,
        priced_count=max(comparable_count, 0),
        entry_error_count=0,
        other_unit_count=0,
        other_units=(),
        calculated_price_count=0,
        median=median_price,
        low=None,
        high=None,
        total_quantity=None,
        first_date="",
        latest_date="",
        institution_count=0,
        supplier_count=0,
        outlier_count=0,
    )


def quote_verdict(
    *,
    quote_unit_price: Decimal | None,
    median_price: Decimal | None,
    comparable_count: int,
    threshold: Decimal = QUOTE_CHECK_THRESHOLD_PERCENT,
    min_trades: int = MIN_COMPARABLE_TRADES,
) -> QuoteVerdict:
    """Status from ``price_metrics.compare_quote``: 비교 근거 부족 below ``min_trades`` trades,
    확인 필요 above the median by more than ``threshold`` %, otherwise 거래 범위 안 (조건 미확인)."""

    comparison = price_metrics.compare_quote(
        quote_unit_price,
        _verdict_summary(median_price, comparable_count),
        threshold=threshold,
        min_priced=min_trades,
    )
    if comparison.status == price_metrics.STATUS_INSUFFICIENT:
        if comparable_count <= 0:
            reason = "같은 제품으로 확인된 나라장터 거래가 없어 비교하지 않았습니다."
        elif comparable_count < min_trades or median_price is None or median_price <= 0:
            reason = (
                f"같은 제품 거래가 {comparable_count}건뿐이라 가운데 값으로 비교하기에는 부족합니다."
            )
        else:
            reason = "견적서에서 단가를 읽지 못해 거래 가격과 비교하지 않았습니다."
        return QuoteVerdict(VERDICT_INSUFFICIENT, VERDICT_INSUFFICIENT, reason)
    delta = comparison.difference_percent
    if delta is None:  # compare_quote only returns CHECK/IN_RANGE with a percent
        return QuoteVerdict(VERDICT_INSUFFICIENT, VERDICT_INSUFFICIENT, comparison.reason)
    if comparison.status == price_metrics.STATUS_CHECK and delta < 0:
        # Far below the traded range: a unit/quantity/configuration question, not a bargain.
        return QuoteVerdict(
            VERDICT_CHECK,
            f"{VERDICT_CHECK} (가운데 값보다 {abs(delta):.1f}% 낮음)",
            f"견적 단가가 같은 제품 거래 {comparable_count}건의 가운데 값보다 {abs(delta):.1f}% 낮습니다. "
            "단위·수량·구성(설치·옵션 포함 여부)이 거래와 같은지 확인하세요.",
        )
    if comparison.status == price_metrics.STATUS_CHECK:
        return QuoteVerdict(
            VERDICT_CHECK,
            f"{VERDICT_CHECK} (가운데 값보다 {delta:.1f}% 높음)",
            f"견적 단가가 같은 제품 거래 {comparable_count}건의 가운데 값보다 {delta:.1f}% 높습니다. "
            f"기준({threshold:g}%)을 넘었습니다.",
        )
    if delta >= 0:
        where = f"가운데 값보다 {delta:.1f}% 높지만 기준({threshold:g}%) 안입니다."
    else:
        where = f"가운데 값보다 {abs(delta):.1f}% 낮습니다."
    return QuoteVerdict(
        VERDICT_IN_RANGE,
        VERDICT_IN_RANGE,
        f"견적 단가가 같은 제품 거래 {comparable_count}건의 {where} VAT·설치·옵션 조건이 같은지는 확인하지 않았습니다.",
    )


# ── 품목 하나의 비교 결과 ──


@dataclass(frozen=True)
class QuoteItemComparison:
    index: int
    title: str
    subtitle: str
    quantity_text: str
    quote_unit_price: Decimal | None
    quote_unit: str
    comparable_count: int
    other_unit_count: int
    reference_count: int
    median_price: Decimal | None
    low_price: Decimal | None
    high_price: Decimal | None
    main_unit: str | None
    period_label: str
    delta_percent: Decimal | None
    verdict: QuoteVerdict
    data_problem: str | None
    check_points: tuple[str, ...]
    # Same-product trades left out of the prices as 1대 가격 아님 (counted in the same period).
    entry_error_count: int = 0
    # 견적 금액 for display only (see quote_amount). It never feeds the unit price, the verdict, the
    # percent or the median.
    quote_amount: Decimal | None = None
    # The same-product unit prices the verdict was made on (TradeStats.prices), only for the 판정 기준 띠
    # in the detail card. They never feed the unit price, the verdict, the percent, the median or the Excel.
    comparable_prices: tuple[Decimal, ...] = ()

    @property
    def number(self) -> int:
        return self.index + 1


def _text(value: object) -> str:
    return " ".join(str(value or "").split())


def _decimal(value: object) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        number = Decimal(str(value))
    except Exception:
        return None
    return number if number.is_finite() else None


def _number(value: Decimal) -> str:
    return f"{value:,.0f}" if value == value.to_integral_value() else f"{value.normalize():,}"


def item_title(item: Any, index: int) -> str:
    return _text(getattr(item, "model_name", "")) or _text(getattr(item, "product_name", "")) or (
        f"품목 {index + 1}"
    )


def item_subtitle(item: Any) -> str:
    model = _text(getattr(item, "model_name", ""))
    parts = [
        _text(getattr(item, "product_name", "")) if model else "",
        _text(getattr(item, "manufacturer", "")),
        _text(getattr(item, "specification", "")),
    ]
    return " · ".join(part for part in parts if part)


def quantity_text(item: Any) -> str:
    quantity = _decimal(getattr(item, "quantity", None))
    unit = _text(getattr(item, "unit", ""))
    if quantity is None:
        return unit or "—"
    return f"{_number(quantity)} {unit}".strip()


def quote_amount(item: Any) -> Decimal | None:
    """견적 금액 of one item: 단가 × 수량, else the amount written on the quote, else unknown.

    단가 × 수량 comes first so a fixed 단가 or 수량 (읽은 값 고치기) moves the amount too. Zero and
    negative values are not amounts, and a missing 수량 is never assumed to be 1. Display only.
    """

    unit_price = _decimal(getattr(item, "unit_price", None))
    quantity = _decimal(getattr(item, "quantity", None))
    if unit_price is not None and unit_price > 0 and quantity is not None and quantity > 0:
        return unit_price * quantity
    written = _decimal(getattr(item, "total_amount", None))
    return written if written is not None and written > 0 else None


# Same wording as the 가격 조사 result's check panel.
LIVE_FAILURE_POINT = "나라장터 실시간 확인에 실패해 최근 며칠 거래가 빠졌을 수 있습니다."


def _data_problem(track_b: Any, *, failed: bool) -> str | None:
    if track_b is None:
        if failed:
            return "거래 자료를 불러오지 못했습니다. 화면 아래 '다시 조사'를 누르세요."
        return "아직 거래 자료를 찾지 않았습니다."
    status = str(getattr(track_b, "status", "") or "")
    if status in {"unavailable", "not_ingested"}:
        return "나라장터 가격 자료를 아직 쓸 수 없습니다. 잠시 뒤 '가격 다시 검색'을 누르세요."
    if status == "insufficient_identity":
        return "품명이나 모델명을 읽지 못해 거래를 찾지 못했습니다. 화면 위 '잘못 읽은 값 고치기'에서 고쳐 주세요."
    return None


def _same_unit(left: str, right: str | None) -> bool:
    return result_summary.unit_key(left) == result_summary.unit_key(right)


def _check_points(
    *,
    item: Any,
    verdict: QuoteVerdict,
    comparable_count: int,
    other_unit_count: int,
    reference_count: int,
    main_unit: str | None,
    period_note: str | None,
    data_problem: str | None,
    safety_status: str,
    live_status: str = "",
    entry_error_count: int = 0,
) -> tuple[str, ...]:
    points: list[str] = []
    if safety_status == SafetyCheckStatus.MATCH.value:
        points.append("식약처 회수·판매중지 기록과 맞는 내용이 있습니다. 의료기기 허가·안전 화면에서 먼저 확인하세요.")
    if data_problem:
        points.append(data_problem)
    if verdict.kind == VERDICT_CHECK:
        points.append("구성품·설치·보증 조건이 거래된 제품과 같은지 견적처에 확인하세요.")
    if 0 < comparable_count < MIN_COMPARABLE_TRADES:
        points.append(f"같은 제품 거래가 {comparable_count}건뿐입니다. 품목 상세 조사에서 거래 원문을 보세요.")
    if comparable_count == 0 and reference_count and not data_problem:
        points.append(
            f"이름이 비슷한 거래 {reference_count}건은 같은 제품인지 확인되지 않아 비교에서 뺐습니다."
        )
    quote_unit = _text(getattr(item, "unit", ""))
    if quote_unit and main_unit and not _same_unit(quote_unit, main_unit):
        points.append(
            f"견적 단위({quote_unit})와 거래 단위({main_unit})가 다릅니다. "
            f"1{main_unit}에 무엇이 들어 있는지 거래 원문으로 확인하세요."
        )
    if other_unit_count and main_unit:
        points.append(
            f"단위가 다른 거래 {other_unit_count}건은 {main_unit} 단위 가격과 섞지 않았습니다."
        )
    if entry_error_count:
        points.append(
            f"1대 가격이 아닌 거래 {entry_error_count}건"
            "은 가격 계산에서 뺐습니다. 가격 조사 화면에서 원문을 확인하세요."
        )
    if period_note:
        points.append(period_note)
    if live_status in {"failure", "partial"}:
        points.append(LIVE_FAILURE_POINT)
    if not _text(getattr(item, "vat_status", "")):
        points.append("견적서에 부가세 포함 여부가 없습니다. 거래가는 부가세 포함 금액입니다.")
    return tuple(dict.fromkeys(points))


@dataclass(frozen=True)
class TradeStats:
    """The trades one item is judged on: default period, same-product (A/B) rows, main unit only,
    computed by ``price_metrics.summarize_same_model``.

    Every place on this page that shows a trade count or price range reads it from here, so the
    table, the card and the folded status lists never disagree.
    """

    period_label: str
    period_note: str | None
    split: result_summary.UnitSplit
    prices: tuple[Decimal, ...]
    reference_count: int
    entry_error_count: int = 0
    # The contract summary these numbers come from (None only for hand-built stats in tests).
    summary: price_metrics.SameModelSummary | None = None

    @property
    def count(self) -> int:
        return len(self.prices)

    @property
    def median(self) -> Decimal | None:
        return price_metrics.median(self.prices)

    @property
    def low(self) -> Decimal | None:
        return self.prices[0] if self.prices else None

    @property
    def high(self) -> Decimal | None:
        return self.prices[-1] if self.prices else None

    @property
    def main_unit(self) -> str | None:
        return self.split.main_unit

    @property
    def other_count(self) -> int:
        return len(self.split.other)

    @property
    def other_units(self) -> tuple[str, ...]:
        return tuple(self.split.other_units)


def comparable_trade_stats(track_b: Any, *, today: date | None = None) -> TradeStats:
    today = today or datetime.now(ZoneInfo("Asia/Seoul")).date()
    direct = strict_comparison_candidates(track_b) if track_b is not None else ()
    references = (
        (*category_reference_candidates(track_b), *reference_candidates(track_b))
        if track_b is not None
        else ()
    )
    choice = result_summary.choose_period(
        [getattr(candidate, "transaction_date", None) for candidate in direct],
        requested=result_summary.DEFAULT_PERIOD_LABEL,
        user_chose=False,
        today=today,
    )
    # The unit chosen over every period wins whenever this period has a trade in it (same as the
    # result screen), so 최근 3년 / 5년 / 전체 compare one unit.
    trades = [price_metrics.PriceTrade.from_candidate(candidate) for candidate in direct]
    summary = price_metrics.summarize_same_model(
        trades, cutoff=choice.cutoff, preferred_unit=price_metrics.main_unit(trades)
    )
    direct = result_summary.filter_candidates(direct, choice.cutoff)
    references = result_summary.filter_candidates(references, choice.cutoff)
    split = result_summary.split_by_main_unit(direct, preferred=summary.main_unit)
    entry_errors = result_summary.filter_candidates(
        [candidate for candidate, _error in entry_error_candidates(track_b)] if track_b is not None else (),
        choice.cutoff,
    )
    return TradeStats(
        period_label=choice.label,
        period_note=choice.note,
        split=split,
        prices=summary.prices,
        reference_count=len(references),
        entry_error_count=len(entry_errors),
        summary=summary,
    )


def build_item_comparison(
    index: int,
    item: Any,
    track_b: Any,
    *,
    today: date,
    failed: bool = False,
    safety_status: str = "",
    live_status: str = "",
) -> QuoteItemComparison:
    """Same numbers as the 가격 조사 result: default period (최근 3년, widened when empty),
    same-product (A/B) trades only, and only the most common unit in the median."""

    quote = _decimal(getattr(item, "unit_price", None))
    quote = quote if quote is not None and quote > 0 else None
    data_problem = _data_problem(track_b, failed=failed)

    stats = comparable_trade_stats(track_b, today=today)
    split = stats.split
    count = stats.count
    mid = stats.median
    delta = percent_difference(quote, mid) if quote is not None and mid is not None and mid > 0 else None

    verdict = quote_verdict(quote_unit_price=quote, median_price=mid, comparable_count=count)
    if data_problem and count == 0:
        verdict = QuoteVerdict(VERDICT_INSUFFICIENT, VERDICT_INSUFFICIENT, data_problem)

    return QuoteItemComparison(
        index=index,
        title=item_title(item, index),
        subtitle=item_subtitle(item),
        quantity_text=quantity_text(item),
        quote_unit_price=quote,
        quote_unit=_text(getattr(item, "unit", "")),
        comparable_count=count,
        other_unit_count=len(split.other),
        reference_count=stats.reference_count,
        median_price=mid,
        low_price=stats.low,
        high_price=stats.high,
        main_unit=split.main_unit,
        period_label=stats.period_label,
        delta_percent=delta,
        verdict=verdict,
        data_problem=data_problem,
        check_points=_check_points(
            item=item,
            verdict=verdict,
            comparable_count=count,
            other_unit_count=len(split.other),
            reference_count=stats.reference_count,
            main_unit=split.main_unit,
            period_note=stats.period_note,
            data_problem=data_problem,
            safety_status=safety_status,
            live_status=live_status,
            entry_error_count=stats.entry_error_count,
        ),
        entry_error_count=stats.entry_error_count,
        quote_amount=quote_amount(item),
        comparable_prices=stats.prices,
    )


# ── 결론 문장, 금액 비중 띠, 표 ──


@dataclass(frozen=True)
class VerdictCounts:
    total: int
    check: tuple[str, ...]
    insufficient: tuple[str, ...]
    in_range: tuple[str, ...]


def verdict_counts(comparisons: Sequence[QuoteItemComparison]) -> VerdictCounts:
    def titles(kind: str) -> tuple[str, ...]:
        return tuple(c.title for c in comparisons if c.verdict.kind == kind)

    return VerdictCounts(
        total=len(comparisons),
        check=titles(VERDICT_CHECK),
        insufficient=titles(VERDICT_INSUFFICIENT),
        in_range=titles(VERDICT_IN_RANGE),
    )


def conclusion_sentence(comparisons: Sequence[QuoteItemComparison]) -> str:
    """One plain sentence on the whole quote. It counts verdicts and never judges or recommends."""

    counts = verdict_counts(comparisons)
    total = counts.total
    if not total:
        return ""
    if len(counts.insufficient) == total:
        return f"{total}개 품목 모두 비교할 근거가 부족해 판정하지 않았습니다."
    if counts.check:
        # 높음 / 낮음 follow the sign of the 차이 % the table shows.
        deltas = [c.delta_percent for c in comparisons if c.verdict.kind == VERDICT_CHECK]
        high = sum(1 for d in deltas if d is not None and d > 0)
        low = sum(1 for d in deltas if d is not None and d < 0)
        return (
            f"{total}개 품목 가운데 {len(counts.check)}개는 견적 조건을 확인해야 합니다. "
            f"거래보다 높음 {high}개, 낮음 {low}개입니다."
        )
    if counts.insufficient:
        return (
            f"{total}개 품목 가운데 확인 필요로 나온 품목은 없습니다. "
            f"{len(counts.insufficient)}개는 비교할 근거가 부족해 판정하지 않았습니다."
        )
    return f"{total}개 품목 모두 거래 범위 안입니다. 부가세·설치·옵션 조건이 같은지는 확인하지 않았습니다."


@dataclass(frozen=True)
class AmountShareRow:
    kind: str
    count: int
    amount: Decimal


@dataclass(frozen=True)
class AmountShares:
    rows: tuple[AmountShareRow, ...]  # in VERDICT_ORDER
    unknown_count: int  # items whose 견적 금액 is unknown: left out of every amount

    @property
    def total(self) -> Decimal:
        return sum((row.amount for row in self.rows), Decimal(0))


def amount_shares(comparisons: Sequence[QuoteItemComparison]) -> AmountShares:
    """Count and 견적 금액 per verdict. Display only: nothing here feeds a verdict."""

    rows = tuple(
        AmountShareRow(
            kind,
            sum(1 for c in comparisons if c.verdict.kind == kind),
            sum((c.quote_amount for c in comparisons if c.verdict.kind == kind and c.quote_amount is not None), Decimal(0)),
        )
        for kind in VERDICT_ORDER
    )
    return AmountShares(rows, sum(1 for c in comparisons if c.quote_amount is None))


def amount_share_html(shares: AmountShares, *, file_name: str) -> str:
    """The 판정별 견적 금액 비중 band. Each verdict is named in text next to its colour."""

    total = shares.total
    name = _file_tag(file_name)
    if total <= 0:
        lines = "".join(
            f'<li><i class="qr-share-dot qr-share-{VERDICT_TONES[row.kind]}"></i>{html.escape(row.kind)} {row.count}개</li>'
            for row in shares.rows
        )
        return (
            f'<div class="qr-share">{name}'
            '<p class="qr-share-note">견적 금액을 읽지 못해 금액 비중을 보여 주지 않습니다</p>'
            f'<ul class="qr-share-legend">{lines}</ul></div>'
        )

    percents = {row.kind: row.amount * 100 / total for row in shares.rows}
    segments = "".join(
        f'<i class="qr-share-seg qr-share-{VERDICT_TONES[row.kind]}" style="width:{percents[row.kind]:.4f}%"></i>'
        for row in shares.rows
        if row.amount > 0
    )
    label = "견적 금액 비중: " + ", ".join(f"{row.kind} {percents[row.kind]:.1f}%" for row in shares.rows)
    lines = "".join(
        f'<li><i class="qr-share-dot qr-share-{VERDICT_TONES[row.kind]}"></i>'
        f"{html.escape(row.kind)} {row.count}개 · {_won(row.amount)} ({percents[row.kind]:.1f}%)</li>"
        for row in shares.rows
    )
    unknown = (
        f'<p class="qr-share-note">금액을 알 수 없는 품목 {shares.unknown_count}개는 비중에서 뺐습니다</p>'
        if shares.unknown_count
        else ""
    )
    return (
        f'<div class="qr-share"><div class="qr-share-head">{name}<span>견적 합계 {_won(total)}</span></div>'
        f'<div class="qr-share-bar" role="img" aria-label="{html.escape(label)}">{segments}</div>'
        f'<ul class="qr-share-legend">{lines}</ul>{unknown}</div>'
    )


def overview_html(comparisons: Sequence[QuoteItemComparison], *, file_name: str) -> str:
    sentence = conclusion_sentence(comparisons)
    marked = re.sub(r"\d+개는 견적 조건을 확인", r"<em>\g<0></em>", html.escape(sentence))
    head = f'<p class="qr-conclusion">{marked}</p>' if sentence else ""
    return head + amount_share_html(amount_shares(comparisons), file_name=file_name)


def _file_tag(file_name: str) -> str:
    name = _text(file_name) or "올린 파일"
    return f'<span class="qr-filetag" title="{html.escape(name)}">{html.escape(name)}</span>'


# Wide screens show both name columns; narrow ones (a 1024px window with the side menu open) drop
# 번호/수량 so 판정 stays on screen without sideways scrolling.
TABLE_COLUMNS = ("번호", "모델", "품명", "수량", "견적 단가", "견적 금액", "거래 가운데 값", "차이 %", "판정")
COMPACT_TABLE_COLUMNS = ("모델", "품명", "견적 단가", "거래 가운데 값", "차이 %", "판정")


def table_rows(comparisons: Sequence[QuoteItemComparison], items: Sequence[Any] = ()) -> list[dict[str, object]]:
    """Rows for st.dataframe. Money stays numeric so the grid right-aligns it.

    The model and the item name sit in their own columns so neither is cut by the other.
    The trade count lives in the detail card; the table keeps to what fits beside it.
    """

    rows: list[dict[str, object]] = []
    for c in comparisons:
        item = items[c.index] if c.index < len(items) else None
        model = _text(getattr(item, "model_name", "")) if item is not None else ""
        product = _text(getattr(item, "product_name", "")) if item is not None else ""
        if item is None:
            model, product = c.title, ""
        rows.append(
            {
                "번호": c.number,
                "모델": model or "—",
                "품명": product or (c.title if not model else ""),
                "수량": c.quantity_text,
                "견적 단가": float(c.quote_unit_price) if c.quote_unit_price is not None else None,
                "견적 금액": float(c.quote_amount) if c.quote_amount is not None else None,
                "거래 가운데 값": float(c.median_price) if c.median_price is not None else None,
                "차이 %": float(c.delta_percent) if c.delta_percent is not None else None,
                "판정": [c.verdict.kind],
            }
        )
    return rows


# ── 판정으로 거르기: 표의 행 위치와 품목 번호는 거르면 달라지므로 바꾸는 일은 모두 여기서 한다 ──

VERDICT_FILTER_ALL = "전체"


def verdict_filter_options(comparisons: Sequence[QuoteItemComparison]) -> list[str]:
    """Button values: 전체, then every verdict that has at least one item. Counts go in the label only."""

    present = {c.verdict.kind for c in comparisons}
    return [VERDICT_FILTER_ALL, *(kind for kind in VERDICT_ORDER if kind in present)]


def verdict_filter_label(comparisons: Sequence[QuoteItemComparison], value: str) -> str:
    count = len(comparisons) if value == VERDICT_FILTER_ALL else sum(c.verdict.kind == value for c in comparisons)
    return f"{value} {count}"


def resolve_verdict_filter(comparisons: Sequence[QuoteItemComparison], value: object) -> str:
    """The filter to draw: None, an unknown name or a verdict with no items left all mean 전체."""

    return value if value in verdict_filter_options(comparisons) else VERDICT_FILTER_ALL  # type: ignore[return-value]


def filter_comparisons(comparisons: Sequence[QuoteItemComparison], value: object) -> list[QuoteItemComparison]:
    if value not in VERDICT_ORDER:
        return list(comparisons)
    return [c for c in comparisons if c.verdict.kind == value]


def item_for_row(filtered: Sequence[QuoteItemComparison], row: int) -> int | None:
    """Item number (not row position) of a row in the filtered table."""

    return filtered[row].index if 0 <= row < len(filtered) else None


def row_for_item(filtered: Sequence[QuoteItemComparison], item: int) -> int:
    for row, comparison in enumerate(filtered):
        if comparison.index == item:
            return row
    return 0


def item_after_filter(filtered: Sequence[QuoteItemComparison], current: int) -> int:
    """Keep the chosen item if the filtered list has it, else take the list's first."""

    if not filtered or any(c.index == current for c in filtered):
        return current
    return filtered[0].index


def neighbor_items(filtered: Sequence[QuoteItemComparison], current: int) -> tuple[int | None, int | None]:
    """Item numbers of the previous and next item inside the filtered list (None at either end)."""

    row = row_for_item(filtered, current)
    previous_item = filtered[row - 1].index if row > 0 else None
    next_item = filtered[row + 1].index if row + 1 < len(filtered) else None
    return previous_item, next_item


DIFFERENCE_HELD = "비교 보류"


def difference_text(delta: float | None, verdict_kind: str) -> str | None:
    """The 차이 % cell as the screen shows it: 비교 근거 부족 items say 비교 보류 instead of a number."""

    if verdict_kind == VERDICT_INSUFFICIENT:
        return DIFFERENCE_HELD
    return None if delta is None else f"{delta:+.1f}%"


def screen_table_rows(rows: Sequence[dict[str, object]]) -> list[dict[str, object]]:
    """Copies of ``table_rows`` for st.dataframe. Only 차이 % turns into text; the numbers in ``rows``
    stay as they are because the downloaded Excel reads them."""

    return [
        {**row, "차이 %": difference_text(row["차이 %"], (row["판정"] or [""])[0])}
        for row in rows
    ]


# ── 선택한 품목의 견적 조건 ──


@dataclass(frozen=True)
class ConditionRow:
    label: str
    value: str
    status: str
    tone: str


def _joined(*values: object) -> str:
    return " · ".join(dict.fromkeys(text for text in (_text(value) for value in values) if text))


def condition_rows(item: Any, *, main_unit: str | None) -> list[ConditionRow]:
    """What the quote says about the conditions that change a price. Missing means 'ask'."""

    unit = _text(getattr(item, "unit", ""))
    if unit and main_unit:
        unit_status, unit_tone = ("거래와 같음", TONE_OK) if _same_unit(unit, main_unit) else ("거래와 다름", TONE_WARN)
        unit_value = f"견적 {unit} · 거래 {main_unit}"
    elif unit:
        unit_status, unit_tone, unit_value = "거래 단위 없음", TONE_MUTED, f"견적 {unit}"
    else:
        unit_status, unit_tone, unit_value = "견적서에 없음", TONE_WARN, "단위가 적혀 있지 않음"

    rows = [ConditionRow("단위", unit_value, unit_status, unit_tone)]
    for label, value in (
        ("부가세", _joined(getattr(item, "vat_status", ""))),
        ("설치·운송", _joined(getattr(item, "installation_condition", ""), getattr(item, "delivery_condition", ""))),
        ("구성·옵션", _joined(getattr(item, "option_condition", ""), getattr(item, "specification", ""))),
        ("보증·유지보수", _joined(getattr(item, "warranty_condition", ""), getattr(item, "maintenance_condition", ""))),
    ):
        if value:
            rows.append(ConditionRow(label, value, "견적서에 있음", TONE_OK))
        else:
            rows.append(ConditionRow(label, "적혀 있지 않음", "견적처에 확인", TONE_WARN))
    return rows


def condition_table_html(rows: Sequence[ConditionRow]) -> str:
    body = "".join(
        f"<tr><td class=\"qr-cond-label\">{html.escape(row.label)}</td><td>{html.escape(row.value)}</td>"
        f"<td class=\"qr-cond-status\">{pill_html(row.status, row.tone)}</td></tr>"
        for row in rows
    )
    return (
        '<table class="pc-table qr-cond"><thead><tr><th>구분</th><th>견적서 내용</th>'
        f'<th class="qr-cond-status">상태</th></tr></thead><tbody>{body}</tbody></table>'
    )


# ── 오른쪽 상세 카드 ──


def _won(value: Decimal | None) -> str:
    return f"{value:,.0f}원" if value is not None else "—"


def _per_unit(unit: str | None) -> str:
    return result_summary.per_unit_label(unit).strip() or "1단위당"


SUPPLIERS_NAMED = 2
SUPPLIER_BASIS = "나라장터 납품 이력 기준"
OTHER_MODELS_LINE = "같은 품목의 다른 모델 · 품목 상세 조사에서 봅니다"
HIST_NOTE = "옅은 띠가 판정 기준 · 막대 하나는 가격 구간 하나"


def _distribution_block(c: QuoteItemComparison) -> str:
    """The 가격 조사 result's 분포 + 판정 기준 띠 + 견적 위치, drawn only for an item that got a verdict
    (비교 근거 부족 and a missing quote get none), from the prices that verdict used."""

    if c.verdict.kind == VERDICT_INSUFFICIENT or c.quote_unit_price is None:
        return ""
    dist = result_board.build_distribution(
        c.comparable_prices, low=c.low_price, high=c.high_price, median=c.median_price, quote=c.quote_unit_price
    )
    if dist is None:
        return ""
    picture = result_board.distribution_html(
        dist, quote=c.quote_unit_price, verdict_ok=c.verdict.kind == VERDICT_IN_RANGE
    )
    return f'<div class="qr-hist">{picture}<div class="qr-histnote">{HIST_NOTE}</div></div>'


def _supplier_lines_html(suppliers: Sequence[tuple[str, int]], *, not_checked: bool = False) -> str:
    """Who delivered most, from the same count as 가격 조사's 누가 파는가 (all 나라장터 납품 이력, no period)."""

    if suppliers:
        named = " · ".join(f"{html.escape(str(name))} {count}건" for name, count in suppliers[:SUPPLIERS_NAMED])
        line = f"많이 납품한 곳 · {named} · 모두 {len(suppliers)}곳 · {SUPPLIER_BASIS}"
    elif not_checked:
        # The 확인할 점 above already says why; "none" would claim a search that never happened.
        line = "많이 납품한 곳 · 확인하지 못했습니다"
    else:
        line = "많이 납품한 곳 · 나라장터 납품 이력 없음"
    return f'<div class="qr-supplier">{line}</div><div class="qr-supplier">{OTHER_MODELS_LINE}</div>'


def detail_card_html(
    comparison: QuoteItemComparison,
    *,
    total: int,
    identity_html: str = "",
    suppliers: Sequence[tuple[str, int]] = (),
) -> str:
    """The selected item. ``identity_html`` (견적서에 적힌 값 next to 확인된 제품, from
    product_identity.pair_html) replaces the model title and the glued grey line under it.
    ``suppliers`` is (업체, 거래 건수) most deliveries first, from result_board.supplier_ranking."""

    c = comparison
    tone = c.verdict.tone
    quote_sub = _per_unit(c.quote_unit or None) if c.quote_unit_price is not None else "견적서에 단가 없음"
    if c.median_price is not None:
        median_sub = f"같은 제품 {c.comparable_count}건 · {_per_unit(c.main_unit)} · {c.period_label}"
    else:
        median_sub = "같은 제품 거래 없음" if c.data_problem is None else "거래 자료 없음"

    if c.verdict.kind == VERDICT_INSUFFICIENT:
        # Same word as the table: a thin item shows no percent, even when one can be computed.
        headline = DIFFERENCE_HELD
        headline_class = "qr-delta qr-muted"
    elif c.delta_percent is not None:
        sign = "+" if c.delta_percent > 0 else ""
        headline = f"가운데 값보다 {sign}{c.delta_percent:.1f}%"
        headline_class = f"qr-delta qr-{tone}"
    else:
        headline = "차이를 계산하지 않았습니다"
        headline_class = "qr-delta qr-muted"

    points = "".join(f"<li>{html.escape(point)}</li>" for point in c.check_points) or (
        "<li>추가로 확인할 점이 없습니다. 그래도 VAT·설치 조건은 견적서 원문으로 확인하세요.</li>"
    )
    picture = _distribution_block(c)
    range_line = ""
    # The picture's axis already says 최저·최고, so the line stays only where there is no picture.
    if not picture and c.low_price is not None and c.high_price is not None and c.comparable_count >= 2:
        range_line = (
            f'<div class="qr-range">거래 가격 {_won(c.low_price)} ~ {_won(c.high_price)}</div>'
        )
    if identity_html:
        head = f'<div class="qr-identity">{identity_html}</div>'
    else:
        subtitle = f'<div class="qr-hint">{html.escape(c.subtitle)}</div>' if c.subtitle else ""
        head = f'<div class="qr-detail-title">{html.escape(c.title)}</div>{subtitle}'
    return (
        '<div class="qr-detail">'
        f'<span class="pc-pill pc-info">선택한 품목 {c.number} / {total}</span>'
        f"{head}"
        '<div class="qr-prices">'
        f'<div class="qr-cell"><div class="qr-lbl">견적 단가</div><div class="qr-num">{_won(c.quote_unit_price)}</div>'
        f'<div class="qr-lbl">{html.escape(quote_sub)}</div></div>'
        f'<div class="qr-cell"><div class="qr-lbl">거래 가운데 값</div><div class="qr-num">{_won(c.median_price)}</div>'
        f'<div class="qr-lbl">{html.escape(median_sub)}</div></div>'
        "</div>"
        '<div class="qr-divider"></div>'
        '<div class="qr-lbl qr-strong">비교 결과</div>'
        f'<div class="{headline_class}">{html.escape(headline)}</div>'
        f'<div class="qr-verdict">{pill_html(c.verdict.label, tone)}</div>'
        f'<p class="qr-reason">{html.escape(c.verdict.reason)}</p>'
        f"{picture}{range_line}"
        f'<div class="qr-points"><b>확인할 점</b><ul>{points}</ul></div>'
        f"{_supplier_lines_html(suppliers, not_checked=bool(c.data_problem))}"
        "</div>"
    )


LAYOUT_CSS = """
<style>
.qr-conclusion {font-size:23px !important; font-weight:400; color:var(--pc-navy); line-height:1.5; margin:0 0 14px 0;
  letter-spacing:-0.6px; word-break:keep-all;}
.qr-conclusion em {font-style:normal; font-weight:700; background:linear-gradient(transparent 62%, #ffd7a8 62%);}
.qr-share {margin:0 0 14px 0;}
.qr-share-head {display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:6px 12px;
  margin:0 0 6px 0; font-size:12px; color:#4a524c; font-weight:700;}
.qr-share-bar {display:flex; width:100%; height:10px; border-radius:5px; overflow:hidden; background:#f7f7f4;
  margin:0 0 10px 0;}
.qr-share-seg {display:block; height:100%; min-width:3px;}
.qr-share-seg + .qr-share-seg {border-left:2px solid #fff;}
.qr-share-warn {background:#9a5b00;} .qr-share-muted {background:#cfcfc7;} .qr-share-ok {background:#16734b;}
.qr-share-legend {display:flex; flex-wrap:wrap; gap:4px 18px; list-style:none; margin:0; padding:0; font-size:13px;
  color:#4a524c; font-variant-numeric:tabular-nums;}
.qr-share-legend li {margin:0; padding:0;}
.qr-share-dot {display:inline-block; width:10px; height:10px; border-radius:3px; margin-right:6px; vertical-align:baseline;}
.qr-share-note {font-size:11px; color:#667069; margin:6px 0 0 0;}
.qr-filetag {display:inline-block; max-width:100%; overflow-wrap:anywhere; word-break:break-all;
  vertical-align:bottom; font-size:11px; color:#667069; border:1px solid #e3e3dd; background:#f7f7f4;
  padding:3px 8px; border-radius:6px;}
.qr-rule {font-size:13px; color:#667069; line-height:1.6; margin:0;}
.qr-rule b {color:#4a524c;}
.qr-section-title {font-size:17px; font-weight:700; color:var(--pc-navy); margin:0;}
.qr-section-sub {font-size:12px; color:var(--pc-muted); margin:2px 0 0 0;}
.qr-foot {font-size:11px; color:#667069; margin:4px 0 0 0; line-height:1.6;}
.qr-detail .pc-pill {margin-bottom:10px;}
.qr-identity {margin:2px 0 4px 0;}
.qr-detail-title {font-size:20px; font-weight:800; color:var(--pc-navy); letter-spacing:-0.5px; line-height:1.35;
  word-break:keep-all;}
.qr-hint {font-size:12px; color:#667069; margin:4px 0 0 0;}
.qr-prices {display:grid; grid-template-columns:1fr 1fr; gap:9px; margin:14px 0 14px 0;}
.qr-cell {padding:13px 14px; background:#f7f7f4; border-radius:9px; min-height:92px;}
.qr-num {font-size:18px; font-weight:800; color:var(--pc-navy); margin:6px 0; font-variant-numeric:tabular-nums;
  word-break:keep-all;}
.qr-lbl {font-size:11px; color:#667069; line-height:1.5;}
.qr-strong {font-weight:700; font-size:12px;}
.qr-divider {height:1px; background:#e3e3dd; margin:2px 0 12px 0;}
.qr-delta {font-size:22px; font-weight:800; letter-spacing:-0.4px; margin:4px 0 8px 0;}
.qr-delta.qr-warn {color:#9a5b00;} .qr-delta.qr-ok {color:#16734b;} .qr-delta.qr-muted {color:#667069; font-size:17px;}
.qr-reason {font-size:13px; color:#4a524c; line-height:1.65; margin:8px 0 6px 0; word-break:keep-all;}
.qr-range {font-size:12px; color:#667069; margin:0 0 8px 0;}
.qr-hist {margin:10px 0 8px 0;}
.qr-histnote {font-size:11px; color:#667069; margin:2px 0 0 0;}
.qr-supplier {font-size:11px; color:#667069; line-height:1.6; margin:8px 0 0 0; word-break:keep-all;
  overflow-wrap:anywhere;}
.qr-supplier + .qr-supplier {margin-top:2px;}
.qr-points {padding:12px 14px; background:#fff6dd; border:1px solid #f0dda6; border-radius:9px; color:#9a5b00;
  font-size:12px; line-height:1.7; margin:12px 0 4px 0;}
.qr-points b {color:#9a5b00;}
.qr-points ul {margin:4px 0 0 0; padding-left:18px;}
.qr-points li {margin:0;}
.qr-cond {margin-top:4px;}
.qr-cond td {vertical-align:middle; color:#4a524c; word-break:keep-all;}
.qr-cond th, .qr-cond td {padding:8px 10px !important; font-size:12px; border-left:0 !important; border-right:0 !important;}
.qr-cond th {background:#f7f7f4 !important; font-size:11px; color:var(--pc-muted);}
.qr-cond-label {width:110px; font-weight:700; color:#1b1f1c !important; white-space:nowrap;}
.qr-cond-status {width:120px; text-align:right;}
.qr-subhead {font-size:15px; font-weight:700; color:var(--pc-navy); margin:18px 0 8px 0;}
.st-key-qr_table_card,.st-key-qr_detail_card {background:var(--pc-surface); border-radius:10px !important;
  border-color:#e3e3dd !important;}
.st-key-qr_detail_card button[kind="primary"], .st-key-qr_detail_card button[kind="secondary"] {border-radius:9px;}
.qr-cell {min-width:0;}
.qr-prices {grid-template-columns:repeat(2,minmax(0,1fr));}
.st-key-qr_grid_compact {display:none;}
/* The side menu leaves little room below ~1560px: swap in the shorter table so 판정 stays visible beside
   the selected-item card, and below ~1200px put that card under the table. */
@media (max-width: 1200px) {
  div[data-testid="stHorizontalBlock"]:has(.st-key-qr_table_card) {flex-wrap:wrap !important;}
  div[data-testid="stHorizontalBlock"]:has(.st-key-qr_table_card) > div[data-testid="stColumn"] {
    flex:1 1 100% !important; width:100% !important; min-width:100% !important;}
  .qr-prices {max-width:560px;}
}
@media (max-width: 1560px) {
  .st-key-qr_grid_wide {display:none;}
  .st-key-qr_grid_compact {display:block;}
}
</style>
"""


ONE_MARKET_PRICE_V1 = True

MACHINE_UNITS_V1 = True
