"""검토 의견: 화면에 이미 있는 값으로 품의서용 글을 만든다(새 계산 없음).

값이 없는 줄은 '없음'·'미확인'이라고 쓴다. 만들어 넣지 않는다.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from purchase_price.ui.quote_input import difference_phrase

REVIEW_MEMO_V1 = True
MEMO_NOTE = "품의서용 · 자동 비교 결과이며 거래 원문은 직접 확인하세요"


def _won(value: Decimal | None) -> str:
    return f"{value:,.0f}원" if value is not None else "미확인"


def _text(value: object, empty: str = "미확인") -> str:
    return " ".join(str(value or "").split()) or empty


def build_review_memo(
    *,
    product: str,
    company: str = "",
    permit: str = "",
    quote: Decimal | None = None,
    unit: str = "",
    trade_count: int = 0,  # 같은 제품 거래 N건
    priced_count: int | None = None,  # 가격 계산에 쓴 거래 K건 (없으면 N 과 같게 본다)
    median: Decimal | None = None,
    low: Decimal | None = None,
    high: Decimal | None = None,
    excluded: str = "",
    verdict: str = "",
    undecided: str = "",  # 견적이 있는데 판정하지 않은 이유
    reference_median: Decimal | None = None,  # 계산 단가까지 넣은 가운데 값(판정에는 쓰지 않음)
    suppliers: Sequence[tuple[str, int]] = (),
    other_models: Sequence[str] = (),
    permit_status: str = "",
    recall_status: str = "",
    check_points: Sequence[str] = (),
    data_basis: str = "",
) -> str:
    per = f"1{unit} 기준 " if unit else ""
    lines = [
        "[가격 검토 의견]",
        f"제품: {_text(product)} / 업체: {_text(company)} / 허가번호: {_text(permit)}",
        f"받은 견적 단가: {per}{_won(quote)}" if quote is not None and quote > 0 else "받은 견적 단가: 없음",
    ]
    priced = trade_count if priced_count is None else priced_count
    reason = excluded.strip(" ()")
    if priced > 0 and median is not None:
        lines.append(
            f"같은 제품 나라장터 거래: {trade_count:,}건 (가격 계산에 쓴 거래 {priced:,}건), {per}가운데 값 {_won(median)}, "
            f"최저 {_won(low)} ~ 최고 {_won(high)}"
        )
        if reason:
            lines.append(f"※ 가격 계산에서 {reason}")
    elif trade_count > 0:
        lines.append(
            f"같은 제품 나라장터 거래: {trade_count:,}건 (가격 계산에 쓸 거래 없음{' — ' + reason if reason else ''})"
        )
    else:
        lines.append("같은 제품 나라장터 거래: 없음")
    has_quote = quote is not None and quote > 0
    if has_quote and undecided:
        lines.append(f"판정: 판정하지 않음 — {_text(undecided)}")
    elif has_quote and median is not None and median > 0 and verdict:
        lines.append(f"판정: {verdict} · 견적은 가운데 값보다 {difference_phrase(quote, median)}")
    elif has_quote and verdict:
        lines.append(f"판정: {verdict}")
    else:
        lines.append("판정: 견적 단가가 없어 하지 않음")
    if reference_median is not None:
        lines.append(f"참고: 계산 단가까지 넣은 가운데 값 {_won(reference_median)} (판정에는 쓰지 않음)")
    lines.append(
        "납품업체(나라장터): " + ", ".join(f"{name} {count}건" for name, count in suppliers[:4])
        if suppliers
        else "납품업체(나라장터): 없음"
    )
    lines.append(
        "같은 품목 다른 모델: " + ", ".join(other_models) + " (사양은 비교하지 않음)"
        if other_models
        else "같은 품목 다른 모델: 없음"
    )
    lines.append(f"식약처 허가: {_text(permit_status)} / 회수·판매중지: {_text(recall_status)}")
    if check_points:
        lines.append("확인할 점:")
        lines.extend(f"- {_text(point, '')}" for point in check_points)
    else:
        lines.append("확인할 점: 없음")
    lines.append(f"자료 기준: {_text(data_basis)}")
    lines.append("※ 자동 비교 결과이며 거래 원문은 직접 확인해야 합니다.")
    return "\n".join(lines)
