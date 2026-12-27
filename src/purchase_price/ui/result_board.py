"""품목 검토 화면 위쪽(C안 PR 2a): 위치 띠 · 판정 줄 · 답 구역 셋(거래가 · 납품업체 · 비슷한 모델).

판정 규칙·계산은 services/price_metrics 가 이미 낸 값을 그대로 받아 보여 주기만 한다.
여기서 새로 계산하는 것은 그림 속 자리(표시용)뿐이다.
새 모듈이라 배포 뒤에도 옛 모듈을 쥔 프로세스와 섞이지 않는다.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from purchase_price.services.price_metrics import (
    MIN_COMPARABLE_TRADES,
    QUOTE_CHECK_THRESHOLD_PERCENT,
    STATUS_CHECK,
    STATUS_IN_RANGE,
)

# theme 는 모듈째로 쓴다: 배포 전부터 떠 있던 프로세스의 옛 theme 에는 새 이름이 없어, 갱신(reload) 뒤인 호출 시점에 읽는다.
from purchase_price.ui import theme

RESULT_BOARD_V1 = True
# C안 PR 2b: 근거 구역이 탭 네 개로 묶였다. 배포 전부터 떠 있던 프로세스의 옛 모듈을 다시 읽게 하는 표식.
RESULT_BOARD_TABS_V1 = True
# 2026-12-26: 순서 띠를 없애고 답 구역 셋(answer_html)과 위치 띠(spy_items)로 바꿨다.
RESULT_BOARD_SECTIONS_V1 = True

HIST_BINS = 12
HIST_PX_PER_TRADE = 5
HIST_MAX_PX = 48
SUPPLIERS_SHOWN = 5
MODELS_SHOWN = 5
PLOT_MAX_TRADES = 300


def _won(value: Decimal | None) -> str:
    return f"{value:,.0f}원" if value is not None else "미확인"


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
    terms: list[str] = []
    if errors:
        terms.append(f"1대 가격 아님 {errors}건")
    if other:
        units = "·".join(str(unit) for unit in summary.other_units)
        terms.append(f"단위가 다른 {other}건" + (f"({theme.esc(units)})" if units else ""))
    if calculated:
        terms.append(f"계산 단가 {calculated}건")
    if not terms:
        return f"전체 {confirmed}건 모두 가격 계산에 썼습니다"
    return f"전체 {confirmed}건 − " + " − ".join(terms) + f" = 가격 계산에 쓴 거래 {priced}건"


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
    return (
        '<div class="pc-judge rl-keep" id="purchase-judge-v1">'
        f'<div class="pc-judge-line">{line}</div>'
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
    low, high = min(*prices, band_low), max(*prices, band_high)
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
    marks = [(date(year, 1, 1), f"{year}년") for year in range(first.year + 1, last.year + 1)]
    if not marks:  # 한 해 안의 거래: 처음과 마지막 날짜만 적는다
        marks = [(day, f"{day:%Y-%m}") for day in dict.fromkeys((first, last))]
    parts += [f'<span class="pc-gx" style="left:{x(day):.1f}%"><u>{label}</u></span>' for day, label in marks]
    parts.append(f'<span class="pc-mid" style="bottom:{y(middle):.1f}%"></span>')
    tags = [(y(middle), "", "시장단가", _short_won(middle))]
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
        css = "pc-pt" + (" pc-left" if left > 55 else "") + (" pc-low" if bottom > 60 else "")
        link = url(trade.record_id)
        who = " · ".join(theme.esc(text) for text in (trade.institution, trade.supplier) if text)
        tip = (
            f'<span class="pc-tip"><b>{_won(trade.unit_price)}</b>{day:%Y-%m-%d}<br>{who}'
            + ("<br>누르면 나라장터 원문" if link else "")
            + "</span>"
        )
        label = theme.esc(f"{day:%Y-%m-%d} {_won(trade.unit_price)} {trade.institution}")
        where = f'class="{css}" style="left:{left:.1f}%;bottom:{bottom:.1f}%" aria-label="{label}"'
        parts.append(
            f'<a {where} href="{theme.esc(link)}" target="_blank" rel="noopener">{tip}</a>'
            if link
            else f'<span {where} role="img" tabindex="0">{tip}</span>'
        )
    notes = [f"점 하나가 거래 한 건 · 옅은 띠는 판정 기준(시장단가 ±{QUOTE_CHECK_THRESHOLD_PERCENT:g}%)"]
    if len(dated) > len(drawn):
        notes.append(f"최근 {len(drawn)}건만 그림")
    if len(trades) > len(dated):
        notes.append(f"거래일이 없는 {len(trades) - len(dated)}건은 그림에서 뺌")
    return (
        f'<div><div class="pc-plot" role="group" aria-label="거래일별 단가">{"".join(parts)}</div>'
        f'<p class="pc-one">{" · ".join(notes)}</p></div>'
    )


def market_price_html(summary: Any, *, unit_label: str, period_label: str) -> str:
    """두 화면이 함께 쓰는 시장단가 숫자와 거래 기준 한 줄."""
    note = " · ".join(part for part in (unit_label.strip(), f"{period_label} 거래 {summary.priced_count:,}건") if part)
    if summary.priced_count < MIN_COMPARABLE_TRADES:
        note += " · 거래가 적어 참고만 하세요"
    return (
        f'<div class="pc-market-price"><p class="pc-big">{_won(summary.median)}</p>'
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
) -> str:
    head = '<section id="rl-price"><h4>시장단가</h4>'
    if summary.median is None:
        return f'{head}<p class="pc-big">미확인</p><p class="pc-one">{theme.esc(count_note)}</p></section>'
    facts = [("최저", _won(summary.low)), ("최고", _won(summary.high)), ("계산에 쓴 거래", f"{summary.priced_count}건")]
    if summary.latest_date:
        facts.append(("최근 거래", summary.latest_date))
    rows = "".join(f"<div><dt>{name}</dt><dd>{theme.esc(value)}</dd></div>" for name, value in facts)
    plot = trade_plot_html(summary.priced_trades, median=summary.median, quote=quote, verdict_ok=verdict_ok, url=url) or (
        f'<p class="pc-one">거래일이 있는 거래가 {MIN_COMPARABLE_TRADES}건 이상일 때 그림을 그립니다.</p>'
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
        head + market_price_html(summary, unit_label=unit_label, period_label=period_label)
        + '<details><summary>자세히 보기</summary>'
        + f'<p class="pc-one">{theme.esc(count_note)}</p>'
        + f'<div class="pc-price"><dl class="pc-facts">{rows}</dl>{plot}</div>'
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
    rows: Sequence[Mapping[str, object]], *, priced_trades: Sequence[Any], url: Callable[[str], str]
) -> str:
    """rows = supplier_rows(track_b). 단가는 가격 계산에 쓴 거래(같은 단위)만으로 최저~최고를 적는다."""

    from purchase_price.ui.result_summary import supplier_summary_rows

    ranked = sorted(
        (row for row in supplier_summary_rows(rows, limit=None) if row.get("납품업체")),
        key=lambda row: -int(row["거래 건수"] or 0),
    )
    if not ranked:
        return (
            '<section id="rl-who"><h4>누가 파는가</h4>'
            '<p class="pc-one">나라장터 납품 이력에 같은 제품의 납품업체 자료가 없습니다.</p></section>'
        )
    prices: dict[str, list[Decimal]] = {}
    for trade in priced_trades:
        prices.setdefault(" ".join(trade.supplier.split()), []).append(trade.unit_price)
    body, unpriced = "", ""
    for row in ranked[:SUPPLIERS_SHOWN]:
        name = str(row["납품업체"])
        paid = prices.get(" ".join(name.split()), [])
        price = "—" if not paid else _won(min(paid)) if min(paid) == max(paid) else f"{min(paid):,.0f}<br>~ {_won(max(paid))}"
        if not paid:
            unpriced = " · 단가 —는 가격 계산에 쓸 거래가 없는 업체(단위가 다르거나 계산 단가)"
        latest = f"최근 납품 {row['최근 거래']}" if row["최근 거래"] else "납품일 미확인"
        body += (
            f"<tr><td>{_link(name, url(name))}<small>{theme.esc(latest)}</small></td>"
            f"<td><b>{int(row['거래 건수'] or 0)}건</b></td><td>{price}</td></tr>"
        )
    more = f' · <a href="#rl-trades">전체 {len(ranked)}곳 보기</a>' if len(ranked) > SUPPLIERS_SHOWN else ""
    return (
        f'<section id="rl-who"><h4>누가 파는가<small>나라장터 납품업체 {len(ranked)}곳</small></h4>'
        f"<table><tr><th>업체</th><th>납품</th><th>단가</th></tr>{body}</table>"
        f'<p class="pc-one">업체를 누르면 그 업체의 납품 이력이 새 탭에서 열립니다{unpriced}{more}</p></section>'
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
    """(시장 자료 속 이 제품, 가격이 있는 다른 모델 최대 MODELS_SHOWN 개 — 거래 많은 순).

    한 품목에 보급형·고가형이 섞여 있으면(가정용 AED 와 병원용 제세동기) 이 제품과 같은 쪽에서만 고른다.
    검색한 이름이 시장 자료에 없으면(표기가 다르면) 이 제품의 가운데 값(price)이 가까운 쪽, 그것도 모르면 가리지 않는다.
    이 제품 = 검색 모델과 이름이 같은 행 중 제조사(maker)로 하나로 가려지는 행. 같은 이름 행은 다른 모델로 세지 않는다."""

    from purchase_price.services.category_market import searched_model_key, top_models, upper_tier
    from purchase_price.ui.result_summary import unit_key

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
    return (own if own is not None and usable(own) else None), others[:MODELS_SHOWN]


def models_section_html(
    market: Any,
    *,
    pending: bool,
    searched_model: str,
    main_unit: str | None,
    maker: str = "",
    price: Decimal | None = None,
    url: Callable[[str], str],
) -> str:
    def empty(text: str) -> str:
        return f'<section id="rl-models"><h4>비슷한 모델은</h4><p class="pc-one">{text}</p></section>'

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
            delta = f"<small>이 제품보다 {gap}</small>"
        name = theme.esc(model.model_name) if mine else _link(model.model_name, url(model.model_name))
        under = "이 제품" if mine else model.manufacturer or "제조사 미기재"
        return (
            f"<tr{' class=pc-mine' if mine else ''}><td>{f'<b>{name}</b>' if mine else name}<small>{theme.esc(under)}</small></td>"
            f"<td><b>{_won(own_price if mine else model.median)}</b>{delta}</td>"
            f"<td>{'' if mine and price is not None else f'{model.trade_count:,}건'}</td></tr>"
        )

    body = (row(own, mine=True) if own is not None else "") + "".join(row(model, mine=False) for model in others)
    return (
        '<section id="rl-models"><h4>비슷한 모델은<small>같은 품목 · 거래 많은 순</small></h4>'
        f"<table><tr><th>모델</th><th>가격</th><th>거래</th></tr>{body}</table>"
        '<p class="pc-one">모델을 누르면 가격 조사가 새 탭에서 열립니다 · 사양은 비교하지 않았습니다</p></section>'
    )


def answer_html(*sections: str) -> str:
    return f'<div class="pc-ans" id="purchase-answer-board-v1">{"".join(sections)}</div>'


def spy_items(
    *, quote_entered: bool, status: str, label: str, median: Decimal | None, suppliers: int, models: int, trades: int
) -> list[theme.SpyItem]:
    """위치 띠 다섯 칸. 이름 옆에 그 구역의 답을 적는다. 색은 판정 상태 코드로만 정한다."""

    tone = {STATUS_CHECK: "warn", STATUS_IN_RANGE: "ok"}.get(status, "") if quote_entered else ""
    return [
        theme.SpyItem("purchase-judge-v1", "판정", label if quote_entered else "견적 넣기", tone),
        theme.SpyItem("rl-price", "시장단가", _won(median)),
        theme.SpyItem("rl-who", "납품업체", f"{suppliers}곳"),
        theme.SpyItem("rl-models", "비슷한 모델", f"{models}개" if models else ""),
        theme.SpyItem("rl-trades", "거래 내역", f"{trades}건"),
    ]


RESULT_BOARD_REFERENCE_V1 = True


def reference_spy_items(*, median: Decimal | None, models: int, safety: str, bids: int = 0) -> list[theme.SpyItem]:
    items = [
        theme.SpyItem("cm-model-trades", "이 모델 거래", "0건"),
        theme.SpyItem("cm-reference-price", "참고 시세(다른 모델)", _won(median) if median is not None else "없음"),
        theme.SpyItem("cm-reference-models", "다른 모델", f"{models}개"),
    ]
    if bids:
        items.append(theme.SpyItem("cm-reference-awards", "입찰 기록", f"{bids}건"))
    return [*items, theme.SpyItem("cm-reference-safety", "안전·회수", safety)]


ONE_MARKET_PRICE_V1 = True
