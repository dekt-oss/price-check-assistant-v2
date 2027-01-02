"""홈 화면 "오늘"(C안 PR 3b): 머리글+날짜 · 가격 조사 시작 칸 · 최근 검토 표 · 참고 소식(뉴스 · 고시) · 맨 아래 한 줄."""

from __future__ import annotations

import importlib
import pathlib
import re
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
import streamlit

from purchase_price.services import medtech
from purchase_price.ui import medtech_map, quote_input, recent_reviews

AppTest = importlib.import_module("streamlit.testing.v1").AppTest
ROOT = pathlib.Path(__file__).resolve().parents[1]
HOME = ROOT / "pages" / "0_홈.py"
PRICE_PAGE = "pages/1_대시보드.py"
NEWS_PAGE = "pages/20_병원_News_Radar.py"
MEDTECH_PAGE = "pages/23_의료기술_지도.py"
RECENT_KEY = "home_recent_searches"
HANDOFF_KEY = "purchase_workspace_handoff_v1"


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """저장된 뉴스 목록이 없는 곳을 가리키고(원격 목록을 내려받지 않는다), 화면 안의 캐시는 시험마다 비운다."""

    from purchase_price.config import get_settings

    monkeypatch.setenv("NEWS_RADAR_INDEX_PATH", str(tmp_path / "no-news.json.gz"))
    monkeypatch.delenv("PRICE_CHECK_MEDTECH_MAP", raising=False)
    get_settings.cache_clear()
    streamlit.cache_data.clear()
    yield
    streamlit.cache_data.clear()
    get_settings.cache_clear()


@pytest.fixture
def switched(monkeypatch) -> list[tuple[str, dict | None]]:
    """st.switch_page 를 가로챈다: AppTest 는 메뉴에 등록된 화면이 없어 실제 이동을 못 한다."""

    calls: list[tuple[str, dict | None]] = []

    def fake(page, *, query_params=None):
        calls.append((str(page), None if query_params is None else dict(query_params)))

    monkeypatch.setattr(streamlit, "switch_page", fake)
    return calls


@pytest.fixture
def links(monkeypatch) -> list[tuple[str, str, dict | None]]:
    """st.page_link 가 받은 (화면 경로, 글, 주소 값)."""

    seen: list[tuple[str, str, dict | None]] = []
    monkeypatch.setattr(
        streamlit, "page_link", lambda page, *, label, query_params=None, **kw: seen.append((str(page), label, query_params))
    )
    return seen


def _run(recent: object = None, **state) -> AppTest:
    app = AppTest.from_file(str(HOME), default_timeout=60)
    if recent is not None:
        app.session_state[RECENT_KEY] = recent
    for key, value in state.items():
        app.session_state[key] = value
    app.run()
    assert not app.exception, [str(item.value) for item in app.exception]
    return app


def _html(app: AppTest) -> str:
    return "\n".join(str(m.value) for m in app.markdown)


def _captions(app: AppTest) -> list[str]:
    return [str(c.value) for c in app.caption]


def _input(app: AppTest, label: str):
    return next(t for t in app.text_input if t.label == label)


def _button(app: AppTest, label: str):
    return next(b for b in app.button if b.label == label)


def _record(query: str = "M40", **kw) -> dict:
    record = recent_reviews.records([(query, "09:00")])[0]
    record.update(at=datetime.now(recent_reviews.KST).replace(microsecond=0).isoformat(timespec="seconds"))
    record.update(kw)
    return record


# ── 순수 함수: 가격 조사 화면으로 넘기기 전의 준비 ──


def test_stage_open_strips_the_query_and_clears_the_previous_result() -> None:
    state = {recent_reviews.RESULT_KEY: {"old": 1}, recent_reviews.OPEN_QUOTE_KEY: ("X", "1", "")}
    assert recent_reviews.stage_open(state, "  M40  ", quote_text="650만", period_label="최근 1년") == "M40"
    assert recent_reviews.RESULT_KEY not in state
    assert state[recent_reviews.OPEN_QUOTE_KEY] == ("M40", "650만", "최근 1년")  # 가격 조사 화면이 검색어와 견준다


def test_stage_open_without_quote_or_period_drops_the_one_time_value() -> None:
    state = {recent_reviews.OPEN_QUOTE_KEY: ("X", "1", "")}
    assert recent_reviews.stage_open(state, "M40") == "M40"
    assert recent_reviews.OPEN_QUOTE_KEY not in state
    assert recent_reviews.stage_open({}, "   ") == ""


def test_stage_open_drops_a_quote_review_handoff_left_in_the_session() -> None:
    # 견적서 검토가 넘긴 품목이 남아 있으면 가격 조사 화면이 주소의 검색어보다 먼저 쓴다.
    for query in ("M40", ""):
        state = {HANDOFF_KEY: {"model_name": "OLD", "source": "quote_review"}}
        recent_reviews.stage_open(state, query, quote_text="650만")
        assert HANDOFF_KEY not in state


def test_session_keys_match_the_price_page_and_a_marker_exists() -> None:
    price = (ROOT / "pages" / "1_대시보드.py").read_text(encoding="utf-8")
    result = re.search(r'^HOME_SEARCH_STATE_KEY = "([^"]+)"', price, re.M)
    quote = re.search(r'^HOME_OPEN_QUOTE_KEY = "([^"]+)"', price, re.M)
    assert result and result.group(1) == recent_reviews.RESULT_KEY
    assert quote and quote.group(1) == recent_reviews.OPEN_QUOTE_KEY
    assert recent_reviews.RECENT_REVIEWS_STAGE_OPEN_V1 is True


# ── 머리글 · 날짜 ──


def test_header_is_the_app_name_with_todays_korean_date() -> None:
    html = _html(_run())
    assert '<div class="pc-title">병원 구매정보 도우미</div>' in html
    today = medtech_map.today_kst()
    weekday = "월화수목금토일"[today.weekday()]
    assert f"{today.year}년 {today.month}월 {today.day}일 {weekday}요일" in html
    assert "구매 업무와 병원 경영 정보를 한곳에서 확인합니다." not in html


# ── 가격 조사 시작 칸 ──


def test_start_box_has_search_quote_one_button_and_the_quote_review_entry() -> None:
    app = _run()
    html = _html(app)
    assert "가격 조사" in html and "견적서로 여러 품목 한 번에" in html
    assert _input(app, "검색어").placeholder == "모델명 · 품목명 · 업체명 · 허가번호"
    assert _input(app, "견적 단가 (선택)").value == ""
    assert [b.label for b in app.button] == ["가격 조사", "견적서 올리기"]
    assert len(app.file_uploader) == 0  # 올리는 칸은 가격 조사 시작 화면에 있다
    assert "부가세" not in html and "부가세" not in " ".join(_captions(app))


def test_empty_query_stays_on_home_and_says_so(switched) -> None:
    app = _run()
    _input(app, "검색어").set_value("   ")
    _button(app, "가격 조사").click().run()
    assert switched == []
    assert any("검색어" in str(w.value) for w in app.warning)


def test_unreadable_quote_shows_the_price_screens_message_and_stays(switched) -> None:
    app = _run()
    _input(app, "검색어").set_value("M40")
    _input(app, "견적 단가 (선택)").set_value("abc")
    _button(app, "가격 조사").click().run()
    assert switched == []
    assert any(quote_input.MSG_NOT_NUMBER in str(w.value) for w in app.warning)
    assert recent_reviews.OPEN_QUOTE_KEY not in app.session_state


def test_query_only_opens_the_price_screen_on_that_search(switched) -> None:
    app = _run(**{recent_reviews.RESULT_KEY: {"old": 1}, recent_reviews.OPEN_QUOTE_KEY: ("OLD", "1", "")})
    _input(app, "검색어").set_value("  M40 ")
    _button(app, "가격 조사").click().run()
    assert switched == [(PRICE_PAGE, {"q": "M40"})]
    assert recent_reviews.RESULT_KEY not in app.session_state  # 이전 결과가 남아 새 검색을 건너뛰지 않게
    assert recent_reviews.OPEN_QUOTE_KEY not in app.session_state


def test_query_and_quote_hand_the_quote_over_the_session_not_the_address(switched) -> None:
    app = _run()
    _input(app, "검색어").set_value("M40")
    _input(app, "견적 단가 (선택)").set_value("650만")
    _button(app, "가격 조사").click().run()
    assert switched == [(PRICE_PAGE, {"q": "M40"})]  # 주소에는 검색어뿐
    assert app.session_state[recent_reviews.OPEN_QUOTE_KEY] == ("M40", "650만", "")


def test_handoff_left_by_the_quote_review_is_dropped_by_each_way_out_of_home(switched) -> None:
    handoff = {HANDOFF_KEY: {"model_name": "OLD", "quote_unit_price": 42, "source": "quote_review"}}
    app = _run(**handoff)
    _input(app, "검색어").set_value("NEW")
    _button(app, "가격 조사").click().run()
    assert HANDOFF_KEY not in app.session_state
    app = _run([_record("M40")], **handoff)
    app.session_state["today_recent_table::v0"] = {"selection": {"rows": [0], "columns": []}}
    app.run()
    assert HANDOFF_KEY not in app.session_state
    app = _run(**handoff)
    _button(app, "견적서 올리기").click().run()
    assert HANDOFF_KEY not in app.session_state


def test_price_screen_searches_the_home_query_not_a_left_over_quote_review_item(monkeypatch) -> None:
    """Home.py 를 실제 메뉴·실제 st.switch_page 로 돌려 받는 쪽까지 본다. 조회만 가짜다(식별 조회 첫 걸음에서 멈춘다)."""

    from purchase_price.services import search_routing

    looked_up: list[str] = []

    def stop_at_lookup(text, *args, **kwargs):
        looked_up.append(str(text))
        raise ValueError("조회 대체")  # 가격 조사 화면이 경고로 받아 넘기는 오류

    monkeypatch.setattr(search_routing, "parse_permit_number", stop_at_lookup)
    app = AppTest.from_file(str(ROOT / "Home.py"), default_timeout=90)
    app.session_state[HANDOFF_KEY] = {"model_name": "OLD", "quote_unit_price": 42, "source": "quote_review"}
    app.switch_page("pages/0_홈.py").run()
    assert not app.exception, [str(item.value) for item in app.exception]
    _input(app, "검색어").set_value("NEW")
    _input(app, "견적 단가 (선택)").set_value("111")
    _button(app, "가격 조사").click().run()
    assert not app.exception, [str(item.value) for item in app.exception]
    assert app.query_params["q"] == "NEW"  # 주소에는 검색어만
    assert looked_up == ["NEW"]  # 옛 품목(OLD)으로 조회하지 않는다
    assert HANDOFF_KEY not in app.session_state


def test_upload_button_opens_the_start_screen_without_an_old_result(switched) -> None:
    app = _run(**{recent_reviews.RESULT_KEY: {"old": 1}, recent_reviews.OPEN_QUOTE_KEY: ("OLD", "1", "")})
    _button(app, "견적서 올리기").click().run()
    assert switched == [(PRICE_PAGE, None)]
    assert recent_reviews.RESULT_KEY not in app.session_state
    assert recent_reviews.OPEN_QUOTE_KEY not in app.session_state


# ── 최근 검토 ──


def test_no_records_shows_one_line_instead_of_a_table() -> None:
    app = _run()
    assert len(app.dataframe) == 0
    assert "이 창에서 조사한 것이 여기에 남습니다." in _captions(app)


def test_recent_table_uses_the_same_cells_as_the_price_start_screen() -> None:
    records = [
        _record(display="환자감시장치 · 가업체", status="check", label="확인 필요", percent="47.7", quote="6500000", unit_phrase="1대"),
        _record("DFM100", status=""),
        ("OLD", "14:05"),
    ]
    app = _run(records)
    items = recent_reviews.records(records)
    expected = recent_reviews.table_rows(items, datetime.now(recent_reviews.KST))
    table = app.dataframe[0].value
    assert list(table.columns) == list(recent_reviews.COLUMNS)
    assert table.to_dict("records") == expected
    assert table.iloc[0].tolist()[:3] == ["M40 · 환자감시장치 · 가업체", "확인 필요 +47.7%", "1대당 6,500,000원"]
    assert "최근 검토" in _html(app)


def test_recent_table_shows_every_record_not_only_three() -> None:
    app = _run([(f"Q{n}", "09:00") for n in range(5)])
    assert len(app.dataframe[0].value) == 5


def test_picking_a_row_reopens_that_search_with_its_quote_and_period(switched) -> None:
    app = _run([_record("M40", quote="6500000", period="최근 5년"), ("OLD", "14:05")])
    app.session_state["today_recent_table::v0"] = {"selection": {"rows": [0], "columns": []}}
    app.run()
    assert not app.exception, [str(item.value) for item in app.exception]
    assert switched == [(PRICE_PAGE, {"q": "M40"})]
    assert app.session_state[recent_reviews.OPEN_QUOTE_KEY] == ("M40", "6500000", "최근 5년")
    assert app.session_state["today_recent_table::version"] == 1  # 같은 행이 되풀이해 열리지 않게 표 key 판을 올린다


# ── 참고 소식: 뉴스 · 고시 ──


def test_reference_has_news_and_notices_only() -> None:
    html = _html(_run())
    assert re.findall(r"<h4>(.*?)</h4>", html) == ["병원 뉴스", "신의료기술 고시"]
    assert "사전규격" not in html and "공시 기준" not in html
    assert "아직 자동 수집 자료가 없습니다. 다음 자동 확인 뒤 표시됩니다." in html  # 저장 목록이 아직 없을 때


def _fake_notices(monkeypatch, rows: list[tuple[str, date, str]] | Exception) -> None:
    def recently_started(cards, today, *, limit):
        if isinstance(rows, Exception):
            raise rows
        return tuple(
            SimpleNamespace(item=SimpleNamespace(tech_id=i, start=start, title=title), curation=None)
            for i, start, title in rows[:limit]
        )

    monkeypatch.setattr(medtech, "load_catalog", lambda *args, **kwargs: ())
    monkeypatch.setattr(medtech, "recently_started", recently_started)


def test_each_notice_line_opens_its_own_detail_newest_first(monkeypatch, links) -> None:
    _fake_notices(monkeypatch, [("t2", date(2026, 12, 1), "새 기술"), ("t1", date(2026, 11, 1), "앞 기술")])
    _run()
    assert [(page, label, params) for page, label, params in links] == [
        (NEWS_PAGE, "병원 뉴스 모두 보기", None),
        (MEDTECH_PAGE, ":gray[2026.12.01]  새 기술", {"tech": "t2"}),
        (MEDTECH_PAGE, ":gray[2026.11.01]  앞 기술", {"tech": "t1"}),
        (MEDTECH_PAGE, "신의료기술 고시 모두 보기", None),
    ]


def test_committed_notices_are_listed_newest_first(links) -> None:
    _run()
    starts = re.findall(r":gray\[([\d.]+)\]", " ".join(label for _, label, _ in links))
    assert len(starts) == 5 and starts == sorted(starts, reverse=True)


def test_reference_skips_the_medtech_screen_when_it_is_off(monkeypatch, links) -> None:
    monkeypatch.setenv("PRICE_CHECK_MEDTECH_MAP", "0")
    html = _html(_run())
    assert "<h4>신의료기술 고시</h4>" not in html and "<h4>병원 뉴스</h4>" in html
    assert [page for page, _, _ in links] == [NEWS_PAGE]


def test_notices_say_none_when_nothing_is_active(monkeypatch) -> None:
    _fake_notices(monkeypatch, [])
    assert "지금 고시 기간 중인 기술이 없습니다." in _html(_run())


def test_notices_say_unreadable_when_the_data_cannot_be_read(monkeypatch) -> None:
    _fake_notices(monkeypatch, RuntimeError("broken"))
    assert "고시 자료를 읽지 못했습니다." in _html(_run())


def test_news_cell_says_not_checked_when_the_stored_list_cannot_be_read(tmp_path, monkeypatch) -> None:
    from purchase_price.config import get_settings

    broken = tmp_path / "news.json.gz"
    broken.write_bytes(b"not gzip")
    monkeypatch.setenv("NEWS_RADAR_INDEX_PATH", str(broken))
    get_settings.cache_clear()
    html = _html(_run())
    assert "확인 안 됨" in html and "자동 수집 자료를 불러오지 못했습니다." in html


def test_news_cell_falls_back_to_this_sessions_check_without_a_stored_list(monkeypatch) -> None:
    from purchase_price.services import news_radar_index as nri

    monkeypatch.setattr(nri, "resolve_store", lambda settings: None)
    html = _html(_run())
    assert "<h4>병원 뉴스</h4>" in html and "새 관심기사" in html


# ── 없앤 것 · 맨 아래 한 줄 ──


def test_old_cards_and_group_headings_are_gone() -> None:
    html = _html(_run())
    for old in ("pc-home-card", "오늘의 현황", "구매 업무", "병원 경영 정보", "이번 접속 최근 조사"):
        assert old not in html
    source = HOME.read_text(encoding="utf-8")
    assert "_card_row" not in source and "height=142" not in source
    assert "container(border=True, height" not in source


def test_footer_line_says_where_recent_reviews_stay() -> None:
    app = _run()
    assert any("최근 검토는 이 브라우저 창에만 남습니다." in text for text in _captions(app) + [_html(app)])


def test_news_cell_says_not_checked_when_the_keyword_list_cannot_be_read(tmp_path, monkeypatch) -> None:
    from purchase_price.config import get_settings
    from purchase_price.services import news_radar as radar
    from purchase_price.services import news_radar_index as nri

    path = tmp_path / "news.json.gz"
    nri.LocalNewsRadarStore(path).write_index(nri.NewsRadarIndex())
    monkeypatch.setenv("NEWS_RADAR_INDEX_PATH", str(path))
    get_settings.cache_clear()

    def broken(*args, **kwargs):
        raise OSError("keywords unreadable")

    monkeypatch.setattr(radar, "load_keyword_groups", broken)
    app = _run()  # 예외 없이 그려져야 한다
    html = _html(app)
    assert "확인 안 됨" in html and "자동 수집 자료를 불러오지 못했습니다." in html
    assert "<h4>신의료기술 고시</h4>" in html
    assert any("최근 검토는 이 브라우저 창에만 남습니다." in text for text in _captions(app) + [html])


def test_news_cell_shows_five_latest_keyword_articles_newest_first_without_bars(tmp_path, monkeypatch) -> None:
    from datetime import UTC, timedelta

    from purchase_price.config import get_settings
    from purchase_price.services import news_radar as radar
    from purchase_price.services import news_radar_index as nri

    now = datetime.now(UTC).replace(microsecond=0)

    def make(article_id: str, title: str, minutes_ago: int, domain: str = "news.example") -> radar.NewsEntry:
        when = now - timedelta(minutes=minutes_ago)
        return radar.NewsEntry(article_id, title, f"https://{domain}/{article_id}", "", domain, when, ("k",), when)

    # 가장 최신이지만 제목에 키워드가 없는 기사 1건 + 가장 오래됐지만 우리병원·전문지인 기사 1건 + 일반 키워드 기사 6건.
    entries = [
        make("body-only", "제목 무관 소식", 1),
        make("a1", "병원 AI 도입 소식 1", 2),
        make("a2", "병원 AI 도입 소식 2", 3),
        make("a3", "병원 AI 도입 소식 3", 4),
        make("a4", "병원 AI 도입 소식 4", 5),
        make("a5", "병원 AI 도입 소식 5", 6),
        make("a6", "병원 AI 도입 소식 6", 7),
        make("old-ours", "부산백병원 오래된 소식", 30, "dailymedi.com"),
    ]
    run = nri.CollectionRun(now, now, 1, 1, 0, 8, 0)
    index = nri.NewsRadarIndex(generated_at=now, items={e.article_id: e for e in entries}, runs=[run])
    path = tmp_path / "news.json.gz"
    nri.LocalNewsRadarStore(path).write_index(index)
    monkeypatch.setenv("NEWS_RADAR_INDEX_PATH", str(path))
    get_settings.cache_clear()

    html = _html(_run())
    assert "<h4>병원 뉴스</h4><span>최신 기사</span>" in html
    assert "주요 이슈" not in html and "많이 보도된 순" not in html
    assert re.findall(r'<div class="pc-home-group">(.*?)</div>', html) == ["부산백병원", "그 밖의 최신 기사"]
    list_html = "".join(re.findall(r'<ul class="pc-issues">(.*?)</ul>', html))
    assert "<i" not in list_html and "<u" not in list_html and "매체" not in list_html
    assert "제목 무관 소식" not in list_html
    assert "소식 5" not in list_html
    shown = [re.sub(r"</?b>", "", text) for text in re.findall(r"<a [^>]+>(.*?)</a>", list_html)]
    assert shown == ["부산백병원 오래된 소식", *(f"병원 AI 도입 소식 {n}" for n in range(1, 5))]
    assert len(re.findall(r"<em>\d{2}-\d{2} \d{2}:\d{2}</em>", list_html)) == 5
    assert "오늘 기사 " in html and " · 자동 확인 " in html


@pytest.mark.parametrize(("ours", "shown_ours", "shown_others"), [(4, 3, 2), (1, 1, 4), (0, 0, 5)])
def test_home_news_puts_busan_paik_first_and_fills_five(tmp_path, monkeypatch, ours, shown_ours, shown_others) -> None:
    from purchase_price.config import get_settings
    from purchase_price.services import news_radar as radar
    from purchase_price.services import news_radar_index as nri

    now = datetime.now(UTC)
    titles = [f"부산백병원 소식 {n}" for n in range(ours)] + [f"병원 AI 도입 소식 {n}" for n in range(6)]
    items = {
        str(i): radar.NewsEntry(str(i), t, f"https://news.example/{i}", "", "news.example",
                                now - timedelta(minutes=i), ("k",), now)
        for i, t in enumerate(titles)
    }
    path = tmp_path / "news.json.gz"
    run = nri.CollectionRun(now, now, 1, 1, 0, len(items), 0)
    nri.LocalNewsRadarStore(path).write_index(nri.NewsRadarIndex(generated_at=now, items=items, runs=[run]))
    monkeypatch.setenv("NEWS_RADAR_INDEX_PATH", str(path))
    get_settings.cache_clear()

    html = _html(_run())
    blocks = re.findall(r'<ul class="pc-issues">(.*?)</ul>', html)
    assert [block.count("<li>") for block in blocks] == [n for n in (shown_ours, shown_others) if n]
    assert ('<div class="pc-home-group">부산백병원</div>' in html) is bool(ours)


def test_home_reloads_every_news_module_when_the_radar_copy_is_old(monkeypatch) -> None:
    from purchase_price.services import news_radar as radar

    for name in ("services.news_radar_index", "services.news_alerts", "ui.news_board"):
        importlib.import_module(f"purchase_price.{name}")
    reloaded: list[str] = []
    monkeypatch.setattr(radar, "MODULES_REVISION", "old")
    monkeypatch.setattr(importlib, "reload", lambda module: reloaded.append(module.__name__) or module)
    _run()
    assert [name for name in reloaded if "news" in name] == [
        f"purchase_price.{name}"
        for name in ("services.news_radar", "services.news_radar_index", "services.news_alerts", "ui.news_board")
    ]


def test_home_reloads_stale_news_board_without_article_list_html(monkeypatch) -> None:
    import sys
    import types

    ui_pkg = importlib.import_module("purchase_price.ui")
    real = importlib.import_module("purchase_price.ui.news_board")
    stale = types.ModuleType("purchase_price.ui.news_board")
    stale.__file__ = real.__file__
    monkeypatch.setitem(sys.modules, "purchase_price.ui.news_board", stale)
    monkeypatch.setattr(ui_pkg, "news_board", stale)
    _run()
    assert hasattr(stale, "article_list_html")
    assert hasattr(sys.modules["purchase_price.ui.news_board"], "article_list_html")
    assert hasattr(ui_pkg.news_board, "article_list_html")


def test_home_source_never_uses_issues_or_by_priority() -> None:
    source = HOME.read_text(encoding="utf-8")
    assert "recent_news_issues" not in source
    assert "by_priority" not in source
    assert "issue_list_html" not in source


def test_home_survives_every_source_failing(monkeypatch) -> None:
    from purchase_price.services import news_radar_index as nri

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(nri, "resolve_store", boom)
    monkeypatch.setattr(medtech, "load_catalog", boom)
    html = _html(_run("garbage"))
    assert "새 관심기사" in html and "고시 자료를 읽지 못했습니다." in html
