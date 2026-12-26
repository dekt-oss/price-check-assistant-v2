from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from purchase_price.services import purchase_notices as hp
from purchase_price.ui import equipment_radar as view


def _notice(**kw):
    base = {"kind": "bid", "notice_no": "N1", "category": "equipment", "institution": "가나병원", "posted": "2026-12-01",
            "title": "인공호흡기 2대 구매", "detail_name": "인공호흡기", "budget": 100_000_000, "estimate": None,
            "award_amount": None, "winner": None, "deadline": None, "spec_urls": '["https://www.g2b.go.kr/a"]',
            "quantity": "2", "unit": "대", "url": "https://www.g2b.go.kr/n", "notice_kind": "등록공고", "award_lots": None}
    return {**base, **kw}


def _award(no="N1", amount=90_000_000, **kw):
    return _notice(**{"kind": "award", "notice_no": no, "detail_name": None, "award_amount": amount, "award_lots": 1,
                      "winner": "A상사", "posted": "2026-12-10", "quantity": None, "unit": None, "url": None, "spec_urls": "[]", **kw})


def _rows(*raw):
    return hp.purchases(raw, [])


def test_hospitals_of_every_kind_are_kept_and_others_are_not() -> None:
    for name in ["서울대학교병원", "충청북도충주의료원", "(의료）길의료재단", "국립암센터", "한국원자력의학원", "보건복지부 국립재활원", "제주춘강의원"]:
        assert hp.is_hospital(name), name
    for name in ["경상남도", "충북대학교", "전남대학교 동물병원", "연세대학교의료원 산학협력단", "서울특별시공공보건의료재단", "대전광역시 보건환경연구원"]:
        assert not hp.is_hospital(name), name


def test_a_notice_and_its_award_become_one_row_and_prespec_and_cancelled_are_left_out() -> None:
    rows = _rows(_notice(), _award(), _notice(notice_no="N2", kind="prespec"), _notice(notice_no="N3", notice_kind="취소공고"),
                 _notice(notice_no="N4", institution="경상남도"))
    assert [r["notice_no"] for r in rows] == ["N1"]
    assert rows[0]["awarded"] and rows[0]["winner"] == "A상사" and rows[0]["unit_award"] == 45_000_000
    assert rows[0]["detail_name"] == "인공호흡기" and rows[0]["url"] and rows[0]["spec_url"]


def test_the_daily_university_rows_add_notices_but_never_replace_the_ones_with_a_quantity() -> None:
    bare = {k: v for k, v in _notice().items() if k not in {"quantity", "unit", "url", "notice_kind", "award_lots"}}
    rows = hp.purchases([_notice()], [bare, {**bare, "notice_no": "N9", "posted": "2026-12-20", "title": "초음파"}])
    assert [(r["notice_no"], r["quantity"]) for r in rows] == [("N9", None), ("N1", "2")]


def test_unit_award_only_for_one_kind_of_equipment_bought_by_count() -> None:
    def unit(award=None, **kw):
        return _rows(_notice(**kw), _award(**(award or {})))[0]["unit_award"]

    assert unit() == 45_000_000 and unit(unit="SET") == 45_000_000
    for bad in [{"unit": "식"}, {"quantity": None}, {"quantity": "0"}, {"category": "supply"}, {"title": "인공호흡기 외 3종"},
                {"title": "인공호흡기 단가계약"}, {"title": "취약지 응급의료기관 장비지원 사업"},
                {"title": "2026년 취약지응급의료기관장비지원"}, {"title": "인공호흡기 109 set 구매", "quantity": "1"}, {"title": "환자감시장치 및 인공호흡기"}]:
        assert unit(**bad) is None, bad
    assert unit(award={"award_lots": 2}) is None and unit(award={"amount": None}) is None


def test_items_count_purchases_and_average_needs_three_awards() -> None:
    raw = []
    for n, amount in enumerate([20_000_000, 40_000_000, 90_000_000]):
        raw += [_notice(notice_no=f"V{n}", quantity="1", title="인공호흡기 구매"), _award(f"V{n}", amount)]
    raw += [_notice(notice_no="B1", title="침대", detail_name="전동침대", quantity="1"), _award("B1")]
    vent, bed = hp.by_item(_rows(*raw))
    assert (vent["name"], vent["notices"], vent["priced"], vent["average"], vent["low"], vent["high"]) == (
        "인공호흡기", 3, 3, 50_000_000, 20_000_000, 90_000_000)
    assert bed["priced"] == 1 and bed["average"] is None  # 1건으로 평균이라 하지 않는다


def test_a_reposted_notice_is_one_purchase_even_under_a_new_number() -> None:
    """2026: 395 of 2,998 equipment notices say 재공고 in the title but are registered as 등록공고."""

    rows = _rows(_notice(notice_no="A", posted="2026-11-12"), _notice(notice_no="B", posted="2026-11-24", title="인공호흡기 2대 구매 (긴급)"),
                 _notice(notice_no="C", posted="2026-12-23", title="[2차 재공고] 인공호흡기 2대 구매"),
                 _notice(notice_no="D", posted="2026-06-01"),  # 120일보다 오래됨: 다른 구매
                 _notice(notice_no="E", posted="2026-12-01", institution="다라병원"))
    assert [r["notice_no"] for r in rows] == ["C", "E", "D"]
    bought = _rows(_notice(notice_no="A", posted="2026-11-12"), _award("A"), _notice(notice_no="B", posted="2026-12-01"))
    assert [r["notice_no"] for r in bought] == ["B", "A"]  # 낙찰된 뒤 같은 이름은 새 구매


def test_filters_by_category_award_period_and_text_with_or_without_spaces() -> None:
    rows = _rows(_notice(), _award(), _notice(notice_no="N2", category="supply", title="마스크"), _notice(notice_no="N3", posted="2026-01-01"),
                 _notice(notice_no="N4", title="이동형 초음파 1대", detail_name="초음파영상진단장치", institution="다라 의료원"))

    def nos(**kw):
        return {r["notice_no"] for r in view.filter_rows(rows, categories=["equipment"], **kw)}

    assert nos() == {"N1", "N3", "N4"} and nos(awarded_only=True) == {"N1"} and nos(since=date(2026, 11, 1)) == {"N1", "N4"}
    assert nos(text="초음파 영상") == {"N4"} and nos(text="다라의료원") == {"N4"} and nos(institutions=["가나병원"]) == {"N1", "N3"}


def test_board_shows_most_bought_average_price_and_recent_hospitals_and_escapes() -> None:
    raw = [_notice(notice_no="X", detail_name="<b>x</b>", institution="<i>병원</i>", url="javascript:alert(1)", posted="2026-11-01"),
           _award("X", 5_000_000, posted="2026-12-20")]
    for n in range(3):
        raw += [_notice(notice_no=f"V{n}", quantity="1", title="인공호흡기"), _award(f"V{n}", 159_992_558)]
    rows = _rows(*raw)
    first, second, third = view.purchase_board_cells(rows, hp.by_item(rows))
    assert first.big == "3건" and first.big_note == "인공호흡기"
    assert second.big == "1.6억원" and second.big_note == "인공호흡기" and "참고값" in second.note
    assert third.big == "2026-12-20" and "&lt;i&gt;병원" in third.body_html and "javascript:" not in third.body_html and "500만원" in third.body_html
    assert "<b>x</b>" not in first.body_html + third.body_html
    assert [c.big for c in view.purchase_board_cells([], [])] == ["—", "—", "—"]


def test_short_won_never_shows_ten_thousand_man() -> None:
    assert view.short_won(99_960_000) == "1.0억원" and view.short_won(99_940_000) == "9,994만원" and view.short_won(2_550_815) == "255만원"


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
    return [{"posted": d} for d in days]


def test_period_options_are_all_then_years_then_quarters_newest_first_only_with_data() -> None:
    options = view.period_options(_dated("2026-02-01", "2026-12-31", "2025-07-01", None, "미확인"))
    assert [view.period_label(o) for o in options] == ["전체", "2026년", "2025년", "2026년 4분기", "2026년 1분기", "2025년 3분기"]


def test_period_range_uses_calendar_quarters_and_filter_applies_both_ends() -> None:
    assert view.period_range(("quarter", 2026, 1)) == (date(2026, 1, 1), date(2026, 3, 31))
    assert view.period_range(("quarter", 2026, 4)) == (date(2026, 10, 1), date(2026, 12, 31))
    assert view.period_range(("year", 2025)) == (date(2025, 1, 1), date(2025, 12, 31))
    assert view.period_range(view.PERIOD_ALL) == (None, None)
    rows = _rows(*(_notice(notice_no=str(n), posted=d, title=f"구매{n}") for n, d in enumerate(["2026-03-31", "2026-04-01", "2026-06-30", "2026-07-01", None, "깨진값"])))
    since, until = view.period_range(("quarter", 2026, 2))
    assert [r["posted"] for r in view.filter_rows(rows, categories=["equipment"], since=since, until=until)] == ["2026-06-30", "2026-04-01"]
    assert len(view.filter_rows(rows, categories=["equipment"])) == 6  # 전체일 때만 날짜 없는 행도 남는다


def test_default_period_is_this_year_else_latest_year_else_all() -> None:
    options = view.period_options(_dated("2026-05-01", "2025-05-01"))
    assert view.default_period(options, date(2026, 1, 2)) == ("year", 2026)
    assert view.default_period(options, date(2027, 1, 2)) == ("year", 2026)  # 묵은 스냅샷
    assert view.default_period(view.period_options(_dated(None)), date(2026, 1, 2)) == view.PERIOD_ALL


def _page(monkeypatch, tmp_path, history, radar_rows):
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    from purchase_price.services import equipment_radar as radar
    from purchase_price.services import equipment_trends as trends
    from purchase_price.ui import award_history

    def give(value):
        def call(*_a):
            if isinstance(value, Exception):
                raise value
            return value
        return call

    monkeypatch.setattr(award_history, "snapshot_path", lambda: "x")
    monkeypatch.setattr(hp, "read_history", give(history))
    monkeypatch.setattr(radar, "download_current", lambda *_: (tmp_path / "x.sqlite", {}))
    monkeypatch.setattr(radar, "read_sqlite", lambda _p: (radar_rows, {"data_as_of": "2026-12-24"}))
    monkeypatch.setattr(trends, "download_current", lambda *_: None)
    st.cache_data.clear()
    st.cache_resource.clear()
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "pages" / "22_주요장비_Radar.py"), default_timeout=30).run()
    st.cache_data.clear()
    st.cache_resource.clear()
    assert not app.exception
    return app


def test_page_shows_every_hospital_and_the_average_and_no_prespec(monkeypatch, tmp_path) -> None:
    today = datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()
    history = []
    for n in range(3):
        history += [_notice(notice_no=f"V{n}", posted=today, institution="충청북도충주의료원"), _award(f"V{n}", posted=today)]
    app = _page(monkeypatch, tmp_path, history, [_notice(notice_no="P", kind="prespec", posted=today, deadline=today),
                                                 _notice(notice_no="Z", posted=today, title="낙찰 전 공고")])
    feed = app.tabs[0]
    board = next(m.value for m in feed.markdown if "pc-board" in m.value)
    assert "4,500만원" in board and "충청북도충주의료원" in board and "예산의 몇" not in board
    assert "사전규격" not in " ".join(str(x.value) for x in [*app.markdown, *app.caption])
    items, listing = (d.value for d in feed.dataframe)
    assert list(items["1대 평균(원)"]) == [45_000_000] and list(listing["1대당(원)"])[:3] == [45_000_000] * 3 and list(listing["구매 건"])[3] == "낙찰 전 공고"


def test_page_still_works_when_the_nationwide_data_cannot_be_read(monkeypatch, tmp_path) -> None:
    today = datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()
    app = _page(monkeypatch, tmp_path, OSError("down"), [])  # 둘 다 비면 표 없이 안내만
    assert app.warning and not app.tabs[0].dataframe
    app = _page(monkeypatch, tmp_path, OSError("down"), [_notice(posted=today, institution="서울대학교병원")])
    assert "전국 병원 자료(OSError)" in app.warning[0].value and len(app.tabs[0].dataframe[1].value) == 1
