"""Supplier (납품업체) name matching for the 협상 카드.

Conservative on purpose: only company-form markers, spaces, punctuation and Latin case are
removed. Two names that still differ afterwards are different suppliers (no fuzzy matching).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

# Company-form markers in the forms 나라장터 and 견적서 use. Parenthesised forms first so the
# bare words below do not leave empty brackets behind.
_COMPANY_FORMS = re.compile(
    r"\((?:주|유|재|사|합|합자|합명|유한|주식)\)|[㈜㈔㈕]|주식회사|유한회사|유한책임회사|재단법인|사단법인|합자회사|합명회사"
)
_NOT_WORD = re.compile(r"[\W_]+")


def normalize_supplier_name(name: str | None) -> str:
    """Comparison key: '(주)메디칼 코리아' and '주식회사 메디칼코리아' both give '메디칼코리아'."""

    text = unicodedata.normalize("NFKC", str(name or ""))
    text = _COMPANY_FORMS.sub("", text)
    return _NOT_WORD.sub("", text).casefold()


def same_supplier(left: str | None, right: str | None) -> bool:
    key = normalize_supplier_name(left)
    return bool(key) and key == normalize_supplier_name(right)


def distinct_name_counts(names: Iterable[str | None]) -> tuple[int, int]:
    """(distinct raw names, distinct normalized names) — how much the normalization merges."""

    raw = {str(name).strip() for name in names if str(name or "").strip()}
    return len(raw), len({normalize_supplier_name(name) for name in raw} - {""})
