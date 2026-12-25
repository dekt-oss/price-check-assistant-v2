import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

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


def _award(detail, amount=None, notice="X", **kw):
    return _row(kind="award", detail_name=detail, award_amount=amount, notice_no=notice, **kw)


def test_feed_board_first_cell_counts_details_by_count_then_name_top_four_and_skips_blank() -> None:
    awards = [_award(n) for n in ["초음파", "초음파", "초음파", "MRI", "MRI", "CT", "엑스선", "내시경", "혈압계"]] + [_award("")]
    first = view.feed_board_cells(awards, [], [])[0]
    assert first.question == "무엇이 많이 낙찰되나" and first.big == "초음파 3건" and first.big_note == ""
    ranked = re.findall(r"<span>([^<]*)</span><i[^>]*></i><b>([^<]*)</b>", first.body_html)  # 나타나는 순서대로
    assert ranked == [("초음파", "3건"), ("MRI", "2건"), ("CT", "1건"), ("내시경", "1건")]  # 동점(1건)은 이름순: CT, 내시경 → 엑스선·혈압계는 4개 제한으로 빠짐
    assert "엑스선" not in first.body_html and "혈압계" not in first.body_html
    assert "이 조건의 낙찰 10건" in first.note and "세부품명 없는 낙찰 1건 제외" in first.note
    widths = re.findall(r"width:([\d.]+)%", first.body_html)
    assert widths == ["100.0", "66.7", "33.3", "33.3"]


def test_feed_board_long_name_keeps_big_text_to_count_and_all_big_text_is_short() -> None:
    first = view.feed_board_cells([_award("초고주파 수술기 및 부속품")] * 2, [], [])[0]
    assert first.big == "2건" and first.big_note == "초고주파 수술기 및 부속품" and "초고주파 수술기 및 부속품" in first.body_html
    cells = view.feed_board_cells([_award("MRI")], [("MRI", 0.953)], [_row(kind="prespec")])
    assert all(len(c.big) <= view.BIG_MAX for c in cells)


def test_feed_board_without_awards_shows_dash_not_numbers() -> None:
    first, second, third = view.feed_board_cells([], [], [])
    assert first.big == "—" and first.note == "이 조건의 낙찰이 없습니다" and first.body_html == ""
    assert second.big == "—" and third.big == "0건"
    only_blank = view.feed_board_cells([_award("")], [], [])[0]
    assert only_blank.big == "—" and "세부품명 없는 낙찰 1건 제외" in only_blank.note


def test_feed_board_second_cell_is_the_median_ratio_or_dash() -> None:
    awards = [_award("A")] * 3
    second = view.feed_board_cells(awards, [("A", 0.9), ("A", 0.95), ("B", 1.0)], [])[1]
    assert second.big == "95.0%" and second.big_note == "3건의 가운데 값" and "나라장터 낙찰률" in second.note
    none = view.feed_board_cells(awards, [], [])[1]
    assert none.big == "—" and "배정예산과 이어지는 공고가 없습니다" in none.note


def test_feed_board_third_cell_counts_soon_with_earliest_deadline() -> None:
    soon = [_row(kind="prespec", deadline="2026-12-06"), _row(kind="prespec", deadline="2026-12-08")]
    third = view.feed_board_cells([], [], soon)[2]
    assert third.big == "2건" and third.big_note == "7일 안에 의견 마감" and "2026-12-06" in third.note and "화면 아래" in third.note


def test_feed_board_html_escapes_text_from_the_data() -> None:
    from purchase_price.ui import theme

    html = theme.board_html(view.feed_board_cells([_award("<script>x</script>")], [], []))
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_feed_tab_puts_answer_board_first_and_deadline_table_last(monkeypatch, tmp_path) -> None:
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    from purchase_price.services import equipment_radar as radar
    from purchase_price.services import equipment_trends as trends

    soon_day = datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()
    rows = [
        _row(notice_no="N1", budget=100_000_000, posted=soon_day),
        _row(notice_no="N1", kind="award", award_amount=90_000_000, winner="A", posted=soon_day),
        _row(notice_no="P1", kind="prespec", deadline=soon_day, posted=soon_day),
    ]
    monkeypatch.setattr(radar, "download_current", lambda *_: (tmp_path / "x.sqlite", {}))
    monkeypatch.setattr(radar, "read_sqlite", lambda _p: (rows, {"data_as_of": "2026-12-24"}))
    monkeypatch.setattr(trends, "download_current", lambda *_: None)
    st.cache_data.clear()
    page = __import__("pathlib").Path(__file__).resolve().parents[1] / "pages" / "22_주요장비_Radar.py"
    app = AppTest.from_file(str(page), default_timeout=30).run()
    assert not app.exception
    feed = app.tabs[0]
    order = []
    for child in (feed.children[i] for i in sorted(feed.children)):
        kind = type(child).__name__
        if kind == "Markdown" and "pc-board" in child.value:
            order.append("board")
        elif kind == "Block" and any("pc-board" in str(getattr(c, "value", "")) for c in child.children.values()):
            order.append("board")
        elif kind == "Block" and any(c.type == "column" for c in child.children.values()):
            order.append("filters")
        elif kind == "Dataframe":
            order.append("table")
        elif kind == "Expander":
            order.append("ratio")
        elif kind == "Block" and any(type(c).__name__ == "Dataframe" for c in child.children.values()):
            order.append("soon")
    assert order == ["board", "filters", "table", "ratio", "soon"]
    board = next(m.value for m in feed.markdown if "pc-board" in m.value)
    assert "90.0%" in board and "1건" in board
    st.cache_data.clear()


def test_awards_without_a_detail_name_take_it_from_the_bid_with_the_same_notice_number() -> None:
    rows = [_row(notice_no="N1", detail_name="MRI"), _row(notice_no="N2", detail_name="CT")]
    awards = [
        _row(notice_no="N1", kind="award", detail_name=None),
        _row(notice_no="N2", kind="award", detail_name="초음파"),  # 이미 있으면 그대로
        _row(notice_no="N9", kind="award", detail_name=""),  # 이어지는 공고가 없으면 비워 둔다
    ]
    assert [a["detail_name"] for a in view.with_bid_detail_names(awards, rows)] == ["MRI", "초음파", None]
    assert view.feed_board_cells(view.with_bid_detail_names(awards[:1], rows), [], [])[0].big == "MRI 1건"
