"""최근 검토 기록(순수 모듈): 넣기 · 결과 덧붙이기 · 옛 모양 읽기 · 표의 칸 글 · 시각 표시."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from purchase_price.services.price_metrics import (
    STATUS_CHECK,
    STATUS_IDENTITY_NEEDED,
    STATUS_IN_RANGE,
    STATUS_INSUFFICIENT,
    STATUS_LABELS,
)
from purchase_price.ui import recent_reviews as rr

KST = ZoneInfo("Asia/Seoul")
NOW = datetime(2026, 12, 24, 15, 30, tzinfo=KST)


def _at(day: int, hour: int = 9, minute: int = 5) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=KST)


def _checked(state: dict, query: str = "M40", **kw) -> None:
    values = {
        "display": "환자감시장치 · 가업체",
        "status": STATUS_CHECK,
        "label": STATUS_LABELS[STATUS_CHECK],
        "percent": Decimal("47.7"),
        "quote": Decimal("6500000"),
        "unit_phrase": "1대",
        "priced_count": 6,
    }
    values.update(kw)
    rr.update_result(state, query, **values)


def _row(state: dict, now: datetime = NOW) -> dict[str, str]:
    return rr.table_rows(rr.records(state[rr.SESSION_KEY]), now)[0]


# ── 넣기 ──


def test_remember_puts_the_newest_first_and_keeps_one_record_per_query() -> None:
    state: dict = {}
    rr.remember(state, "M40", _at(24, 9, 5))
    rr.remember(state, "DFM100", _at(24, 9, 6))
    rr.remember(state, " M40 ", _at(24, 9, 7))
    assert [r["query"] for r in rr.records(state[rr.SESSION_KEY])] == ["M40", "DFM100"]
    assert rr.home_pairs(state[rr.SESSION_KEY]) == [("M40", "09:07"), ("DFM100", "09:06")]


def test_remember_drops_the_old_result_values_of_a_query_searched_again() -> None:
    state: dict = {}
    rr.remember(state, "M40", _at(24))
    _checked(state)
    rr.remember(state, "M40", _at(24, 10))
    record = rr.records(state[rr.SESSION_KEY])[0]
    assert record["status"] == "" and record["quote"] is None and record["display"] == ""


def test_remember_keeps_five_records_and_ignores_an_empty_query() -> None:
    state: dict = {}
    for index in range(7):
        rr.remember(state, f"Q{index}", _at(24, 9, index))
    rr.remember(state, "   ", _at(24, 10))
    assert [r["query"] for r in rr.records(state[rr.SESSION_KEY])] == ["Q6", "Q5", "Q4", "Q3", "Q2"]


# ── 결과 덧붙이기 ──


def test_update_result_changes_only_the_existing_record_in_place() -> None:
    state: dict = {}
    rr.remember(state, "A", _at(24, 9, 1))
    rr.remember(state, "M40", _at(24, 9, 2))
    rr.remember(state, "B", _at(24, 9, 3))
    before = [(r["query"], r["at"]) for r in rr.records(state[rr.SESSION_KEY])]
    _checked(state)
    after = rr.records(state[rr.SESSION_KEY])
    assert [(r["query"], r["at"]) for r in after] == before  # order and time stay
    assert after[1]["status"] == STATUS_CHECK and after[1]["quote"] == "6500000" and after[1]["percent"] == "47.7"
    assert after[0]["status"] == "" and after[2]["status"] == ""


def test_update_result_does_nothing_for_a_query_without_a_record() -> None:
    state: dict = {}
    _checked(state, "M40")
    assert rr.SESSION_KEY not in state
    rr.remember(state, "A", _at(24))
    _checked(state, "M40")
    assert [r["query"] for r in rr.records(state[rr.SESSION_KEY])] == ["A"]


def test_update_result_follows_a_changed_quote_and_can_clear_it() -> None:
    state: dict = {}
    rr.remember(state, "M40", _at(24))
    _checked(state)
    _checked(state, quote=Decimal("4400000"), status=STATUS_IN_RANGE, label=STATUS_LABELS[STATUS_IN_RANGE], percent=Decimal("0"))
    assert _row(state)["견적 금액"] == "1대당 4,400,000원"
    _checked(state, quote=None, percent=None)
    assert _row(state)["검토 결과"] == rr.NO_QUOTE_RESULT


def test_the_period_the_verdict_was_made_on_is_kept_replaced_and_cleared_with_the_result() -> None:
    state: dict = {}
    rr.remember(state, "M40", _at(24))
    assert rr.records(state[rr.SESSION_KEY])[0]["period"] == ""  # 새로 검색하면 비어 있다가
    _checked(state, period="전체")
    assert rr.records(state[rr.SESSION_KEY])[0]["period"] == "전체"
    _checked(state, period="최근 3년")  # 결과 화면에서 기간을 바꾸면 따라 바뀐다
    assert rr.records(state[rr.SESSION_KEY])[0]["period"] == "최근 3년"
    _checked(state)  # 기간을 넘기지 않으면 비운다
    assert rr.records(state[rr.SESSION_KEY])[0]["period"] == ""
    assert rr.records([("OLD", "14:05")])[0]["period"] == ""  # 옛 모양은 기간이 없다
    assert rr.records([{"query": "A", "period": "전체"}])[0]["period"] == "전체"


# ── 읽기: 옛 모양 · 틀린 모양 ──


def test_records_reads_the_old_tuple_shape_and_skips_wrong_shapes() -> None:
    raw = [("PNB-704", "14:05"), ["DFM100", "13:50"], "oops", ("", "1"), None, ("a",), {"query": " "}, 5]
    items = rr.records(raw)
    assert [(r["query"], r["clock"], r["at"], r["status"]) for r in items] == [
        ("PNB-704", "14:05", "", ""),
        ("DFM100", "13:50", "", ""),
    ]
    assert rr.home_pairs(raw) == [("PNB-704", "14:05"), ("DFM100", "13:50")]
    assert rr.records("not a list") == [] and rr.records(None) == []


def test_old_shape_records_survive_remember_and_update() -> None:
    state: dict = {rr.SESSION_KEY: [("PNB-704", "14:05")]}
    rr.remember(state, "M40", _at(24, 15, 0))
    _checked(state)
    items = rr.records(state[rr.SESSION_KEY])
    assert [r["query"] for r in items] == ["M40", "PNB-704"]
    assert items[1]["clock"] == "14:05"


def test_home_pairs_of_new_records_are_query_and_clock() -> None:
    state: dict = {}
    rr.remember(state, "M40", _at(23, 8, 9))
    _checked(state)
    assert rr.home_pairs(state[rr.SESSION_KEY]) == [("M40", "08:09")]


# ── 표의 칸 글 ──


def test_target_text_adds_the_product_name_when_there_is_one() -> None:
    assert rr.target_text({"query": "M40", "display": ""}) == "M40"
    assert rr.target_text({"query": "M40", "display": "환자감시장치 · 가업체"}) == "M40 · 환자감시장치 · 가업체"


def test_result_text_follows_the_five_cases_in_order() -> None:
    state: dict = {}
    rr.remember(state, "M40", _at(24))
    # 1. no verdict at all (a search that ended without one, or an old record)
    assert _row(state)["검토 결과"] == "—" and _row(state)["견적 금액"] == "—"
    # 2. a verdict without a quote
    _checked(state, quote=None, percent=None, status=STATUS_INSUFFICIENT, label=STATUS_LABELS[STATUS_INSUFFICIENT])
    assert _row(state)["검토 결과"] == "견적 넣지 않음" and _row(state)["견적 금액"] == "넣지 않음"
    # 3. check / in range carry the signed percent with one decimal
    _checked(state)
    assert _row(state)["검토 결과"] == "확인 필요 +47.7%"
    _checked(state, status=STATUS_IN_RANGE, label=STATUS_LABELS[STATUS_IN_RANGE], percent=Decimal("-3.2"))
    assert _row(state)["검토 결과"] == "거래 범위 안 (조건 미확인) -3.2%"
    _checked(state, status=STATUS_IN_RANGE, label=STATUS_LABELS[STATUS_IN_RANGE], percent=Decimal("0"))
    assert _row(state)["검토 결과"] == "거래 범위 안 (조건 미확인) +0.0%"
    _checked(state, percent=None)
    assert _row(state)["검토 결과"] == "확인 필요"
    # 4. too few trades: the name and the count of priced trades
    _checked(state, status=STATUS_INSUFFICIENT, label=STATUS_LABELS[STATUS_INSUFFICIENT], percent=None, priced_count=2)
    assert _row(state)["검토 결과"] == "비교 근거 부족 · 거래 2건"
    # 5. any other status: the name only
    _checked(state, status=STATUS_IDENTITY_NEEDED, label=STATUS_LABELS[STATUS_IDENTITY_NEEDED], percent=None)
    assert _row(state)["검토 결과"] == "동일 제품 확인 필요"


def test_a_failed_lookup_with_a_quote_has_no_verdict_but_keeps_the_quote_amount() -> None:
    state: dict = {}
    rr.remember(state, "M40", _at(24))
    rr.update_result(state, "M40", quote=Decimal("6500000"), unit_phrase="1대")
    assert _row(state)["검토 결과"] == "—" and _row(state)["견적 금액"] == "1대당 6,500,000원"


def test_amount_text_without_a_unit_is_the_amount_only() -> None:
    state: dict = {}
    rr.remember(state, "M40", _at(24))
    _checked(state, unit_phrase="")
    assert _row(state)["견적 금액"] == "6,500,000원"
    _checked(state, unit_phrase="1 set")
    assert _row(state)["견적 금액"] == "1 set당 6,500,000원"


def test_percent_is_rounded_half_up_and_negative_zero_reads_plus() -> None:
    state: dict = {}
    rr.remember(state, "M40", _at(24))
    _checked(state, percent=Decimal("-0.04"))
    assert _row(state)["검토 결과"].endswith("+0.0%")
    _checked(state, percent=Decimal("12.25"))
    assert _row(state)["검토 결과"].endswith("+12.3%")


# ── 시각 표시 ──


def test_when_text_today_yesterday_and_older_in_korean_time() -> None:
    def shown(at: datetime | str, clock: str = "") -> str:
        iso = at if isinstance(at, str) else at.isoformat()
        return rr.when_text({"at": iso, "clock": clock}, NOW)

    assert shown(_at(24, 9, 5)) == "오늘 09:05"
    assert shown(_at(23, 23, 59)) == "어제 23:59"
    assert shown(_at(1, 7, 0)) == "12-1 07:00"
    assert shown(datetime(2026, 1, 2, 8, 9, tzinfo=KST)) == "1-2 08:09"
    # a time kept in another zone is shown in Korean time
    assert shown(datetime.fromisoformat("2026-12-23T16:00:00+00:00")) == "오늘 01:00"
    # an old-shape record only has a clock
    assert shown("", "14:05") == "14:05"


def test_remember_stores_korean_time_and_when_text_reads_it_back() -> None:
    state: dict = {}
    rr.remember(state, "M40", datetime.fromisoformat("2026-12-24T00:10:00+00:00"))  # 09:10 KST
    assert _row(state)["마지막 검토"] == "오늘 09:10"
