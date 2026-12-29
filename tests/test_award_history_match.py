"""Conservative trade-to-notice matching, entirely offline."""
from datetime import date, timedelta

import pytest

from purchase_price.services.award_history import index_notices, match_notice


def _notice(**changes):
    return {"institution": "가 병원", "winner": "가상사", "title": "장비 구매", "posted": "2026-03-01", **changes}


def test_match_single_candidate_and_institution_index():
    notice = _notice()
    for notices in ([notice], index_notices([_notice(institution="다른병원"), notice])):
        assert match_notice("가-병원", "가 상사", "장비-구매", "2026-03-02", notices) is notice


@pytest.mark.parametrize("seller", ["(주)가상사", "㈜가상사", "주식회사 가 상사", "(유)가상사", "유한회사 가상사"])
def test_match_supplier_corporate_forms(seller):
    notice = _notice(winner=seller)
    assert match_notice("가병원", "가상사", "장비 구매", "2026-03-02", [notice]) is notice
    assert match_notice("가병원", seller, "장비 구매", "2026-03-02", [_notice()]) is not None


def test_the_title_must_be_the_same_and_unique():
    notice = _notice()
    other = _notice(title="다른 사업")
    assert match_notice("가병원", "가상사", "장비-구매", "2026-03-02", [notice, other]) is notice
    assert match_notice("가병원", "가상사", "모름", "2026-03-02", [notice]) is None
    assert match_notice("가병원", "가상사", "", "2026-03-02", [_notice(title="")]) is None
    assert match_notice("", "가상사", "장비 구매", "2026-03-02", [_notice(institution="")]) is None
    assert match_notice("가병원", "가상사", "장비 구매", "2026-03-02", [notice, notice]) is None


@pytest.mark.parametrize("changes,day,seller", [
    ({"posted": "2026-03-03"}, "2026-03-02", "가상사"),
    ({"posted": "2025-03-01"}, "2026-03-02", "가상사"),
    ({"posted": "잘못된 날짜"}, "2026-03-02", "가상사"),
    ({}, "2026-02-30", "가상사"),
    ({}, "", "가상사"),
    ({}, "2026-03-02", ""),
    ({}, "2026-03-02", "(주)"),
    ({"winner": ""}, "2026-03-02", "가상사"),
    ({"winner": "다른판매사"}, "2026-03-02", "가상사"),
    ({"institution": "다른기관"}, "2026-03-02", "가상사"),
])
def test_invalid_or_nonmatching_contract_has_no_notice(changes, day, seller):
    assert match_notice("가병원", seller, "장비 구매", day, [_notice(**changes)]) is None


def test_posting_day_and_365_day_boundary_are_inclusive():
    notice = _notice()
    for offset in (0, 365):
        day = (date(2026, 3, 1) + timedelta(days=offset)).isoformat()
        assert match_notice("가병원", "가상사", "장비 구매", day, [notice]) is notice
