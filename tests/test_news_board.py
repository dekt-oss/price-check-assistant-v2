"""병원 뉴스 답 세 칸 순수 함수 시험. 날짜·시각은 고정 값으로 넘긴다."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta

from purchase_price.services import news_radar as radar
from purchase_price.ui import news_board as nb
from purchase_price.ui import theme

NOW = datetime(2026, 12, 25, 3, 0, tzinfo=UTC)  # 한국 12-25 12:00
TODAY = date(2026, 12, 25)


def issue(n, title, sources, groups=("our_hospital",)):
    return radar.NewsIssue(
        issue_id=f"i{n}", title=title, article_ids=(f"a{n}",), group_keys=groups, group_names=("분류",),
        source_count=sources, article_count=sources + 1, first_published_at=NOW - timedelta(hours=3),
        latest_published_at=NOW, representative_article_id=f"a{n}", score=100 - n,
    )


def entry(n, title, hours_ago, status=radar.STATUS_NEW, url="https://a.kr/1", published=True):
    when = NOW - timedelta(hours=hours_ago)
    return radar.NewsEntry(
        article_id=f"e{n}", title=title, url=url, naver_link="", source_domain=f"s{n}.kr",
        published_at=when if published else None, keywords=("k",), detected_at=when, status=status,
    )


def cells(issues, items=None, entries=(), unread=2):
    return nb.board_cells(issues, items or {}, entries, unread=unread, last_checked_text="12-25 11:30", today=TODAY)


def page(cs):
    return theme.board_html(cs)


def test_procurement_issue_leads_first_cell_and_is_left_out_of_second() -> None:
    issues = [issue(1, "구매 이슈 <b>", 2, ("procurement",)), issue(2, "일반 이슈", 5), issue(3, "또 다른", 3)]
    items = {"a1": entry(9, "대표", 1, url="https://n.kr/a?x=1&y=2")}
    first, second, _ = cells(issues, items)
    assert (first.big, first.big_note) == ("1건", "최근 3일 구매·관리 이슈")
    assert "구매 이슈 &lt;b&gt;" in first.body_html and "<b>구매 이슈 <b>" not in first.body_html
    assert 'href="https://n.kr/a?x=1&amp;y=2"' in first.body_html and 'rel="noopener noreferrer"' in first.body_html
    assert "매체 2곳 · 기사 3건 · 최근 12-25 12:00" in first.body_html
    assert (second.big, second.big_note) == ("2건", "최근 3일 · 구매·관리 이슈는 뺌")
    assert "구매 이슈" not in second.body_html
    assert 1 + 2 == len(issues)  # 두 묶음의 합 = 최근 이슈 수


def test_no_procurement_issue_says_none_and_second_cell_counts_everything() -> None:
    first, second, _ = cells([issue(1, "일반", 4)])
    assert first.big == "없음" and "구매·관리 키워드로 묶인 이슈가 없습니다" in first.note
    assert (second.big, second.big_note) == ("1건", "최근 3일")
    empty_first, empty_second, _ = cells([])
    assert empty_first.big == "없음" and (empty_second.big, empty_second.big_note) == ("0건", "최근 3일")
    assert empty_second.body_html == ""


def test_rank_follows_source_count_in_displayed_order_with_ties_kept_and_three_rows() -> None:
    issues = [issue(1, "가", 2), issue(2, "나", 5), issue(3, "다", 5), issue(4, "라", 3), issue(5, "마", 9, ("procurement",))]
    second = cells(issues)[1]
    labels = re.findall(r"<li><span>(.*?)</span>", second.body_html)  # 막대는 짧게, 제목이 자리를 다 쓴다
    assert labels == ["나", "다", "라"]  # 같으면 저장된 순서, 세 줄까지
    assert re.findall(r"width:([\d.]+)%", second.body_html) == ["100", "100", "60"]
    assert re.findall(r"<em>(.*?)</em>", second.body_html) == ["매체 5곳", "매체 5곳", "매체 3곳"]


def test_without_issue_data_first_two_cells_show_dash_and_third_still_counts() -> None:
    first, second, third = cells(None, entries=[entry(1, "기사", 1)])
    for cell in (first, second):
        assert cell.big == "—" and cell.note == "주요 이슈 자료가 아직 없습니다" and cell.body_html == ""
    assert third.big == "1건"


def test_today_cell_counts_and_lists_newest_first_up_to_three_skipping_ignored_and_other_days() -> None:
    entries = [
        entry(1, "가장 오래", 5), entry(2, "최신", 1), entry(3, "중간", 2), entry(4, "넷째", 3),
        entry(5, "관심없음", 1, status=radar.STATUS_IGNORED), entry(6, "어제", 20),
    ]
    third = cells([], entries=entries, unread=7)[2]
    assert (third.big, third.big_note) == ("4건", "읽지 않은 새 기사 7건")
    assert re.findall(r"\d\d:\d\d ·</span><span[^>]*><a [^>]*>(.*?)</a>", third.body_html) == ["최신", "중간", "넷째"]
    assert "마지막 확인 12-25 11:30" in third.note and "제목에 관심 키워드가 있는 기사만 셉니다" in third.note
    assert "관심없음" not in third.body_html and "어제" not in third.body_html


def test_today_cell_with_no_articles_keeps_the_note_and_has_no_list() -> None:
    third = cells([])[2]
    assert third.big == "0건" and third.big_note and third.body_html == ""
    assert "마지막 확인 12-25 11:30" in third.note


def test_titles_are_escaped_and_only_http_links_become_anchors() -> None:
    entries = [
        entry(1, "<script>x</script>", 1, url="javascript:alert(1)"),
        entry(2, "정상", 2, url='https://a.kr/"onmouseover="x'),
    ]
    html = cells([], entries=entries)[2].body_html
    assert "<script>" not in html and "&lt;script&gt;x&lt;/script&gt;" in html
    assert "javascript:" not in html
    assert 'href="https://a.kr/&quot;onmouseover=&quot;x"' in html
    assert html.count("<a ") == 1 and html.count('target="_blank"') == 1
    first = cells([issue(1, "구매", 1, ("procurement",))], {"a1": entry(9, "대표", 1, url="ftp://x")})[0]
    assert "<a " not in first.body_html and "구매" in first.body_html  # 주소가 http 가 아니면 글만
    missing = cells([issue(1, "구매", 1, ("procurement",))])[0]
    assert "<a " not in missing.body_html


def test_today_row_ellipsizes_only_the_title_and_never_ends_with_a_dangling_dot() -> None:
    blank = entry(1, "가" * 300, 1)
    blank = radar.NewsEntry(**{**blank.__dict__, "source_domain": ""}) if hasattr(blank, "__dict__") else blank
    html = cells([], entries=[blank, entry(2, "짧은 제목", 2)])[2].body_html
    first, second = html.split("</li>")[:2]
    assert "출처 확인 안 됨" in first and "s2.kr" in second
    assert not re.search(r"·\s*</span></li>$", first + "</li>")
    spans = re.findall(r"<span style=\"([^\"]*)\">", first)
    assert [("text-overflow:ellipsis" in x) for x in spans] == [False, True, False]
    assert "출처 확인 안 됨" not in re.search(r"<span style=\"[^\"]*ellipsis[^\"]*\">.*?</span>", first).group(0)


def test_big_text_is_ten_characters_or_fewer_in_every_branch() -> None:
    cases = [
        cells(None),
        cells([]),
        cells([issue(1, "아주 긴 제목" * 20, 3, ("procurement",)), issue(2, "x" * 300, 9)], entries=[entry(1, "가" * 300, 1)]),
    ]
    for cs in cases:
        assert len(cs) == 3 and all(len(c.big) <= 10 for c in cs)
    assert 'overflow:hidden;text-overflow:ellipsis' in cases[2][2].body_html
    assert "가" * 300 in cases[2][2].body_html  # 글 자체는 자르지 않는다
    assert page(cases[2]).count("pc-big") == 3


# ── 제목 속 관심 키워드 굵게 ──


def _keyword(*groups):
    return radar.Keyword("k", "g", "분류", title_terms=tuple(tuple(g) for g in groups))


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
