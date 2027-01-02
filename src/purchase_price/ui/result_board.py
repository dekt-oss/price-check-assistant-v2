"""품목 검토 화면 위쪽(C안 PR 2a): 위치 띠 · 판정 줄 · 답 구역 셋(거래가 · 납품업체 · 비슷한 모델).

판정 규칙·계산은 services/price_metrics 가 이미 낸 값을 그대로 받아 보여 주기만 한다.
여기서 새로 계산하는 것은 그림 속 자리(표시용)뿐이다.
새 모듈이라 배포 뒤에도 옛 모듈을 쥔 프로세스와 섞이지 않는다.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_FLOOR, Decimal
from typing import Any

from purchase_price.services.price_metrics import (
    MIN_COMPARABLE_TRADES,
    QUOTE_CHECK_THRESHOLD_PERCENT,
    unit_key,
)

# theme 는 모듈째로 쓴다: 배포 전부터 떠 있던 프로세스의 옛 theme 에는 새 이름이 없어, 갱신(reload) 뒤인 호출 시점에 읽는다.
from purchase_price.ui import theme

FIVE_SECTIONS_V1 = True
SIX_TABS_V1 = True  # 표식: 유지보수 탭
TAB_COUNTS_V1 = True  # 표식: 탭 제목 건수와 「다른 모델」
RESULT_TABS = ("가격정보", "다른 모델", "구매·납품", "규격·입찰", "유지보수", "허가·안전")

RESULT_BOARD_V1 = True
# C안 PR 2b: 근거 구역이 탭 네 개로 묶였다. 배포 전부터 떠 있던 프로세스의 옛 모듈을 다시 읽게 하는 표식.
RESULT_BOARD_TABS_V1 = True
# 2026-12-26: 순서 띠를 없애고 답 구역 셋(answer_html)과 위치 띠(spy_items)로 바꿨다.
RESULT_BOARD_SECTIONS_V1 = True
PRICE_BINS_V5 = True
# 표식: 결과 화면의 탭 링크(그래프 막대)가 거래 내역이 있는 탭을 연다.
SUPPLIER_TAB_LINK_V1 = True
# similar_models 가 앞 5개가 아니라 모두 돌려준다(위치 띠의 「비슷한 모델 N개」가 실제 개수).
SIMILAR_MODELS_ALL_V1 = True

HIST_BINS = 12
HIST_PX_PER_TRADE = 5
HIST_MAX_PX = 48
SUPPLIERS_SHOWN = 5
MODELS_SHOWN = 5
PLOT_MAX_TRADES = 300


def _won(value: Decimal | None) -> str:
    return f"{value:,.0f}원" if value is not None else "미확인"


def tab_title(name: str, count: int | None) -> str:
    """탭 제목. 건수를 모르면(None) 이름만."""

    return name if count is None else f"{name} ({count:,})"


# ── 판정 줄 ──


def judge_range_lines(*, median: Decimal | None) -> list[str]:
    """판정에 쓴 시장단가 ±20% 범위."""
    if median is None:
        return []
    threshold = QUOTE_CHECK_THRESHOLD_PERCENT
    lo = median * (Decimal(100) - threshold) / 100
    hi = median * (Decimal(100) + threshold) / 100
    return [f"판정 기준 {lo:,.0f}~{hi:,.0f}원 (시장단가 ±{threshold:g}%)"]


def verdict_headline_html(*, quote: Decimal, summary: Any, comparison: Any, per: str) -> str | None:
    """판정이 난 경우의 문장: 판정에 쓰인 가운데 값(summary.median)과 차이(comparison)로만 만든다."""

    amount, percent = comparison.difference_amount, comparison.difference_percent
    if summary.median is None or amount is None or percent is None:
        return None
    head = f"내 견적가 {theme.esc(_won(quote))}은 {theme.esc(per)}시장단가"
    if amount == 0:
        return f"{head}와 같습니다."
    up = amount > 0
    return (
        f'{head}보다 <em class="{"rl-up" if up else "rl-down"}">'
        f"{abs(amount):,.0f}원({abs(percent):,.1f}%) {'높습니다' if up else '낮습니다'}</em>."
    )


def verdict_basis(*, summary: Any, unit: str | None) -> str:
    """lead_view 의 거래 기준 문장과 같은 꼴, 건수는 가격 계산에 쓴 거래(summary.priced_count)."""

    from purchase_price.ui.result_layout import excluded_note, unit_phrase

    phrase = unit_phrase(unit)
    scope = f"같은 제품 {phrase} 단위 거래" if phrase else "같은 제품 거래"
    latest = f" · 최근 거래 {summary.latest_date}" if summary.latest_date else ""
    return f"{scope} {summary.priced_count}건 기준{excluded_note(summary)} · 가운데 값 {_won(summary.median)}{latest}"


def undecided_reason(*, summary: Any, comparison: Any, direct_count: int) -> str:
    """판정이 나지 않은 이유(summary 의 건수로 만든다). direct_count = 같은 제품 거래 N건."""

    from purchase_price.services.price_metrics import STATUS_IDENTITY_NEEDED
    from purchase_price.ui.result_layout import excluded_note

    if comparison.status == STATUS_IDENTITY_NEEDED or summary.priced_count > 0:
        return str(comparison.reason)
    if summary.calculated_price_count >= direct_count:
        return f"같은 제품 거래 {direct_count}건이 모두 총액÷수량으로 계산한 단가라 가격 계산에 쓸 거래가 없습니다."
    return f"같은 제품 거래 {direct_count}건 중 가격 계산에 쓸 거래가 없습니다{excluded_note(summary)}."


def undecided_headline_html(*, quote: Decimal, reason: str) -> str:
    return f"내 견적가 {theme.esc(_won(quote))}은 판정하지 않았습니다. {theme.esc(reason)}"


def no_priced_note(direct_count: int) -> str:
    return f"같은 제품 거래 {direct_count}건 · 가격 계산에 쓸 거래 없음"


def trade_count_line(summary: Any) -> str:
    """거래 내역 탭 맨 위 한 줄: 전체 거래에서 가격 계산에 쓴 거래까지 등식으로 풀어 준다.

    price_result.summary 의 필드만 쓴다. 등식이 맞지 않으면 등식 없이 두 숫자와 제외 사유만 말한다.
    """

    from purchase_price.ui.result_layout import excluded_note

    confirmed = int(summary.confirmed_count)
    priced = int(summary.priced_count)
    if confirmed <= 0:
        return ""
    errors = int(summary.entry_error_count)
    other = int(summary.other_unit_count)
    calculated = int(summary.calculated_price_count)
    if confirmed - errors - other - calculated != priced:
        return (
            f"전체 {confirmed}건 가운데 가격 계산에 쓴 거래 {priced}건"
            + theme.esc(excluded_note(summary))
        )
    # 계산은 단위가 안 적힌 거래를 주 단위로 본다(price_metrics). 그 사실을 숨기지 않는다.
    blank = sum(1 for trade in getattr(summary, "priced_trades", ()) if not unit_key(trade.unit)) if summary.main_unit else 0
    note = f" (단위가 안 적힌 {blank}건은 1{theme.esc(summary.main_unit)}로 봄)" if blank else ""
    terms: list[str] = []
    if errors:
        terms.append(f"1대 가격 아님 {errors}건")
    if other:
        units = "·".join(str(unit) for unit in summary.other_units)
        terms.append(f"단위가 다른 {other}건" + (f"({theme.esc(units)})" if units else ""))
    if calculated:
        terms.append(f"계산 단가 {calculated}건")
    if not terms:
        return f"전체 {confirmed}건 모두 가격 계산에 썼습니다{note}"
    return f"전체 {confirmed}건 − " + " − ".join(terms) + f" = 가격 계산에 쓴 거래 {priced}건{note}"


def reference_line(*, direct_count: int, priced_count: int, all_median: Decimal | None) -> str:
    """계산 단가까지 넣은 값은 판정에 쓰지 않고 참고로만 보여 준다. 건수가 같으면 빈 글."""

    if all_median is None or direct_count == priced_count:
        return ""
    return f"참고 · 계산 단가까지 넣으면 같은 제품 거래 {direct_count}건, 가운데 값 {_won(all_median)} (판정에는 쓰지 않음)"


def judge_html(
    *,
    headline_html: str,
    quote_entered: bool,
    verdict_made: bool,
    median: Decimal | None,
    status_html: str = "",
) -> str:
    """견적이 있으면 판정과 근거를, 없으면 시장단가 비교 안내만 표시한다."""
    if quote_entered:
        line = headline_html
    elif median is not None:
        line = theme.esc(f"견적 단가를 넣으면 시장단가 {_won(median)}과 비교해 드립니다.")
    else:
        line = theme.esc("견적 단가를 넣으면 시장단가와 비교해 드립니다.")
    subs = judge_range_lines(median=median) if quote_entered and verdict_made else []
    sub_html = " · ".join(theme.esc(text) for text in subs)
    line_class = "pc-judge-line" if quote_entered else "pc-judge-line pc-judge-hint"
    return (
        '<div class="pc-judge rl-keep" id="purchase-judge-v1">'
        f'<div class="{line_class}">{line}</div>'
        + (status_html if quote_entered else "")
        + (f'<div class="pc-judge-sub">{sub_html}</div>' if sub_html else "")
        + "</div>"
    )


def basis_html(*, basis: str = "", ref_line: str = "", chips_html: str = "") -> str:
    """답 칸과 확인할 점 아래의 조용한 줄: 판정에 쓴 거래, 참고 값, 기간·단위·이상 거래·자료 기준."""

    lines = "".join(f"<div>{theme.esc(text)}</div>" for text in (basis, ref_line) if text)
    if not lines and not chips_html:
        return ""
    return f'<div class="pc-basis rl-keep" id="purchase-basis-v1">{lines}{chips_html}</div>'


# ── 거래가 분포 ──


@dataclass(frozen=True)
class Distribution:
    low: Decimal
    high: Decimal
    counts: tuple[int, ...]
    dropped: int  # 축 밖이라 그림에서 뺀 거래
    band_from: float  # 판정 기준 띠 (0~100 %)
    band_to: float
    quote_at: float | None  # 견적 위치 (0~100 %), 견적이 없으면 None
    quote_side: str  # "" (축 안) · "above" · "below"

    @property
    def drawn(self) -> int:
        return sum(self.counts)


def _pct(value: Decimal, low: Decimal, high: Decimal) -> float:
    return float(min(max((value - low) / (high - low) * 100, Decimal(0)), Decimal(100)))


def build_distribution(
    prices: Sequence[Decimal],
    *,
    low: Decimal | None,
    high: Decimal | None,
    median: Decimal | None,
    quote: Decimal | None,
    bins: int = HIST_BINS,
) -> Distribution | None:
    """비교에 쓰인 거래 단가를 같은 폭 구간으로 나눠 건수를 센다. 축은 summary 의 최저~최고.

    단가가 MIN_COMPARABLE_TRADES 건 미만이면 None. 값이 모두 같으면(최저=최고) 막대 하나.
    축 밖의 거래는 양 끝 구간에 넣지 않고 세지 않는다(dropped)."""

    if low is None or high is None or high < low or median is None or len(prices) < MIN_COMPARABLE_TRADES or bins < 1:
        return None
    flat = high == low
    bins = 1 if flat else bins
    counts = [0] * bins
    dropped = 0
    span = high - low
    for price in prices:
        if price < low or price > high:
            dropped += 1
            continue
        index = 0 if flat else min(int((price - low) / span * bins), bins - 1)
        counts[index] += 1
    threshold = QUOTE_CHECK_THRESHOLD_PERCENT

    def at(value: Decimal) -> float:
        # 축 길이가 0 이면 비교만 한다: 아래 0, 같음 50, 위 100.
        return (50.0 if value == low else 0.0 if value < low else 100.0) if flat else _pct(value, low, high)

    band_from = at(median * (Decimal(100) - threshold) / 100) if not flat else 0.0
    band_to = at(median * (Decimal(100) + threshold) / 100) if not flat else 100.0
    quote_at, side = None, ""
    if quote is not None and quote > 0:
        quote_at = at(quote)
        side = "above" if quote > high else "below" if quote < low else ""
    return Distribution(low, high, tuple(counts), dropped, band_from, band_to, quote_at, side)


def distribution_html(dist: Distribution, *, quote: Decimal | None, verdict_ok: bool) -> str:
    """분포 막대 + 판정 기준 띠 + 견적 위치. 1건은 5px, 가장 높은 막대는 상한에서 자르고 건수를 적는다."""

    bars = []
    for count in dist.counts:
        height = min(count * HIST_PX_PER_TRADE, HIST_MAX_PX) if count else 0
        label = f"<u>{count}건</u>" if count * HIST_PX_PER_TRADE > HIST_MAX_PX or len(dist.counts) == 1 else ""
        bars.append(f'<i style="height:{height}px">{label}</i>')
    band = (
        f'<em class="pc-band" title="판정 기준" style="left:{dist.band_from:.1f}%;'
        f'width:{max(dist.band_to - dist.band_from, 0.0):.1f}%"></em>'
    )
    mark = ""
    if dist.quote_at is not None and quote is not None:
        where = {"above": " (최고보다 높음)", "below": " (최저보다 낮음)"}.get(dist.quote_side, "")
        end = " pc-end" if dist.quote_at > 60 else ""
        tone = " pc-ok" if verdict_ok else ""
        mark = (
            f'<span class="pc-me{tone}{end}" style="left:{dist.quote_at:.1f}%">'
            f"<b>내 견적{theme.esc(where)}</b></span>"
        )
    axis = f'<div class="pc-axis"><span>최저 {dist.low:,.0f}</span><span>최고 {dist.high:,.0f}</span></div>'
    dropped = (
        f'<div class="pc-axis"><span>분포 그림에서 뺀 거래 {dist.dropped}건</span></div>' if dist.dropped else ""
    )
    return f'<div class="pc-hist" role="img" aria-label="거래가 분포">{band}{"".join(bars)}{mark}</div>{axis}{dropped}'


# ── 답 구역 ①: 거래가 (날짜별 점 그림) ──


def _short_won(value: float) -> str:
    if abs(value) >= 100_000_000:
        return f"{value / 100_000_000:,.2f}".rstrip("0").rstrip(".") + "억"
    if abs(value) >= 10_000:
        return f"{value / 10_000:,.0f}만" if value % 10_000 == 0 else f"{value / 10_000:,.1f}만"
    return f"{value:,.0f}"


def _trade_tip_html(trade: Any, *, link: str | None) -> str:
    day = getattr(trade, "date_value", None)
    day_text = f"{day:%Y-%m-%d}" if day is not None else str(getattr(trade, "trade_date", "") or "")
    who = " · ".join(
        theme.esc(text)
        for text in (getattr(trade, "institution", ""), getattr(trade, "supplier", ""))
        if text
    )
    date_line = f"{theme.esc(day_text)}<br>" if day_text else ""
    return (
        f'<span class="pc-tip"><b>{theme.esc(_won(trade.unit_price))}</b>{date_line}{who}'
        + ("<br>누르면 나라장터 원문" if link else "")
        + "</span>"
    )


def _trade_aria_label(trade: Any) -> str:
    day = getattr(trade, "date_value", None)
    day_text = f"{day:%Y-%m-%d}" if day is not None else str(getattr(trade, "trade_date", "") or "")
    institution = str(getattr(trade, "institution", "") or "")
    parts = [part for part in (day_text, _won(trade.unit_price), institution) if part]
    return theme.esc(" ".join(parts))


def _ticks(low: float, high: float, count: int = 4) -> list[float]:
    """축 눈금: low~high 를 덮는 보기 좋은 간격(1 · 2 · 2.5 · 5 × 10ⁿ)."""

    raw = (high - low) / count
    size = 10.0 ** math.floor(math.log10(raw))
    step = next(size * unit for unit in (1, 2, 2.5, 5, 10) if size * unit >= raw * 0.999)
    first = math.floor(low / step)
    return [index * step for index in range(first, math.ceil(high / step) + 1)]


def trade_plot_html(
    trades: Sequence[Any],
    *,
    median: Decimal | None,
    quote: Decimal | None,
    verdict_ok: bool,
    url: Callable[[str], str | None],
) -> str:
    """가격 계산에 쓴 거래 한 건이 점 하나(가로 거래일, 세로 단가). 점을 누르면 나라장터 원문이 새 탭에 열린다.

    판정 기준 띠와 가운데 값 선은 판정에 쓴 median 으로만 그린다. 날짜 있는 거래가 MIN_COMPARABLE_TRADES 건 미만이면 빈 글."""

    dated = sorted(
        ((trade.date_value, trade) for trade in trades if trade.date_value is not None and trade.unit_price),
        key=lambda pair: pair[0],
    )
    if median is None or median <= 0 or len(dated) < MIN_COMPARABLE_TRADES:
        return ""
    drawn = dated[-PLOT_MAX_TRADES:]
    prices = [float(trade.unit_price) for _, trade in drawn]
    middle = float(median)
    share = float(QUOTE_CHECK_THRESHOLD_PERCENT) / 100
    band_low, band_high = middle * (1 - share), middle * (1 + share)
    # 동떨어진 거래 하나가 그림을 납작하게 만들지 않게, 막대 그림과 같은 범위(가운데 값의 0.4~1.6배)로 축을 잡는다.
    core = [price for price in prices if middle * 0.4 <= price <= middle * 1.6]
    low, high = min(*core, band_low, band_high), max(*core, band_low, band_high)
    asked = float(quote) if quote is not None and quote > 0 else None
    # 견적이 거래 범위에서 아주 멀면(자릿수 오타 등) 축을 늘리지 않고 끝에 붙여 그림 밖이라고 적는다.
    off = asked is not None and not low * 0.4 <= asked <= high * 1.8
    if asked is not None and not off:
        low, high = min(low, asked), max(high, asked)
    ticks = _ticks(low, high)
    floor, top = ticks[0], ticks[-1]

    def y(value: float) -> float:
        return min(max((value - floor) / (top - floor) * 100, 0.0), 100.0)

    first, last = drawn[0][0], drawn[-1][0]
    span = (last - first).days

    def x(day: date) -> float:
        return 3 + (day - first).days / span * 94 if span else 50.0

    parts = [
        f'<span class="pc-zone" style="bottom:{y(band_low):.1f}%;height:{y(band_high) - y(band_low):.1f}%"></span>',
        *(f'<span class="pc-gy" style="bottom:{y(tick):.1f}%"><u>{_short_won(tick)}</u></span>' for tick in ticks),
    ]
    marks: list[tuple[date, str]] = []
    start = first.year * 12 + first.month - 1
    for step in (1, 2, 3, 6, 12, 24, 60):
        index = (start // step + 1) * step
        marks = []
        while (day := date(index // 12, index % 12 + 1, 1)) < last:
            marks.append((day, f"{day.year % 100:02d}년 {day.month}월"))
            index += step
        if len(marks) <= 5:
            break
    if len(marks) < 3:  # 눈금이 적으면 처음과 마지막 날짜만 적는다
        marks = [(day, f"{day:%y}년 {day.month}월 {day.day}일") for day in dict.fromkeys((first, last))]
    ends = {marks[0][0], marks[-1][0]}  # 좁은 화면에서는 글자가 겹치지 않게 처음과 끝 눈금만 읽는다
    parts += [
        f'<span class="pc-gx{"" if day in ends else " pc-gx-mid"}" style="left:{x(day):.1f}%"><u>{label}</u></span>'
        for day, label in marks
    ]
    parts.append(f'<span class="pc-mid" style="bottom:{y(middle):.1f}%"></span>')
    tags = [(y(middle), "", "시장단가", _bin_money(Decimal(str(median))))]
    if asked is not None:
        tone = " pc-ok" if verdict_ok else ""
        at = y(asked)
        parts.append(f'<span class="pc-quote{tone}" style="bottom:{at:.1f}%"></span>')
        # 두 이름표가 겹치지 않게 견적 쪽을 밀어 둔다.
        if abs(at - y(middle)) < 16:
            at = y(middle) + (16 if asked >= middle else -16)
        tags.append((at, f" pc-q{tone}", "내 견적" + (" (그림 밖)" if off else ""), _short_won(asked)))
    parts += [
        f'<span class="pc-tag{css}" style="bottom:{at:.1f}%">{name}<b>{value}</b></span>' for at, css, name, value in tags
    ]
    for day, trade in drawn:
        left, bottom = x(day), y(float(trade.unit_price))
        outside = not floor <= float(trade.unit_price) <= top
        css = "pc-pt" + (" pc-left" if left > 55 else "") + (" pc-low" if bottom > 60 else "")
        link = url(trade.record_id)
        tip = _trade_tip_html(trade, link=link)
        if outside:
            tip = f'<u class="pc-out">{_short_won(float(trade.unit_price))}</u>' + tip
        label = _trade_aria_label(trade)
        where = f'class="{css}" style="left:{left:.1f}%;bottom:{bottom:.1f}%" aria-label="{label}"'
        parts.append(
            f'<a {where} href="{theme.esc(link)}" target="_blank" rel="noopener">{tip}</a>'
            if link
            else f'<span {where} role="img" tabindex="0">{tip}</span>'
        )
    notes = [f"점 하나가 거래 한 건 · 옅은 띠는 판정 기준(시장단가 ±{QUOTE_CHECK_THRESHOLD_PERCENT:g}%)"]
    if any(not floor <= price <= top for price in prices):
        notes.append("그림 범위를 벗어난 거래는 끝에 붙여 금액을 적음")
    if len(dated) > len(drawn):
        notes.append(f"최근 {len(drawn)}건만 그림")
    if len(trades) > len(dated):
        notes.append(f"거래일이 없는 {len(trades) - len(dated)}건은 그림에서 뺌")
    return (
        f'<div><div class="pc-plot" role="group" aria-label="거래일별 단가">{"".join(parts)}</div>'
        f'<p class="pc-one">{" · ".join(notes)}</p></div>'
    )


@dataclass(frozen=True)
class PriceBins:
    start: Decimal
    end: Decimal
    step: Decimal
    counts: tuple[int, ...]
    below: int
    above: int
    q1: Decimal
    q3: Decimal


def _nice_step(raw: Decimal) -> Decimal:
    size = Decimal(10) ** raw.adjusted()
    return next(size * unit for unit in map(Decimal, ("1", "2", "2.5", "5", "10")) if size * unit >= raw)


_DOT_MAX_ROWS = 8
_DOT_NEAR = Decimal("3.8")


def _stack_dots(xs: Sequence[Decimal]) -> tuple[list[int], int]:
    last: list[Decimal] = []
    out: list[int] = []
    for x in xs:
        level = next((i for i, prev in enumerate(last) if x - prev >= _DOT_NEAR), len(last))
        if level == len(last):
            last.append(x)
        else:
            last[level] = x
        out.append(level)
    return out, len(last)


def build_price_bins(
    summary: Any, *, quote: Decimal | None = None, reach: Decimal = Decimal("1.6")
) -> PriceBins | None:
    """표시용 가격 구간. 판정 값은 바꾸지 않고 모든 거래를 반열린 구간 하나에 센다."""
    prices = sorted(trade.unit_price for trade in summary.priced_trades if trade.unit_price is not None)
    median = summary.median
    if len(prices) < MIN_COMPARABLE_TRADES or median is None or median <= 0:
        return None
    low_bound = median * Decimal("0.4") if reach <= Decimal("1.6") else Decimal(0)
    high_bound = median * reach
    core = [p for p in prices if low_bound <= p <= high_bound]
    if quote is not None and low_bound <= quote <= high_bound:
        core.append(quote)
    lo, hi = (min(core), max(core)) if core else (median, median)
    step = max(Decimal(1), _nice_step((hi - lo) / 9 if hi != lo else median * Decimal("0.1")))  # 1원보다 잘면 구간 이름이 같아진다
    start = (lo / step).to_integral_value(rounding=ROUND_FLOOR) * step
    end = ((hi / step).to_integral_value(rounding=ROUND_FLOOR) + 1) * step
    counts = [0] * int((end - start) / step)
    below = above = 0
    for price in prices:
        if price < start:
            below += 1
        elif price >= end:
            above += 1
        else:
            counts[int((price - start) / step)] += 1

    def quartile(fraction: Decimal) -> Decimal:
        rank = (len(prices) - 1) * fraction
        index = int(rank)
        return prices[index] + (prices[min(index + 1, len(prices) - 1)] - prices[index]) * (rank - index)

    return PriceBins(start, end, step, tuple(counts), below, above, quartile(Decimal(".25")), quartile(Decimal(".75")))


def _bin_money(value: Decimal) -> str:
    if abs(value) >= 10000:
        return f"{value / 10000:,.4f}".rstrip("0").rstrip(".") + "만"
    return f"{value:,.4f}".rstrip("0").rstrip(".")


def _bin_layout(bins: PriceBins, quote: Decimal | None):
    show_low = bins.below > 0 or (quote is not None and quote < bins.start)
    show_high = bins.above > 0 or (quote is not None and quote >= bins.end)
    # 떨어진 꼬리 칸과 본 축 사이에는 0.35칸의 여백을 둔다. 모든 위치 계산도 Decimal.
    gap = Decimal(".35")
    slots = Decimal(len(bins.counts)) + (1 + gap) * (int(show_low) + int(show_high))
    width = Decimal(96) / slots
    left = Decimal(2) + (1 + gap) * width * int(show_low)
    right = left + len(bins.counts) * width
    low_center, high_center = Decimal(2) + width / 2, right + (gap + Decimal(".5")) * width

    def at(price: Decimal) -> Decimal:
        if price < bins.start:
            return low_center if show_low else left
        if price >= bins.end:
            return high_center if show_high else right
        return left + (price - bins.start) / bins.step * width

    return show_low, show_high, width, left, right, low_center, high_center, at


def price_bins_html(
    summary: Any, *, quote: Decimal | None = None, url: Callable[[str], str | None] | None = None
) -> str:
    quote = quote if quote is not None and quote > 0 else None
    wide = build_price_bins(summary, quote=quote, reach=Decimal(3))
    if wide is None:
        return ""
    trades = sorted(
        (trade for trade in summary.priced_trades if trade.unit_price is not None),
        key=lambda trade: trade.unit_price,
    )
    show_low, show_high, width, left, right, low_center, high_center, at = _bin_layout(wide, quote)
    xs = [at(trade.unit_price) for trade in trades]
    levels, rows = _stack_dots(xs)
    dots = rows <= _DOT_MAX_ROWS
    if dots:
        bins = wide
    else:
        bins = build_price_bins(summary, quote=quote)
        if bins is None:
            return ""
        show_low, show_high, width, left, right, low_center, high_center, at = _bin_layout(bins, quote)

    def interval(index: int) -> str:
        a = bins.start + index * bins.step
        return f"{_bin_money(a)}~{_bin_money(a + bins.step)} 원"

    median_at = at(summary.median)
    quote_at = at(quote) if quote is not None else None
    two_rows = quote_at is not None and abs(quote_at - median_at) < 34
    # 휴대폰에서는 견적 이름표가 늘 아랫줄이라, 높이를 여기서 정하는 막대는 두 줄 자리를 비워 둔다.
    head = (56 if two_rows or (quote is not None and not dots) else 28) + 20
    marks = [median_at] + ([quote_at] if quote_at is not None else [])
    tails = []
    if show_low:
        tails.append((low_center, bins.below, f"{_bin_money(bins.start)} 미만"))
    if show_high:
        tails.append((high_center, bins.above, f"{_bin_money(bins.end)} 이상"))

    parts: list[str] = []
    n = len(bins.counts)
    every = 2 if n > 6 else 1
    for i in range(n + 1):
        if i % every:
            continue
        if (show_low and i == 0) or (show_high and i == n):
            continue
        x = left + i * width
        value = bins.start + i * bins.step
        edge = " pc-tick-start" if i == 0 else " pc-tick-end" if i == n else ""
        parts.append(
            f'<span class="pc-bin-grid" style="left:{x:.4f}%"></span>'
            f'<span class="pc-bin-tick pc-tick-{i % 2}{edge}" style="left:{x:.4f}%">{theme.esc(_bin_money(value))}</span>'
        )
    parts.append(f'<span class="pc-bin-base" style="left:{left:.4f}%;width:{right - left:.4f}%"></span>')
    for center, _, label in tails:
        side = "pc-tail-low" if center == low_center else "pc-tail-high"
        parts.append(
            f'<span class="pc-bin-base" style="left:{center - width / 2:.4f}%;width:{width:.4f}%"></span>'
            f'<span class="pc-bin-tick pc-tail-tick {side}" style="left:{center:.4f}%;width:{width:.4f}%">{theme.esc(label)}</span>'
        )

    if dots:
        for trade, x, level in zip(trades, xs, levels):
            css = "pc-bin-dot" + (" pc-in" if bins.q1 <= trade.unit_price <= bins.q3 else "") + (" pc-left" if x > 50 else "")
            record_id = str(getattr(trade, "record_id", "") or "")
            link = url(record_id) if url is not None and record_id else None
            tip = _trade_tip_html(trade, link=link)
            label = _trade_aria_label(trade)
            where = f'class="{css}" style="left:{x:.3f}%;bottom:calc(32px + {level} * var(--d))" aria-label="{label}"'
            parts.append(
                f'<a {where} href="{theme.esc(link)}" target="_blank" rel="noopener">{tip}</a>'
                if link
                else f'<span {where} role="img" tabindex="0">{tip}</span>'
            )
        for word, trade, x in (("최저", trades[0], xs[0]), ("최고", trades[-1], xs[-1])):
            if abs(x - median_at) < 9 or (quote_at is not None and abs(x - quote_at) < 9):
                continue
            top = max(lv for q, lv in zip(xs, levels) if abs(q - x) < _DOT_NEAR) + 1
            parts.append(
                f'<span class="pc-bin-end" style="left:{x:.3f}%;bottom:calc(34px + {top} * var(--d))">'
                f'{word} {theme.esc(_bin_money(trade.unit_price))}</span>'
            )
    else:
        if bins.q1 != bins.q3:
            q1_at, q3_at = at(bins.q1), at(bins.q3)
            parts.append(f'<span class="pc-bin-mid" style="left:{q1_at:.4f}%;width:{q3_at - q1_at:.4f}%"></span>')
        bars = [(left + (Decimal(i) + Decimal(".5")) * width, count, interval(i)) for i, count in enumerate(bins.counts)]
        maximum = max(bins.below, bins.above, *bins.counts)
        for center, count, label in bars + tails:
            if not count:
                continue
            height = max(Decimal(3), Decimal(count) / maximum * (230 - 28 - head))
            parts.append(
                f'<a class="pc-bin-bar" href="#rl-trades" aria-label="{theme.esc(f"{label} · {count}건")}" '
                f'style="left:calc({center - width / 2:.4f}% + 1px);width:calc({width:.4f}% - 2px);height:{height:.4f}px"></a>'
            )
            hit = next((mark for mark in marks if abs(mark - center) < Decimal("3.5")), None)
            count_at = center if hit is None else hit + (Decimal(-4) if center <= hit else Decimal(4))
            count_at = min(Decimal(96), max(Decimal(4), count_at))
            parts.append(
                f'<span class="pc-bin-count" aria-hidden="true" style="left:{count_at:.4f}%;bottom:{height + 30:.4f}px">'
                f'{theme.esc(str(count))}</span>'
            )

    labels = [("시장단가", summary.median, "")]
    if quote is not None:
        labels.append(("내 견적", quote, " pc-bin-quote"))
    for name, price, css in labels:
        position = at(price)
        row = 28 if css and two_rows else 0
        off = " (그림 밖)" if css and (price < bins.start or price >= bins.end) else ""
        parts.append(
            f'<span class="pc-bin-line{css}" style="left:{position:.4f}%;top:{row + 24}px"></span>'
            f'<span class="pc-bin-tag{css}" style="--bin-at:{position:.4f}%;top:{row}px">'
            f'{theme.esc(f"{name} {_bin_money(price)}{off}")}</span>'
        )
    prices = [trade.unit_price for trade in trades]
    # 막대 그림에서 가운데 절반이 한 값이면 그은 선이 없으므로 색 표시도 붙이지 않는다.
    key = '<i class="pc-bin-key"></i>' if dots else '<i class="pc-bin-key pc-bar"></i>' if bins.q1 != bins.q3 else ""
    if bins.q1 == bins.q3:
        value = bins.q1
        index = int((value - bins.start) / bins.step)
        if value < bins.start or value >= bins.end:
            label = f"{_bin_money(bins.start)} 미만" if value < bins.start else f"{_bin_money(bins.end)} 이상"
            count = bins.below if value < bins.start else bins.above
        else:
            label, count = interval(index), bins.counts[index]
        note = f"{label} 구간 {count}건 가운데 {prices.count(value)}건이 정확히 {_bin_money(value)} 원입니다"
        # 휴대폰에서 "440 / 만 원" 으로 갈라지지 않게 묶는다
        main_note = re.sub(r"(정확히 [^ ]+ 원입니다)", r"<span>\1</span>", theme.esc(note))
    else:
        main_note = theme.esc(f"거래의 가운데 절반 {_bin_money(bins.q1)}~{_bin_money(bins.q3)}원")
    note_parts = [f'<span>{key}{main_note}</span>']
    if quote is not None:
        compare = (
            f"견적보다 싼 거래 {sum(p < quote for p in prices)}건"
            f" · 같은 가격 {prices.count(quote)}건 · 비싼 거래 {sum(p > quote for p in prices)}건"
        )
        note_parts.append(f"<span>{theme.esc(compare)}</span>")
    css_bins = "pc-bins" + ("" if dots else " pc-bins-bar") + (" pc-has-quote" if quote is not None else "")
    return (
        f'<div class="{css_bins}" style="--rows:{rows if dots else 0};--head:{head}px" '
        f'role="group" aria-label="가격대별 거래 건수">{"".join(parts)}</div>'
        f'<p class="pc-bin-note">{"".join(note_parts)}</p>'
    )


def chart_views_html(*, bins: str, period: str) -> str:
    if not bins and not period:
        return f'<p class="pc-one">거래가 {MIN_COMPARABLE_TRADES}건 이상일 때 그림을 그립니다.</p>'
    switch = (
        '<div class="pc-view-switch" role="group" aria-label="그래프 보기 방식">'
        '<label class="pc-view-bins"><input type="radio" name="pc-view" value="bins" aria-label="가격대별 그래프">가격대별</label>'
        '<label class="pc-view-period"><input type="radio" name="pc-view" value="period" aria-label="기간별 그래프">기간별</label></div>'
    ) if bins and period else ""
    return (
        '<div class="pc-chart">' + '<div class="pc-chart-tools">' + switch
        + '<label class="pc-chart-fold"><input type="checkbox" aria-label="그래프 접기 또는 보기">'
        '<span class="pc-fold-close">그래프 접기</span><span class="pc-fold-open">그래프 보기</span></label></div>'
        + '<div class="pc-chart-body">'
        + (f'<div class="pc-chart-bins">{bins}</div>' if bins else "")
        + (f'<div class="pc-chart-period{" pc-only" if not bins else ""}">{period}</div>' if period else "")
        + '</div></div>'
    )


def market_price_html(summary: Any, *, unit_label: str, period_label: str) -> str:
    """두 화면이 함께 쓰는 시장단가 숫자와 거래 기준 한 줄."""
    note = " · ".join(part for part in (unit_label.strip(), f"{period_label} 거래 {summary.priced_count:,}건") if part)
    if summary.priced_count < MIN_COMPARABLE_TRADES:
        note += " · 거래가 적어 참고만 하세요"
    return (
        f'<div class="pc-market-price"><p class="pc-big">{theme.esc(_won(summary.median))}</p>'
        f'<p class="pc-unit">{theme.esc(note)}</p></div>'
    )


def price_section_html(
    summary: Any,
    *,
    unit_label: str,
    period_label: str,
    count_note: str,
    quote: Decimal | None,
    verdict_ok: bool,
    url: Callable[[str], str | None],
    warnings_html: str = "",
) -> str:
    head = '<section id="rl-price"><h4>가격 분포</h4>'
    if summary.median is None:
        return (
            f'{head}<p class="pc-big">미확인</p>{warnings_html}'
            f'<p class="pc-one">{theme.esc(count_note)}</p>'
            + chart_views_html(bins="", period="") + '</section>'
        )
    facts = [("최저", _won(summary.low)), ("최고", _won(summary.high)), ("계산에 쓴 거래", f"{summary.priced_count}건")]
    if summary.latest_date:
        facts.append(("최근 거래", summary.latest_date))
    rows = "".join(f"<div><dt>{name}</dt><dd>{theme.esc(value)}</dd></div>" for name, value in facts)
    plot = chart_views_html(
        bins=price_bins_html(summary, quote=quote, url=url),
        period=trade_plot_html(summary.priced_trades, median=summary.median, quote=quote, verdict_ok=verdict_ok, url=url),
    )
    bulk = [trade for trade in summary.priced_trades if trade.quantity is not None and trade.quantity >= 50]
    bulk_html = ""
    if bulk:
        unit = summary.main_unit or "개"
        bulk_rows = "".join(
            "<tr>" + "".join(f"<td>{theme.esc(value)}</td>" for value in (
                trade.trade_date, trade.institution, f"{trade.quantity.normalize():,f}{unit}", _won(trade.unit_price)
            )) + "</tr>"
            for trade in sorted(bulk, key=lambda trade: trade.trade_date, reverse=True)[:20]
        )
        more = f'<p class="pc-one">나머지 {len(bulk) - 20}건은 Excel에 있습니다.</p>' if len(bulk) > 20 else ""
        bulk_html = (
            f'<details><summary>대량 구매 {len(bulk)}건 (50{theme.esc(unit)} 이상)</summary>'
            '<table><tr><th>거래일</th><th>기관</th><th>수량</th><th>단가</th></tr>'
            f'{bulk_rows}</table>{more}</details>'
        )
    return (
        head + warnings_html + plot
        + '<details><summary>자세히 보기</summary>'
        + f'<p class="pc-one">{theme.esc(unit_label.strip())} · {theme.esc(period_label)}</p>'
        + '<p class="pc-one">거래를 싼 순서로 세웠을 때 한가운데 값입니다</p>'
        + f'<dl class="pc-facts">{rows}</dl>'
        + f'<p class="pc-one">{theme.esc(count_note)}</p>'
        + bulk_html + '</details></section>'
    )


# ── 답 구역 ②: 납품업체 ──


def supplier_ranking(rows: Sequence[Mapping[str, object]]) -> list[tuple[str, int]]:
    """supplier_summary_rows 와 같은 집계(납품업체·거래 건수)를 건수 많은 순으로."""

    from purchase_price.ui.result_summary import supplier_summary_rows

    pairs = [
        (str(row["납품업체"]), int(row["거래 건수"] or 0))
        for row in supplier_summary_rows(rows, limit=None)
        if row.get("납품업체")
    ]
    return sorted(pairs, key=lambda pair: -pair[1])


def _link(text: str, href: str) -> str:
    name = theme.esc(text)
    return f'<a href="{theme.esc(href)}" target="_blank" rel="noopener">{name}&nbsp;↗</a>' if href else name


def suppliers_section_html(
    rows: Sequence[Mapping[str, object]],
    *,
    priced_trades: Sequence[Any],
    url: Callable[[str], str],
    contacts: Mapping[str, Any] | None = None,
) -> str:
    """rows = supplier_rows(track_b). 단가는 가격 계산에 쓴 거래(같은 단위)만으로 최저~최고를 적는다."""

    from purchase_price.ui import supplier_contact as contact_ui
    from purchase_price.ui.result_summary import supplier_summary_rows

    ranked = sorted(
        (row for row in supplier_summary_rows(rows, limit=None) if row.get("납품업체")),
        key=lambda row: -int(row["거래 건수"] or 0),
    )
    if not ranked:
        return (
            '<section id="rl-who"><h4>납품업체</h4>'
            '<p class="pc-one">나라장터 납품 이력에 같은 제품의 납품업체 자료가 없습니다.</p></section>'
        )
    prices: dict[str, list[Decimal]] = {}
    for trade in priced_trades:
        prices.setdefault(" ".join(trade.supplier.split()), []).append(trade.unit_price)
    body, unpriced, partial = "", "", ""
    show_contact = contacts is not None
    for row in ranked[:SUPPLIERS_SHOWN]:
        name = str(row["납품업체"])
        count = int(row["거래 건수"] or 0)
        paid = prices.get(" ".join(name.split()), [])
        price = "—" if not paid else _won(min(paid)) if min(paid) == max(paid) else f"{min(paid):,.0f}<br>~ {_won(max(paid))}"
        price_plain = (
            "" if not paid
            else _won(min(paid)) if min(paid) == max(paid)
            else f"{min(paid):,.0f}~{_won(max(paid))}"
        )
        if 0 < len(paid) < count:  # 납품 건수에는 단가 계산에서 뺀 거래도 들어 있다
            price += f"<small>{count}건 중 {len(paid)}건의 단가</small>"
            partial = " · 납품 건수보다 단가 건수가 적은 것은 1대 가격이 아니거나 단위가 다르거나 계산한 단가인 거래를 뺐기 때문입니다"
        if not paid:
            unpriced = " · 단가 —는 가격 계산에 쓸 거래가 없는 업체(단위가 다르거나 계산 단가)"
        latest = f"최근 납품 {row['최근 거래']}" if row["최근 거래"] else "납품일 미확인"
        contact_td = badge = ""
        if show_contact:
            perf_parts = [f"{count}건", latest]
            if price_plain:
                perf_parts.append(price_plain)
            contact = contact_ui.get_contact(contacts, name)
            badge = contact_ui.closed_badge_html(contact)
            badge = f" {badge}" if badge else ""
            contact_td = f"<td>{contact_ui.contact_cell_html(contact, performance=' · '.join(perf_parts), history_url=url(name))}</td>"
        body += (
            f"<tr><td><span style=\"display:flex;align-items:center;gap:5px\"><span>{_link(name, url(name))}</span>{badge}</span><small>{theme.esc(latest)}</small></td>"
            f"{contact_td}<td><b>{count}건</b></td><td>{price}</td></tr>"
        )
    css = contact_ui.CONTACT_CSS if show_contact else ""
    head_cols = "<th>업체</th><th>연락처</th><th>납품</th><th>단가</th>" if show_contact else "<th>업체</th><th>납품</th><th>단가</th>"
    hint_lead = (
        "업체를 누르면 납품 이력이 새 탭에서 열리고, 연락처를 누르면 주소·홈페이지·실적이 펼쳐집니다"
        if show_contact
        else "업체를 누르면 그 업체의 납품 이력이 새 탭에서 열립니다"
    )
    table_tag = '<table class="pc-who-contacts">' if show_contact else "<table>"
    return (
        f'{css}<section id="rl-who"><h4>납품업체<small>나라장터 납품업체 {len(ranked)}곳</small></h4>'
        f"{table_tag}<tr>{head_cols}</tr>{body}</table>"
        f'<p class="pc-one">{hint_lead}{unpriced}{partial}</p></section>'
    )


# ── 답 구역 ③: 비슷한 모델 ──


def _maker_key(name: str | None) -> str:
    """제조사 이름 비교 키(법인 표기 제거). 비었거나 "미확인"/"없음"이면 모름("")."""

    from purchase_price.services.mfds_business_license_view import company_core_key

    text = str(name or "").strip()
    return "" if text in {"미확인", "없음"} else company_core_key(text)


def similar_models(
    market: Any, *, searched_model: str, main_unit: str | None, maker: str = "", price: Decimal | None = None
) -> tuple[Any | None, list[Any]]:
    """(시장 자료 속 이 제품, 가격이 있는 다른 모델 모두 — 거래 많은 순).

    한 품목에 보급형·고가형이 섞여 있으면(가정용 AED 와 병원용 제세동기) 이 제품과 같은 쪽에서만 고른다.
    검색한 이름이 시장 자료에 없으면(표기가 다르면) 이 제품의 가운데 값(price)이 가까운 쪽, 그것도 모르면 가리지 않는다.
    이 제품 = 검색 모델과 이름이 같은 행 중 제조사(maker)로 하나로 가려지는 행. 같은 이름 행은 다른 모델로 세지 않는다."""

    from purchase_price.services.category_market import searched_model_key, top_models, upper_tier

    def usable(model: Any) -> bool:
        return model.median is not None and (
            not main_unit or not model.unit or unit_key(model.unit) == unit_key(main_unit)
        )

    # 순위 제한 없이 전체(거래 많은 순)를 읽는다. 모델 수는 거래 수를 넘지 않는다.
    ranked = top_models(market, by="trades", limit=len(market.trades))
    tier = upper_tier(market)
    if tier is not None:
        level = market.level.median
        known = any(model.matches(searched_model) for model in ranked)
        if tier.has_model(searched_model) or (
            not known and price is not None and price * price > level * tier.level.median
        ):
            ranked = tier.models
        elif known or price is not None:
            upper = {searched_model_key(model.model_name) for model in tier.models}
            ranked = [model for model in ranked if searched_model_key(model.model_name) not in upper]
    same = [model for model in ranked if model.matches(searched_model)]
    want = _maker_key(maker)
    if len(same) == 1:
        row_maker = _maker_key(same[0].manufacturer)
        own = same[0] if not want or not row_maker or row_maker == want else None
    else:
        picked = [model for model in same if want and _maker_key(model.manufacturer) == want]
        own = picked[0] if len(picked) == 1 else None
    others = [model for model in ranked if not model.matches(searched_model) and usable(model)]
    return (own if own is not None and usable(own) else None), others


def models_section_html(
    market: Any,
    *,
    pending: bool,
    searched_model: str,
    main_unit: str | None,
    maker: str = "",
    price: Decimal | None = None,
    own_count: int | None = None,
    url: Callable[[str], str],
) -> str:
    def empty(text: str) -> str:
        return f'<section id="rl-models"><h4>같은 품목 모델</h4><p class="pc-one">{text}</p></section>'

    if market is None:
        return empty("같은 품목의 다른 모델을 불러오는 중입니다." if pending else "같은 품목 시장 자료가 없습니다.")
    own, others = similar_models(market, searched_model=searched_model, main_unit=main_unit, maker=maker, price=price)
    if not others:
        return empty("같은 품목에 가격이 있는 다른 모델이 없습니다.")

    # One price per model on the screen: this product's row shows the 시장단가 above, not the market sample's.
    own_price = price if price is not None else (own.median if own is not None else None)

    def row(model: Any, *, mine: bool) -> str:
        delta = ""
        if own is not None and not mine and own_price > 0:
            gap = f"{(model.median - own_price) / own_price * 100:+,.0f}%".replace("-", "−")
            delta = "<small>이 제품과 거의 같음</small>" if gap in {"+0%", "−0%"} else f"<small>이 제품보다 {gap}</small>"
        name = theme.esc(model.model_name) if mine else _link(model.model_name, url(model.model_name))
        under = "이 제품" if mine else model.manufacturer or "제조사 미기재"
        count = (f"{own_count:,}건" if own_count is not None else "") if mine and price is not None else f"{model.trade_count:,}건"
        return (
            f"<tr{' class=pc-mine' if mine else ''}><td>{f'<b>{name}</b>' if mine else name}<small>{theme.esc(under)}</small></td>"
            f"<td><b>{_won(own_price if mine else model.median)}</b>{delta}</td>"
            f"<td>{count}</td></tr>"
        )

    body = (row(own, mine=True) if own is not None else "") + "".join(row(model, mine=False) for model in others[:MODELS_SHOWN])
    rest = others[MODELS_SHOWN:]
    more = (
        f"<details><summary>나머지 {len(rest):,}개 보기</summary><table><tr><th>모델</th><th>가격</th><th>거래</th></tr>"
        f'{"".join(row(model, mine=False) for model in rest)}</table></details>'
        if rest
        else ""
    )
    return (
        '<section id="rl-models"><h4>같은 품목 모델<small>거래 많은 순</small></h4>'
        f"<table><tr><th>모델</th><th>가격</th><th>거래</th></tr>{body}</table>{more}"
        '<p class="pc-one">모델을 누르면 가격 조사가 새 탭에서 열립니다 · 사양은 비교하지 않았습니다</p></section>'
    )


def answer_html(*sections: str, basis_markup: str = "", after_price_html: str = "") -> str:
    price = sections[0] if sections else ""
    return (
        '<div class="pc-ans" id="purchase-answer-board-v1">'
        f'<div class="pc-price-col">{price}{basis_markup}{after_price_html}</div>'
        f'<div class="pc-answer-side">{"".join(sections[1:])}</div></div>'
    )


RESULT_BOARD_REFERENCE_V1 = True


ONE_MARKET_PRICE_V1 = True

MACHINE_UNITS_V1 = True
RESULT_POLISH_V1 = True
CLOSED_BADGE_V2 = True
SUPPLIER_CONTACT_V1 = True
SUPPLIER_CONTACT_V2 = True


def price_line_html(
    level: Any, *, unit: str | None, reference: bool = False, product: str = "", note: str = ""
) -> str:
    """Display the already computed price level; ``product`` names whose price it is when it is not the model's."""
    count = level.count if reference else level.priced_count
    name = "제품군 시세" if reference else "시장단가"
    from purchase_price.ui.category_market import unit_text

    label = f"{name} · {unit_text(unit)}"
    first = f'<div><dt class="pc-price-label">{theme.esc(label)}</dt><dd class="pc-price-value">{theme.esc(_won(level.median))}</dd></div>'
    facts = (("최저", _won(level.low)), ("최고", _won(level.high)), ("거래", f"{count:,}건"))
    rows = first + "".join(f"<div><dt>{key}</dt><dd>{theme.esc(value)}</dd></div>" for key, value in facts)
    few = '<small>거래가 적어 참고만 하세요</small>' if 0 < count < MIN_COMPARABLE_TRADES else ''
    group = f'<div class="pc-price-group">{theme.esc(product)}<small>{theme.esc(note)}</small></div>' if product else ''
    return (
        f'<div class="pc-price-line rl-keep" id="purchase-price-line-v1">{group}'
        f'<dl class="pc-price-grid">{rows}</dl>{few}</div>'
    )
