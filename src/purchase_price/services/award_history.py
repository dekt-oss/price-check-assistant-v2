"""낙찰 이력: nationwide 의료기기(물품분류 42) 입찰공고 and their 낙찰 in one SQLite snapshot for the price search.

Plan docs/plans/2026-12-24-award-history-in-price-search.md (3.1절, 10절). Same 7-day windows, completeness
rule, merge and file layout as the equipment radar. Differences: every institution, no 2천만 원 floor, no
사전규격, 999 rows a page, plus 수량·단위, the notice link and its kind (등록·변경·취소).
Budgets and award totals are reference only: never a same-product unit price, never used by the quote verdict.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Collection, Iterable, Iterator, Mapping
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from purchase_price.services import equipment_radar as radar

SCHEMA = "award-history-sqlite-v1"
PREFIX = "derived/v1/award-history"
STATE_NAME = "award-history-current"
BID_DETAIL_V1 = True
BID_VALUES_V1 = True  # 표식: lookup 이 입찰 마감일·낙찰률도 돌려준다
# award_raw: 낙찰액 as the API gave it. `award_amount` follows the radar rule (under 1만 원 = 미기재), but 6% of
# award rows are under 1만 원 (단가 입찰), and refetching five years costs about 1,500 calls.
COLUMNS = (*radar.COLUMNS, "quantity", "unit", "url", "notice_kind", "award_lots", "award_raw", "spec_url")
SPEC_LINK_V1 = True  # 표식: 규격서 링크를 첨부 순서가 아니라 파일 이름으로 고른다
MEDICAL_SEGMENT = "42"  # 물품분류 앞 두 자리: 의료기기. 41(실험·검체)은 의료 밖 장비가 섞여 첫 버전에서 뺀다.
PAGE_SIZE = 999  # the largest page both services answered (2026-12-24): about 6 calls a week instead of 50
KINDS = ("bid", "award")
LOOKUP_DAYS = 3 * 365  # the screen's default period (docs/metrics/price.md 8절)


QUOTE_TOP_V1 = True


def _match_name(value: object) -> str:
    return "".join(ch for ch in str(value or "").lower() if ch.isalnum())


def _match_supplier(value: object) -> str:
    text = str(value or "").lower()
    for form in ("(주)", "㈜", "주식회사", "(유)", "유한회사"):
        text = text.replace(form, "")
    return _match_name(text)


def index_notices(notices: Iterable[Mapping[str, Any]]) -> dict[str, list[Mapping[str, Any]]]:
    """Group notices once per screen, so each trade only scans its institution."""
    index: dict[str, list[Mapping[str, Any]]] = {}
    for notice in notices:
        index.setdefault(_match_name(notice.get("institution")), []).append(notice)
    return index


def match_notice(
    institution: str,
    supplier: str,
    title: str,
    day: str,
    notices: Iterable[Mapping[str, Any]] | Mapping[str, list[Mapping[str, Any]]],
) -> Mapping[str, Any] | None:
    """The one notice with the same institution, supplier and title posted in the year before the trade, else None."""
    try:
        trade_day = date.fromisoformat(day)
    except (TypeError, ValueError):
        return None
    buyer, seller, name = _match_name(institution), _match_supplier(supplier), _match_name(title)
    if not (buyer and seller and name):
        return None
    index = notices if isinstance(notices, Mapping) else index_notices(notices)
    candidates = []
    for notice in index.get(buyer, []):
        if _match_supplier(notice.get("winner")) != seller or _match_name(notice.get("title")) != name:
            continue
        try:
            posted = date.fromisoformat(str(notice.get("posted") or ""))
        except ValueError:
            continue
        if 0 <= (trade_day - posted).days <= 365:
            candidates.append(notice)
    return candidates[0] if len(candidates) == 1 else None


def collect(fetch: radar.PageFetcher, begin: date, end: date) -> dict[str, list[dict[str, Any]]]:
    """Every 물품 bid notice and award for [begin, end], no institution filter; raises on any gap.

    Both are asked by the same window: the award query dates are the notice's posting dates (10 sample weeks,
    2022~2026, had every award's notice in the same week's bids), so awards arrive when the window is re-collected.
    """

    raw: dict[str, list[dict[str, Any]]] = {kind: [] for kind in KINDS}
    for w_begin, w_end in radar.windows(begin, end):
        span = {"inqryDiv": "1", "inqryBgnDt": f"{w_begin:%Y%m%d}0000", "inqryEndDt": f"{w_end:%Y%m%d}2359"}
        # Bids are filtered week by week: a week is about 3,000 rows of 100 fields, a 182-day piece 80,000.
        raw["bid"].extend(item for item in radar._window_rows(fetch, "bid", span, PAGE_SIZE) if _medical(item))
        raw["award"].extend(radar._window_rows(fetch, "award", span, PAGE_SIZE))
    return raw


def _text(item: Mapping[str, Any], name: str) -> str | None:
    return str(item.get(name) or "").strip() or None


def _medical(item: Mapping[str, Any]) -> bool:
    return (_text(item, "dtilPrdctClsfcNo") or "").startswith(MEDICAL_SEGMENT)


def _won(value: Any) -> int:
    try:
        return max(int(float(str(value).replace(",", ""))), 0)
    except (TypeError, ValueError):
        return 0


def _award_items(awards: Iterable[Mapping[str, Any]]) -> Iterator[tuple[dict[str, Any], int]]:
    """(item, lots) per notice. A notice split into lots (bidClsfcNo) has one award row per lot (5% of awarded
    notices): the lots of its newest 변경차수 are summed, each lot counted once by its last 재입찰.
    A lot without an amount adds 0, so the sum of a partly priced notice is a lower bound (0.1% of award rows)."""

    lots: dict[tuple[str, str], tuple[tuple[int, int], Mapping[str, Any]]] = {}
    for item in awards:
        key = (str(item.get("bidNtceNo") or "").strip(), str(item.get("bidClsfcNo") or "").strip())
        version = (radar._order(item.get("bidNtceOrd")), radar._order(item.get("rbidNo")))
        if key not in lots or version >= lots[key][0]:
            lots[key] = (version, item)
    notices: dict[str, list[tuple[int, Mapping[str, Any]]]] = {}
    for (notice_no, _), ((order, _), item) in lots.items():
        notices.setdefault(notice_no, []).append((order, item))
    for entries in notices.values():
        newest = max(order for order, _ in entries)
        items = [item for order, item in entries if order == newest]
        if len(items) == 1:
            yield dict(items[0]), 1
            continue
        winners = dict.fromkeys(w for i in items if (w := _text(i, "bidwinnrNm")))
        yield {
            **items[0],
            "sucsfbidAmt": sum(_won(i.get("sucsfbidAmt")) for i in items),
            "bidwinnrNm": ", ".join(winners),
            "sucsfbidRate": None,  # per-lot figures: meaningless for the sum
            "prtcptCnum": None,
        }, len(items)


def spec_link(files: Iterable[tuple[str | None, str | None]]) -> str | None:
    """The 규격서 among a notice's attachments (name, url), by file name. None when no name says so, or when
    several do (one per 품목): the reader then opens the notice. The first attachment is nearly always the 공고문."""

    found = []
    for name, url in files:
        name = re.sub(r"규격\s*[·ㆍ,./&+_및]*\s*가격", "", name or "")  # 「규격·가격 동시입찰」 공고문
        if url and re.search("규격서|사양서|시방서", name) and not re.search(
            "공고|확인|신청|제안|비교|사유|검토|서약|평가|동의|요령|안내|양식", name
        ):
            found.append(url)
    return found[0] if len(found) == 1 else None


def rows(raw: Mapping[str, list[dict[str, Any]]], known_bids: Collection[str] = ()) -> list[dict[str, Any]]:
    """Medical bid notices, and the awards of those notices or of `known_bids` (already in the snapshot)."""

    bids = []
    for item in raw["bid"]:
        if _medical(item) and (row := radar.normalize("bid", item, None)):
            bids.append({
                **row,
                "_drop": False,  # no amount floor here
                "quantity": _text(item, "prdctQty"),
                "unit": _text(item, "prdctUnit"),
                "url": _text(item, "bidNtceDtlUrl"),
                "notice_kind": _text(item, "ntceKindNm"),
                "award_lots": None,
                "award_raw": None,
                "spec_url": spec_link(
                    (_text(item, f"ntceSpecFileNm{i}"), _text(item, f"ntceSpecDocUrl{i}")) for i in range(1, 11)
                ),
            })
    wanted = {row["notice_no"] for row in bids} | set(known_bids)
    awards = []
    for item, lot_count in _award_items(a for a in raw["award"] if _text(a, "bidNtceNo") in wanted):
        if row := radar.normalize("award", item, None):
            awards.append({
                **row, "_drop": False, "quantity": None, "unit": None, "url": None, "notice_kind": None,
                "award_lots": lot_count, "award_raw": _text(item, "sucsfbidAmt"), "spec_url": None,
            })
    return bids + awards


def download_current(settings: Any, cache_dir: Path) -> tuple[Path, dict[str, Any]] | None:
    """Local copy of the snapshot the `award-history-current` pointer names (None before the first run)."""

    return radar.download_current(
        settings, cache_dir, state_name=STATE_NAME, prefix=PREFIX, schema=SCHEMA, stem="award-history"
    )


def lookup(path: Path | str, codes: Iterable[str]) -> tuple[list[dict[str, Any]], str, str]:
    """(notices, since, data_as_of): bid notices of the medical 세부품명 `codes`, each with its award.

    Awarded notices first (they carry the amount the reader came for), then newest first.

    The 3 years before the snapshot date; every collected year when those have none (`since` is then "").
    취소공고 are left out. `awarded` is 1 when 나라장터 holds an award for the notice.
    """

    wanted = sorted({code for code in codes if str(code).startswith(MEDICAL_SEGMENT)})
    if not wanted:
        return [], "", ""
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        meta = dict(db.execute("SELECT key, value FROM meta").fetchall())
        if meta.get("schema") != SCHEMA:
            raise ValueError(f"not a {SCHEMA} snapshot: {meta.get('schema')}")
        # Snapshots written before 2026-12-28 have no spec_url: the table then links the notice only.
        columns = {r[1] for r in db.execute("PRAGMA table_info(notices)")}
        spec = "b.spec_url" if "spec_url" in columns else "NULL"
        deadline = "b.deadline" if "deadline" in columns else "NULL"
        rate = "a.award_rate" if "award_rate" in columns else "NULL"
        found = [
            dict(row)
            for row in db.execute(
                f"""SELECT b.notice_no, b.notice_order, b.posted, b.institution, b.title, b.detail_name, b.quantity, b.unit,
                           b.budget, b.estimate, {deadline} AS deadline, {spec} AS spec_url, b.url, b.notice_kind,
                           a.notice_no IS NOT NULL AS awarded, a.posted AS award_date, a.award_amount,
                           a.award_raw, a.award_lots, a.winner, a.participants, {rate} AS award_rate
                    FROM notices b LEFT JOIN notices a ON a.kind = 'award' AND a.notice_no = b.notice_no
                    WHERE b.kind = 'bid' AND b.detail_code IN ({", ".join("?" for _ in wanted)})
                      AND COALESCE(b.notice_kind, '') != '취소공고'
                    ORDER BY awarded DESC, b.posted DESC, b.notice_no""",
                wanted,
            )
        ]
    as_of = str(meta.get("data_as_of") or "")
    since = (date.fromisoformat(as_of) - timedelta(days=LOOKUP_DAYS)).isoformat() if as_of else ""
    recent = [row for row in found if (row["posted"] or "") >= since]
    return (recent, since, as_of) if recent and since else (found, "", as_of)
