"""병원 뉴스 목록·홈 최신 기사 HTML 순수 함수 시험. 날짜·시각은 고정 값으로 넘긴다."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from purchase_price.services import news_radar as radar
from purchase_price.ui import news_board as nb
from purchase_price.ui import theme

NOW = datetime(2026, 12, 25, 3, 0, tzinfo=UTC)  # 한국 12-25 12:00


def entry(
    n: int,
    title: str,
    hours_ago: int,
    status: str = radar.STATUS_NEW,
    url: str = "https://a.kr/1",
    published: bool = True,
    naver_link: str = "",
) -> radar.NewsEntry:
    when = NOW - timedelta(hours=hours_ago)
    return radar.NewsEntry(
        article_id=f"e{n}",
        title=title,
        url=url,
        naver_link=naver_link,
        source_domain=f"s{n}.kr",
        published_at=when if published else None,
        keywords=("k",),
        detected_at=when,
        status=status,
    )


def _keyword(*groups: tuple[str, ...]) -> radar.Keyword:
    return radar.Keyword("k", "g", "분류", title_terms=groups)


def test_article_list_keeps_order_shows_time_and_has_no_bars() -> None:
    entries = [
        entry(1, "가 기사", 1, url="https://n.kr/1?a=1&b=2"),
        entry(2, "나 기사", 2, url="https://n.kr/2"),
        entry(3, "다 기사", 3, published=False, url="https://n.kr/3"),
    ]
    html = nb.article_list_html(entries)
    assert html.startswith('<ul class="pc-issues">')
    assert re.findall(r"<li><span><a [^>]+>(.*?)</a></span>", html) == ["가 기사", "나 기사", "다 기사"]
    assert re.findall(r"<em>(.*?)</em>", html) == ["12-25 11:00", "12-25 10:00", "시간 확인 안 됨"]
    assert 'href="https://n.kr/1?a=1&amp;b=2"' in html and 'rel="noopener noreferrer"' in html
    assert "<i>" not in html and "<i " not in html and "<u>" not in html and "<u " not in html and "매체" not in html
    assert nb.article_list_html([]) == '<ul class="pc-issues"></ul>'


def test_article_list_escapes_text_and_links_only_http() -> None:
    bad = entry(1, "<script>가</script>", 1, url="javascript:alert(1)")
    quoted = entry(2, "나", 2, url='https://a.kr/"onmouseover="x')
    html = nb.article_list_html([bad, quoted])
    assert "<script>" not in html and "&lt;script&gt;가&lt;/script&gt;" in html
    assert "javascript:" not in html
    assert 'href="https://a.kr/&quot;onmouseover=&quot;x"' in html


TODAY = radar.to_seoul(NOW).date()


def test_article_row_shows_date_time_source_and_escapes_text() -> None:
    item = entry(1, "<script>제목", 1, url="javascript:alert(1)", naver_link="https://n.news.naver.com/1")
    row = nb.article_row_html(item, today=TODAY, topic="다른 백병원", unmatched=True)
    assert "<script>" not in row and "&lt;script&gt;제목" in row and "<b>" not in row
    assert "javascript:" not in row
    assert "<span>12-25 (금)</span><span>11:00</span>" in row and "nb-today" in row
    assert "s1.kr" in row and '<span class="nb-topic">다른 백병원</span>' in row and "제목에 키워드 없음" in row
    assert 'href="https://n.news.naver.com/1"' in row and "네이버에서 보기" in row
    assert "NEW" not in row


def test_article_row_for_an_older_article_in_a_box() -> None:
    row = nb.article_row_html(entry(2, "지난 기사", 30, status=radar.STATUS_IGNORED), today=TODAY, compact=True)
    assert 'class="nb-art nb-box"' in row and "<span>12-24 (목)</span><span>06:00</span>" in row
    assert "nb-today" not in row and "nb-topic" not in row and 'class="nb-title"' in row


def test_article_row_says_when_time_is_unknown() -> None:
    row = nb.article_row_html(entry(3, "시각 없는 기사", 1, published=False), today=TODAY)
    assert "<span>시간 확인 안 됨</span>" in row and "nb-today" not in row


def _grouped(*group_keys: str) -> list[radar.Keyword]:
    return [radar.Keyword("k", key, "분류") for key in group_keys]


def test_topic_takes_the_first_matching_group_in_order() -> None:
    assert radar.topic_of(_grouped("ai_digital", "paik_network", "peer_hospitals")) == "다른 백병원"
    assert radar.topic_of(_grouped("ai_digital", "management", "procurement", "peer_hospitals")) == "부산 병원"
    assert radar.topic_of(_grouped("ai_digital", "management", "procurement")) == "구매·안전"
    assert radar.topic_of(_grouped("ai_digital", "management")) == "경영·정책"
    assert radar.topic_of(_grouped("ai_digital")) == "AI·디지털"
    assert radar.topic_of([]) == radar.topic_of(_grouped("new_group")) == "기타"


def test_busan_paik_wins_even_next_to_other_paik_hospitals() -> None:
    keywords = radar.active_keywords(radar.load_keyword_groups())

    def topic(title: str) -> str:
        return radar.topic_of(k for k in keywords if radar.title_matches(title, k))

    assert topic("해운대백병원·부산백병원 AI 도입") == "부산백병원"
    assert topic("상계·부산백병원 협진") == "부산백병원"
    assert topic("해운대백병원 AI 도입") == "다른 백병원"
    assert topic("인제대 백병원 소식") == "다른 백병원"


def test_press_name_prefers_the_longest_known_address(monkeypatch) -> None:
    monkeypatch.setattr(radar, "_press_names", lambda: {"ga.example": "가나일보", "m.sub.ga.example": "다라신문"})
    assert radar.press_name("ga.example") == "가나일보"
    assert radar.press_name("news.ga.example") == "가나일보"
    assert radar.press_name("m.sub.ga.example") == "다라신문"
    assert radar.press_name("unknown.example") == "unknown.example"
    assert radar.press_name("") == ""
    row = nb.article_row_html(entry(1, "기사", 1), today=TODAY)
    assert "s1.kr" in row
    monkeypatch.setattr(radar, "_press_names", lambda: {"s1.kr": "마바뉴스"})
    row = nb.article_row_html(entry(1, "기사", 1), today=TODAY)
    assert "마바뉴스" in row and "s1.kr" not in row


def test_press_name_survives_a_missing_table(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(radar, "DEFAULT_PRESS_FILE", tmp_path / "none.json")
    radar._press_names.cache_clear()
    try:
        assert radar.press_name("m.ga.example") == "m.ga.example"
    finally:
        radar._press_names.cache_clear()


def test_hospital_ai_adoption_is_ai_not_procurement() -> None:
    keywords = radar.active_keywords(radar.load_keyword_groups())
    matched = [k for k in keywords if radar.title_matches("가나병원 AI 도입", k)]
    assert radar.topic_of(matched) == "AI·디지털"
    assert not any(k.text == "병원 의료장비 도입" for k in matched)


def test_removed_issue_and_board_helpers_are_gone_and_css_is_trimmed() -> None:
    for removed in ("issue_list_html", "board_cells", "_issue_cells", "_today_cell", "issues_table_html"):
        assert not hasattr(nb, removed)
    assert ".st-key-news_marks {display:none;}" in nb.NEWS_LIST_CSS
    assert ".nb-art {" in nb.NEWS_LIST_CSS
    for removed_css in (".nb-row", ".nb-bar", ".nb-sheet", "pc_sheet_news_issues"):
        assert removed_css not in nb.NEWS_LIST_CSS
    assert ".pc-issues {" in theme.THEME_CSS
    assert ".pc-issues i" not in theme.THEME_CSS


# ── 제목 속 관심 키워드 굵게 ──


def test_keywords_in_a_title_are_bold_without_changing_the_title() -> None:
    title = "가나 병원, <로봇 수술> 1000례"
    html = nb.title_html(title, [_keyword(("로봇수술",))])
    assert "<b>로봇 수술</b>" in html and "&lt;" in html
    assert re.sub(r"</?b>", "", html) == theme.esc(title)  # 글자는 원문 그대로
    assert nb.title_html(title) == theme.esc(title)
    assert nb.title_html("가나병원 소식", [_keyword(("가나",))]) == "<b>가나병원</b> 소식"  # 이름 중간에서 끊지 않는다


def test_common_words_and_titles_that_do_not_match_stay_plain() -> None:
    both = _keyword(("병원",), ("입찰",))
    assert nb.title_html("병원 장비 입찰", [both]) == "병원 장비 <b>입찰</b>"
    assert "<b>" not in nb.title_html("병원 장비 소식", [both])


def test_purchase_keyword_needs_an_equipment_word_and_skips_animal_hospitals() -> None:
    keyword = next(
        k for g in radar.load_keyword_groups() for k in g.keywords if k.text == "병원 의료장비 도입"
    )
    assert radar.title_matches("가나병원, AI 내시경 장비 도입", keyword)
    assert not radar.title_matches("가나병원 심층진료 제도 도입", keyword)
    assert not radar.title_matches("동물병원 초음파 도입", keyword)
    assert not radar.title_matches("가나공항 주차로봇·이동형 병원 허용", keyword)
    assert radar.title_matches("가나병원 재활 로봇 공급", keyword)
