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


def _summary_caption(app: AppTest) -> str:
    return next(text for text in _captions(app) if text.startswith("오늘 나온 기사 "))


def _flatten(block):
    for el in block:
        yield el
        children = getattr(el, "children", None)
        if children:
            yield from _flatten(children.values())


def test_page_shows_stored_articles_and_collection_status_in_korean_time(stored_list) -> None:
    app = _run()
    captions = _captions(app)
    status = next(text for text in captions if text.startswith("자동 수집 상태"))
    assert radar.seoul_time_text(FINISHED, "%H:%M") in status
    assert "키워드 2개 중 1개 확인" in status
    # 실패한 키워드는 접기 밖 경고로만 한 번 적는다.
    assert "확인 못 한 키워드" not in status
    assert [w.value for w in app.warning if "확인 못 한 키워드: 병원 AI 도입" in w.value]
    assert "읽음·중요·관심없음 표시는 이 브라우저에만 30일 동안 저장됩니다." in captions
    assert len(app.selectbox) == 3
    assert any(re.search(r"<div><b>NEW</b> · a\.kr · \d\d-\d\d \d\d:\d\d</div>", str(item.value)) for item in app.markdown)
    assert all("HTTP 500" not in warning.value for warning in app.warning)
    assert all("HTTP 500" not in caption for caption in captions)


def test_page_presents_a_simple_primary_news_workflow(stored_list) -> None:
    app = _run()

    assert any('<div class="pc-title">병원 뉴스</div>' in str(m.value) for m in app.markdown)
    assert len(app.metric) == 0
    summary = _summary_caption(app)
    assert "오늘 나온 기사 3건" in summary and "읽지 않은 새 기사 3건" in summary and "마지막 확인" in summary
    all_markdown = "\n".join(str(m.value) for m in app.markdown)
    assert "pc-board" not in all_markdown
    assert "최근 3일 주요 이슈" not in all_markdown
    assert "구매팀이 먼저 볼 것" not in all_markdown
    assert "그 밖에 많이 보도된 이슈" not in all_markdown
    assert not any("나머지 이슈" in b.label for b in app.button)
    assert not any(radio.label == "정렬" for radio in app.radio)
    order = [  # 화면에 나타나는 순서대로 훑는다(종류별 목록 번호끼리는 비교가 안 된다)
        "summary" if el.type == "caption" and str(el.value).startswith("오늘 나온 기사 ")
        else "scan" if el.type == "button" and el.label == "새 기사 확인"
        else "list" if el.type == "markdown" and ">최신 기사</div>" in str(el.value)
        else None
        for el in _flatten(app.main)
    ]
    assert "scan" in order and "summary" in order and "list" in order
    assert order.index("scan") < order.index("summary") < order.index("list")  # 제목 오른쪽 → 한 줄 요약 → 목록
    assert app.button[0].label == "새 기사 확인"
    assert any(text.startswith("네이버 뉴스 검색 결과를 나온 시간 순서대로 보여 줍니다.") for text in _captions(app))
    assert [expander.label for expander in app.expander if expander.label in {"관심 키워드 설정", "상세 필터"}] == [
        "관심 키워드 설정",
        "상세 필터",
    ]
    assert not any("문자·이메일 알림 준비 중" in text for text in _captions(app))  # 알림 기능이 꺼진 화면에는 안내를 두지 않는다


def test_page_shows_articles_without_issue_box_even_when_index_has_no_issues(stored_list) -> None:
    store = nri.LocalNewsRadarStore(stored_list)
    index = store.read_index()
    assert index is not None
    index.issues = ()
    store.write_index(index)

    app = _run()

    all_text = "\n".join(str(m.value) for m in app.markdown)
    assert "주요 이슈" not in all_text and "최근 3일" not in all_text
    assert sum(1 for item in app.markdown if ".nb-art {" in str(item.value)) == 1
    assert sum(1 for item in app.markdown if ".st-key-news_marks {display:none;}" in str(item.value)) == 1
    assert any('<div class="nb-art' in str(item.value) for item in app.markdown)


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
    app = _run()
    assert sent == [None] and "읽지 않은 새 기사 3건" in _summary_caption(app)

    article = app.selectbox[0].key.split("::")[1]
    browser[article] = radar.STATUS_IMPORTANT
    _deliver(app)

    assert app.selectbox(key=f"news_radar_status::{article}").value == radar.STATUS_IMPORTANT
    assert "읽지 않은 새 기사 2건" in _summary_caption(app)
    assert sent[-1] == {article: radar.STATUS_IMPORTANT}


def test_status_chosen_before_the_browser_answers_wins(stored_list, monkeypatch) -> None:
    browser: dict = {}
    sent = _fake_browser(monkeypatch, browser)
    app = _run()
    article = app.selectbox[0].key.split("::")[1]
    app.selectbox[0].set_value(radar.STATUS_IGNORED).run()
    assert sent[-1] is None

    browser[article] = radar.STATUS_READ
    _deliver(app)

    assert sent[-1] == {article: radar.STATUS_IGNORED}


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
    import streamlit as st

    store = nri.LocalNewsRadarStore(stored_list)
    items = [
        radar.NewsEntry(
            "old-ours",
            "부산백병원 가 소식",
            "https://dailymedi.com/old",
            "",
            "dailymedi.com",
            FINISHED - timedelta(hours=5),
            ("부산백병원",),
            FINISHED - timedelta(hours=5),
        ),
        radar.NewsEntry(
            "mid-ai",
            "병원 AI 도입 나 소식",
            "https://news.example/mid",
            "",
            "news.example",
            FINISHED - timedelta(hours=3),
            ("병원 AI 도입",),
            FINISHED - timedelta(hours=3),
        ),
        radar.NewsEntry(
            "new-ai",
            "병원 AI 도입 다 소식",
            "https://other.example/new",
            "",
            "other.example",
            FINISHED - timedelta(hours=1),
            ("병원 AI 도입",),
            FINISHED - timedelta(hours=1),
        ),
    ]
    index = nri.NewsRadarIndex(
        generated_at=FINISHED,
        items={entry.article_id: entry for entry in items},
    )
    store.write_index(index)
    st.cache_data.clear()

    app = _run()
    assert not any(radio.label == "정렬" for radio in app.radio)
    captions = _captions(app)
    assert any(text.startswith("네이버 뉴스 검색 결과를 나온 시간 순서대로 보여 줍니다.") for text in captions)
    assert not any(text.startswith("중요도순:") for text in captions)
    rows = [str(item.value) for item in app.markdown if '<div class="nb-art' in str(item.value)]
    assert [
        next(label for label in ("다 소식", "나 소식", "가 소식") if label in row)
        for row in rows
    ] == ["다 소식", "나 소식", "가 소식"]


def test_page_uses_neutral_title_mismatch_wording() -> None:
    board = PAGE.parents[1] / "src/purchase_price/ui/news_board.py"
    source = PAGE.read_text(encoding="utf-8") + board.read_text(encoding="utf-8")

    assert "본문에서만 언급" not in source
    assert "제목에 키워드 없음" in source


def _write_issues(stored_list, count: int) -> None:
    import dataclasses

    import streamlit as st

    store = nri.LocalNewsRadarStore(stored_list)
    index = store.read_index()
    base = index.issues[0]
    index.issues = tuple(dataclasses.replace(base, issue_id=f"x{i}", title=f"이슈 {i}") for i in range(count))
    store.write_index(index)
    st.cache_data.clear()  # 화면이 5분 동안 읽은 자료를 기억한다


def _issue_cards(app: AppTest) -> int:
    return sum(str(t.value).count('<div class="nb-row"><div>') for t in app.markdown)


def test_page_shows_no_issue_box_or_more_issues_button_even_with_many_issues(stored_list) -> None:
    _write_issues(stored_list, 7)
    app = _run()
    assert _issue_cards(app) == 0
    assert not any("나머지 이슈" in b.label for b in app.button)
    visible = "\n".join(
        [*(str(m.value) for m in app.markdown), *(i.value for i in app.info), *(w.value for w in app.warning)]
    )
    assert "주요 이슈" not in visible


def test_page_source_never_uses_issues_or_by_priority() -> None:
    source = PAGE.read_text(encoding="utf-8")
    assert "recent_news_issues" not in source
    assert "by_priority" not in source
    assert "SORT_EXPLANATIONS" not in source
    assert 'NEWS_PAGE_REVISION = "2027-01-03-article-time"' in source
    assert '"purchase_price.ui.news_board"' in source
    assert radar.MODULES_REVISION == "2027-01-03-article-time"


def test_page_survives_a_stale_theme_copy_without_board_parts(stored_list, monkeypatch) -> None:
    import sys
    import types

    stale = types.ModuleType("purchase_price.ui.theme")  # 옛 사본: 표식·BoardCell·RankRow 없음
    stale.__file__ = importlib.import_module("purchase_price.ui.theme").__file__
    monkeypatch.setitem(sys.modules, "purchase_price.ui.theme", stale)
    monkeypatch.delitem(sys.modules, "purchase_price.ui.news_board", raising=False)
    app = _run()
    assert any(">최신 기사</div>" in str(m.value) for m in app.markdown)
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
    row = news_board.article_row_html(entry, None, [keyword])
    assert "<script>" not in row and "&lt;script&gt;<b>제목</b>" in row and "javascript:" not in row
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
