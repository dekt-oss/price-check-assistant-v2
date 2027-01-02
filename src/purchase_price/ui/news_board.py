"""병원 뉴스 기사 목록과 홈 최신 기사 HTML 조각. 화면·세션·시계를 만지지 않는 순수 함수만 둔다.

기사 제목은 원문 그대로 보여 준다(요약·고쳐 쓰기 금지 — 네이버 검색 이용약관). 길면 CSS 말줄임만 쓴다.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from datetime import date

from purchase_price.services import news_radar as radar
from purchase_price.ui.theme import esc

NO_SOURCE = "출처 확인 안 됨"  # 기사 카드와 같은 글
_WEEKDAYS = "월화수목금토일"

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
    pattern = "|".join(
        r"\s*".join(map(re.escape, word.replace(" ", "")))
        for word in sorted(words, key=len, reverse=True)
    )
    pieces = re.split(f"((?:{pattern})(?:병원)?)", title, flags=re.IGNORECASE)
    return "".join(f"<b>{esc(piece)}</b>" if index % 2 else esc(piece) for index, piece in enumerate(pieces))


def _link(title: str, url: str | None, keywords: Iterable[radar.Keyword] = ()) -> str:
    """http(s) 주소만 링크로 만든다. 아니면 글만."""
    text = title_html(title, keywords)
    if url and url.startswith(("http://", "https://")):
        return f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{text}</a>'
    return text


def article_list_html(
    entries: Sequence[radar.NewsEntry], keywords: Iterable[radar.Keyword] = ()
) -> str:
    """홈 화면 최신 기사 줄: 제목(원문 링크, 관심 키워드만 굵게)과 오른쪽 보도 시각."""

    keywords = tuple(keywords)
    rows = "".join(
        f"<li><span>{_link(entry.title, entry.url, keywords)}</span>"
        f"<em>{esc(radar.seoul_time_text(entry.published_at))}</em></li>"
        for entry in entries
    )
    return f'<ul class="pc-issues">{rows}</ul>'


NEWS_LIST_CSS = """
<style>
.st-key-news_marks {display:none;}  /* 보이지 않는 표시 저장 부품 */
/* 첫 상자(부산백병원)만 눈에 띄게 */
[class*="st-key-pc_sheet_"].st-key-pc_sheet_news_box_0 {border-left:3px solid var(--pc-primary);}
.st-key-pc_sheet_news_box_0 .pc-section-title {color:var(--pc-primary);}
.nb-art {display:flex; gap:14px; align-items:flex-start; padding:9px 0;}
.nb-art + .nb-art {border-top:1px solid var(--pc-border);}
.nb-when {flex:0 0 78px; display:flex; flex-direction:column; font-size:13.5px; line-height:1.55; color:var(--pc-text);
  font-variant-numeric:tabular-nums; word-break:keep-all;}
.nb-box .nb-when {flex-basis:122px; flex-direction:row; flex-wrap:wrap; column-gap:7px;}
.nb-today .nb-when {color:var(--pc-primary); font-weight:700;}
.nb-main {flex:1 1 0; min-width:0;}
.nb-art .nb-title {display:block; font-size:16px; font-weight:600; line-height:1.5; color:var(--pc-text);
  text-decoration:none; overflow-wrap:anywhere;}
.nb-art a.nb-title:visited {color:var(--pc-muted);}
.nb-art a.nb-title:hover {color:var(--pc-primary); text-decoration:underline; text-underline-offset:3px;}
.nb-box .nb-title {font-size:15px; display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:2; overflow:hidden;}
.nb-meta {font-size:12px; line-height:1.6; color:var(--pc-muted);}
.nb-meta .nb-topic {padding:0 6px; border:1px solid var(--pc-border); border-radius:4px;}
.nb-art .nb-meta a {color:var(--pc-muted);}
[data-testid="stMarkdownContainer"]:has(> .nb-art, > .nb-list) {margin-bottom:0;}
/* 목록 한 줄: 기사와 별표를 좁은 화면에서도 한 줄에 둔다. */
.st-key-pc_sheet_news_list {gap:0;}
[class*="st-key-news_row_"] {flex-wrap:nowrap; gap:8px; border-bottom:1px solid var(--pc-border);}
[class*="st-key-news_row_"] > :first-child {flex:1 1 0; min-width:0;}
@media (max-width: 640px) {
  .nb-art {gap:10px;}
  .nb-box .nb-when {flex-basis:78px; flex-direction:column;}
}
</style>
"""


def _http(url: str | None) -> bool:
    return bool(url) and url.startswith(("http://", "https://"))


def article_row_html(
    entry: radar.NewsEntry,
    *,
    today: date,
    topic: str | None = None,
    unmatched: bool = False,
    compact: bool = False,
) -> str:
    """기사 한 줄: 왼쪽에 나온 날짜·시각, 가운데 제목(원문 링크)과 출처. ``compact`` 는 한눈에 상자용."""

    published = radar.to_seoul(entry.published_at) if entry.published_at else None
    when = (
        f"<span>{published:%m-%d} ({_WEEKDAYS[published.weekday()]})</span><span>{published:%H:%M}</span>"
        if published
        else f"<span>{radar.UNKNOWN_TIME_TEXT}</span>"
    )
    title = (
        f'<a class="nb-title" href="{esc(entry.url)}" target="_blank" rel="noopener noreferrer">{esc(entry.title)}</a>'
        if _http(entry.url)
        else f'<span class="nb-title">{esc(entry.title)}</span>'
    )
    facts = [esc(radar.press_name(entry.source_domain) or NO_SOURCE)]
    if topic:
        facts.append(f'<span class="nb-topic">{esc(topic)}</span>')
    if unmatched:
        facts.append("제목에 키워드 없음")
    if entry.naver_link != entry.url and _http(entry.naver_link):
        facts.append(f'<a href="{esc(entry.naver_link)}" target="_blank" rel="noopener noreferrer">네이버에서 보기</a>')
    classes = "nb-art" + (" nb-box" if compact else "") + (" nb-today" if published and published.date() == today else "")
    return (
        f'<div class="{classes}"><div class="nb-when">{when}</div>'
        f'<div class="nb-main">{title}<div class="nb-meta">{" · ".join(facts)}</div></div></div>'
    )
