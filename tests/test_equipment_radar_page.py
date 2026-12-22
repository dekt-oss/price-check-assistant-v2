from datetime import date

from purchase_price.ui import equipment_radar as view


def _row(**kw):
    base = {"kind": "bid", "category": "equipment", "institution": "서울대학교병원", "posted": "2026-12-01",
            "title": "[의료기기] VENTILATOR 1SET", "detail_name": "인공호흡기", "budget": None, "estimate": 50_000_000,
            "award_amount": None, "winner": None, "deadline": "2026-12-10", "spec_urls": '["https://www.g2b.go.kr/a"]'}
    return {**base, **kw}


def test_default_filter_shows_equipment_only_and_respects_period_and_text() -> None:
    rows = [_row(), _row(category="supply", title="의약품 단가계약"), _row(posted="2026-01-01"), _row(title="초음파 1대")]
    shown = view.filter_rows(rows, categories=["equipment"], kinds=list(view.KIND_LABELS), since=date(2026, 11, 1))
    assert len(shown) == 2
    assert view.filter_rows(rows, categories=["equipment"], kinds=["bid"], text="초음파") == [rows[3]]


def test_table_labels_amount_kind_and_spec_link() -> None:
    row = view.table_rows([_row()])[0]
    assert row["금액"] == "추정가격 50,000,000원" and row["단계"] == "입찰공고" and row["규격서"] == "https://www.g2b.go.kr/a"
    assert view.table_rows([_row(estimate=None, spec_urls="[]")])[0]["금액"] == "금액 미기재"
    assert view.table_rows([_row(award_amount=40_000_000, winner="A")])[0]["금액"] == "낙찰총액 40,000,000원"


def test_closing_soon_lists_prespecs_within_a_week() -> None:
    rows = [_row(kind="prespec", deadline="2026-12-06"), _row(kind="prespec", deadline="2026-12-30"), _row(deadline="2026-12-05")]
    assert [r["deadline"] for r in view.closing_soon(rows, today=date(2026, 12, 4))] == ["2026-12-06"]


def test_switch_off_hides_the_radar(monkeypatch) -> None:
    monkeypatch.setenv("PRICE_CHECK_EQUIPMENT_RADAR", "0")
    assert not view.enabled()
    monkeypatch.delenv("PRICE_CHECK_EQUIPMENT_RADAR")
    assert view.enabled()


def test_price_links_encode_the_model_and_skip_unknown_models(monkeypatch) -> None:
    monkeypatch.setenv("PUBLIC_APP_URL", "https://example.test/")
    rows = view.with_price_links([{"모델": "A+B & C/D #1", "2025년": 1}, {"모델": "모델명 미기재", "2025년": 2}])
    assert rows[0]["가격 조사"] == "https://example.test/?q=A%2BB%20%26%20C%2FD%20%231"
    assert rows[1]["가격 조사"] is None and rows[1]["2025년"] == 2


def test_trend_caption_says_company_may_differ_from_overseas_maker() -> None:
    assert "허가업체(수입사·제조사)" in view.trend_caption({}) and "해외 제조사와 다를 수 있습니다" in view.trend_caption({})


def _dated(*days):
    return [_row(posted=d) for d in days]


def test_period_options_are_all_then_years_then_quarters_newest_first_only_with_data() -> None:
    options = view.period_options(_dated("2026-02-01", "2026-12-31", "2025-07-01", None, "미확인"))
    assert [view.period_label(o) for o in options] == ["전체", "2026년", "2025년", "2026년 4분기", "2026년 1분기", "2025년 3분기"]


def test_period_range_uses_calendar_quarters_and_filter_applies_both_ends() -> None:
    assert view.period_range(("quarter", 2026, 1)) == (date(2026, 1, 1), date(2026, 3, 31))
    assert view.period_range(("quarter", 2026, 4)) == (date(2026, 10, 1), date(2026, 12, 31))
    assert view.period_range(("year", 2025)) == (date(2025, 1, 1), date(2025, 12, 31))
    assert view.period_range(view.PERIOD_ALL) == (None, None)
    rows = _dated("2026-03-31", "2026-04-01", "2026-06-30", "2026-07-01", "2025-06-30", None, "깨진값")
    since, until = view.period_range(("quarter", 2026, 2))
    shown = view.filter_rows(rows, categories=["equipment"], kinds=["bid"], since=since, until=until)
    assert [r["posted"] for r in shown] == ["2026-04-01", "2026-06-30"]
    everything = view.filter_rows(rows, categories=["equipment"], kinds=["bid"])
    assert len(everything) == len(rows)  # 전체일 때만 날짜 없는 행도 남는다


def test_default_period_is_this_year_else_latest_year_else_all() -> None:
    options = view.period_options(_dated("2026-05-01", "2025-05-01"))
    assert view.default_period(options, date(2026, 1, 2)) == ("year", 2026)
    assert view.default_period(options, date(2027, 1, 2)) == ("year", 2026)  # 묵은 스냅샷
    assert view.default_period(view.period_options(_dated(None)), date(2026, 1, 2)) == view.PERIOD_ALL


def test_award_budget_ratio_joins_bid_budget_by_notice_and_flags_small_groups() -> None:
    rows = [
        _row(notice_no="N1", budget=100_000_000),
        _row(notice_no="N1", kind="award", detail_name="", award_amount=95_000_000),
        _row(notice_no="N2", budget=None),
        _row(notice_no="N2", kind="award", detail_name="", award_amount=50_000_000),  # 예산 없음: 빠짐
        _row(notice_no="N3", kind="award", detail_name="", award_amount=10_000_000),  # 입찰공고 없음: 빠짐
    ]
    pairs = view.award_budget_ratios([r for r in rows if r["kind"] == "award"], rows)
    assert pairs == [("인공호흡기", 0.95)]
    table = view.award_budget_table(pairs + [("초음파", 0.9)] * 5)
    assert [(r["세부품명"], r["건수"], r["예산 대비 낙찰액(가운데 값, %)"], r["참고"]) for r in table] == [
        ("초음파", 5, 90.0, ""),
        ("인공호흡기", 1, 95.0, "참고용(건수 적음)"),
    ]
