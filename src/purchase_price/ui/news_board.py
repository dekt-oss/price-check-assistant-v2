"""병원 뉴스 화면 위쪽 답 세 칸. 화면·세션·시계를 만지지 않는 순수 함수만 둔다.

기사 제목은 원문 그대로 보여 준다(요약·고쳐 쓰기 금지 — 네이버 검색 이용약관). 길면 CSS 말줄임만 쓴다.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date

from purchase_price.services import news_radar as radar
from purchase_price.ui.theme import BoardCell, esc

PROCUREMENT_KEY = "procurement"  # data/news_keywords.json 의 「구매·관리」 분류
NO_ISSUE_DATA_NOTE = "주요 이슈 자료가 아직 없습니다"
_LINE = "white-space:nowrap;overflow:hidden;text-overflow:ellipsis"
NO_SOURCE = "출처 확인 안 됨"  # 기사 카드와 같은 글


# 어느 병원 기사에나 나오는 말은 굵게 해도 눈길을 끌 정보가 없다.
_COMMON_WORDS = frozenset({"병원", "의료", "의료원", "분원", "진료"})


def title_html(title: str, keywords: Iterable[radar.Keyword] = ()) -> str:
    """기사 제목 원문 그대로. 관심 키워드에 걸린 낱말만 굵게 보인다(글자는 바꾸지 않는다)."""

    words = {
        word
        for keyword in keywords
        if radar.title_matches(title, keyword)
        for group in keyword.required_terms
        for word in group
        if word not in _COMMON_WORDS
    }
    if not words:
        return esc(title)
    # 제목 일치 검사처럼 띄어쓰기를 가리지 않는다. 긴 낱말부터 찾고, 병원 이름은 "병원"까지 굵게 한다.
    pattern = "|".join(r"\s*".join(map(re.escape, word.replace(" ", ""))) for word in sorted(words, key=len, reverse=True))
    pieces = re.split(f"((?:{pattern})(?:병원)?)", title, flags=re.IGNORECASE)
    return "".join(f"<b>{esc(piece)}</b>" if index % 2 else esc(piece) for index, piece in enumerate(pieces))


def _link(title: str, url: str | None, keywords: Iterable[radar.Keyword] = ()) -> str:
    """http(s) 주소만 링크로 만든다. 아니면 글만."""
    text = title_html(title, keywords)
    if url and url.startswith(("http://", "https://")):
        return f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{text}</a>'
    return text


def issue_list_html(issues: Sequence[radar.NewsIssue], items: Mapping[str, object], keywords: Iterable[radar.Keyword]) -> str:
    """이슈 줄: 제목(대표 기사 링크)이 자리를 다 쓰고, 보도한 매체 수는 오른쪽의 짧은 막대와 숫자로만 보인다."""

    keywords = tuple(keywords)
    widest = max((issue.source_count for issue in issues), default=0) or 1
    rows = "".join(
        f"<li><span>{_link(issue.title, getattr(items.get(issue.representative_article_id), 'url', None), keywords)}</span>"
        f'<i><u style="width:{issue.source_count / widest * 100:.0f}%"></u></i><em>매체 {issue.source_count}곳</em></li>'
        for issue in issues
    )
    return f'<ul class="pc-issues">{rows}</ul>'


def _when(entry: radar.NewsEntry):
    return entry.published_at or entry.detected_at


def board_cells(
    issues: Sequence[radar.NewsIssue] | None,
    items: Mapping[str, object],
    entries: Iterable[radar.NewsEntry],
    *,
    unread: int,
    last_checked_text: str,
    today: date,
    keywords: Iterable[radar.Keyword] = (),
) -> list[BoardCell]:
    """issues: 최근 이슈 전체(자르기 전). 이슈 자료가 없으면 None. 칸마다 큰 숫자와 한 줄만: 목록은 아래 표·기사에 있다."""
    return [*_issue_cells(issues, items, tuple(keywords)), _today_cell(entries, unread, last_checked_text, today)]


def _issue_cells(issues, items, keywords) -> list[BoardCell]:
    if issues is None:
        return [
            BoardCell("구매팀이 먼저 볼 것", "—", note=NO_ISSUE_DATA_NOTE),
            BoardCell("그 밖에 많이 보도된 이슈", "—", note=NO_ISSUE_DATA_NOTE),
        ]
    procurement = [i for i in issues if PROCUREMENT_KEY in i.group_keys]
    others = [i for i in issues if PROCUREMENT_KEY not in i.group_keys]

    if procurement:
        top = procurement[0]
        rep = items.get(top.representative_article_id)
        first = BoardCell(
            "구매팀이 먼저 볼 것", f"{len(procurement)}건", "최근 3일 구매·관리 이슈",
            body_html=f'<p style="margin:.25rem 0;{_LINE}">{_link(top.title, getattr(rep, "url", None), keywords)}</p>',
        )
    else:
        first = BoardCell(
            "구매팀이 먼저 볼 것", "없음", note="최근 3일에 구매·관리 키워드로 묶인 이슈가 없습니다"
        )

    second = BoardCell(
        "그 밖에 많이 보도된 이슈", f"{len(others)}건",
        "최근 3일 · 구매·관리 이슈는 뺌" if procurement else "최근 3일",
    )
    return [first, second]


def _today_cell(entries, unread: int, last_checked_text: str, today: date) -> BoardCell:
    count = sum(
        1 for e in entries if e.status != radar.STATUS_IGNORED and radar.to_seoul(_when(e)).date() == today
    )
    return BoardCell(
        "오늘 나온 기사", f"{count}건", f"읽지 않은 새 기사 {unread}건",
        note=f"마지막 확인 {last_checked_text} · 제목에 관심 키워드가 있는 기사만 셉니다",
    )


NEWS_LIST_CSS = """
<style>
.st-key-news_marks {display:none;}  /* 보이지 않는 표시 저장 부품 */
.nb-sheet {background:var(--pc-surface); border:1px solid var(--pc-border); border-radius:8px; padding:8px 26px 14px; margin:0 0 12px;}
/* 화면의 흰 상자 안에서는 표가 상자를 겹쳐 그리지 않는다. */
.st-key-pc_sheet_news_issues .nb-sheet {border:0; padding:0; margin:0;}
.nb-row {display:grid; grid-template-columns:minmax(0,1fr) 150px 112px 56px 96px; gap:16px; align-items:start;
  padding:11px 0; border-bottom:1px solid var(--pc-border); font-size:14px; line-height:1.55; color:var(--pc-text-2);}
.nb-row:last-child {border-bottom:0;}
.nb-row.nb-head {font-size:13px; font-weight:600; border-bottom:2px solid var(--pc-navy);}
.nb-num {text-align:right; white-space:nowrap;}
.nb-row a, .nb-art a {color:var(--pc-text); font-weight:600; font-size:15px; text-decoration:underline;
  text-decoration-color:var(--pc-border-strong); text-underline-offset:3px;}
:is(.nb-row > div, .nb-art) > a {font-weight:400; font-size:16px;} :is(.nb-row > div, .nb-art) > a b {font-weight:750;}
.nb-row a:hover, .nb-art a:hover {color:var(--pc-primary);}
.nb-bar {display:flex; align-items:center; justify-content:flex-end; gap:8px;}
.nb-bar i {display:block; height:8px; border-radius:4px; background:var(--pc-border-strong);}
.nb-row summary {cursor:pointer; width:fit-content; font-size:13px; color:var(--pc-primary); margin-top:2px;}
.nb-row ul {margin:6px 0 0; padding:0; list-style:none; max-height:320px; overflow:auto;}
.nb-row li {margin:0; padding:3px 0; font-size:13.5px;}
.nb-row li a {font-size:13.5px; font-weight:400;}
.nb-art {font-size:12px; line-height:1.6; color:var(--pc-muted); padding-bottom:8px;}
.nb-art.nb-read > a:not(:hover) {color:var(--pc-muted);}
.nb-art a.nb-small {font-size:12px; font-weight:400; color:var(--pc-muted);}
.st-key-pc_sheet_news_list {gap:6px;}
/* Streamlit 의 markdown 음수 여백이 아래 padding 을 먹어 글이 구분선에 붙는다. */
.st-key-pc_sheet_news_list [data-testid="stMarkdownContainer"]:has(> .nb-art) {margin-bottom:0;}
/* 상태 선택: 작게, 오른쪽 끝, 제목 첫 줄과 가운데 맞춤. */
.st-key-pc_sheet_news_list [data-testid="stSelectbox"] {width:120px; max-width:100%; margin:-4px 0 0 auto;}
.st-key-pc_sheet_news_list [data-testid="stElementContainer"]:has(> [data-testid="stSelectbox"]) {width:100%;}
.st-key-pc_sheet_news_list [data-testid="stSelectbox"] [role="group"],
.st-key-pc_sheet_news_list [data-testid="stSelectbox"] [data-baseweb="select"] > div {height:32px; min-height:32px;}
.st-key-pc_sheet_news_list [data-testid="stSelectbox"] :is(input, [role="group"], [data-baseweb="select"]) {font-size:13px;}
.st-key-pc_sheet_news_list > [data-testid="stLayoutWrapper"] + [data-testid="stLayoutWrapper"] {border-top:1px solid var(--pc-border); padding-top:8px;}
@media (max-width: 1100px) {.nb-row {grid-template-columns:minmax(0,1fr) 110px 56px;} .nb-row > :nth-child(2), .nb-row > :nth-child(5) {display:none;}}
</style>
"""


def issues_table_html(
    issues: Sequence[radar.NewsIssue], items: Mapping[str, object], keywords: Iterable[radar.Keyword] = ()
) -> str:
    """주요 이슈 표: 제목(대표 기사 링크) · 분류 · 보도한 매체 막대 · 기사 수 · 최근 보도. 관련 기사는 제목 아래에 접는다."""

    keywords = tuple(keywords)
    widest = max((issue.source_count for issue in issues), default=0) or 1
    rows = []
    for issue in issues:
        representative = items.get(issue.representative_article_id)
        related = "".join(
            f"<li>{_link(items[key].title, items[key].url)} · {esc(radar.seoul_time_text(items[key].published_at))}</li>"
            for key in issue.article_ids
            if key in items
        )
        names = issue.group_names
        shown = f"{names[0]} 외 {len(names) - 1}" if len(names) > 1 else (names[0] if names else "분류 확인 안 됨")
        rows.append(
            f'<div class="nb-row"><div>{_link(issue.title, getattr(representative, "url", None), keywords)}'
            f"<details><summary>관련 기사 {issue.article_count}건 · 첫 보도 "
            f"{esc(radar.seoul_time_text(issue.first_published_at))}</summary><ul>{related}</ul></details></div>"
            f'<div title="{esc(" · ".join(names))}">{esc(shown)}</div>'
            f'<div class="nb-bar"><i style="width:{issue.source_count / widest * 56:.0f}px"></i>{issue.source_count}곳</div>'
            f'<div class="nb-num">{issue.article_count}건</div>'
            f'<div class="nb-num">{esc(radar.seoul_time_text(issue.latest_published_at))}</div></div>'
        )
    head = (
        '<div class="nb-row nb-head"><div>이슈</div><div>분류</div><div class="nb-num">보도한 매체</div>'
        '<div class="nb-num">기사</div><div class="nb-num">최근 보도</div></div>'
    )
    return f'<div class="nb-sheet">{head}{"".join(rows)}</div>'


def article_row_html(
    entry: radar.NewsEntry, info: radar.RankedEntry | None, keywords: Iterable[radar.Keyword] = ()
) -> str:
    """최신 기사 한 줄: 제목(원문 링크, 관심 키워드만 굵게)과 그 아래 작은 출처. 보도 시각은 마우스를 올리면 보인다."""

    facts = [entry.source_domain or NO_SOURCE]
    if info and not info.relevant:
        facts.append("제목에 키워드 없음")
    new = entry.status == radar.STATUS_NEW
    naver = ""
    if entry.naver_link and entry.naver_link != entry.url and entry.naver_link.startswith(("http://", "https://")):
        naver = (
            f' · <a class="nb-small" href="{esc(entry.naver_link)}" target="_blank" rel="noopener noreferrer">네이버에서 보기</a>'
        )
    return (
        f'<div class="nb-art{"" if new else " nb-read"}" title="보도 {esc(radar.seoul_time_text(entry.published_at))}">'
        f'{_link(entry.title, entry.url, keywords)}'
        f'<div>{"<b>NEW</b> · " if new else ""}{esc(" · ".join(facts))}{naver}</div></div>'
    )
