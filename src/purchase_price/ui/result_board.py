"""품목 검토 화면 위쪽(C안 PR 2a): 순서 띠 · 판정 줄 · 답 세 칸 · 확인할 점.

판정 규칙·계산은 services/price_metrics 가 이미 낸 값을 그대로 받아 보여 주기만 한다.
여기서 새로 계산하는 것은 분포 그림의 구간 나누기(표시용)와 순위 막대 너비뿐이다.
새 모듈이라 배포 뒤에도 옛 모듈을 쥔 프로세스와 섞이지 않는다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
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
# C안 PR 3a: 가격 조사 시작 화면의 순서 띠(start_flow_steps).
RESULT_BOARD_START_FLOW_V1 = True

HIST_BINS = 12
HIST_PX_PER_TRADE = 5
HIST_MAX_PX = 48
SUPPLIERS_SHOWN = 4
MODELS_SHOWN = 2


def _won(value: Decimal | None) -> str:
    return f"{value:,.0f}원" if value is not None else "미확인"


# ── 순서 띠 ──


FLOW_NAMES = ("넣기", "가격 판정", "근거 확인", "검토 의견")
_EVIDENCE_NOTE = "거래·납품업체·다른 모델·허가"
_OPINION_NOTE = "품의서용 글 복사"


def flow_steps(*, product: str, quote_entered: bool, status: str, label: str) -> list[theme.FlowStep]:
    """넣기 → 가격 판정 → 근거 확인 → 검토 의견. 색은 판정 상태 코드로만 정한다."""

    if quote_entered:
        verdict = label
        tone = {STATUS_CHECK: "warn", STATUS_IN_RANGE: "ok"}.get(status, "")
    else:
        verdict, tone = "견적 단가를 넣으면 판정", ""
    return [
        theme.FlowStep(FLOW_NAMES[0], f"{product} · 견적 단가 {'있음' if quote_entered else '없음'}", "ok" if quote_entered else ""),
        theme.FlowStep(FLOW_NAMES[1], verdict, tone),
        theme.FlowStep(FLOW_NAMES[2], _EVIDENCE_NOTE),
        theme.FlowStep(FLOW_NAMES[3], _OPINION_NOTE),
    ]


def start_flow_steps() -> list[theme.FlowStep]:
    """가격 조사 시작 화면의 순서 띠: 같은 네 단계 이름, 아직 조사 전이라 색은 주지 않는다."""

    return [
        theme.FlowStep(FLOW_NAMES[0], "제품 이름 또는 견적서"),
        theme.FlowStep(FLOW_NAMES[1], f"거래 가운데 값 ±{QUOTE_CHECK_THRESHOLD_PERCENT:g}% 기준"),
        theme.FlowStep(FLOW_NAMES[2], _EVIDENCE_NOTE),
        theme.FlowStep(FLOW_NAMES[3], _OPINION_NOTE),
    ]


# ── 판정 줄 ──


def judge_range_lines(
    *, median: Decimal | None, low: Decimal | None, high: Decimal | None
) -> list[str]:
    """판정 기준 범위(가운데 값 ±기준%)와 실제 거래 최저~최고. 값이 모자라면 줄을 만들지 않는다."""

    if median is None or low is None or high is None:
        return []
    threshold = QUOTE_CHECK_THRESHOLD_PERCENT
    lo = median * (Decimal(100) - threshold) / 100
    hi = median * (Decimal(100) + threshold) / 100
    return [
        f"판정 기준 {lo:,.0f}~{hi:,.0f}원 (가운데 값 ±{threshold:g}%)",
        f"실제 거래 {low:,.0f}~{high:,.0f}원",
    ]


def verdict_headline_html(*, quote: Decimal, summary: Any, comparison: Any, per: str) -> str | None:
    """판정이 난 경우의 문장: 판정에 쓰인 가운데 값(summary.median)과 차이(comparison)로만 만든다."""

    amount, percent = comparison.difference_amount, comparison.difference_percent
    if summary.median is None or amount is None or percent is None:
        return None
    head = f"내 견적가 {theme.esc(_won(quote))}은 {theme.esc(per)}거래 가운데 값"
    if amount == 0:
        return f"{head}과 같습니다."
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
        terms.append(f"입력 오류 의심 {errors}건")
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
    low: Decimal | None,
    high: Decimal | None,
    status_html: str = "",
) -> str:
    """견적이 있으면 headline_html(판정이 났으면 판정값 문장, 아니면 lead_view 문장), 없으면 안내 문장.
    작은 글씨 한 줄: 판정이 났을 때만 판정 기준·실제 거래. 거래 기준 문장과 칩은 basis_html 이 답 칸 아래에 둔다."""

    if quote_entered:
        line = headline_html
    elif median is not None:
        line = theme.esc(f"견적 단가를 넣으면 거래 가운데 값 {_won(median)}과 견줘 판정합니다.")
    else:
        line = theme.esc("견적 단가를 넣으면 거래 가운데 값과 견줘 판정합니다.")
    # 견적이 없을 때는 판정 기준 없이 실제 거래 범위만(summary 값). 값이 하나뿐이면 범위 줄을 내지 않는다.
    no_quote_range = (
        [f"실제 거래 {low:,.0f}~{high:,.0f}원"]
        if not quote_entered and low is not None and high is not None and low != high
        else []
    )
    subs = (
        (judge_range_lines(median=median, low=low, high=high) if quote_entered and verdict_made else [])
        + no_quote_range
    )
    sub_html = " · ".join(theme.esc(text) for text in subs)
    return (
        '<div class="pc-judge rl-keep" id="purchase-judge-v1">'
        f'<div class="pc-judge-line">{line}</div>'
        + status_html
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


# ── 답 세 칸 ──


def supplier_ranking(rows: Sequence[Mapping[str, object]]) -> list[tuple[str, int]]:
    """supplier_summary_rows 와 같은 집계(납품업체·거래 건수)를 건수 많은 순으로."""

    from purchase_price.ui.result_summary import supplier_summary_rows

    pairs = [
        (str(row["납품업체"]), int(row["거래 건수"] or 0))
        for row in supplier_summary_rows(rows, limit=None)
        if row.get("납품업체")
    ]
    return sorted(pairs, key=lambda pair: -pair[1])


def supplier_cell(rows: Sequence[Mapping[str, object]], *, institutions: int | None = None) -> theme.BoardCell:
    ranking = supplier_ranking(rows)
    if not ranking:
        return theme.BoardCell("누가 파는가", "자료 없음", note="나라장터 납품 이력 기준 · 같은 제품의 납품업체 자료가 없습니다.")
    top_name, top_count = ranking[0]
    peak = max(top_count, 1)
    body = theme.rank_html(
        [theme.RankRow(name, count / peak * 100, f"{count}건") for name, count in ranking[:SUPPLIERS_SHOWN]]
    )
    note = f"나라장터 납품 이력 기준 · 모두 {len(ranking)}곳"
    if institutions:
        note += f"이 {institutions}개 기관에 납품"
    return theme.BoardCell("누가 파는가", top_name, f"{top_count}건 · 가장 많이 납품", body, note)


def _maker_key(name: str | None) -> str:
    """제조사 이름 비교 키(법인 표기 제거). 비었거나 "미확인"/"없음"이면 모름("")."""

    from purchase_price.services.mfds_business_license_view import company_core_key

    text = str(name or "").strip()
    return "" if text in {"미확인", "없음"} else company_core_key(text)


def similar_models(
    market: Any, *, searched_model: str, main_unit: str | None, maker: str = ""
) -> list[tuple[str, Decimal]]:
    """거래가 많은 다른 모델 중 가격이 있는 것 최대 2개 + 이 제품(라벨 "")을 싼 순서로.

    이 제품 = 검색 모델과 이름이 같은 시장 자료 행 중 제조사(maker)로 하나로 가려지는 행.
    같은 이름 행은 다른 모델로 세지 않는다."""

    from purchase_price.services.category_market import top_models
    from purchase_price.ui.result_summary import unit_key

    def usable(model: Any) -> bool:
        return model.median is not None and (
            not main_unit or not model.unit or unit_key(model.unit) == unit_key(main_unit)
        )

    # 순위 제한 없이 전체(거래 많은 순)를 읽는다. 모델 수는 거래 수를 넘지 않는다.
    ranked = top_models(market, by="trades", limit=len(market.trades))
    same = [model for model in ranked if model.matches(searched_model)]
    want = _maker_key(maker)
    if len(same) == 1:
        row_maker = _maker_key(same[0].manufacturer)
        own_row = same[0] if not want or not row_maker or row_maker == want else None
    else:
        picked = [model for model in same if want and _maker_key(model.manufacturer) == want]
        own_row = picked[0] if len(picked) == 1 else None
    others = [(model.label, model.median) for model in ranked if not model.matches(searched_model) and usable(model)]
    others = others[:MODELS_SHOWN]
    if own_row is None or not usable(own_row):
        return sorted(others, key=lambda pair: pair[1])
    return sorted([*others, ("", own_row.median)], key=lambda pair: pair[1])


def models_cell(
    market: Any,
    *,
    pending: bool,
    searched_model: str,
    main_unit: str | None,
    maker: str = "",
) -> theme.BoardCell:
    question = "비슷한 모델은"
    if market is None:
        if pending:
            return theme.BoardCell(question, "불러오는 중", note="같은 품목의 다른 모델을 정리하고 있습니다. 사양은 비교하지 않았습니다.")
        return theme.BoardCell(question, "자료 없음", note="같은 품목 시장 자료가 없습니다. 사양은 비교하지 않았습니다.")
    models = similar_models(market, searched_model=searched_model, main_unit=main_unit, maker=maker)
    others = [pair for pair in models if pair[0]]
    if not others:
        return theme.BoardCell(question, "자료 없음", note="가격이 있는 다른 모델이 없습니다. 사양은 비교하지 않았습니다.")
    # 이 제품 값은 같은 시장 표본에서 온 값일 때만 있다(위 가운데 값과 기간·집계가 다를 수 있다).
    own = next((price for label, price in models if not label), None)
    peak = max(price for _, price in models)
    rows = []
    for label, price in models:
        mine = not label
        delta = ""
        if own is not None and not mine and own > 0:
            delta = f"{(price - own) / own * 100:+,.1f}%".replace("-", "−")
        rows.append(
            theme.RankRow(
                label or (searched_model or "이 제품"),
                float(price / peak * 100),
                _won(price),
                delta or ("이 제품" if mine else ""),
                delta_down=bool(delta) and own is not None and price < own,
                highlight=mine,
            )
        )
    names = " · ".join(label for label, _ in others)
    sub = ""
    if own is not None:
        cheaper = all(price < own for _, price in others)
        pricier = all(price > own for _, price in others)
        verdict = "보다 쌈" if cheaper else "보다 비쌈" if pricier else "와 가격이 엇갈림"
        sub = f"{searched_model or '이 제품'}{verdict}"
    count = len(getattr(market, "models", ()) or ())
    note = (
        f"같은 품목 분류{f' {count}개 모델' if count else ''} 가운데 거래가 많은 것 · 싼 순서 · "
        "사양은 비교하지 않았습니다 · 같은 품목 시장 표본 기준 · 위 가운데 값과 기간·집계가 다를 수 있습니다"
    )
    return theme.BoardCell(question, names, sub, theme.rank_html(rows), note)


def price_cell(
    *,
    median: Decimal | None,
    unit_label: str,
    count_note: str,
    dist: Distribution | None,
    quote: Decimal | None,
    verdict_ok: bool,
    low: Decimal | None,
    high: Decimal | None,
) -> theme.BoardCell:
    if median is None:
        # 값이 없으면 숫자 0 으로 채우지 않는다.
        return theme.BoardCell("얼마에 거래됐나", "미확인", note=count_note)
    body = distribution_html(dist, quote=quote, verdict_ok=verdict_ok) if dist is not None else ""
    if dist is None and low is not None and high is not None and low != high:
        body = f'<p class="pc-one">거래가 {theme.esc(_won(low))} ~ {theme.esc(_won(high))}</p>'
    note = count_note
    if dist is not None:
        note += " · 옅은 띠가 판정 기준 · 막대 하나는 가격 구간 하나"
    return theme.BoardCell("얼마에 거래됐나", _won(median), f"{unit_label}가운데 값", body, note)


def board(cells: Sequence[theme.BoardCell]) -> str:
    return theme.board_html(cells)
