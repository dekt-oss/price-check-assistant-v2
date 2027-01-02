from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from purchase_price.services import purchase_deliveries as pd_svc
from purchase_price.services import purchase_notices as hp
from purchase_price.ui import equipment_radar as view


def _notice(**kw):
    base = {
        "kind": "bid",
        "notice_no": "N1",
        "category": "equipment",
        "institution": "가나병원",
        "posted": "2026-12-01",
        "title": "인공호흡기 2대 구매",
        "detail_name": "인공호흡기",
        "budget": 100_000_000,
        "estimate": None,
        "award_amount": None,
        "winner": None,
        "deadline": None,
        "spec_urls": '["https://www.g2b.go.kr/a"]',
        "quantity": "2",
        "unit": "대",
        "url": "https://www.g2b.go.kr/n",
        "notice_kind": "등록공고",
        "award_lots": None,
    }
    return {**base, **kw}


def _award(no="N1", amount=90_000_000, **kw):
    return _notice(
        **{
            "kind": "award",
            "notice_no": no,
            "detail_name": None,
            "award_amount": amount,
            "award_lots": 1,
            "winner": "A상사",
            "posted": "2026-12-10",
            "quantity": None,
            "unit": None,
            "url": None,
            "spec_urls": "[]",
            **kw,
        }
    )


def _delivery(**kw):
    base = {
        "date": "2026-12-15",
        "institution": "서울대학교병원",
        "product_class": "인공호흡기",
        "manufacturer": "Drager",
        "model_name": "EVITA V800",
        "unit_price": 52_000_000,
        "quantity": 2,
        "unit": "대",
        "supplier": "메디컬상사",
        "business_name": "중환자실 인공호흡기 구매",
        "delivery_request_number": "D-1",
        "product_sequence": "1",
        "change_order_number": 0,
        "detail_code": "4227220201",
    }
    return {**base, **kw}


def _rows(*raw):
    return hp.purchases(raw, [])


def test_hospitals_of_every_kind_are_kept_and_others_are_not() -> None:
    for name in [
        "서울대학교병원",
        "충청북도충주의료원",
        "(의료）길의료재단",
        "국립암센터",
        "한국원자력의학원",
        "보건복지부 국립재활원",
        "제주춘강의원",
    ]:
        assert hp.is_hospital(name), name
    for name in [
        "경상남도",
        "충북대학교",
        "전남대학교 동물병원",
        "연세대학교의료원 산학협력단",
        "서울특별시공공보건의료재단",
        "대전광역시 보건환경연구원",
    ]:
        assert not hp.is_hospital(name), name


def test_a_notice_and_its_award_become_one_row_and_prespec_and_cancelled_are_left_out() -> None:
    rows = _rows(
        _notice(),
        _award(),
        _notice(notice_no="N2", kind="prespec"),
        _notice(notice_no="N3", notice_kind="취소공고"),
        _notice(notice_no="N4", institution="경상남도"),
    )
    assert [r["notice_no"] for r in rows] == ["N1"]
    assert rows[0]["awarded"] and rows[0]["winner"] == "A상사" and rows[0]["unit_award"] == 45_000_000
    assert rows[0]["detail_name"] == "인공호흡기" and rows[0]["url"]


def test_the_daily_university_rows_add_notices_but_never_replace_the_ones_with_a_quantity() -> None:
    bare = {
        k: v for k, v in _notice().items() if k not in {"quantity", "unit", "url", "notice_kind", "award_lots"}
    }
    rows = hp.purchases([_notice()], [bare, {**bare, "notice_no": "N9", "posted": "2026-12-20", "title": "초음파"}])
    assert [(r["notice_no"], r["quantity"]) for r in rows] == [("N9", None), ("N1", "2")]


def test_unit_award_only_for_one_kind_of_equipment_bought_by_count() -> None:
    def unit(award=None, **kw):
        return _rows(_notice(**kw), _award(**(award or {})))[0]["unit_award"]

    assert unit() == 45_000_000 and unit(unit="SET") == 45_000_000
    for bad in [
        {"unit": "식"},
        {"quantity": None},
        {"quantity": "0"},
        {"category": "supply"},
        {"title": "인공호흡기 외 3종"},
        {"title": "인공호흡기 단가계약"},
        {"title": "취약지 응급의료기관 장비지원 사업"},
        {"title": "2026년 취약지응급의료기관장비지원"},
        {"title": "인공호흡기 109 set 구매", "quantity": "1"},
        {"title": "환자감시장치 및 인공호흡기"},
    ]:
        assert unit(**bad) is None, bad
    assert unit(award={"award_lots": 2}) is None and unit(award={"amount": None}) is None


def test_items_count_purchases_and_average_needs_three_awards() -> None:
    raw = []
    for n, amount in enumerate([20_000_000, 40_000_000, 90_000_000]):
        raw += [_notice(notice_no=f"V{n}", quantity="1", title="인공호흡기 구매"), _award(f"V{n}", amount)]
    raw += [_notice(notice_no="B1", title="침대", detail_name="전동침대", quantity="1"), _award("B1")]
    vent, bed = hp.by_item(_rows(*raw))
    assert (vent["name"], vent["notices"], vent["priced"], vent["average"], vent["low"], vent["high"]) == (
        "인공호흡기",
        3,
        3,
        50_000_000,
        20_000_000,
        90_000_000,
    )
    assert bed["priced"] == 1 and bed["average"] is None  # 1건으로 평균이라 하지 않는다


def test_a_reposted_notice_is_one_purchase_even_under_a_new_number() -> None:
    """2026: 395 of 2,998 equipment notices say 재공고 in the title but are registered as 등록공고."""

    rows = _rows(
        _notice(notice_no="A", posted="2026-11-12"),
        _notice(notice_no="B", posted="2026-11-24", title="인공호흡기 2대 구매 (긴급)"),
        _notice(notice_no="C", posted="2026-12-23", title="[2차 재공고] 인공호흡기 2대 구매"),
        _notice(notice_no="D", posted="2026-06-01"),  # 120일보다 오래됨: 다른 구매
        _notice(notice_no="E", posted="2026-12-01", institution="다라병원"),
    )
    assert [r["notice_no"] for r in rows] == ["C", "E", "D"]
    bought = _rows(_notice(notice_no="A", posted="2026-11-12"), _award("A"), _notice(notice_no="B", posted="2026-12-01"))
    assert [r["notice_no"] for r in bought] == ["B", "A"]  # 낙찰된 뒤 같은 이름은 새 구매


def test_filters_by_category_award_period_and_text_with_or_without_spaces() -> None:
    rows = _rows(
        _notice(),
        _award(),
        _notice(notice_no="N2", category="supply", title="마스크"),
        _notice(notice_no="N3", posted="2026-01-01"),
        _notice(notice_no="N4", title="이동형 초음파 1대", detail_name="초음파영상진단장치", institution="다라 의료원"),
    )

    def nos(**kw):
        return {r["notice_no"] for r in view.filter_rows(rows, categories=["equipment"], **kw)}

    assert nos() == {"N1", "N3", "N4"} and nos(awarded_only=True) == {"N1"} and nos(since=date(2026, 11, 1)) == {"N1", "N4"}
    assert nos(text="초음파 영상") == {"N4"} and nos(text="다라의료원") == {"N4"} and nos(institutions=["가나병원"]) == {"N1", "N3"}


def test_consumable_contracts_with_a_free_lease_are_supplies_not_equipment() -> None:
    rows = _rows(
        _notice(notice_no="C1", title="펄스장 절제술 시스템 무상임대 조건부 소모품 단가계약"),
        _notice(notice_no="C2", title="혈액분석기 2대 임대(소모품단가계약)"),
        _notice(notice_no="E1", title="전자동정제분류 포장시스템 1SET구매(장비,소모품 일괄입찰)"),
        _notice(notice_no="E2", title="인공호흡기 단가계약"),
    )
    assert {r["notice_no"] for r in view.filter_rows(rows, categories=["equipment"])} == {"E1", "E2"}
    assert {r["notice_no"] for r in view.filter_rows(rows, categories=["supply"])} == {"C1", "C2"}


def test_filter_deliveries_filters_by_category_hospital_period_and_model_text() -> None:
    deliveries = [
        _delivery(delivery_request_number="D1", date="2026-12-10", institution="서울대학교병원", model_name="EVITA V800"),
        _delivery(
            delivery_request_number="D2",
            date="2026-02-01",
            institution="다라 의료원",
            product_class="초음파영상진단장치",
            model_name="Voluson E10",
        ),
    ]
    assert view.filter_deliveries(deliveries, categories=["supply"]) == []
    assert [r["delivery_request_number"] for r in view.filter_deliveries(deliveries, text="voluson")] == ["D2"]
    assert [r["delivery_request_number"] for r in view.filter_deliveries(deliveries, text="다라의료원")] == ["D2"]
    assert [
        r["delivery_request_number"] for r in view.filter_deliveries(deliveries, since=date(2026, 11, 1))
    ] == ["D1"]
    assert [
        r["delivery_request_number"] for r in view.filter_deliveries(deliveries, institutions=["서울대학교병원"])
    ] == ["D1"]


def test_top_items_chart_shows_eight_rows_and_the_whole_row_can_be_clicked() -> None:
    items = [
        {"name": f"품목{i}", "notices": 20 - i, "average": 159_992_558 if i == 0 else None} for i in range(15)
    ]
    frame = view.top_items_frame(items)
    assert len(frame) == 8
    assert list(frame["공고"])[:2] == ["20건", "19건"]
    assert list(frame["평균"])[:2] == ["1.6억원", "—"]

    spec = view.top_items_chart(items).to_dict()
    bars, names, counts, averages, count_head, average_head, hit = spec["layer"]
    # 막대 끝 글자 대신 오른쪽 맞춤 두 숫자 열(열 제목 포함)이고 아래 눈금은 없다
    assert [counts["encoding"]["text"]["field"], averages["encoding"]["text"]["field"]] == ["공고", "평균"]
    assert counts["mark"]["align"] == averages["mark"]["align"] == "right"
    titles = [spec["datasets"][head["data"]["name"]][0]["t"] for head in (count_head, average_head)]
    assert titles == ["공고", "1대 평균 낙찰가"] and bars["encoding"]["x"]["axis"] is None
    assert bars["mark"]["size"] == 14 and names["mark"]["fontSize"] >= 13
    assert names["encoding"]["text"]["field"] == "품목"
    # 투명 막대가 맨 위에서 이름(왼쪽 0)부터 오른쪽 끝까지 덮는다
    assert hit["mark"]["opacity"] == 0
    assert hit["encoding"]["x"] == {"value": 0} and hit["encoding"]["x2"] == {"value": "width"}
    ys = [layer["encoding"]["y"] for layer in spec["layer"] if "sort" in layer["encoding"]["y"]]
    assert {tuple(y["sort"]) for y in ys} == {tuple(frame["품목"])}
    (pick,) = spec["params"]
    assert pick["name"] == "item_pick" and pick["views"] == [hit["name"]]
    assert view.top_items_chart([]) is None


def test_top_items_chart_narrow_width_keeps_a_forward_range() -> None:
    spec = view.top_items_chart([{"name": "품목", "notices": 1234, "average": None}]).to_dict()
    start, end = spec["layer"][0]["encoding"]["x"]["scale"]["range"]
    assert start["expr"] == "width < 480 ? 0 : 190" and end["expr"] == "width < 480 ? width - 170 : width - 230"
    assert eval(end["expr"].split("?")[1].split(":")[0], {"width": 310}) > 0
    assert spec["layer"][-1]["mark"]["size"]["expr"] == "width < 480 ? 50 : 32"


def test_tables_dialog_helpers_and_notes_escape_and_guard_urls(monkeypatch) -> None:
    monkeypatch.setenv("PUBLIC_APP_URL", "https://example.test/")
    rows = _rows(
        _notice(
            notice_no="X",
            detail_name="<b>x</b>",
            institution="<i>병원</i>",
            url="javascript:alert(1)",
            posted="2026-11-01",
        ),
        _award("X", 5_000_000, posted="2026-12-20"),
    )
    listed = view.table_rows(rows)
    assert list(listed[0]) == ["날짜", "병원", "품목", "공고 종류", "낙찰금액(원)"]
    assert listed[0]["공고 종류"] == "낙찰"
    detail = view.record_detail_html(rows[0])
    assert "<i>" not in detail and "&lt;i&gt;병원&lt;/i&gt;" in detail and "5,000,000원" in detail
    assert view.record_source(rows[0])[1] is None
    unpriced = view.record_detail_html(_rows(_notice())[0])
    assert "1대 가격 미확인" in unpriced and "100,000,000" not in unpriced  # 예산은 가격으로 보이지 않는다
    bundled = view.record_detail_html(_delivery(), mixed=True)
    assert "52,000,000원 · 묶음 가격 섞임 가능" in bundled and "104,000,000원" in bundled and "메디컬상사" in bundled

    notice_tbl = view.notice_detail_table(rows)
    assert list(notice_tbl[0]) == ["병원", "구매 건", "1대당(원)", "총액(원)", "업체", "공고"]
    assert notice_tbl[0]["공고"] is None

    recent = view.recent_delivery_rows([_delivery(delivery_request_number=f"D{i}") for i in range(10)])
    assert len(recent) == 8
    assert list(recent[0]) == ["날짜", "병원", "품목", "모델", "1대 가격(원)"]

    header_few = view.item_dialog_header_html(
        {"notices": 2, "priced": 1, "average": None, "low": None, "high": None},
        notice_count=2,
        highlight_model="<script>bad</script>",
    )
    assert "평균 없음" in header_few and "모델·사양 혼합" in header_few
    assert "<script>" not in header_few and "&lt;script&gt;bad&lt;/script&gt;" in header_few

    header_avg = view.item_dialog_header_html(
        {"notices": 5, "priced": 3, "average": 159_992_558, "low": 100_000_000, "high": 200_000_000},
        notice_count=5,
    )
    assert "1.6억원" in header_avg and "낙찰 3건" in header_avg and "1.0억원 ~ 2.0억원" in header_avg

    models = pd_svc.by_model(
        [
            _delivery(model_name="M-B", unit_price=30_000_000),
            _delivery(model_name="M-B", unit_price=50_000_000),
            _delivery(model_name="M-A", unit_price=45_000_000),
        ]
    )
    model_tbl = view.model_summary_table(models, highlight_model="M-A")
    assert model_tbl[0]["모델"] == "M-A (선택)"
    assert model_tbl[0]["가격 조사"] == "https://example.test/?q=M-A"
    assert model_tbl[1]["가운데 값(원)"] == 40_000_000 and model_tbl[1]["가격 범위"] == "3,000만~5,000만원"
    bundle = pd_svc.by_model([_delivery(unit_price=5_600_000), _delivery(unit_price=123_500_000)])
    (mixed_row,) = view.model_summary_table(bundle)
    assert mixed_row["가운데 값(원)"] is None and mixed_row["가격 범위"] == "560만~1.2억원 · 묶음 가격 섞임 가능"

    deliv_tbl = view.delivery_detail_table(
        [_delivery(model_name="M-B"), _delivery(model_name="M-A")],
        highlight_model="M-A",
    )
    assert list(deliv_tbl[0]) == ["병원", "모델", "1대 가격(원)", "수량", "업체", "날짜"]
    assert deliv_tbl[0]["모델"] == "M-A (선택)"

    notes = view.data_notes_markdown("전국 병원 2026-12-24까지", "2026-12-25")
    assert "2026-12-24" in notes and "2026-12-25" in notes and "자체 조달시스템" in notes and "지난해" in notes


def test_a_delivery_without_a_price_keeps_its_row_in_every_table() -> None:
    blank = _delivery(model_name="M-A", unit_price=None)
    rows = [blank, _delivery(model_name="M-B")]
    assert [r["1대 가격(원)"] for r in view.recent_delivery_rows(rows)] == [None, 52_000_000]
    assert [r["1대 가격(원)"] for r in view.delivery_detail_table(rows, highlight_model="M-B")] == [52_000_000, None]
    priced, unpriced = view.model_summary_table(pd_svc.by_model(rows))
    assert priced["모델"] == "M-B"
    assert (unpriced["모델"], unpriced["가격 확인"], unpriced["가운데 값(원)"], unpriced["가격 범위"]) == ("M-A", 0, None, None)
    detail = view.record_detail_html(blank, mixed=True)
    assert "1대 가격 미확인" in detail and view.MIXED_PRICE_TEXT not in detail and "None" not in detail


def test_resolve_dialog_trigger_opens_once_on_change_and_never_reopens_closed() -> None:
    state: dict = {}
    recent_rows = [_delivery(product_class="초음파영상진단장치", model_name="Voluson E10")]
    listing_rows = [{"detail_name": "인공호흡기"}]
    f1 = (("year", 2026), ("equipment",), (), False, "")
    f2 = (("year", 2026), ("equipment",), (), True, "")

    # 첫 실행: 열리지 않는다
    assert (
        view.resolve_dialog_trigger(
            state,
            chart_item=None,
            recent_index=None,
            recent_rows=recent_rows,
            listing_index=None,
            listing_rows=listing_rows,
            filter_key=f1,
        )
        is None
    )
    # 막대 클릭: 한 번 열린다
    assert view.resolve_dialog_trigger(
        state,
        chart_item="인공호흡기",
        recent_index=None,
        recent_rows=recent_rows,
        listing_index=None,
        listing_rows=listing_rows,
        filter_key=f1,
    ) == ("인공호흡기", None)
    # 창을 닫고 다시 그려져도 선택값이 그대로면 다시 열리지 않는다
    assert (
        view.resolve_dialog_trigger(
            state,
            chart_item="인공호흡기",
            recent_index=None,
            recent_rows=recent_rows,
            listing_index=None,
            listing_rows=listing_rows,
            filter_key=f1,
        )
        is None
    )
    # 최근 산 병원 줄 클릭: 누른 납품과 함께 열린다
    assert view.resolve_dialog_trigger(
        state,
        chart_item="인공호흡기",
        recent_index=0,
        recent_rows=recent_rows,
        listing_index=None,
        listing_rows=listing_rows,
        filter_key=f1,
    ) == ("초음파영상진단장치", recent_rows[0])
    # 조건이 바뀌면 기존 선택이 남아 있어도 창을 열지 않는다
    assert (
        view.resolve_dialog_trigger(
            state,
            chart_item="인공호흡기",
            recent_index=0,
            recent_rows=recent_rows,
            listing_index=None,
            listing_rows=listing_rows,
            filter_key=f2,
        )
        is None
    )
    # 목록 줄 클릭: 열린다
    assert view.resolve_dialog_trigger(
        state,
        chart_item="인공호흡기",
        recent_index=0,
        recent_rows=recent_rows,
        listing_index=0,
        listing_rows=listing_rows,
        filter_key=f2,
    ) == ("인공호흡기", listing_rows[0])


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
    options = view.period_options(_dated("2026-02-01", "2026-12-31", "2025-07-01", None, "미확인"), date(2027, 1, 2))
    assert [view.period_label(o) for o in options] == ["최근 12개월", "전체", "2026년", "2025년", "2026년 4분기", "2026년 1분기", "2025년 3분기"]


def test_period_range_uses_calendar_quarters_and_filter_applies_both_ends() -> None:
    assert view.period_range(("quarter", 2026, 1), date(2027, 1, 2)) == (date(2026, 1, 1), date(2026, 3, 31))
    assert view.period_range(("quarter", 2026, 4), date(2027, 1, 2)) == (date(2026, 10, 1), date(2026, 12, 31))
    assert view.period_range(("year", 2025), date(2027, 1, 2)) == (date(2025, 1, 1), date(2025, 12, 31))
    assert view.period_range(view.PERIOD_ALL, date(2027, 1, 2)) == (None, None)
    rows = _rows(
        *(
            _notice(notice_no=str(n), posted=d, title=f"구매{n}")
            for n, d in enumerate(["2026-03-31", "2026-04-01", "2026-06-30", "2026-07-01", None, "깨진값"])
        )
    )
    since, until = view.period_range(("quarter", 2026, 2), date(2027, 1, 2))
    assert [r["posted"] for r in view.filter_rows(rows, categories=["equipment"], since=since, until=until)] == [
        "2026-06-30",
        "2026-04-01",
    ]
    assert len(view.filter_rows(rows, categories=["equipment"])) == 6  # 전체일 때만 날짜 없는 행도 남는다


def test_default_period_is_recent_12_months_else_latest_year_else_all() -> None:
    today = date(2027, 1, 2)
    options = view.period_options(_dated("2026-02-01", "2027-01-02", "2025-05-01"), today)
    assert view.default_period(options) == view.PERIOD_RECENT  # 새해 첫 공고가 있어도 올해만 보지 않는다
    since, until = view.period_range(view.PERIOD_RECENT, today)
    assert since <= date(2026, 2, 1) <= until
    old = view.period_options(_dated("2025-05-01", "2024-05-01"), today)
    assert view.PERIOD_RECENT not in old and view.default_period(old) == ("year", 2025)
    assert view.default_period(view.period_options(_dated(None), today)) == view.PERIOD_ALL


def test_recent_12_months_includes_both_ends_and_handles_leap_day() -> None:
    today = date(2027, 1, 2)
    assert view.period_range(view.PERIOD_RECENT, today) == (date(2026, 1, 2), today)
    assert view.period_range(view.PERIOD_RECENT, date(2028, 2, 29)) == (date(2027, 2, 28), date(2028, 2, 29))
    for day, inside in (("2026-01-01", False), ("2026-01-02", True), ("2027-01-02", True), ("2027-01-03", False)):
        assert (view.PERIOD_RECENT in view.period_options(_dated(day), today)) is inside, day


def _page(monkeypatch, tmp_path, history, radar_rows, deliveries=()):
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    from purchase_price.services import equipment_radar as radar
    from purchase_price.services import equipment_trends as trends
    from purchase_price.ui import award_history

    def give(value):
        def call(*_a, **_kw):
            if isinstance(value, Exception):
                raise value
            return value

        return call

    monkeypatch.setattr(award_history, "snapshot_path", lambda: "x")
    monkeypatch.setattr(hp, "read_history", give(history))
    monkeypatch.setattr(radar, "download_current", lambda *_: (tmp_path / "x.sqlite", {}))
    monkeypatch.setattr(radar, "read_sqlite", lambda _p: (radar_rows, {"data_as_of": "2026-12-24"}))
    if deliveries is not None:  # None: 진짜 load_deliveries 가 병원 납품 사본을 읽는다
        monkeypatch.setattr(
            pd_svc,
            "load_deliveries",
            give(deliveries if isinstance(deliveries, Exception) else (list(deliveries), "2026-12-25")),
        )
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
    app = _page(
        monkeypatch,
        tmp_path,
        history,
        [_notice(notice_no="P", kind="prespec", posted=today, deadline=today), _notice(notice_no="Z", posted=today, title="낙찰 전 공고")],
        deliveries=[_delivery(date=today)],
    )
    feed = app.tabs[0]
    all_text = " ".join(str(x.value) for x in [*app.markdown, *app.caption])
    assert "pc-board" not in all_text
    assert "사전규격" not in all_text
    assert "다시 올린 공고는 한 건으로 셉니다" not in all_text
    assert "낙찰 금액이 나온 구매를 먼저" not in all_text
    assert "자료 기준 ·" not in all_text

    tables = [d.value for d in feed.dataframe]
    recent = next(t for t in tables if "모델" in t.columns)
    listing = next(t for t in tables if "공고 종류" in t.columns)
    items = next(t for t in tables if "1대 평균(원)" in t.columns)
    assert list(recent["모델"]) == ["EVITA V800"]
    assert list(listing.columns) == ["날짜", "병원", "품목", "공고 종류", "낙찰금액(원)"]
    assert list(listing["공고 종류"]) == ["낙찰"] * 3 + ["입찰"]
    assert list(items["1대 평균(원)"]) == [45_000_000]
    folded = next(e for e in app.expander if e.label.startswith("병원 구매 목록"))
    assert not folded.proto.expanded and "공고 종류" in folded.dataframe[0].value.columns
    assert {d.proto.placeholder for d in feed.dataframe} == {"—"}  # 빈 금액이 「None」으로 보이지 않게


def test_page_still_works_when_the_nationwide_data_cannot_be_read(monkeypatch, tmp_path) -> None:
    today = datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()
    app = _page(monkeypatch, tmp_path, OSError("down"), [])  # 둘 다 비면 표 없이 안내만
    assert app.warning and not app.tabs[0].dataframe
    app = _page(monkeypatch, tmp_path, OSError("down"), [_notice(posted=today, institution="서울대학교병원")])
    assert "전국 병원 자료(OSError)" in app.warning[0].value
    listing = next(d.value for d in app.tabs[0].dataframe if "공고 종류" in d.value.columns)
    assert len(listing) == 1


def test_page_still_works_when_deliveries_fail_to_load(monkeypatch, tmp_path) -> None:
    today = datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()
    app = _page(
        monkeypatch,
        tmp_path,
        [_notice(posted=today, institution="서울대학교병원")],
        [],
        deliveries=OSError("r2 down"),
    )
    assert any("납품 자료(OSError)" in w.value for w in app.warning)
    listing = next(d.value for d in app.tabs[0].dataframe if "공고 종류" in d.value.columns)
    assert len(listing) == 1


def test_page_reads_deliveries_from_the_hospital_copy_and_never_downloads_the_full_index(monkeypatch, tmp_path) -> None:
    from types import SimpleNamespace

    from test_purchase_deliveries import _make_db, _row

    from purchase_price import config
    from purchase_price.services import track_b_hospital_index as hospital_index
    from purchase_price.services import track_b_r2_quote_index as full_index

    today = datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()
    copy = _make_db(tmp_path / "copy.sqlite", [_row(transaction_date=today)])
    reads: list[int] = []
    monkeypatch.setattr(config, "get_settings", lambda: SimpleNamespace(r2_configured=True))
    monkeypatch.setattr(
        hospital_index, "hospital_snapshot", lambda *_: (reads.append(1), (copy, {"data_as_of": "2026-12-30"}))[1]
    )

    def full_index_is_never_read(*_a, **_k):
        raise AssertionError("사본이 있으면 전체 색인을 받지 않는다")

    monkeypatch.setattr(full_index, "_local_index_snapshot", full_index_is_never_read)
    app = _page(
        monkeypatch,
        tmp_path,
        [_notice(posted=today, institution="서울대학교병원")],
        [],
        deliveries=None,
    )
    recent = next(d.value for d in app.tabs[0].dataframe if "모델" in d.value.columns)
    assert list(recent["모델"]) == ["Voluson E10"] and reads == [1]
    assert any("2026-12-30" in m.value for m in app.markdown)  # 자료 기준일은 사본 포인터의 것


def test_a_storage_error_on_the_copy_reads_as_could_not_load_and_is_not_kept(monkeypatch, tmp_path) -> None:
    from types import SimpleNamespace

    from purchase_price import config
    from purchase_price.services import track_b_hospital_index as hospital_index

    today = datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()
    calls: list[int] = []

    def down(*_a, **_k):
        calls.append(1)
        raise ConnectionError("r2 down")

    monkeypatch.setattr(config, "get_settings", lambda: SimpleNamespace(r2_configured=True))
    monkeypatch.setattr(hospital_index, "hospital_snapshot", down)
    app = _page(monkeypatch, tmp_path, [_notice(posted=today, institution="서울대학교병원")], [], deliveries=None)
    assert any("납품 자료(ConnectionError)" in w.value for w in app.warning)  # 「납품 없음」이 아니다
    assert not any("납품 기록이 없습니다" in m.value for m in app.markdown)
    app.run()  # 실패는 캐시에 남지 않아 다음 실행에서 다시 읽는다
    assert len(calls) == 2


def test_feed_filters_survive_a_visit_to_another_tab_and_a_stale_choice_falls_back(monkeypatch, tmp_path) -> None:
    today = datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()
    app = _page(
        monkeypatch,
        tmp_path,
        [_notice(posted=today, institution="서울대학교병원"), _award(posted=today)],
        [],
        deliveries=[_delivery(date=today)],
    )

    def show(tab: str, widget=None) -> None:
        app.session_state["radar_tab"] = tab  # AppTest 는 위젯을 누를 때 탭을 처음 값으로 되돌린다
        (widget or app).run()
        assert not app.exception, tab

    show("병원 구매 현황", app.text_input(key="feed_text").set_value("인공호흡기"))
    show("병원 구매 현황", app.checkbox(key="feed_awarded").check())
    show("병원 구매 현황", app.multiselect(key="feed_institutions").set_value(["서울대학교병원"]))
    chosen_period = app.selectbox(key="feed_period").value
    assert chosen_period == view.PERIOD_RECENT  # 처음 연 화면의 기본 기간
    show("도입 추세")
    show("병원 비교")
    show("병원 구매 현황")
    assert app.text_input(key="feed_text").value == "인공호흡기"
    assert app.checkbox(key="feed_awarded").value is True
    assert app.multiselect(key="feed_institutions").value == ["서울대학교병원"]
    assert app.selectbox(key="feed_period").value == chosen_period

    # 자료가 바뀌어 고른 기간·병원이 선택지에 없으면 기본값으로 돌아가고 오류가 없다
    show("도입 추세")
    app.session_state["feed_period"] = ("year", 1999)
    app.session_state["feed_institutions"] = ["없어진병원"]
    show("병원 구매 현황")
    assert app.selectbox(key="feed_period").value != ("year", 1999)
    assert app.multiselect(key="feed_institutions").value == []


def test_loading_mark_goes_on_every_page_before_the_page_runs(monkeypatch) -> None:
    from purchase_price.ui import theme

    sent: list[str] = []
    monkeypatch.setattr(theme.st, "markdown", lambda body, *, unsafe_allow_html: sent.append(body if unsafe_allow_html else ""))
    theme.apply_app_theme()
    assert "불러오는 중" in sent[0] and 'data-test-script-state="running"' in sent[0] and "pointer-events:none" in sent[0]
    home = (Path(__file__).resolve().parents[1] / "Home.py").read_text(encoding="utf-8")
    assert home.index("\napply_app_theme()") < home.index("\npage.run()")


def test_radar_tabs_share_the_big_tab_rules_of_the_price_result_without_its_panel_box() -> None:
    from purchase_price.ui import theme

    css = theme.THEME_CSS
    for selector in ('[role="tablist"]', '[role="tab"] p', '[role="tab"][aria-selected="true"]'):
        assert f".st-key-radar_tab {selector}, .st-key-rl_result {selector} {{" in css
    assert '.st-key-radar_tab [role="tabpanel"]' not in css
