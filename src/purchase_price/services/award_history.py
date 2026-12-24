"""낙찰 이력: nationwide 의료기기(물품분류 42) 입찰공고 and their 낙찰 in one SQLite snapshot for the price search.

Plan docs/plans/2026-12-24-award-history-in-price-search.md (3.1절, 10절). Same 7-day windows, completeness
rule, merge and file layout as the equipment radar. Differences: every institution, no 2천만 원 floor, no
사전규격, 999 rows a page, plus 수량·단위, the notice link and its kind (등록·변경·취소).
Budgets and award totals are reference only: never a same-product unit price, never used by the quote verdict.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping
from datetime import date
from typing import Any

from purchase_price.services import equipment_radar as radar

SCHEMA = "award-history-sqlite-v1"
PREFIX = "derived/v1/award-history"
STATE_NAME = "award-history-current"
# award_raw: 낙찰액 as the API gave it. `award_amount` follows the radar rule (under 1만 원 = 미기재), but 6% of
# award rows are under 1만 원 (단가 입찰), and refetching five years costs about 1,500 calls.
COLUMNS = (*radar.COLUMNS, "quantity", "unit", "url", "notice_kind", "award_lots", "award_raw")
MEDICAL_SEGMENT = "42"  # 물품분류 앞 두 자리: 의료기기. 41(실험·검체)은 의료 밖 장비가 섞여 첫 버전에서 뺀다.
PAGE_SIZE = 999  # the largest page both services answered (2026-12-24): about 6 calls a week instead of 50
KINDS = ("bid", "award")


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
            })
    wanted = {row["notice_no"] for row in bids} | set(known_bids)
    awards = []
    for item, lot_count in _award_items(a for a in raw["award"] if _text(a, "bidNtceNo") in wanted):
        if row := radar.normalize("award", item, None):
            awards.append({
                **row, "_drop": False, "quantity": None, "unit": None, "url": None, "notice_kind": None,
                "award_lots": lot_count, "award_raw": _text(item, "sucsfbidAmt"),
            })
    return bids + awards
