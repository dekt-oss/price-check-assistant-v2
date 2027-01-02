"""News Radar page reads a stored list (local file override) and keeps statuses in the browser."""

from __future__ import annotations

import importlib
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from purchase_price.clients.naver_news import NaverNewsItem
from purchase_price.config import get_settings
from purchase_price.services import news_radar as radar
from purchase_price.services import news_radar_index as nri
from purchase_price.services import news_subscriptions as subs
from purchase_price.ui import news_marks

AppTest = importlib.import_module("streamlit.testing.v1").AppTest
PAGE = Path(__file__).resolve().parents[1] / "pages" / "20_병원_News_Radar.py"
FINISHED = datetime.now(UTC).replace(microsecond=0)


@pytest.fixture
def stored_list(tmp_path, monkeypatch):
    index_path = tmp_path / "news.json.gz"
    keyword = radar.Keyword("부산백병원", "our_hospital", "우리병원", "immediate")
    failing = radar.Keyword("병원 AI 도입", "ai_digital", "AI·디지털", "daily")
    index = nri.NewsRadarIndex()

    def search(text, display):
        if text == failing.text:
            from purchase_price.clients.naver_news import NaverNewsClientError

            raise NaverNewsClientError("NAVER 뉴스 검색 오류 HTTP 500", status_code=500)
        titles = (
            "부산백병원 원내 약 조제 알림톡 서비스 운영",
            "부산백병원 원내약 조제현황 알림톡 서비스",
            "약 나왔어요 부산백병원 조제 알림톡 운영",
        )
        return [
            NaverNewsItem(title, "", f"https://a.kr/{n}", FINISHED, "a.kr")
            for n, title in enumerate(titles)
        ]

    groups = (
        radar.KeywordGroup("our_hospital", "우리병원", True, (keyword,)),
        radar.KeywordGroup("ai_digital", "AI·디지털", True, (failing,)),
    )
    nri.collect(index, [keyword, failing], search, groups=groups, clock=lambda: FINISHED)
    nri.LocalNewsRadarStore(index_path).write_index(index)
    monkeypatch.setenv("NEWS_RADAR_INDEX_PATH", str(index_path))
    get_settings.cache_clear()
    yield index_path
    get_settings.cache_clear()


def _run() -> AppTest:
    app = AppTest.from_file(str(PAGE), default_timeout=30)
    app.run()
    assert [item.value for item in app.exception] == []
    return app


def _captions(app: AppTest) -> list[str]:
    return [item.value for item in app.caption]


def _rows(app: AppTest) -> list[str]:
    """화면의 기사 줄 하나하나(상자는 한 markdown 에 여러 줄이 들어 있다)."""

    return [
        row
        for item in app.markdown
        for row in re.findall(r'<div class="nb-art.*?</div></div></div>', str(item.value))
    ]


def _pick(app: AppTest, topic: str) -> None:
    app.session_state["news_radar_topic"] = topic
    app.run()
    assert [item.value for item in app.exception] == []


def _stars(app: AppTest) -> list:
    return [b for b in app.button if b.label in ("☆", "★")]


def _option_texts(app: AppTest) -> list[str]:
    return [option.content for option in app.button_group[0].proto.options]


def _write_entries(stored_list, *specs: tuple[str, str, int]) -> None:
    """(id, 지어낸 제목, 몇 시간 전) 목록으로 저장 자료를 바꾼다."""

    import streamlit as st

    items = {
        key: radar.NewsEntry(
            key, title, f"https://news.example/{key}", "", "news.example",
            FINISHED - timedelta(hours=hours), (), FINISHED - timedelta(hours=hours),
        )
        for key, title, hours in specs
    }
    nri.LocalNewsRadarStore(stored_list).write_index(nri.NewsRadarIndex(generated_at=FINISHED, items=items))
    st.cache_data.clear()  # 화면이 5분 동안 읽은 자료를 기억한다


def test_page_shows_stored_articles_and_collection_status_in_korean_time(stored_list) -> None:
    app = _run()
    captions = _captions(app)
    status = next(text for text in captions if text.startswith("자동 수집 상태"))
    assert radar.seoul_time_text(FINISHED, "%H:%M") in status
    assert "키워드 2개 중 1개 확인" in status
    # 실패한 키워드는 접기 밖 경고로만 한 번 적는다.
    assert "확인 못 한 키워드" not in status
    assert [w.value for w in app.warning if "확인 못 한 키워드: 병원 AI 도입" in w.value]
    assert "별표는 이 브라우저에만 30일 동안 저장됩니다. 기사는 3주까지만 보관됩니다." in captions
    assert f"마지막 확인 {radar.seoul_time_text(FINISHED)}" in captions
    assert not any("키워드 확인" in text or "문자" in text or "읽지 않은" in text for text in captions)
    assert len(app.selectbox) == 0 and len(app.multiselect) == 0
    assert all("HTTP 500" not in warning.value for warning in app.warning)
    assert all("HTTP 500" not in caption for caption in captions)


def test_front_has_five_boxes_and_every_row_has_date_and_time(stored_list) -> None:
    _write_entries(
        stored_list,
        *((f"ai{n}", f"가나병원 AI 도입 {n}번", n) for n in range(7)),
        ("paik", "부산백병원 새 소식", 1),
        ("peer", "동아대병원 새 소식", 2),
        ("buy", "가나 의료기기 회수", 3),
    )
    app = _run()
    titles = [
        re.search(r'pc-section-title">([^<]+)<', str(m.value)).group(1)
        for m in app.markdown
        if '<div class="pc-section-title">' in str(m.value)
    ]
    assert titles == ["부산백병원", "다른 백병원", "부산 병원", "구매·안전", "경영·정책", "AI·디지털"]
    rows = _rows(app)
    assert len(rows) == 8  # 1 + 1 + 1 + 0 + 5
    assert all(re.search(r"<span>\d\d-\d\d \([월화수목금토일]\)</span><span>\d\d:\d\d</span>", row) for row in rows)
    assert "최근 3주 기사가 없습니다." in [str(m.value) for m in app.markdown]
    assert _option_texts(app) == [
        "한눈에", "부산백병원 1", "다른 백병원 0", "부산 병원 1", "구매·안전 1", "경영·정책 0", "AI·디지털 7", "★ 담은 기사 0",
    ]
    assert not _stars(app)

    next(b for b in app.button if b.label == "7건 모두 보기").click().run()
    assert app.session_state["news_radar_topic"] == "AI·디지털"
    assert len(_rows(app)) == 7 and len(_stars(app)) == 7
    assert not any("nb-topic" in row for row in _rows(app))

    app.session_state["news_radar_topic"] = None  # 선택을 풀면 한눈에
    app.run()
    assert app.session_state["news_radar_topic"] == "한눈에"


def test_list_shows_thirty_then_more_and_resets_on_change(stored_list) -> None:
    _write_entries(stored_list, *((f"ai{n}", f"가나병원 AI 도입 {n}번", n) for n in range(35)))
    app = _run()
    _pick(app, "AI·디지털")
    assert len(_rows(app)) == 30
    next(b for b in app.button if b.label == "30건 더 보기").click().run()
    assert len(_rows(app)) == 35
    _pick(app, "한눈에")
    _pick(app, "AI·디지털")
    assert len(_rows(app)) == 30


def test_search_lists_all_topics_and_keeps_the_picked_topic(stored_list) -> None:
    _write_entries(
        stored_list,
        ("a", "부산백병원 회의 소식", 2),
        ("b", "가나병원 AI 도입 회의", 1),
        ("c", "가나병원 AI 도입 다른 일", 3),
    )
    app = _run()
    app.text_input(key="news_radar_query").input("회 의").run()
    rows = _rows(app)
    assert ["AI 도입 회의" in rows[0], "부산백병원 회의" in rows[1], len(rows)] == [True, True, 2]
    assert '<span class="nb-topic">AI·디지털</span>' in rows[0] and '<span class="nb-topic">부산백병원</span>' in rows[1]
    assert "AI·디지털 1" in _option_texts(app)

    _pick(app, "AI·디지털")
    app.text_input(key="news_radar_query").input("").run()
    assert app.session_state["news_radar_topic"] == "AI·디지털" and len(_rows(app)) == 2
    app.text_input(key="news_radar_query").input("news.example").run()  # 주소로도 찾는다
    assert len(_rows(app)) == 2


def test_search_finds_the_press_name_and_shows_it(stored_list, monkeypatch) -> None:
    monkeypatch.setattr(radar, "_press_names", lambda: {"news.example": "가나일보"})
    _write_entries(stored_list, ("a", "부산백병원 회의 소식", 2))
    app = _run()
    app.text_input(key="news_radar_query").input("가나 일보").run()
    assert len(_rows(app)) == 1 and "가나일보" in _rows(app)[0]


def test_body_only_results_appear_as_other_only_when_asked(stored_list) -> None:
    _write_entries(stored_list, ("x", "관계없는 제목", 1))
    app = _run()
    assert not any(text.startswith("기타") for text in _option_texts(app)) and not _rows(app)
    app.checkbox(key="news_radar_body_only").check().run()
    assert "기타 1" in _option_texts(app)
    _pick(app, "기타")
    assert "제목에 키워드 없음" in _rows(app)[0]
    app.checkbox(key="news_radar_body_only").uncheck().run()
    assert app.session_state["news_radar_topic"] == "한눈에"


def test_stale_warning_threshold_covers_the_overnight_pause() -> None:
    assert "STALE_AFTER = timedelta(hours=10)" in PAGE.read_text(encoding="utf-8")
    assert "06~22시 2시간마다 자동 확인" in PAGE.read_text(encoding="utf-8")


def _fake_browser(monkeypatch, browser: dict) -> list:
    """부품 대신 단추를 둔다. 누르면 실제처럼 화면 실행 전에 브라우저 값이 들어오고 콜백이 돈다."""

    import streamlit as st

    sent: list = []

    def sync(marks, on_load):
        sent.append(None if marks is None else dict(marks))

        def deliver():
            st.session_state[news_marks.COMPONENT_KEY] = {"marks": dict(browser)}
            on_load()

        st.button("브라우저 값", on_click=deliver)

    monkeypatch.setattr(news_marks, "sync", sync)
    return sent


def _deliver(app: AppTest) -> None:
    next(b for b in app.button if b.label == "브라우저 값").click().run()
    assert [item.value for item in app.exception] == []


def test_browser_marks_are_loaded_before_anything_is_written(stored_list, monkeypatch) -> None:
    browser: dict = {}
    sent = _fake_browser(monkeypatch, browser)
    _write_entries(stored_list, ("a", "부산백병원 가", 1), ("b", "부산백병원 나", 2))
    app = _run()
    assert sent == [None] and "★ 담은 기사 0" in _option_texts(app)

    browser.update({"a": radar.STATUS_IMPORTANT, "b": radar.STATUS_IGNORED})
    _deliver(app)

    assert "★ 담은 기사 1" in _option_texts(app)
    assert len(_rows(app)) == 2  # 저장된 관심없음 기사도 보인다
    assert sent[-1] == {}  # 불러온 값은 다시 쓰지 않는다


def test_star_puts_the_article_in_the_kept_list_and_is_saved(stored_list, monkeypatch) -> None:
    browser: dict = {}
    sent = _fake_browser(monkeypatch, browser)
    _write_entries(stored_list, ("a", "부산백병원 가", 1), ("b", "부산백병원 나", 2))
    app = _run()
    _deliver(app)
    _pick(app, "부산백병원")

    app.button(key="news_star_a").click().run()
    assert app.button(key="news_star_a").label == "★" and sent[-1] == {"a": radar.STATUS_IMPORTANT}
    _pick(app, "담은 기사")
    assert len(_rows(app)) == 1 and "부산백병원 가" in _rows(app)[0] and "nb-topic" in _rows(app)[0]

    app.button(key="news_star_a").click().run()
    assert sent[-1] == {"a": radar.STATUS_NEW} and not _rows(app)


def test_star_chosen_before_the_browser_answers_wins(stored_list, monkeypatch) -> None:
    browser: dict = {}
    sent = _fake_browser(monkeypatch, browser)
    _write_entries(stored_list, ("a", "부산백병원 가", 1))
    app = _run()
    _pick(app, "부산백병원")
    app.button(key="news_star_a").click().run()
    assert sent[-1] is None

    browser["a"] = radar.STATUS_IGNORED
    _deliver(app)

    assert sent[-1] == {"a": radar.STATUS_IMPORTANT}


def test_only_clicked_marks_are_written_back(stored_list, monkeypatch) -> None:
    browser = {"a": radar.STATUS_IMPORTANT}
    sent = _fake_browser(monkeypatch, browser)
    _write_entries(stored_list, ("a", "부산백병원 가", 1), ("b", "부산백병원 나", 2))
    app = _run()
    _deliver(app)
    _pick(app, "부산백병원")

    app.button(key="news_star_b").click().run()

    assert sent[-1] == {"b": radar.STATUS_IMPORTANT}  # 다른 탭에서 취소한 a 의 별표를 되살리지 않는다


def test_loaded_drops_unknown_browser_values(monkeypatch) -> None:
    import streamlit as st

    marks = {"a": "read", "b": "starred", "c": 1, "d": ["read"], 5: "read"}
    monkeypatch.setattr(st, "session_state", {news_marks.COMPONENT_KEY: {"marks": marks}})
    assert news_marks.loaded() == {"a": "read"}
    monkeypatch.setattr(st, "session_state", {news_marks.COMPONENT_KEY: {"marks": "read"}})
    assert news_marks.loaded() == {}


def test_no_shared_status_file_is_left_in_app_or_collector() -> None:
    root = PAGE.parents[1]
    for path in (
        PAGE,
        root / "src/purchase_price/services/news_radar_index.py",
        root / "src/purchase_price/scripts/collect_news_radar.py",
        root / "src/purchase_price/ui/news_marks.py",
    ):
        assert "status.json" not in path.read_text(encoding="utf-8"), path.name


def test_page_has_no_sort_control_and_shows_articles_newest_first(stored_list) -> None:
    _write_entries(
        stored_list,
        ("old", "병원 AI 도입 가 소식", 5),
        ("mid", "병원 AI 도입 나 소식", 3),
        ("new", "병원 AI 도입 다 소식", 1),
    )
    app = _run()
    _pick(app, "AI·디지털")
    assert not any(radio.label == "정렬" for radio in app.radio)
    assert "네이버 뉴스 검색 결과를 나온 시간 순서대로 보여 줍니다." in _captions(app)
    assert [
        next(label for label in ("다 소식", "나 소식", "가 소식") if label in row) for row in _rows(app)
    ] == ["다 소식", "나 소식", "가 소식"]


def test_page_uses_neutral_title_mismatch_wording() -> None:
    board = PAGE.parents[1] / "src/purchase_price/ui/news_board.py"
    source = PAGE.read_text(encoding="utf-8") + board.read_text(encoding="utf-8")

    assert "본문에서만 언급" not in source
    assert "제목에 키워드 없음" in source


def test_page_shows_no_issue_box_or_more_issues_button_even_with_many_issues(stored_list) -> None:
    import dataclasses

    store = nri.LocalNewsRadarStore(stored_list)
    index = store.read_index()
    base = index.issues[0]
    index.issues = tuple(dataclasses.replace(base, issue_id=f"x{i}", title=f"이슈 {i}") for i in range(7))
    store.write_index(index)

    app = _run()
    assert not any("나머지 이슈" in b.label for b in app.button)
    visible = "\n".join(
        [*(str(m.value) for m in app.markdown), *(i.value for i in app.info), *(w.value for w in app.warning)]
    )
    assert "주요 이슈" not in visible and "이슈 0" not in visible


def test_page_source_never_uses_issues_or_by_priority() -> None:
    source = PAGE.read_text(encoding="utf-8")
    assert "recent_news_issues" not in source
    assert "by_priority" not in source
    assert "SORT_EXPLANATIONS" not in source
    assert 'NEWS_PAGE_REVISION = "2027-01-03-busanpaik-first"' in source
    assert '"purchase_price.ui.news_board"' in source
    assert radar.MODULES_REVISION == "2027-01-03-busanpaik-first"


def test_page_survives_a_stale_theme_copy_without_board_parts(stored_list, monkeypatch) -> None:
    import sys
    import types

    stale = types.ModuleType("purchase_price.ui.theme")  # 옛 사본: 표식·BoardCell·RankRow 없음
    stale.__file__ = importlib.import_module("purchase_price.ui.theme").__file__
    monkeypatch.setitem(sys.modules, "purchase_price.ui.theme", stale)
    monkeypatch.delitem(sys.modules, "purchase_price.ui.news_board", raising=False)
    app = _run()
    assert any(">다른 백병원</div>" in str(m.value) for m in app.markdown)
    assert any(".nb-art {" in str(m.value) for m in app.markdown)


def test_article_rows_and_home_list_escape_text_and_link_only_http() -> None:
    from purchase_price.ui import news_board

    entry = radar.NewsEntry(
        article_id="a",
        title="<script>제목",
        url="javascript:alert(1)",
        naver_link="",
        source_domain="a.kr",
        published_at=FINISHED,
        keywords=("병원",),
        detected_at=FINISHED,
    )
    keyword = radar.Keyword("k", "g", "분류", title_terms=((("제목",)),))
    row = news_board.article_row_html(entry, today=FINISHED.date())
    assert "<script>" not in row and "&lt;script&gt;제목" in row and "javascript:" not in row
    home_list = news_board.article_list_html([entry], [keyword])
    assert "<script>" not in home_list and "&lt;script&gt;<b>제목</b>" in home_list and "javascript:" not in home_list
    assert "<i" not in home_list and "매체" not in home_list


@pytest.mark.parametrize(("name", "label"), [("confirm", "알림 받기 확인"), ("unsubscribe", "알림 그만 받기")])
def test_mail_link_changes_nothing_until_the_button_is_pressed(stored_list, tmp_path, monkeypatch, name, label) -> None:
    monkeypatch.setenv("SUBSCRIBER_STORE_PATH", str(tmp_path / "subs"))
    store = subs.LocalSubscriberStore(tmp_path / "subs")
    person = subs.request_subscription(store, "user@example.com", [subs.PREF_DAILY])
    before = store.all()
    app = AppTest.from_file(str(PAGE), default_timeout=30)
    app.query_params[name] = person.confirm_link_token if name == "confirm" else person.unsubscribe_link_token

    app.run()
    app.run()  # 새로 고쳐도 단추가 남고 저장 상태는 그대로
    assert store.all() == before

    next(b for b in app.button if b.label == label).click().run()
    assert [item.value for item in app.exception] == [] and len(app.success) == 1
    assert [s.status for s in store.all()] == ([subs.STATUS_CONFIRMED] if name == "confirm" else [])
    assert name not in app.query_params


def test_direct_scan_waits_five_minutes_across_visitors(stored_list, monkeypatch) -> None:
    import streamlit as st

    calls: list[int] = []

    def fake_scan(state, keywords, search):
        calls.append(1)
        state.last_scan_at = datetime.now(UTC)
        return 0

    monkeypatch.setattr(radar, "scan_keywords", fake_scan)
    monkeypatch.setenv("NAVER_CLIENT_ID", "test-id")
    monkeypatch.setenv("NAVER_CLIENT_SECRET", "test-secret")
    get_settings.cache_clear()
    st.cache_resource.clear()

    def press() -> AppTest:  # 새 방문자
        app = _run()
        next(b for b in app.button if b.label == "새 기사 확인").click().run()
        assert [item.value for item in app.exception] == []
        return app

    press()
    second = press()
    assert len(calls) == 1
    assert any("분 전에 확인했습니다. 잠시 뒤 다시 눌러 주세요." in item.value for item in second.info)
    st.cache_resource.clear()
