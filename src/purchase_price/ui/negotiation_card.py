"""협상 카드: the chosen supplier's own same-model deliveries (plan 2026-12-03 A1).

Lists rows of the same-product (A/B) trades the verdict already uses; it computes no new price
figure (no supplier median, average or rank) and never feeds the verdict.
"""

from __future__ import annotations

import os
from collections import Counter
from typing import Any

import streamlit as st

from purchase_price.services.supplier_names import normalize_supplier_name, same_supplier
from purchase_price.ui.track_b_transactions import strict_comparison_candidates

NEGOTIATION_CARD_V1 = True
CAPTION = "협상 참고 사실입니다. 설치·보증·옵션·VAT 조건이 같은지는 확인하지 않았습니다. 판정에 쓰지 않습니다."
DIRECT_INPUT = "직접 입력"
# Picked suppliers by card key, kept outside the widgets: Streamlit drops a widget's value when the item is
# not drawn, and the 검토 결과 Excel must still list every item's choice.
CHOSEN_SESSION_KEY = "negotiation_card_chosen"


def enabled() -> bool:
    return os.environ.get("PRICE_CHECK_NEGOTIATION_CARD", "1").strip() != "0"


def supplier_options(track_b: Any) -> list[str]:
    """One spelling per supplier (the most frequent), most trades first."""

    counts: Counter[str] = Counter()
    spellings: dict[str, Counter[str]] = {}
    for candidate in strict_comparison_candidates(track_b):
        name = str(getattr(candidate, "supplier", "") or "").strip()
        key = normalize_supplier_name(name)
        if not key:
            continue
        counts[key] += 1
        spellings.setdefault(key, Counter())[name] += 1
    ordered = sorted(counts, key=lambda key: (-counts[key], spellings[key].most_common(1)[0][0]))
    return [spellings[key].most_common(1)[0][0] for key in ordered]


def _quantity(value: Any) -> str:
    return "미확인" if value is None else f"{value:,.10g}"


def supplier_history(track_b: Any, supplier: str) -> tuple[list[dict[str, object]], int]:
    """(this supplier's same-model rows newest first, number of other suppliers' same-model trades)."""

    candidates = strict_comparison_candidates(track_b)
    own = [c for c in candidates if same_supplier(getattr(c, "supplier", None), supplier)]
    own.sort(key=lambda c: str(getattr(c, "transaction_date", "") or ""), reverse=True)
    rows = [
        {
            "거래일": getattr(c, "transaction_date", None) or "미확인",
            "수요기관": getattr(c, "demand_institution", None) or "미확인",
            "단가": f"{c.price:,.0f}원" if getattr(c, "price", None) is not None else "미확인",
            "수량": _quantity(getattr(c, "quantity", None)),
            "단위": getattr(c, "unit", None) or "미확인",
        }
        for c in own
    ]
    return rows, len(candidates) - len(own)


def render_negotiation_card(track_b: Any, *, key: str) -> None:
    """Draw the card inside the current container; nothing when switched off or without A/B trades."""

    if not enabled() or not strict_comparison_candidates(track_b):
        return

    with st.expander("협상 카드 · 이 업체가 같은 모델을 다른 기관에 납품한 이력", expanded=False):
        choice = st.selectbox(
            "견적 업체",
            [*supplier_options(track_b), DIRECT_INPUT],
            index=None,
            placeholder="견적서를 낸 업체를 고르세요",
            key=f"{key}_supplier",
        )
        supplier = st.text_input("업체명", key=f"{key}_supplier_text") if choice == DIRECT_INPUT else choice
        chosen = st.session_state.setdefault(CHOSEN_SESSION_KEY, {})
        if supplier and str(supplier).strip():
            chosen[key] = str(supplier).strip()
        else:
            chosen.pop(key, None)
        if supplier:
            rows, others = supplier_history(track_b, supplier)
            if rows:
                st.dataframe(rows, use_container_width=True, hide_index=True)
                st.caption(f"{supplier} 납품 {len(rows)}건 · 다른 업체의 같은 모델 거래 {others}건")
            else:
                # Zero matches is often a spelling difference, so do not call every trade "다른 업체".
                st.info(
                    f"이 업체의 같은 모델 납품 기록을 찾지 못했습니다. 업체명 표기를 확인해 주세요 "
                    f"(이 모델의 같은 제품 거래는 모두 {others}건)."
                )
        st.caption(CAPTION)
