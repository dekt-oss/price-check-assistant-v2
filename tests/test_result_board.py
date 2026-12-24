from decimal import Decimal
from types import SimpleNamespace

from purchase_price.services.category_market import (
    KIND_EQUIPMENT,
    CategoryMarket,
    CategoryTrade,
    ClassifiedTrade,
)
from purchase_price.services.price_metrics import (
    QUOTE_CHECK_THRESHOLD_PERCENT,
    STATUS_CHECK,
    STATUS_IN_RANGE,
)
from purchase_price.ui import result_board as rb

D = Decimal


def test_distribution_counts_add_up_and_axis_outliers_are_dropped_not_clamped() -> None:
    prices = [D(p) for p in (100, 100, 150, 200, 200, 400)]
    dist = rb.build_distribution(prices, low=D(100), high=D(200), median=D(150), quote=None)
    assert dist is not None
    assert dist.dropped == 1 and dist.drawn == 5
    assert dist.drawn + dist.dropped == len(prices)
    assert len(dist.counts) == rb.HIST_BINS
    assert dist.counts[0] == 2 and dist.counts[-1] == 2  # 최고값은 마지막 구간에 들어간다
    assert dist.quote_at is None


def test_distribution_puts_a_quote_outside_the_axis_at_the_ends() -> None:
    kw = {"low": D(100), "high": D(200), "median": D(150)}
    above = rb.build_distribution([D(100), D(150), D(200)], quote=D(900), **kw)
    below = rb.build_distribution([D(100), D(150), D(200)], quote=D(10), **kw)
    inside = rb.build_distribution([D(100), D(150), D(200)], quote=D(150), **kw)
    assert (above.quote_at, above.quote_side) == (100.0, "above")
    assert (below.quote_at, below.quote_side) == (0.0, "below")
    assert (inside.quote_at, inside.quote_side) == (50.0, "")
    assert "최고보다 높음" in rb.distribution_html(above, quote=D(900), verdict_ok=False)


def test_distribution_band_uses_the_quote_check_threshold() -> None:
    dist = rb.build_distribution([D(0), D(500), D(1000)], low=D(0), high=D(1000), median=D(500), quote=None)
    share = float(QUOTE_CHECK_THRESHOLD_PERCENT) / 100
    assert dist.band_from == 500 * (1 - share) / 10
    assert dist.band_to == 500 * (1 + share) / 10


def test_no_distribution_without_a_median_a_range_or_prices() -> None:
    assert rb.build_distribution([D(1)], low=D(1), high=D(1), median=D(1), quote=None) is None
    assert rb.build_distribution([D(1), D(2)], low=D(1), high=D(2), median=None, quote=None) is None
    assert rb.build_distribution([], low=D(1), high=D(2), median=D(1), quote=None) is None


def test_tall_bars_are_cut_and_labelled_with_the_count() -> None:
    dist = rb.build_distribution([D(100)] * 20 + [D(200)], low=D(100), high=D(200), median=D(100), quote=None)
    html = rb.distribution_html(dist, quote=None, verdict_ok=False)
    assert f"height:{rb.HIST_MAX_PX}px" in html and "20건" in html


def test_judge_range_lines_use_the_threshold_and_stay_empty_without_numbers() -> None:
    lines = rb.judge_range_lines(median=D(4400000), low=D(2930556), high=D(6585500))
    assert lines == ["판정 기준 3,520,000~5,280,000원 (가운데 값 ±20%)", "실제 거래 2,930,556~6,585,500원"]
    assert rb.judge_range_lines(median=None, low=D(1), high=D(2)) == []


def test_judge_html_guides_without_a_quote_and_shows_lines_only_when_judged() -> None:
    kw = {"median": D(4400000), "low": D(1), "high": D(9), "headline_html": "<b>H</b>"}
    guide = rb.judge_html(quote_entered=False, verdict_made=False, **kw)
    assert "견적 단가를 넣으면 거래 가운데 값 4,400,000원과 견줘 판정합니다" in guide and "판정 기준" not in guide
    judged = rb.judge_html(quote_entered=True, verdict_made=True, **kw)
    assert "<b>H</b>" in judged and "판정 기준 3,520,000" in judged
    not_judged = rb.judge_html(quote_entered=True, verdict_made=False, **kw)
    assert "<b>H</b>" in not_judged and "판정 기준" not in not_judged


def test_flow_steps_colour_follows_the_status_code() -> None:
    def tones(**kw):
        return [s.tone for s in rb.flow_steps(product="M40", label="확인 필요", **kw)]

    assert tones(quote_entered=True, status=STATUS_CHECK)[1] == "warn"
    assert tones(quote_entered=True, status=STATUS_IN_RANGE)[1] == "ok"
    assert tones(quote_entered=True, status="insufficient")[1] == ""
    steps = rb.flow_steps(product="M40", quote_entered=False, status=STATUS_CHECK, label="확인 필요")
    assert steps[1].note == "견적 단가를 넣으면 판정" and steps[1].tone == ""
    assert steps[0].note == "M40 · 견적 단가 없음"
    assert [s.name for s in steps] == ["넣기", "가격 판정", "근거 확인", "검토 의견"]


def test_supplier_cell_names_the_most_frequent_supplier_or_says_no_data() -> None:
    rows = [
        {"공급업체": "나", "직접거래건수": 3},
        {"공급업체": "가", "직접거래건수": 17},
        {"공급업체": "다", "직접거래건수": 1},
        {"공급업체": "라", "직접거래건수": 1},
        {"공급업체": "마", "직접거래건수": 1},
    ]
    cell = rb.supplier_cell(rows)
    assert cell.big == "가" and "17건" in cell.big_note
    assert cell.body_html.count("<li") == rb.SUPPLIERS_SHOWN
    assert "나라장터 납품 이력 기준" in cell.note and "5곳" in cell.note
    empty = rb.supplier_cell([])
    assert empty.big == "자료 없음" and empty.body_html == ""


def _trade(model, maker, price, n=0, unit="대"):
    return ClassifiedTrade(
        CategoryTrade(
            source_record_id=f"{maker}{model}{n}", raw_object_key="", transaction_date="2026-01-01",
            institution=f"기관{n}", manufacturer=maker, model_name=model, quantity=D(1), unit=unit,
            unit_price=D(price), total_amount=None, supplier="", business_name="", product_title="",
            specification="", detail_code="",
        ),
        KIND_EQUIPMENT,
    )


def _real_market(*specs):
    """specs: (model, maker, price, 거래 건수[, 단위])."""
    trades = tuple(
        _trade(m, mk, pr, n, *unit) for m, mk, pr, count, *unit in specs for n in range(count)
    )
    return CategoryMarket(status="ok", product_name="환자감시장치", trades=trades)


def test_models_cell_is_honest_when_the_market_is_missing() -> None:
    pending = rb.models_cell(None, pending=True, searched_model="M40", main_unit="대")
    assert pending.big == "불러오는 중" and "사양은 비교하지 않았습니다" in pending.note
    none = rb.models_cell(None, pending=False, searched_model="M40", main_unit="대")
    assert none.big == "자료 없음" and "사양은 비교하지 않았습니다" in none.note


def test_models_cell_lists_two_cheaper_models_and_this_product_cheapest_first() -> None:
    market = _real_market(
        ("M40", "", 4400000, 9),
        ("IP-3010", "", 2970000, 8),
        ("VP-700", "", 3050000, 7),
        ("셋째", "", 5000000, 6),
        ("무가격", "", 1000000, 10, "개"),  # 거래가 가장 많지만 시장 기준 단위(대)의 가격이 없다
    )
    cell = rb.models_cell(market, pending=False, searched_model="M40", main_unit="대")
    assert cell.big == "IP-3010 · VP-700"
    assert "−32.5%" in cell.body_html and "−30.7%" in cell.body_html
    assert cell.body_html.index("IP-3010") < cell.body_html.index("VP-700") < cell.body_html.index("M40")
    assert "셋째" not in cell.body_html and "무가격" not in cell.body_html
    assert [label for label, _ in rb.similar_models(market, searched_model="M40", main_unit="대")] == [
        "IP-3010", "VP-700", ""
    ]
    assert "사양은 비교하지 않았습니다" in cell.note


def test_price_cell_never_fills_a_missing_median_with_zero() -> None:
    cell = rb.price_cell(median=None, unit_label="", count_note="같은 제품 거래 0건", dist=None, quote=None,
                         verdict_ok=False, low=None, high=None)
    assert cell.big == "미확인" and "0원" not in cell.big


def test_distribution_needs_three_prices_and_draws_one_bar_when_all_equal() -> None:
    assert rb.build_distribution([D(100), D(200)], low=D(100), high=D(200), median=D(150), quote=None) is None
    flat = rb.build_distribution([D(100)] * 3, low=D(100), high=D(100), median=D(100), quote=D(150))
    assert flat is not None and flat.counts == (3,) and flat.quote_at == 100.0 and flat.quote_side == "above"
    html = rb.distribution_html(flat, quote=D(150), verdict_ok=False)
    assert "3건" in html and "최저 100" in html and "최고 100" in html


def test_verdict_headline_uses_comparison_values() -> None:
    summary = SimpleNamespace(median=D(1100000))
    cmp_up = SimpleNamespace(difference_amount=D(100000), difference_percent=D("9.1"))
    cmp_same = SimpleNamespace(difference_amount=D(0), difference_percent=D(0))
    up = rb.verdict_headline_html(quote=D(1200000), summary=summary, comparison=cmp_up, per="1대당 ")
    assert "내 견적가 1,200,000원은 1대당 거래 가운데 값보다" in up and "100,000원(9.1%) 높습니다" in up
    same = rb.verdict_headline_html(quote=D(1100000), summary=summary, comparison=cmp_same, per="")
    assert same.endswith("가운데 값과 같습니다.")


def test_models_cell_uses_the_market_value_for_this_product_and_drops_percent_without_it() -> None:
    cell = rb.models_cell(
        _real_market(("M40", "", 2000000, 3), ("Peer1", "", 1500000, 2)),
        pending=False, searched_model="M40", main_unit="대",
    )
    assert "−25.0%" in cell.body_html and "기간·집계가 다를 수 있습니다" in cell.note
    cell = rb.models_cell(
        _real_market(("Peer1", "", 1500000, 2)), pending=False, searched_model="M40", main_unit="대"
    )
    assert "−" not in cell.body_html and "Peer1" in cell.body_html and cell.big_note == ""


def test_this_product_is_found_even_below_the_fiftieth_trade_rank() -> None:
    specs = [(f"X{i}", "", 1000000 + i, 2) for i in range(50)] + [("M40", "", 4000000, 1)]
    models = rb.similar_models(_real_market(*specs), searched_model="M40", main_unit="대")
    assert ("", D(4000000)) in models


def test_models_are_shown_cheapest_first_without_this_product() -> None:
    market = _real_market(("A", "", 5000000, 3), ("B", "", 3000000, 2))
    assert rb.similar_models(market, searched_model="M40", main_unit="대") == [("B", D(3000000)), ("A", D(5000000))]


_MAKERS = (("M40", "OtherMaker", 5000000, 4), ("M40", "OwnMaker", 2000000, 1), ("Peer", "", 3000000, 2))


def test_same_name_rows_are_told_apart_by_the_screen_maker() -> None:
    market = _real_market(*_MAKERS)
    got = rb.similar_models(market, searched_model="M40", main_unit="대", maker="(주)OwnMaker")
    assert got == [("", D(2000000)), ("Peer", D(3000000))]
    cell = rb.models_cell(market, pending=False, searched_model="M40", main_unit="대", maker="OwnMaker")
    assert "+50.0%" in cell.body_html and "보다 비쌈" in cell.big_note


def test_unknown_or_unmatched_maker_marks_no_product_and_no_percent() -> None:
    market = _real_market(*_MAKERS)
    for maker in ("", "미확인", "ThirdMaker"):
        assert rb.similar_models(market, searched_model="M40", main_unit="대", maker=maker) == [("Peer", D(3000000))]
    cell = rb.models_cell(market, pending=False, searched_model="M40", main_unit="대")
    assert "%</b>" not in cell.body_html and "이 제품" not in cell.body_html and cell.big_note == ""


def test_a_single_same_name_row_of_another_maker_is_not_this_product() -> None:
    market = _real_market(("M40", "OtherMaker", 5000000, 4), ("Peer", "", 3000000, 2))
    assert rb.similar_models(market, searched_model="M40", main_unit="대", maker="OwnMaker") == [("Peer", D(3000000))]
    # 제조사를 모르면 하나뿐인 같은 이름 행이 이 제품이다.
    assert ("", D(5000000)) in rb.similar_models(market, searched_model="M40", main_unit="대", maker="")


# ── 거래 내역 탭 맨 위 건수 한 줄 (C안 PR 2b) ──


def _summary(**kw: object) -> SimpleNamespace:
    base = {
        "confirmed_count": 10,
        "priced_count": 10,
        "entry_error_count": 0,
        "other_unit_count": 0,
        "other_units": (),
        "calculated_price_count": 0,
    }
    base.update(kw)
    ns = SimpleNamespace(**base)
    ns.excluded_count = ns.confirmed_count - ns.priced_count
    return ns


def test_trade_count_line_without_any_term_says_all_were_used() -> None:
    assert rb.trade_count_line(_summary()) == "전체 10건 모두 가격 계산에 썼습니다"


def test_trade_count_line_one_term_and_three_terms_are_an_equation() -> None:
    one = rb.trade_count_line(_summary(priced_count=8, entry_error_count=2))
    assert one == "전체 10건 − 입력 오류 의심 2건 = 가격 계산에 쓴 거래 8건"
    three = rb.trade_count_line(
        _summary(
            confirmed_count=20,
            priced_count=12,
            entry_error_count=2,
            other_unit_count=4,
            other_units=("set", "식"),
            calculated_price_count=2,
        )
    )
    assert three == (
        "전체 20건 − 입력 오류 의심 2건 − 단위가 다른 4건(set·식) − 계산 단가 2건 = 가격 계산에 쓴 거래 12건"
    )


def test_trade_count_line_other_unit_without_names_has_no_parentheses() -> None:
    line = rb.trade_count_line(_summary(priced_count=7, other_unit_count=3))
    assert line == "전체 10건 − 단위가 다른 3건 = 가격 계산에 쓴 거래 7건"


def test_trade_count_line_without_a_matching_equation_names_no_equation() -> None:
    # 10 − 1 − 1 − 1 = 7 인데 가격 계산에 쓴 거래는 5건이라 등식이 어긋난다.
    summary = _summary(priced_count=5, entry_error_count=1, other_unit_count=1, other_units=("set",), calculated_price_count=1)
    line = rb.trade_count_line(summary)
    assert line.startswith("전체 10건 가운데 가격 계산에 쓴 거래 5건")
    assert "=" not in line and "−" not in line
    assert "제외 5건" in line


def test_trade_count_line_is_empty_without_trades_and_escapes_unit_names() -> None:
    assert rb.trade_count_line(_summary(confirmed_count=0, priced_count=0)) == ""
    line = rb.trade_count_line(_summary(priced_count=7, other_unit_count=3, other_units=("<b>대</b>",)))
    assert "<b>" not in line and "&lt;b&gt;대&lt;/b&gt;" in line
