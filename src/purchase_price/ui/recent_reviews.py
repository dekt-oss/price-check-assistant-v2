"""최근 검토 기록(C안 PR 3a): 이 브라우저 창에서 조사한 것과, 결과 화면이 낸 판정을 세션에만 둔다.

Streamlit 을 쓰지 않는 순수 모듈이다. 세션에는 평범한 dict 의 list 로 둔다(다시 읽힌 모듈의 클래스와 어긋나지 않게).
금액·차이 %는 글(Decimal 을 글로), 시각은 한국 시각 ISO 글. 옛 모양 ``(검색어, "HH:MM")`` 도 읽는다.
새 값을 계산하지 않는다: 결과 화면이 이미 가진 값을 옮겨 적을 뿐이다.
새 모듈이라 배포 뒤에도 옛 모듈을 쥔 프로세스와 섞이지 않는다.
"""

from __future__ import annotations

from collections.abc import Mapping, MutableMapping, Sequence
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from purchase_price.services.price_metrics import STATUS_CHECK, STATUS_IN_RANGE, STATUS_INSUFFICIENT
from purchase_price.services.purchase_workspace_handoff import (
    PURCHASE_WORKSPACE_HANDOFF_SESSION_KEY,
)

RECENT_REVIEWS_V1 = True
# 표식(C안 PR 3b): 홈 화면이 이 모듈을 쓰기 전에, 이 값이 없는 옛 사본이면 다시 읽는다.
RECENT_REVIEWS_STAGE_OPEN_V1 = True
SESSION_KEY = "home_recent_searches"
# pages/1_대시보드.py 의 HOME_SEARCH_STATE_KEY · HOME_OPEN_QUOTE_KEY 와 같은 글자(시험이 견준다).
RESULT_KEY = "home_unified_search_result"
OPEN_QUOTE_KEY = "home_open_query_quote"
RECENT_LIMIT = 5
KST = ZoneInfo("Asia/Seoul")

NO_VERDICT = "—"
NO_QUOTE_RESULT = "견적 넣지 않음"
NO_QUOTE_AMOUNT = "넣지 않음"

COLUMNS = ("검토 대상", "검토 결과", "견적 금액", "마지막 검토")

_RESULT_FIELDS = ("display", "status", "label", "percent", "quote", "unit_phrase", "priced_count", "period")


def _key(query: object) -> str:
    return " ".join(str(query or "").split())


def _clock_of(at: str) -> str:
    try:
        return datetime.fromisoformat(at).strftime("%H:%M")
    except ValueError:
        return ""


def _blank(query: str, *, at: str = "", clock: str = "") -> dict[str, Any]:
    return {
        "query": query,
        "at": at,
        "clock": clock or _clock_of(at),
        "display": "",
        "status": "",
        "label": "",
        "percent": None,
        "quote": None,
        "unit_phrase": "",
        "priced_count": None,
        "period": "",
    }


def _coerce(item: object) -> dict[str, Any] | None:
    """One stored item as a full record; None when the shape is wrong (it is skipped)."""

    if isinstance(item, Mapping):
        query = _key(item.get("query"))
        if not query:
            return None
        record = _blank(query, at=str(item.get("at") or ""), clock=str(item.get("clock") or "").strip())
        for name in _RESULT_FIELDS:
            if item.get(name) is not None:
                record[name] = item[name]
        return record
    if isinstance(item, (list, tuple)) and len(item) == 2 and _key(item[0]):
        return _blank(_key(item[0]), clock=str(item[1] or "").strip())
    return None


def records(raw: object) -> list[dict[str, Any]]:
    """Every readable record, newest first as stored. The old ``(검색어, "HH:MM")`` shape counts too."""

    if not isinstance(raw, (list, tuple)):
        return []
    return [record for record in map(_coerce, raw) if record is not None]


def remember(state: MutableMapping[str, Any], query: str, now: datetime) -> None:
    """A search was made: the query moves to the front with the new time and no result yet (max 5)."""

    key = _key(query)
    if not key:
        return
    kept = [record for record in records(state.get(SESSION_KEY)) if record["query"] != key]
    now = now.astimezone(KST) if now.tzinfo else now.replace(tzinfo=KST)
    kept.insert(0, _blank(key, at=now.isoformat(timespec="seconds")))
    state[SESSION_KEY] = kept[:RECENT_LIMIT]


def update_result(
    state: MutableMapping[str, Any],
    query: str,
    *,
    display: str = "",
    status: str = "",
    label: str = "",
    percent: Decimal | None = None,
    quote: Decimal | None = None,
    unit_phrase: str = "",
    priced_count: int | None = None,
    period: str = "",
) -> None:
    """Write the result screen's values onto the query's own record. Order and time stay as they are.

    Nothing happens when the query has no record (a quote-review handoff or a picked candidate is not
    a new search). Every call replaces the result values, so a changed quote follows.
    """

    key = _key(query)
    items = records(state.get(SESSION_KEY))
    for record in items:
        if record["query"] != key:
            continue
        record.update(
            display=display,
            status=status,
            label=label,
            percent=None if percent is None else str(percent),
            quote=None if quote is None else f"{quote:f}",  # no exponent: the text is parsed again as a quote
            unit_phrase=unit_phrase,
            priced_count=priced_count,
            period=period,  # the trade period the verdict was made on; reopening the row applies it again
        )
        state[SESSION_KEY] = items
        return


def stage_open(
    state: MutableMapping[str, Any], query: str, *, quote_text: str = "", period_label: str = ""
) -> str:
    """Prepare the session for the 가격 조사 page to open ``query``; returns the query to put in the address.

    The same preparation the page's own ``_open_query`` makes: an earlier result would make the page skip
    the shared-address path, so it is dropped; a quote or trade period waits in the session for the next run
    only (the address cannot carry them). The query is stripped because the page compares it with the
    address text, and a different one would silently drop the quote. An item left by 견적서 검토 is dropped
    too: the page reads it before the address, so it would replace the search made here.
    """

    key = str(query or "").strip()
    state.pop(RESULT_KEY, None)
    state.pop(PURCHASE_WORKSPACE_HANDOFF_SESSION_KEY, None)
    if quote_text or period_label:
        state[OPEN_QUOTE_KEY] = (key, quote_text, period_label)
    else:
        state.pop(OPEN_QUOTE_KEY, None)
    return key


def home_pairs(raw: object) -> list[tuple[str, str]]:
    """The home page's ``(검색어, "HH:MM")`` pairs, whatever shape the session holds."""

    return [(record["query"], record["clock"]) for record in records(raw)]


# ── 표 ──


def _decimal(value: object) -> Decimal | None:
    try:
        return Decimal(str(value)) if value not in (None, "") else None
    except InvalidOperation:
        return None


def _percent_text(value: object) -> str:
    number = _decimal(value)
    if number is None:
        return ""
    rounded = number.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{abs(rounded) if rounded == 0 else rounded:+.1f}%"


def target_text(record: Mapping[str, Any]) -> str:
    display = str(record.get("display") or "").strip()
    return f"{record['query']} · {display}" if display else str(record["query"])


def result_text(record: Mapping[str, Any]) -> str:
    """검토 결과: the first rule that fits (no verdict · no quote · checked/in range · short of trades · other)."""

    status = str(record.get("status") or "")
    if not status:
        return NO_VERDICT
    if _decimal(record.get("quote")) is None:
        return NO_QUOTE_RESULT
    label = str(record.get("label") or "")
    if status in {STATUS_CHECK, STATUS_IN_RANGE}:
        percent = _percent_text(record.get("percent"))
        return f"{label} {percent}" if percent else label
    if status == STATUS_INSUFFICIENT:
        count = record.get("priced_count")
        return f"{label} · 거래 {count}건" if isinstance(count, int) else label
    return label


def amount_text(record: Mapping[str, Any]) -> str:
    quote = _decimal(record.get("quote"))
    if quote is None:
        return NO_VERDICT if not record.get("status") else NO_QUOTE_AMOUNT
    phrase = str(record.get("unit_phrase") or "")
    return f"{phrase}당 {quote:,.0f}원" if phrase else f"{quote:,.0f}원"


def when_text(record: Mapping[str, Any], now: datetime) -> str:
    """오늘 HH:MM · 어제 HH:MM · M-D HH:MM (한국 시각). A record without a date shows its clock only."""

    try:
        at = datetime.fromisoformat(str(record.get("at") or ""))
    except ValueError:
        return str(record.get("clock") or "")
    at = at.astimezone(KST) if at.tzinfo else at.replace(tzinfo=KST)
    today = (now.astimezone(KST) if now.tzinfo else now.replace(tzinfo=KST)).date()
    clock = at.strftime("%H:%M")
    if at.date() == today:
        return f"오늘 {clock}"
    if at.date() == today - timedelta(days=1):
        return f"어제 {clock}"
    return f"{at.month}-{at.day} {clock}"


def table_rows(items: Sequence[Mapping[str, Any]], now: datetime) -> list[dict[str, str]]:
    return [
        {
            COLUMNS[0]: target_text(record),
            COLUMNS[1]: result_text(record),
            COLUMNS[2]: amount_text(record),
            COLUMNS[3]: when_text(record, now),
        }
        for record in items
    ]
