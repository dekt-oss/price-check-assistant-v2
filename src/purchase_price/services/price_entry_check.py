"""1대 가격 아님 거래: one rule for "the unit price in this 나라장터 line cannot be a real price".

나라장터 납품요구 lines are typed in by the ordering institution. Some are entered with the 단가
and 수량 swapped (HeartOn A16-DS, 2024-08-20, 속초시: 단가 1원 · 수량 1,731,000대 · 총액 1,731,000원,
while the purchase was 1대 × 1,731,000원). A "최저 1원" then ends up on the price rail.

The rule flags such lines so every price statistic (median, range, year table, unit groups,
supplier ranges, quote verdicts, 같은 품목 시세) can leave them out while the screen still lists
them with the reason. It never rewrites the numbers: the swapped value is a guess, the 원문 is
the proof.

A line is flagged when the unit price is 0 or below, or at most 10원 (``TINY_UNIT_PRICE``). When
the quantity is also at least 1,000 and quantity x unit price equals the total, the reason says
the 단가 and 수량 look swapped (the real price was typed as the quantity).

Why not also "unit price up to 100원 with a huge quantity": in the 2026-10 index that pattern
(627 current lines at 11~100원) is almost all real bulk buying of cheap goods (봉투 24.75원 x 80,000,
감응테이프 90원 x 14,000), indistinguishable from a swap by the numbers alone. A cheap consumable
at 3,000원 is not flagged either. The reviewed exclusion list is read once per process.
"""

from __future__ import annotations

import csv
import gzip
import re
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

# Runtime marker for callers that may hold an older copy of this module.
ENTRY_CHECK_V1 = True

TINY_UNIT_PRICE = Decimal("10")
# The swap wording needs a tiny price too (see the module note); it is a message, not a wider net.
SWAP_MAX_UNIT_PRICE = TINY_UNIT_PRICE
SWAP_MIN_QUANTITY = Decimal("1000")
# quantity x unit price may differ from the total by this share (or 1원) and still "match".
TOTAL_TOLERANCE = Decimal("0.01")

KIND_SWAPPED = "swapped"
KIND_TINY_PRICE = "tiny_price"
KIND_ZERO_PRICE = "zero_price"

SHORT_LABEL = "1대 가격 아님"
CHECK_SOURCE = "원문 확인"


@dataclass(frozen=True)
class EntryError:
    kind: str
    reason: str
    unit_price: Decimal
    quantity: Decimal | None = None


def _decimal(value: object) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        number = Decimal(str(value).replace(",", "").replace("원", "").strip())
    except Exception:
        return None
    return number if number.is_finite() else None


def _number(value: Decimal) -> str:
    return f"{value:,.0f}" if value == value.to_integral_value() else f"{value.normalize():,}"


def unit_text(unit: object) -> str:
    """The unit name, or '' when unknown. A bare number ('166') is the source's unit code, not a name.

    Every reader of the stored 나라장터 lines passes the unit through here."""

    text = " ".join(str(unit or "").split())
    return "" if text == "미확인" or text.isdigit() else text


# Digits read with a final consonant other than ㄹ: 영(0) 삼(3) 육(6) take 으로, the rest take 로.
_DIGITS_WITH_FINAL = "036"


def _with_ro(text: str) -> str:
    """'대' -> '대로', '식' -> '식으로', '1,731,000' -> '1,731,000으로' (로 / 으로 by the last sound)."""

    last = text[-1:] if text else ""
    if last.isdigit():
        return text + ("으로" if last in _DIGITS_WITH_FINAL else "로")
    if "가" <= last <= "힣":
        final = (ord(last) - ord("가")) % 28
        return text + ("로" if final in (0, 8) else "으로")
    return text + "로"


def _quantity_phrase(quantity: Decimal | None, unit: str) -> str:
    return f"{_number(quantity)}{unit}" if quantity is not None else ""


def is_swap_pattern(unit_price: Decimal, quantity: Decimal | None, total_amount: Decimal | None) -> bool:
    """A tiny unit price times a huge quantity that reproduces the total."""

    if quantity is None or total_amount is None:
        return False
    if not (0 < unit_price <= SWAP_MAX_UNIT_PRICE) or quantity < SWAP_MIN_QUANTITY:
        return False
    allowed = max(Decimal(1), abs(total_amount) * TOTAL_TOLERANCE)
    return abs(quantity * unit_price - total_amount) <= allowed


# What the line is for does not change when the contract is amended; an amount may be corrected.
_KEPT_AFTER_AMENDMENT = {"부품·소모품 값", "다른 모델로 보임", "모델명이 아님", "임대"}
_CHANGE = re.compile(r"\|change:[^|]*")


@lru_cache(maxsize=1)
def _exclusions() -> dict[str, str]:
    path = Path(__file__).resolve().parents[3] / "data" / "price_exclusions.csv.gz"
    with gzip.open(path, "rt", encoding="utf-8", newline="") as source:
        found = {row["record_id"]: row["reason"] for row in csv.DictReader(source)}
    found.update({_CHANGE.sub("", key): why for key, why in found.items() if why in _KEPT_AFTER_AMENDMENT})
    return found


def excluded_reason(record_id: str | None) -> str | None:
    if not record_id:
        return None
    return _exclusions().get(record_id) or _exclusions().get(_CHANGE.sub("", record_id))


def entry_error(
    unit_price: object,
    quantity: object = None,
    total_amount: object = None,
    unit: object = None,
    *,
    record_id: str | None = None,
) -> EntryError | None:
    """The reason this line looks mistyped, or None. A missing unit price is not judged here."""

    price = _decimal(unit_price)
    if price is None:
        return None
    qty = _decimal(quantity)
    if qty is not None and qty <= 0:
        qty = None
    total = _decimal(total_amount)
    unit_name = unit_text(unit)

    if price <= 0:
        kind = KIND_ZERO_PRICE
    elif is_swap_pattern(price, qty, total):
        kind = KIND_SWAPPED
    elif price <= TINY_UNIT_PRICE:
        kind = KIND_TINY_PRICE
    else:
        reason = excluded_reason(record_id)
        return EntryError("not_unit_price", reason, price, qty) if reason is not None else None

    parts = [f"단가 {_number(price)}원"]
    if qty is not None:
        parts.append(f"수량 {_quantity_phrase(qty, unit_name)}")
    written = _with_ro(" · ".join(parts))
    if kind == KIND_SWAPPED:
        reason = f"{written} 적혀 있어 단가와 수량이 뒤바뀐 입력 오류로 보입니다 — {CHECK_SOURCE}"
    else:
        reason = f"{written} 적혀 있어 입력 오류로 보입니다 — {CHECK_SOURCE}"
    return EntryError(kind, reason, price, qty)


def candidate_entry_error(candidate: Any) -> EntryError | None:
    """The same rule for a Track B candidate (price, quantity, total_amount, unit)."""

    return entry_error(
        getattr(candidate, "price", None),
        getattr(candidate, "quantity", None),
        getattr(candidate, "total_amount", None),
        getattr(candidate, "unit", None),
        record_id=getattr(candidate, "source_record_id", None),
    )


def is_entry_error(candidate: Any) -> bool:
    return candidate_entry_error(candidate) is not None


ONE_MARKET_PRICE_V1 = True


# 대 · 세트 · 식 · set all mean "one machine" on an equipment line (화순 "가스마취기 2대", 부산대
# "마취기 2SET", 공주 Atlan "2식" are the same kind of purchase), so they form one unit group;
# 개 / box / roll and other units stay separate.
MACHINE_UNIT = "대"
_UNIT_ALIASES = {
    "대": MACHINE_UNIT,
    "set": MACHINE_UNIT,
    "세트": MACHINE_UNIT,
    "식": MACHINE_UNIT,
    "조": MACHINE_UNIT,
    "ea": "개",
    "개": "개",
}


def unit_group(unit: object) -> str:
    """대 / 식 / 세트(set, SET, 세트) ... as one comparable key; '' when unknown."""

    text = "".join(str(unit or "").split()).casefold()
    if text in {"", "미확인"}:
        return ""
    return _UNIT_ALIASES.get(text, text)


MACHINE_UNITS_V1 = True
