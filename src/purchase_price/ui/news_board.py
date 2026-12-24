"""병원 뉴스 화면 위쪽 답 세 칸. 화면·세션·시계를 만지지 않는 순수 함수만 둔다.

기사 제목은 원문 그대로 보여 준다(요약·고쳐 쓰기 금지 — 네이버 검색 이용약관). 길면 CSS 말줄임만 쓴다.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date

from purchase_price.services import news_radar as radar
from purchase_price.ui.theme import BoardCell, RankRow, esc, rank_html

PROCUREMENT_KEY = "procurement"  # data/news_keywords.json 의 「구매·관리」 분류
NO_ISSUE_DATA_NOTE = "주요 이슈 자료가 아직 없습니다"
RANK_LIMIT = 3
TODAY_LIMIT = 3
_LINE = "white-space:nowrap;overflow:hidden;text-overflow:ellipsis"
_LI = "list-style:none;display:flex;gap:.35em"
_TITLE = f"flex:1 1 auto;min-width:0;{_LINE}"
_FIXED = "flex:none;white-space:nowrap"
NO_SOURCE = "출처 확인 안 됨"  # 기사 카드와 같은 글


def _link(title: str, url: str | None) -> str:
    """http(s) 주소만 링크로 만든다. 아니면 글만."""
    if url and url.startswith(("http://", "https://")):
        return f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(title)}</a>'
    return esc(title)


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
) -> list[BoardCell]:
    """issues: 최근 이슈 전체(자르기 전). 이슈 자료가 없으면 None."""
    return [*_issue_cells(issues, items), _today_cell(entries, unread, last_checked_text, today)]


def _issue_cells(issues, items) -> list[BoardCell]:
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
            body_html=(
                f'<p style="margin:.25rem 0;{_LINE}"><b>{_link(top.title, getattr(rep, "url", None))}</b></p>'
                f'<p class="pc-one">매체 {top.source_count}곳 · 기사 {top.article_count}건 · '
                f"최근 {esc(radar.seoul_time_text(top.latest_published_at))}</p>"
            ),
        )
    else:
        first = BoardCell(
            "구매팀이 먼저 볼 것", "없음", note="최근 3일에 구매·관리 키워드로 묶인 이슈가 없습니다"
        )

    ranked = sorted(others, key=lambda i: -i.source_count)[:RANK_LIMIT]
    widest = max((i.source_count for i in ranked), default=0)
    rows = [
        RankRow(i.title, i.source_count / widest * 100 if widest else 0, f"{i.source_count}곳")
        for i in ranked
    ]
    second = BoardCell(
        "그 밖에 많이 보도된 이슈", f"{len(others)}건",
        "최근 3일 · 구매·관리 이슈는 뺌" if procurement else "최근 3일",
        body_html=rank_html(rows),
    )
    return [first, second]


def _today_cell(entries, unread: int, last_checked_text: str, today: date) -> BoardCell:
    todays = sorted(
        (
            e for e in entries
            if e.status != radar.STATUS_IGNORED and radar.to_seoul(_when(e)).date() == today
        ),
        key=lambda e: radar.to_seoul(_when(e)),
        reverse=True,
    )
    lines = "".join(
        f'<li style="{_LI}"><span style="{_FIXED}">{esc(radar.seoul_time_text(_when(e), "%H:%M"))} ·</span>'
        f'<span style="{_TITLE}">{_link(e.title, e.url)}</span>'
        f'<span style="{_FIXED}">· {esc(e.source_domain or NO_SOURCE)}</span></li>'
        for e in todays[:TODAY_LIMIT]
    )
    return BoardCell(
        "오늘 나온 기사", f"{len(todays)}건", f"읽지 않은 새 기사 {unread}건",
        body_html=f'<ul style="margin:.25rem 0;padding:0">{lines}</ul>' if lines else "",
        note=f"마지막 확인 {last_checked_text} · 제목에 관심 키워드가 있는 기사만 셉니다",
    )
