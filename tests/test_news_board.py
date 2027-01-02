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


def test_article_row_keeps_source_time_new_badge_and_escapes_text() -> None:
    kw = _keyword(("제목",))
    new_entry = entry(
        1,
        "<script>제목",
        1,
        url="javascript:alert(1)",
        naver_link="https://n.news.naver.com/1",
    )
    row = nb.article_row_html(new_entry, radar.RankedEntry(new_entry, False, (), None, 9), [kw])
    assert "<script>" not in row and "&lt;script&gt;<b>제목</b>" in row
    assert "javascript:" not in row
    assert row.count("12-25 11:00") == 1
    assert "<b>NEW</b> · s1.kr · 12-25 11:00 · 제목에 키워드 없음" in row
    assert 'href="https://n.news.naver.com/1"' in row and "네이버에서 보기" in row
    assert "점수" not in row and "9점" not in row


def test_article_row_marks_read_without_new_badge() -> None:
    read_entry = entry(2, "읽은 기사", 2, status=radar.STATUS_READ)
    row = nb.article_row_html(read_entry, radar.RankedEntry(read_entry, True, ("k",), None, 3))
    assert "nb-read" in row and "<b>NEW</b>" not in row and "제목에 키워드 없음" not in row


def test_article_row_says_when_time_is_unknown() -> None:
    row = nb.article_row_html(entry(3, "시각 없는 기사", 1, published=False), None)
    assert "s3.kr · 시간 확인 안 됨" in row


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
