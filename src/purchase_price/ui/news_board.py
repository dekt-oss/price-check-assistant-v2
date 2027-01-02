"""병원 뉴스 기사 목록과 홈 최신 기사 HTML 조각. 화면·세션·시계를 만지지 않는 순수 함수만 둔다.

기사 제목은 원문 그대로 보여 준다(요약·고쳐 쓰기 금지 — 네이버 검색 이용약관). 길면 CSS 말줄임만 쓴다.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from purchase_price.services import news_radar as radar
from purchase_price.ui.theme import esc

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
.nb-art a {color:var(--pc-text); font-weight:600; font-size:15px; text-decoration:underline;
  text-decoration-color:var(--pc-border-strong); text-underline-offset:3px;}
.nb-art > a {font-weight:400; font-size:16px;} .nb-art > a b {font-weight:750;}
.nb-art a:hover {color:var(--pc-primary);}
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
</style>
"""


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
