import dataclasses
from decimal import Decimal
from types import SimpleNamespace

from purchase_price.services.category_market import (
    KIND_EQUIPMENT,
    KIND_PRICE_GAP,
    CategoryMarket,
    CategoryTrade,
    ClassifiedTrade,
    PriceLevel,
)
from purchase_price.services.price_metrics import (
    QUOTE_CHECK_THRESHOLD_PERCENT,
    STATUS_CHECK,
    STATUS_IN_RANGE,
    PriceTrade,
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
    lines = rb.judge_range_lines(median=D(4400000))
    assert lines == ["판정 기준 3,520,000~5,280,000원 (시장단가 ±20%)"]
    assert rb.judge_range_lines(median=None) == []


def test_judge_html_guides_without_a_quote_and_shows_lines_only_when_judged() -> None:
    kw = {"median": D(4400000), "headline_html": "<b>H</b>"}
    guide = rb.judge_html(quote_entered=False, verdict_made=False, **kw)
    assert "견적 단가를 넣으면 시장단가 4,400,000원과 비교해 드립니다" in guide and "판정 기준" not in guide
    judged = rb.judge_html(quote_entered=True, verdict_made=True, **kw)
    assert "<b>H</b>" in judged and "판정 기준 3,520,000" in judged
    not_judged = rb.judge_html(quote_entered=True, verdict_made=False, **kw)
    assert "<b>H</b>" in not_judged and "판정 기준" not in not_judged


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
    assert "내 견적가 1,200,000원은 1대당 시장단가보다" in up and "100,000원(9.1%) 높습니다" in up
    same = rb.verdict_headline_html(quote=D(1100000), summary=summary, comparison=cmp_same, per="")
    assert same.endswith("시장단가와 같습니다.")




# ── 위치 띠 ──


def test_spy_items_name_each_section_with_its_answer_and_colour_only_a_judged_quote() -> None:
    kw = {"label": "확인 필요", "median": D(4400000), "suppliers": 2, "models": 0, "trades": 6}
    items = rb.spy_items(quote_entered=True, status=STATUS_CHECK, **kw)
    assert [(i.name, i.value) for i in items] == [
        ("판정", "확인 필요"), ("시장단가", "4,400,000원"), ("납품업체", "2곳"), ("비슷한 모델", "없음"), ("거래 내역", "6건"),
    ]
    assert rb.spy_items(quote_entered=True, status=STATUS_CHECK, **{**kw, "models": None})[3].value == "확인 중"
    assert rb.spy_items(quote_entered=True, status=STATUS_CHECK, **{**kw, "models": 5})[3].value == "5개"
    assert items[0].tone == "warn"
    assert rb.spy_items(quote_entered=True, status=STATUS_IN_RANGE, **kw)[0].tone == "ok"
    assert rb.spy_items(quote_entered=True, status="insufficient", **kw)[0].tone == ""
    no_quote = rb.spy_items(quote_entered=False, status=STATUS_CHECK, **kw)[0]
    assert (no_quote.value, no_quote.tone) == ("견적 넣기", "")


# ── 답 구역 ①: 점 그림 ──


def _priced(*rows) -> list[PriceTrade]:
    """rows: (단가, 거래일[, 업체])."""
    return [
        PriceTrade(record_id=f"r{i}", unit_price=D(price), trade_date=day, institution="<기관>", supplier=(rest or ["가"])[0])
        for i, (price, day, *rest) in enumerate(rows)
    ]


TRADES = _priced((1000000, "2025-03-01"), (1100000, "2025-09-01"), (1200000, "2026-02-01"))


def _plot(trades=TRADES, median=1100000, quote=None, url=lambda _id: None):
    return rb.trade_plot_html(
        trades, median=None if median is None else D(median), quote=None if quote is None else D(quote),
        verdict_ok=False, url=url,
    )


def test_plot_draws_one_point_per_trade_and_escapes_names() -> None:
    html = _plot()
    assert html.count('class="pc-pt') == 3
    assert "&lt;기관&gt;" in html and "<기관>" not in html
    assert "26년 1월" in html and "2026년" not in html and "시장단가 ±20%" in html and "내 견적" not in html


def test_plot_month_ticks_for_year_and_a_half_and_one_month() -> None:
    import re

    half = _plot(_priced((1000000, "2024-07-15"), (1100000, "2025-04-01"), (1200000, "2026-01-15")))
    assert re.findall(r'class="pc-gx[^>]*><u>([^<]+)</u>', half) == ["25년 1월", "25년 7월", "26년 1월"]
    assert half.count("pc-gx-mid") == 1  # 휴대폰은 가운데 눈금 글자를 숨긴다
    month = _plot(_priced((1000000, "2026-01-01"), (1100000, "2026-01-15"), (1200000, "2026-01-31")))
    assert re.findall(r'class="pc-gx"[^>]*><u>([^<]+)</u>', month) == ["26년 1월 1일", "26년 1월 31일"]


def test_plot_points_open_the_source_only_when_there_is_one() -> None:
    linked = _plot(url=lambda record: f"https://g2b.kr/?a={record}&b=1")
    assert linked.count('target="_blank" rel="noopener"') == 3 and 'href="https://g2b.kr/?a=r0&amp;b=1"' in linked
    assert "<a " not in _plot()


def test_plot_needs_three_dated_trades_and_a_median() -> None:
    assert _plot(TRADES[:2]) == "" and _plot(median=None) == ""
    undated = _priced((1000000, ""), (1100000, "2025-09-01"), (1200000, "2026-02-01"))
    assert _plot(undated) == ""
    assert "거래일이 없는 1건은 그림에서 뺌" in _plot([*TRADES, undated[0]])


def test_price_section_says_why_there_is_no_plot() -> None:
    summary = SimpleNamespace(
        median=D(1100000), low=D(1000000), high=D(1200000), priced_count=2, latest_date="", priced_trades=TRADES[:2]
    )
    html = rb.price_section_html(summary, unit_label="", period_label="최근 3년", count_note="", quote=None, verdict_ok=False, url=lambda _id: None)
    assert "거래가 3건 이상일 때 그림을 그립니다." in html and "pc-pt" not in html


def test_plot_survives_equal_prices_on_one_day() -> None:
    same = _priced(*[(1000000, "2026-02-01")] * 3)
    html = _plot(same, median=1000000)
    assert html.count('class="pc-pt') == 3 and html.count("left:50.0%") >= 3


def test_plot_keeps_the_axis_when_the_quote_is_far_off() -> None:
    near, far = _plot(quote=1300000), _plot(quote=110000000)
    assert "내 견적" in near and "그림 밖" not in near
    assert "내 견적 (그림 밖)" in far and "1억" in far
    assert "2,000만" not in far  # 축은 거래 범위 그대로


def test_price_section_never_fills_a_missing_median_with_zero() -> None:
    summary = SimpleNamespace(median=None, low=None, high=None, priced_count=0, latest_date="", priced_trades=())
    html = rb.price_section_html(
        summary, unit_label="", period_label="최근 3년", count_note="같은 제품 거래 0건", quote=None, verdict_ok=False, url=lambda _id: None
    )
    assert "미확인" in html and "0원" not in html and "같은 제품 거래 0건" in html


# ── 답 구역 ②: 납품업체 ──


def _suppliers(rows, priced=()):
    return rb.suppliers_section_html(rows, priced_trades=priced, url=lambda name: f"https://app/?q={name}&exact=1")


def test_suppliers_are_linked_most_frequent_first_with_their_own_price_range() -> None:
    rows = [{"공급업체": name, "직접거래건수": count} for name, count in
            (("나", 3), ("가", 17), ("다", 1), ("라", 1), ("마", 1), ("바", 1))]
    html = _suppliers(rows, _priced((1000000, "2025-03-01", "가"), (1200000, "2025-04-01", "가"), (900000, "2025-05-01", "나")))
    assert html.index(">가&nbsp;↗") < html.index(">나&nbsp;↗")
    assert html.count('target="_blank"') == rb.SUPPLIERS_SHOWN and 'href="https://app/?q=가&amp;exact=1"' in html
    assert "1,000,000<br>~ 1,200,000원" in html and "<td>900,000원<small>3건 중 1건의 단가</small></td>" in html  # 납품 3건 가운데 1건만 가격 계산에 썼다
    assert "납품 건수보다 단가 건수가 적은 것은 1대 가격이 아니거나 단위가 다르거나 계산한 단가인 거래를 뺐기 때문입니다" in html
    assert "<td>—</td>" in html  # 가격 계산에 쓴 거래가 없는 업체
    assert '<a href="#rl-trades" data-tab="납품업체">전체 6곳 보기</a>' in html


def test_supplier_price_is_found_when_spaces_differ() -> None:
    html = _suppliers([{"공급업체": "주식회사  가나", "직접거래건수": 1}], _priced((1000000, "2025-03-01", "주식회사 가나")))
    assert "<td>1,000,000원</td>" in html and "단가 —" not in html
    assert "납품 건수보다 단가 건수가 적은 것은" not in html


def test_suppliers_section_says_so_without_data() -> None:
    html = _suppliers([])
    assert "납품업체 자료가 없습니다" in html and "<table" not in html


# ── 답 구역 ③: 비슷한 모델 ──


def _names(market, **kw):
    own, others = rb.similar_models(market, **{"searched_model": "M40", "main_unit": "대", **kw})
    return (own.median if own else None), [model.model_name for model in others]


def _models(market, *, pending=False, **kw):
    return rb.models_section_html(
        market, pending=pending, **{"searched_model": "M40", "main_unit": "대", "url": lambda n: f"https://app/?q={n}", **kw}
    )


def test_models_section_is_honest_when_the_market_is_missing() -> None:
    assert "불러오는 중" in _models(None, pending=True)
    assert "시장 자료가 없습니다" in _models(None)
    assert "가격이 있는 다른 모델이 없습니다" in _models(_real_market(("M40", "", 4400000, 9)))


def test_models_are_linked_most_traded_first_against_this_product() -> None:
    market = _real_market(
        ("M40", "", 4000000, 9), ("IP-3010", "가사", 3000000, 8), ("VP-700", "", 5000000, 7),
        ("무가격", "", 1000000, 10, "개"),  # 거래가 가장 많지만 시장 기준 단위(대)의 가격이 없다
    )
    html = _models(market)
    assert html.index("M40") < html.index("IP-3010") < html.index("VP-700") and "무가격" not in html
    assert 'href="https://app/?q=IP-3010" target="_blank"' in html and "?q=M40" not in html
    assert "이 제품보다 −25%" in html and "이 제품보다 +25%" in html
    assert "사양은 비교하지 않았습니다" in html and "제조사 미기재" in html


def test_a_model_with_only_unknown_units_still_has_its_price() -> None:
    html = _models(_real_market(("M40", "", 4000000, 3, ""), ("IP-3010", "", 3000000, 3, "")), main_unit=None)
    assert "3,000,000원" in html


def test_this_products_row_shows_the_same_market_price_as_the_top() -> None:
    html = _models(_real_market(("M40", "", 4000000, 9), ("IP-3010", "", 3000000, 8)), price=D(6000000))
    assert "<b>6,000,000원</b>" in html and "4,000,000" not in html and "9건" not in html
    assert "이 제품보다 −50%" in html
    counted = _models(_real_market(("M40", "", 4000000, 9), ("IP-3010", "", 3000000, 8)), price=D(6000000), own_count=12)
    assert "<td>12건</td>" in counted and "<td>9건</td>" not in counted


def test_models_near_zero_percent_difference_says_almost_equal() -> None:
    market = _real_market(
        ("M40", "", 4000000, 9),
        ("UpTiny", "", 4010000, 8),
        ("DownTiny", "", 3990000, 7),
        ("Higher", "", 4060000, 6),
    )
    html = _models(market, price=D(4000000))
    assert html.count("<small>이 제품과 거의 같음</small>") == 2
    assert "+0%" not in html and "−0%" not in html
    assert "<small>이 제품보다 +2%</small>" in html


def test_models_section_shows_no_percent_without_this_product() -> None:
    html = _models(_real_market(("Peer1", "", 1500000, 2)))
    assert "Peer1" in html and "이 제품보다" not in html


def test_this_product_is_found_even_below_the_fiftieth_trade_rank() -> None:
    specs = [(f"X{i}", "", 1000000 + i, 2) for i in range(50)] + [("M40", "", 4000000, 1)]
    own, others = _names(_real_market(*specs))
    assert own == D(4000000) and len(others) == 50


def test_models_section_folds_the_rest_and_lists_every_model() -> None:
    specs = [("M40", "", 4000000, 9)] + [(f"X{i}", "", 1000000 + i, 2) for i in range(7)]
    html = _models(_real_market(*specs))
    shown, rest = html.split("<summary>나머지 2개 보기</summary>")
    assert shown.count('target="_blank"') == rb.MODELS_SHOWN and rest.count('target="_blank"') == 2
    few = _models(_real_market(*specs[:6]))
    assert "<details>" not in few


def test_models_stay_on_this_products_side_when_a_category_mixes_two_tiers(monkeypatch) -> None:
    from purchase_price.services import category_market as cm

    market = _real_market(("M40", "", 9000000, 2), ("고가", "", 8000000, 2), ("보급", "", 900000, 9))
    ranked = cm.top_models(market, by="trades", limit=9)
    tier = SimpleNamespace(
        models=tuple(m for m in ranked if m.model_name != "보급"),
        has_model=lambda name: name in {"M40", "고가"},
    )
    monkeypatch.setattr(cm, "upper_tier", lambda _market: tier)
    assert _names(market)[1] == ["고가"]
    assert _names(market, searched_model="보급")[1] == []


def test_an_unknown_spelling_goes_to_the_tier_nearest_its_price() -> None:
    base = _real_market(("보급A", "", 1500000, 9), ("보급B", "", 1600000, 5))
    high = tuple(ClassifiedTrade(_trade("고가", "", 15000000, n).trade, KIND_PRICE_GAP) for n in range(4))
    level = PriceLevel("대", 14, D(1500000), D(1500000), D(1600000))
    market = dataclasses.replace(base, trades=base.trades + high, level=level)
    assert _names(market, searched_model="다른표기", price=D(14000000))[1] == ["고가"]
    assert _names(market, searched_model="다른표기", price=D(1400000))[1] == ["보급A", "보급B"]


_MAKERS = (("M40", "OtherMaker", 5000000, 4), ("M40", "OwnMaker", 2000000, 1), ("Peer", "", 3000000, 2))


def test_same_name_rows_are_told_apart_by_the_screen_maker() -> None:
    market = _real_market(*_MAKERS)
    assert _names(market, maker="(주)OwnMaker") == (D(2000000), ["Peer"])
    assert "이 제품보다 +50%" in _models(market, maker="OwnMaker")
    for maker in ("", "미확인", "ThirdMaker"):
        assert _names(market, maker=maker) == (None, ["Peer"])


def test_a_single_same_name_row_of_another_maker_is_not_this_product() -> None:
    market = _real_market(("M40", "OtherMaker", 5000000, 4), ("Peer", "", 3000000, 2))
    assert _names(market, maker="OwnMaker") == (None, ["Peer"])
    # 제조사를 모르면 하나뿐인 같은 이름 행이 이 제품이다.
    assert _names(market) == (D(5000000), ["Peer"])


# ── 거래 내역 탭 맨 위 건수 한 줄 (C안 PR 2b) ──


def _summary(**kw: object) -> SimpleNamespace:
    base = {
        "confirmed_count": 10,
        "priced_count": 10,
        "entry_error_count": 0,
        "other_unit_count": 0,
        "other_units": (),
        "calculated_price_count": 0,
        "main_unit": "대",
    }
    base.update(kw)
    ns = SimpleNamespace(**base)
    ns.excluded_count = ns.confirmed_count - ns.priced_count
    return ns


def test_trade_count_line_without_any_term_says_all_were_used() -> None:
    assert rb.trade_count_line(_summary()) == "전체 10건 모두 가격 계산에 썼습니다"


def test_trade_count_line_one_term_and_three_terms_are_an_equation() -> None:
    one = rb.trade_count_line(_summary(priced_count=8, entry_error_count=2))
    assert one == "전체 10건 − 1대 가격 아님 2건 = 가격 계산에 쓴 거래 8건"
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
        "전체 20건 − 1대 가격 아님 2건 − 단위가 다른 4건(set·식) − 계산 단가 2건 = 가격 계산에 쓴 거래 12건"
    )


def test_trade_count_line_says_when_a_trade_without_a_unit_was_counted() -> None:
    trades = [SimpleNamespace(unit="대"), SimpleNamespace(unit=""), SimpleNamespace(unit="미확인")]
    line = rb.trade_count_line(_summary(confirmed_count=3, priced_count=3, priced_trades=trades))
    assert line == "전체 3건 모두 가격 계산에 썼습니다 (단위가 안 적힌 2건은 1대로 봄)"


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


def test_reference_spy_answers_and_optional_bids() -> None:
    items = rb.reference_spy_items(median=Decimal("1230000"), models=12, safety="관련 안전정보", bids=3)
    assert [(i.name, i.value) for i in items] == [
        ("이 모델 거래", "0건"), ("참고 시세(다른 모델)", "1,230,000원"),
        ("다른 모델", "12개"), ("입찰 기록", "3건"), ("안전·회수", "관련 안전정보")]
    assert [i.anchor for i in items] == ["cm-model-trades", "cm-reference-price", "cm-reference-models",
                                         "cm-reference-awards", "cm-reference-safety"]
    empty = rb.reference_spy_items(median=None, models=0, safety="확인 전")
    assert len(empty) == 4 and empty[1].value == "없음"


def test_market_price_keeps_facts_in_closed_details_and_plot_visible_and_nests_bulk():
    from html.parser import HTMLParser

    from purchase_price.services.price_metrics import summarize_same_model
    class VisibleText(HTMLParser):
        def __init__(self):
            super().__init__()
            self.depth = 0
            self.outside = []
            self.bulk_depth = None
            self.opens = []
        def handle_starttag(self, tag, attrs):
            if tag == 'details':
                self.depth += 1
                self.opens.append(dict(attrs))
        def handle_endtag(self, tag):
            if tag == 'details':
                self.depth -= 1
        def handle_data(self, text):
            if self.depth == 0:
                self.outside.append(text)
            if '대량 구매' in text:
                self.bulk_depth = self.depth
    base = [dataclasses.replace(t, unit='대', quantity=D(q)) for t, q in zip(TRADES, (49, 50, 1000))]
    summary = summarize_same_model(base)
    html = rb.price_section_html(summary, unit_label='1대당 ', period_label='최근 3년', count_note='전체 기준',
                                 quote=None, verdict_ok=False, url=lambda _: None)
    parser = VisibleText()
    parser.feed(html)
    outside = ''.join(parser.outside)
    assert '시장단가' in outside and '1,100,000원' in outside and '1대당 · 최근 3년 거래 3건' in outside
    assert all(word not in outside for word in ('최저', '최고', '전체 기준', '계산에 쓴 거래', '최근 거래'))
    assert '최저' in html and '최고' in html and 'pc-pt' in html
    assert html.index('class="pc-chart"') < html.index('<details><summary>자세히 보기')
    assert '거래를 싼 순서로 세웠을 때 한가운데 값입니다' in outside
    assert parser.bulk_depth == 2 and all('open' not in attrs for attrs in parser.opens)
    assert '대량 구매 2건 (50대 이상)' in html and '1,000대' in html
    assert '&lt;기관&gt;' in html and '<기관>' not in html
    summary = summarize_same_model([dataclasses.replace(t, quantity=D(49)) for t in base])
    html = rb.price_section_html(summary, unit_label='1대당', period_label='최근 3년', count_note='',
                                 quote=None, verdict_ok=False, url=lambda _: None)
    assert '대량 구매' not in html


def test_bulk_table_recent_twenty_other_units_and_overflow():
    from purchase_price.services.price_metrics import summarize_same_model
    trades = [dataclasses.replace(TRADES[0], record_id=str(i), unit='<set>', quantity=D(50),
                                  trade_date=f'2026-01-{i+1:02}') for i in range(22)]
    html = rb.price_section_html(summarize_same_model(trades), unit_label='1 <set>당', period_label='전체',
                                 count_note='', quote=None, verdict_ok=False, url=lambda _: None)
    bulk = html[html.index('<summary>대량 구매'):]
    assert '50&lt;set&gt; 이상' in bulk and '<set>' not in html
    assert bulk.count('<tr>') == 21  # header + latest 20
    assert bulk.index('2026-01-22') < bulk.index('2026-01-03')
    assert '2026-01-02' not in bulk and '나머지 2건은 Excel에 있습니다.' in bulk


def test_market_price_small_sample_and_judge_hides_evidence_without_quote():
    from purchase_price.services.price_metrics import summarize_same_model
    summary = summarize_same_model(TRADES[:1])
    html = rb.market_price_html(summary, unit_label='1대당', period_label='최근 5년')
    assert '1,000,000원' in html and '1대당 · 최근 5년 거래 1건 · 거래가 적어 참고만 하세요' in html
    args = dict(headline_html='판정', verdict_made=True, median=D(1100000), status_html='근거 수준 높음')
    html = rb.judge_html(quote_entered=False, **args)
    assert '근거 수준' not in html and '실제 거래' not in html and '판정 기준' not in html
    assert '견적 단가를 넣으면 시장단가 1,100,000원과 비교해 드립니다.' in html
    html = rb.judge_html(quote_entered=True, **args)
    assert '근거 수준 높음' in html and '시장단가 ±20%' in html and '실제 거래' not in html
