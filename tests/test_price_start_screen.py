"""가격 조사 시작 화면(C안 PR 3a): 머리글 · 두 칸 · 최근 검토 표 · 운영 점검이 찾는 이름표."""

from __future__ import annotations

import contextlib
import dataclasses
import importlib
import pathlib
from datetime import datetime, timedelta

import pytest
import streamlit

from purchase_price.services import price_metrics
from purchase_price.ui import quote_input, recent_reviews

AppTest = importlib.import_module("streamlit.testing.v1").AppTest
PAGE = pathlib.Path(__file__).resolve().parents[1] / "pages" / "1_대시보드.py"
RESULT_KEY = "home_unified_search_result"
RECENT_KEY = "home_recent_searches"


@pytest.fixture(autouse=True)
def _no_page_links(monkeypatch):
    """AppTest 는 다른 화면 파일을 모른다: 결과 화면의 화면 이동 링크는 시험에서 빼 둔다."""

    monkeypatch.setattr(streamlit, "page_link", lambda *args, **kwargs: None)


@pytest.fixture
def parsed_quotes(monkeypatch) -> list[str]:
    """견적 단가 글이 읽힌 순서(시작 화면의 사전 검사, 검색 안쪽, 결과 화면 입력란)."""

    seen: list[str] = []
    original = quote_input.parse_quote_input

    def spy(text):
        seen.append(str(text))
        return original(text)

    monkeypatch.setattr(quote_input, "parse_quote_input", spy)
    return seen


def _kst_at(days_ago: int, hour: int, minute: int = 0) -> str:
    """한국 시계 기준 `days_ago` 일 전 hour:minute 의 ISO 글. 시험이 도는 날짜와 상관없이 오늘·어제 표시가 맞게 한다."""

    day = datetime.now(recent_reviews.KST) - timedelta(days=days_ago)
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0).isoformat(timespec="seconds")


def _record(query: str = "M40", **kw) -> dict:
    record = recent_reviews.records([(query, "09:00")])[0]
    record.update(at=_kst_at(0, 9))
    record.update(kw)
    return record


def _checked_record(**kw) -> dict:
    return _record(
        display="환자감시장치 · 가업체",
        status=price_metrics.STATUS_CHECK,
        label=price_metrics.STATUS_LABELS[price_metrics.STATUS_CHECK],
        percent="47.7",
        quote="6500000",
        unit_phrase="1대",
        priced_count=6,
        **kw,
    )


def _start(recent: list | None = None) -> AppTest:
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    if recent is not None:
        app.session_state[RECENT_KEY] = recent
    app.run()
    assert not app.exception, [str(item.value) for item in app.exception]
    return app


def _html(app: AppTest) -> str:
    return " ".join(str(m.value) for m in app.markdown)


# ── 머리글 · 두 칸 ──


def test_start_screen_header_two_panes_and_no_strip() -> None:
    app = _start()
    html = _html(app)
    assert '<div class="pc-title">가격 조사</div>' in html
    assert "나라장터 거래가와 견적을 비교합니다." in html
    assert "pc-eyebrow" not in html.split("pc-title")[0][-200:]  # 날짜 줄이 없다
    assert "제품 하나 조사" in html and "견적서로 여러 품목 한 번에" in html
    assert "pc-flow" not in html and "pc-spy" not in html  # 결과가 없는 시작 화면에는 순서·위치 띠가 없다
    assert "무엇을 조사할까요" not in html
    assert "다른 업무" not in html and "의료기기 허가·안전 확인" not in html
    # 운영 표식은 그대로
    assert "purchase-home-v2" in html


def test_start_screen_without_records_draws_no_recent_table() -> None:
    app = _start()
    assert len(app.dataframe) == 0
    assert "최근 검토" not in _html(app)
    assert not any("행을 누르면 이어서 봅니다" in str(c.value) for c in app.caption)


def test_start_screen_keeps_the_names_the_production_checks_look_for() -> None:
    app = _start()
    assert [t.label for t in app.text_input].count("통합 검색") == 1
    assert [b.label for b in app.button].count("검색") == 1
    assert app.file_uploader[0].label == "견적서 업로드" and app.file_uploader[0].key == "home_quote_upload"
    assert next(t for t in app.text_input if t.label == "통합 검색").placeholder == "모델명 · 품목명 · 업체명 · 허가번호"
    # 견적 단가는 처음부터 넣을 수 있고, 결과 화면의 "내 견적 단가" 와 이름이 다르다
    labels = [t.label for t in app.text_input]
    assert "견적 단가 (선택)" in labels and "내 견적 단가" not in labels and "내 견적가" not in labels
    for label in ("품명", "제조사", "모델명", "규격"):
        assert label in labels
    assert [s.label for s in app.selectbox] == ["나라장터 검색기간"]


# ── 최근 검토 표 ──


def test_recent_table_cells_and_the_explanation_line() -> None:
    app = _start([_checked_record(), _record("DFM100", status="", at=_kst_at(1, 10, 30)), ("OLD", "14:05")])
    html = _html(app)
    assert "최근 검토" in html and "최근 조사" not in html
    assert any(str(c.value) == "이 창에서 조사한 것 · 행을 누르면 이어서 봅니다" for c in app.caption)
    table = app.dataframe[0].value
    assert list(table.columns) == ["검토 대상", "검토 결과", "견적 금액", "마지막 검토"]
    assert table.iloc[0].tolist() == ["M40 · 환자감시장치 · 가업체", "확인 필요 +47.7%", "1대당 6,500,000원", "오늘 09:00"]
    assert table.iloc[1].tolist() == ["DFM100", "—", "—", "어제 10:30"]
    assert table.iloc[2].tolist() == ["OLD", "—", "—", "14:05"]
    insufficient = price_metrics.STATUS_LABELS[price_metrics.STATUS_INSUFFICIENT]
    assert any(
        str(c.value)
        == f"{insufficient}은 가격 계산에 쓴 같은 제품 거래가 {price_metrics.MIN_COMPARABLE_TRADES}건 미만이라 "
        "견적과 비교하기 어렵다는 뜻입니다."
        for c in app.caption
    )


def test_recent_table_skips_malformed_records_and_keeps_the_rest() -> None:
    app = _start(["oops", None, ("", "1"), ("PNB-704", "14:05")])
    assert app.dataframe[0].value["검토 대상"].tolist() == ["PNB-704"]


def test_picking_a_row_reopens_that_search_with_its_quote(parsed_quotes) -> None:
    app = _start([_checked_record(), ("OLD", "14:05")])
    app.session_state["home_recent_table::v0"] = {"selection": {"rows": [0], "columns": []}}
    app.run()
    assert not app.exception, [str(item.value) for item in app.exception]
    assert app.query_params["q"] == ["M40"] or app.query_params["q"] == "M40"
    # 기록의 견적 글이 검색에 그대로 넘어가고, 결과 화면 견적 입력란에 들어간다
    assert "6500000" in parsed_quotes
    assert RESULT_KEY in app.session_state
    assert next(t for t in app.text_input if t.label == "내 견적 단가").value == "6,500,000"
    # 한 번 쓰고 지운다 · 같은 행이 되풀이해 열리지 않게 표의 key 판이 올라갔다
    assert "home_open_query_quote" not in app.session_state
    assert app.session_state["home_recent_table::version"] == 1
    # 다시 연 검색은 맨 앞으로 올라오고 견적은 기록에 남아 있다(결과 화면이 다시 적는다)
    first = recent_reviews.records(app.session_state[RECENT_KEY])[0]
    assert first["query"] == "M40" and first["quote"] == "6500000"


def test_a_failed_reopen_stays_on_the_start_screen_without_reopening_again(parsed_quotes) -> None:
    app = _start([_record("M40", quote="abc"), ("OLD", "14:05")])
    app.session_state["home_recent_table::v0"] = {"selection": {"rows": [0], "columns": []}}
    app.run()
    assert RESULT_KEY not in app.session_state
    assert any("공유된 검색을 불러오지 못했습니다" in str(w.value) for w in app.warning)
    calls = len(parsed_quotes)
    assert app.session_state["home_recent_table::version"] == 1
    assert "home_open_query_quote" not in app.session_state
    app.run()  # 표의 선택이 비어 있어 행을 다시 열지 않는다
    assert app.session_state["home_recent_table::version"] == 1
    assert "abc" not in parsed_quotes[calls:]


# ── 검색 ──


def test_an_unreadable_quote_is_refused_before_any_search(parsed_quotes) -> None:
    app = _start()
    next(t for t in app.text_input if t.label == "통합 검색").set_value("M40")
    next(t for t in app.text_input if t.label == "견적 단가 (선택)").set_value("abc")
    app.button[0].click().run()
    assert any(quote_input.MSG_NOT_NUMBER in str(w.value) for w in app.warning)
    assert RESULT_KEY not in app.session_state
    assert RECENT_KEY not in app.session_state
    assert parsed_quotes == ["abc"]  # 사전 검사에서 멈춰 검색 안쪽까지 가지 않는다


def test_the_quote_typed_on_the_start_screen_goes_into_the_search(parsed_quotes) -> None:
    app = _start()
    next(t for t in app.text_input if t.label == "통합 검색").set_value("M40")
    next(t for t in app.text_input if t.label == "견적 단가 (선택)").set_value("650만")
    app.button[0].click().run()
    assert not app.exception, [str(item.value) for item in app.exception]
    assert parsed_quotes[:2] == ["650만", "650만"]  # 사전 검사 + 검색 안쪽
    record = recent_reviews.records(app.session_state[RECENT_KEY])[0]
    assert record["query"] == "M40" and record["quote"] == "6500000"
    # 조회가 실패한 검색은 판정을 남기지 않는다("비교 근거 부족" 으로 적으면 틀린 말이 된다)
    assert record["status"] == "" and record["priced_count"] is None


def test_a_search_without_a_quote_leaves_no_quote_in_the_record() -> None:
    app = _start()
    next(t for t in app.text_input if t.label == "통합 검색").set_value("M40")
    app.button[0].click().run()
    record = recent_reviews.records(app.session_state[RECENT_KEY])[0]
    assert record["query"] == "M40" and record["quote"] is None


# ── 결과 화면이 기록에 적는 것 ──


def _result(quote: str | None, *, records: list[str] | None = None) -> AppTest:
    # 같은 제품 거래 6건(가운데 값 4,400,000원)이 있는 결과
    from test_result_board_render import _state

    session: dict = {}
    for index, query in enumerate(records if records is not None else ["A", "M40", "B"]):
        recent_reviews.remember(session, query, recent_reviews_now(index))
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state[RESULT_KEY] = _state(quote)
    if session:
        app.session_state[RECENT_KEY] = session[RECENT_KEY]
    app.run()
    assert not app.exception, [str(item.value) for item in app.exception]
    return app


def recent_reviews_now(minute: int) -> datetime:
    return datetime(2026, 12, 24, 9, minute, tzinfo=recent_reviews.KST)


def test_result_screen_writes_its_verdict_onto_the_searched_record_only() -> None:
    app = _result("6500000")
    items = recent_reviews.records(app.session_state[RECENT_KEY])
    assert [r["query"] for r in items] == ["B", "M40", "A"]  # 순서는 검색했을 때만 바뀐다
    mine = items[1]
    assert mine["status"] == price_metrics.STATUS_CHECK and mine["label"] == "확인 필요"
    assert mine["percent"] == "47.7" and mine["quote"] == "6500000"
    assert mine["unit_phrase"] == "1대" and mine["priced_count"] == 6
    assert mine["at"] == recent_reviews_now(1).isoformat(timespec="seconds")  # 시각도 그대로
    assert items[0]["status"] == "" and items[2]["status"] == ""
    # 표 한 줄은 결과 화면의 판정 줄과 같은 말
    row = recent_reviews.table_rows([mine], recent_reviews_now(5))[0]
    assert row["검토 결과"] == "확인 필요 +47.7%" and row["견적 금액"] == "1대당 6,500,000원"
    assert "내 견적가 6,500,000원은" in _html(app)


def test_result_screen_without_a_quote_records_no_quote_and_no_percent() -> None:
    mine = recent_reviews.records(_result(None).session_state[RECENT_KEY])[1]
    assert mine["status"] == price_metrics.STATUS_INSUFFICIENT and mine["quote"] is None and mine["percent"] is None
    assert recent_reviews.table_rows([mine], recent_reviews_now(5))[0]["검토 결과"] == "견적 넣지 않음"


def test_changing_the_quote_on_the_result_screen_changes_the_record_but_not_its_order() -> None:
    app = _result("6500000")
    next(t for t in app.text_input if t.label == "내 견적 단가").set_value("4,400,000")
    app.run()
    items = recent_reviews.records(app.session_state[RECENT_KEY])
    assert [r["query"] for r in items] == ["B", "M40", "A"]
    assert items[1]["quote"] == "4400000" and items[1]["status"] == price_metrics.STATUS_IN_RANGE
    assert items[1]["percent"] == "0.0"
    assert items[1]["at"] == recent_reviews_now(1).isoformat(timespec="seconds")


def test_result_screen_does_not_create_a_record_for_a_search_it_did_not_remember() -> None:
    app = _result("6500000", records=[])
    assert RECENT_KEY not in app.session_state  # 견적서 검토에서 넘어온 검색 · 후보 고르기는 기록에 새로 넣지 않는다


# ── 최근 검토 행을 다시 열면 그 판정에 쓴 거래 기간이 그대로 적용된다 ──


@pytest.fixture
def m40_trades(monkeypatch) -> set[str]:
    """M40: 최근 3년 안 거래 3건은 400만원, 3년보다 오래된 4건은 650만원. 검색이 읽는 자료 창구를 이것으로 바꾼다.

    돌려주는 집합에 검색어를 넣으면 그 검색어는 거래가 하나도 없는 것으로 읽힌다(찾지 못함 시험용).
    """

    from test_result_board_render import _candidate

    from purchase_price.services import track_b_serving_snapshot

    today = datetime.now(recent_reviews.KST).date()
    rows = [("4000000", today - timedelta(days=100 + i)) for i in range(3)]
    rows += [("6500000", today - timedelta(days=365 * 4 + i)) for i in range(4)]
    candidates = tuple(
        dataclasses.replace(_candidate(i, price, "가업체" if i % 2 else "나업체"), transaction_date=day.isoformat())
        for i, (price, day) in enumerate(rows)
    )

    empty_queries: set[str] = set()

    class Snapshot:
        data_as_of = None
        index_updated_at = None
        refresh_failed = False
        session = None

        def lookup(self, query, quote_unit_price=None):
            from purchase_price.services.track_b_db_quote_comparison import TrackBQuoteComparison

            if {query.product_name, query.model_name} & empty_queries:
                return TrackBQuoteComparison(status="success_0", candidates=(), examined=0)
            return TrackBQuoteComparison(status="success", candidates=candidates, examined=len(candidates))

        def lookup_model_summaries(self, queries, limit_per_model=500):
            from purchase_price.services.track_b_db_quote_comparison import TrackBQuoteComparison

            return [TrackBQuoteComparison(status="success_0", candidates=(), examined=0) for _ in queries]

    @contextlib.contextmanager
    def opener(*args, **kwargs):
        yield Snapshot()

    monkeypatch.setattr(track_b_serving_snapshot, "open_track_b_serving_snapshot", opener)
    return empty_queries


def _search_m40(quote: str) -> AppTest:
    app = _start()
    next(t for t in app.text_input if t.label == "통합 검색").set_value("M40")
    next(t for t in app.text_input if t.label == "견적 단가 (선택)").set_value(quote)
    app.button[0].click().run()
    assert not app.exception, [str(item.value) for item in app.exception]
    return app


def _shown(app: AppTest) -> tuple:
    """결과 화면이 보여 주는 기간·견적·판정(상태 코드와 %)·거래 수."""

    record = recent_reviews.records(app.session_state[RECENT_KEY])[0]
    period = app.get("button_group")[0].value
    quote = next(t for t in app.text_input if t.label == "내 견적 단가").value
    return period, quote, record["status"], record["percent"], record["priced_count"]


def _new_search_then_reopen(app: AppTest) -> AppTest:
    next(b for b in app.get("form_submit_button") if b.proto.label == "새 검색").click().run()
    assert RESULT_KEY not in app.session_state and len(app.dataframe) == 1
    app.session_state["home_recent_table::v0"] = {"selection": {"rows": [0], "columns": []}}
    app.run()
    assert not app.exception, [str(item.value) for item in app.exception]
    return app


def test_reopening_a_row_made_on_the_whole_period_keeps_that_period_and_verdict(m40_trades) -> None:
    app = _search_m40("6500000")
    assert _shown(app)[0] == "최근 3년"  # 기본 기간: 3건, 400만원 대 650만원이라 확인 필요
    app.get("button_group")[0].set_value("전체").run()  # 읽는 사람이 기간을 "전체" 로 고른다
    before = _shown(app)
    assert before == ("전체", "6,500,000", price_metrics.STATUS_IN_RANGE, "0.0", 7)
    row = recent_reviews.table_rows(recent_reviews.records(app.session_state[RECENT_KEY]), datetime.now(recent_reviews.KST))[0]

    after = _shown(_new_search_then_reopen(app))
    assert after == before  # 기간·견적·판정(상태 코드와 %)·거래 수가 표에 적힌 것과 같다
    assert recent_reviews.records(app.session_state[RECENT_KEY])[0]["period"] == "전체"
    assert row["검토 결과"] == f"{price_metrics.STATUS_LABELS[price_metrics.STATUS_IN_RANGE]} +0.0%"
    assert app.query_params["period"] in (["all"], "all")


def test_reopening_a_default_period_row_gives_the_same_verdict(m40_trades) -> None:
    app = _search_m40("6500000")
    before = _shown(app)
    assert before[0] == "최근 3년" and before[2] == price_metrics.STATUS_CHECK and before[4] == 3
    assert _shown(_new_search_then_reopen(app)) == before


def test_reopening_a_row_without_a_period_opens_it_as_before(m40_trades) -> None:
    app = _start([_checked_record()])  # 기간 칸이 없는 기록(견적 6500000)
    assert recent_reviews.records(app.session_state[RECENT_KEY])[0]["period"] == ""
    app.session_state["home_recent_table::v0"] = {"selection": {"rows": [0], "columns": []}}
    app.run()
    assert not app.exception, [str(item.value) for item in app.exception]
    assert app.get("button_group")[0].value == "최근 3년" and "period" not in app.query_params


# ── 다시 연 검색이 판정 없이 끝나도 그 기간이 다음 검색으로 새지 않는다 ──


def _click_row(app: AppTest) -> AppTest:
    app.session_state["home_recent_table::v0"] = {"selection": {"rows": [0], "columns": []}}
    app.run()
    assert not app.exception, [str(item.value) for item in app.exception]
    return app


def _fresh_m40_650() -> tuple:
    """새 세션에서 같은 입력(M40 · 650만원)을 넣었을 때 결과 화면이 보여 주는 것."""

    return _shown(_search_m40("6500000"))


def test_a_reopen_that_ends_without_a_verdict_does_not_leak_its_period_into_the_next_item(m40_trades) -> None:
    m40_trades.add("없는펌프")
    app = _start([_record("없는펌프", period="전체", quote="6500000")])
    _click_row(app)
    assert app.session_state[RESULT_KEY]["route"] == "no_match"  # 판정이 나오지 않는 결과로 끝났다
    next(b for b in app.get("form_submit_button") if b.proto.label == "새 검색").click().run()
    assert RESULT_KEY not in app.session_state

    next(t for t in app.text_input if t.label == "통합 검색").set_value("M40")
    next(t for t in app.text_input if t.label == "견적 단가 (선택)").set_value("6500000")
    app.button[0].click().run()
    assert not app.exception, [str(item.value) for item in app.exception]
    shown = _shown(app)
    assert shown == _fresh_m40_650()
    assert shown[0] == "최근 3년" and shown[2] == price_metrics.STATUS_CHECK and shown[4] == 3


def test_a_failed_reopen_does_not_leak_its_period_into_the_next_item(m40_trades) -> None:
    app = _start([_record("M40", period="전체", quote="abc")])  # 못 읽는 견적이라 다시 열기가 실패한다
    _click_row(app)
    assert RESULT_KEY not in app.session_state
    assert any("공유된 검색을 불러오지 못했습니다" in str(w.value) for w in app.warning)

    next(t for t in app.text_input if t.label == "통합 검색").set_value("M40")
    next(t for t in app.text_input if t.label == "견적 단가 (선택)").set_value("6500000")
    app.button[0].click().run()
    assert not app.exception, [str(item.value) for item in app.exception]
    # 실패한 주소(?q=M40)는 주소에 남아 있어 다음 실행이 그 검색을 견적 없이 다시 연다(이 시험이 다루지 않는 기존 동작).
    # 여기서 보는 것은 하나: 그 행의 기간(전체)이 주소에 남아 이 검색에 붙지 않는다.
    shown = _shown(app)
    assert shown[0] == "최근 3년" and shown[4] == 3
    assert "period" not in app.query_params or app.query_params["period"] in (["3y"], "3y")


def test_a_reopen_ending_at_the_result_screens_nothing_found_does_not_leak_its_period(m40_trades) -> None:
    m40_trades.add("ZZ99")  # 모델명이라 결과 화면(workspace)까지 가지만 거래·허가·회수가 모두 없다
    app = _start([_record("ZZ99", period="전체", quote="6500000")])
    _click_row(app)
    assert app.session_state[RESULT_KEY]["route"] == "workspace"
    assert "period" not in app.query_params  # 그 행의 기간(전체)이 주소에 남지 않는다
    next(b for b in app.get("form_submit_button") if b.proto.label == "새 검색").click().run()
    assert RESULT_KEY not in app.session_state

    next(t for t in app.text_input if t.label == "통합 검색").set_value("M40")
    next(t for t in app.text_input if t.label == "견적 단가 (선택)").set_value("6500000")
    app.button[0].click().run()
    assert not app.exception, [str(item.value) for item in app.exception]
    shown = _shown(app)
    assert shown == _fresh_m40_650()
    assert shown[0] == "최근 3년" and shown[2] == price_metrics.STATUS_CHECK and shown[4] == 3


@pytest.mark.parametrize("query", ["ZZ99", "없는펌프"])
def test_a_reopen_without_a_verdict_keeps_the_period_the_reader_picked(m40_trades, query) -> None:
    m40_trades.add(query)
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state[RECENT_KEY] = [_record(query, period="전체", quote="6500000")]
    app.query_params["period"] = "5y"  # 읽는 사람이 전에 고른 기간
    app.run()
    _click_row(app)
    assert RESULT_KEY in app.session_state
    assert app.query_params["period"] in (["5y"], "5y")


# ── 병원에서 흔히 부르는 품목 이름 ("제세동기" -> "심장충격기") ──


def test_an_everyday_item_name_searches_the_official_one(m40_trades) -> None:
    m40_trades.add("심장충격기")
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.query_params["q"] = "제세동기"
    app.run()
    assert not app.exception, [str(item.value) for item in app.exception]
    state = app.session_state[RESULT_KEY]
    assert state["search_text"] == "심장충격기" and state["common_name"] == "제세동기"


def test_a_link_to_one_registered_product_is_not_replaced_by_the_item(m40_trades) -> None:
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.query_params["q"] = "MRI"  # 이름이 "MRI" 인 휠체어 한 제품을 고른 링크
    app.query_params["identity"] = "token"
    app.run()
    assert not app.exception, [str(item.value) for item in app.exception]
    state = app.session_state[RESULT_KEY]
    assert state["search_text"] == "MRI" and "common_name" not in state


def test_the_result_says_which_official_name_was_used() -> None:
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.session_state[RESULT_KEY] = {
        "route": "category_overview", "search_text": "심장충격기", "heading": "심장충격기",
        "category_rows": [], "common_name": "제세동기",
    }
    app.run()
    assert not app.exception, [str(item.value) for item in app.exception]
    assert "‘제세동기’의 공식 품목명으로 찾았습니다: 심장충격기" in [str(c.value) for c in app.caption]
