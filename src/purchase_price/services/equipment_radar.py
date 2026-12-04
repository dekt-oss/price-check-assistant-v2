"""주요장비 레이더 R1: collect university-hospital 사전규격 / 입찰공고 / 낙찰 notices into one SQLite snapshot.

Plan docs/plans/2026-12-03-next-version-plan.md 5장 R1. Rules kept here:
- Every 7-day window must return exactly `totalCount` rows, otherwise IncompleteCollection is raised and the
  caller publishes nothing (the previous snapshot stays current).
- Every notice of a roster institution is stored, whatever its category; `category` is only a display tag.
- Amounts under 10,000원 (0·1·10 placeholders) are "미기재" and kept; 10,000원~2천만 원 notices are dropped.
- A notice keeps its newest 변경차수 only. Prices here are budgets, estimates and award totals: never a
  same-product unit price, never used by the quote verdict.
"""

from __future__ import annotations

import csv
import json
import re
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from purchase_price.services.equipment_classify import classify_notice
from purchase_price.services.g2b_market_sources import (
    G2B_AWARD_THING_SEARCH_OPERATION,
    G2B_BID_THING_SEARCH_OPERATION,
    G2B_PRESPEC_THING_SEARCH_OPERATION,
)
from purchase_price.services.supplier_names import normalize_supplier_name

RADAR_SCHEMA = "equipment-radar-sqlite-v1"
RADAR_PREFIX = "derived/v1/equipment-radar"
RADAR_STATE_NAME = "equipment-radar-current"
WINDOW_DAYS = 7  # 입찰공고·낙찰 refuse longer ranges since 2026-11-10; 사전규격 uses the same windows.
MIN_AMOUNT = 20_000_000
PLACEHOLDER_AMOUNT = 10_000
INSTITUTION_PATTERNS = ("대학교병원", "대학병원", "치과병원")
KINDS = ("prespec", "bid", "award")
# 규격서 보관 (owner decision 2026-12-04, plan 14장 option 나): tier-1 equipment notices posted from this
# day on; older notices keep links only. Files are content-addressed, so a re-run never stores one twice.
SPEC_START = "2026-12-05"
SPEC_PREFIX = "raw/equipment-specs/v1"
SPEC_MAX_FILES_PER_RUN = 300
SPEC_MAX_BYTES = 30_000_000
OPERATIONS = {
    "prespec": G2B_PRESPEC_THING_SEARCH_OPERATION,
    "bid": G2B_BID_THING_SEARCH_OPERATION,
    "award": G2B_AWARD_THING_SEARCH_OPERATION,
}

PageFetcher = Callable[[str, Mapping[str, Any]], Any]  # (kind, params) -> page with .items and .total_count


class IncompleteCollection(RuntimeError):
    """A window returned fewer rows than its totalCount, or a page failed."""


@dataclass(frozen=True)
class Institution:
    name: str
    code: str
    tier: int


def load_roster(path: Path) -> dict[str, Institution]:
    """Roster keyed by normalized name (official name and every alias)."""

    roster: dict[str, Institution] = {}
    with path.open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            inst = Institution(row["수요기관명"].strip(), row.get("수요기관코드", "").strip(), int(row["순위"]))
            for name in [inst.name, *(a for a in (row.get("별칭") or "").split("|") if a.strip())]:
                roster[normalize_supplier_name(name)] = inst
    return roster


def windows(begin: date, end: date) -> list[tuple[date, date]]:
    out, cursor = [], begin
    while cursor <= end:
        out.append((cursor, min(end, cursor + timedelta(days=WINDOW_DAYS - 1))))
        cursor += timedelta(days=WINDOW_DAYS)
    return out


def _window_rows(fetch: PageFetcher, kind: str, base: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    page_no, total = 1, None
    while True:
        try:
            page = fetch(kind, {**base, "pageNo": page_no, "numOfRows": 100})
        except Exception as exc:  # any failed page makes the whole run unpublishable
            raise IncompleteCollection(f"{kind} page {page_no} failed: {type(exc).__name__}") from exc
        if page.total_count is None:
            raise IncompleteCollection(f"{kind} page {page_no} has no totalCount ({dict(base)})")
        if total is None:
            total = int(page.total_count)  # fixed by the first page; a later change means the source moved
        elif int(page.total_count) != total:
            raise IncompleteCollection(f"{kind} totalCount changed {total} -> {page.total_count} ({dict(base)})")
        rows.extend(page.items)
        if not page.items or len(rows) >= total:
            break
        page_no += 1
    if len(rows) != total:
        raise IncompleteCollection(f"{kind} got {len(rows)} of {total} rows ({dict(base)})")
    # Overlapping pages can repeat a notice and still reach totalCount: count distinct notices too.
    if len({_identity(kind, row) for row in rows}) != total:
        raise IncompleteCollection(f"{kind} returned repeated notices in place of others ({dict(base)})")
    return rows


def _identity(kind: str, row: Mapping[str, Any]) -> tuple[str, ...]:
    fields = {"prespec": ("bfSpecRgstNo", "chgDt"), "bid": ("bidNtceNo", "bidNtceOrd", "bidClsfcNo"),
              "award": ("bidNtceNo", "bidNtceOrd", "bidClsfcNo", "rbidNo")}[kind]
    return tuple(str(row.get(field) or "") for field in fields)


def collect(fetch: PageFetcher, begin: date, end: date) -> dict[str, list[dict[str, Any]]]:
    """Raw API rows per kind for [begin, end]; raises IncompleteCollection on any gap."""

    if begin > end:
        raise ValueError(f"empty collection range {begin}..{end}")
    raw: dict[str, list[dict[str, Any]]] = {kind: [] for kind in KINDS}
    for w_begin, w_end in windows(begin, end):
        span = {"inqryDiv": "1", "inqryBgnDt": f"{w_begin:%Y%m%d}0000", "inqryEndDt": f"{w_end:%Y%m%d}2359"}
        # 사전규격 ignores the institution filter, so it is fetched whole and filtered by the roster.
        raw["prespec"].extend(_window_rows(fetch, "prespec", span))
        for kind in ("bid", "award"):
            for pattern in INSTITUTION_PATTERNS:
                raw[kind].extend(_window_rows(fetch, kind, {**span, "dminsttNm": pattern}))
    return raw


def _amount(value: Any) -> int | None:
    try:
        number = int(float(str(value).replace(",", "")))
    except (TypeError, ValueError):
        return None
    return number if number >= PLACEHOLDER_AMOUNT else None


def _day(value: Any) -> str | None:
    text = "".join(ch for ch in str(value or "") if ch.isdigit())
    if len(text) < 8:
        return None
    try:
        return datetime.strptime(text[:8], "%Y%m%d").date().isoformat()
    except ValueError:
        return None


def _order(value: Any) -> int:
    try:
        return int(str(value or "0").strip() or 0)
    except ValueError:
        return 0


def _prespec_details(value: Any) -> tuple[str, str | None]:
    """'[1^5022129901^영양보충용식품], [2^…]' -> ('영양보충용식품, …', first code)."""

    parts = re.findall(r"\[\s*\d+\^(\d+)\^([^\]]+)\]", str(value or ""))
    if not parts:
        return str(value or "").strip(), None
    names = list(dict.fromkeys(name.strip() for _, name in parts))
    return ", ".join(names), parts[0][0]


def normalize(kind: str, item: Mapping[str, Any], roster: Mapping[str, Institution]) -> dict[str, Any] | None:
    """One row, or None when the institution is not on the roster; `_drop` marks 1만~2천만 원 notices."""

    if kind == "prespec":
        institution = str(item.get("rlDminsttNm") or item.get("orderInsttNm") or "").strip()
        title = str(item.get("prdctClsfcNoNm") or item.get("bfSpecNm") or "").strip()
        detail, detail_code = _prespec_details(item.get("prdctDtlList") or item.get("prdctClsfcNoNm"))
        # A 사전규격 keeps its number when changed; the change time (chgDt) orders the versions.
        changed = "".join(ch for ch in str(item.get("chgDt") or "") if ch.isdigit())[:14]
        notice_no, order = str(item.get("bfSpecRgstNo") or "").strip(), _order(changed)
        posted, deadline = _day(item.get("rgstDt") or item.get("rcptDt")), _day(item.get("opninRgstClseDt"))
        amounts = {"budget": _amount(item.get("asignBdgtAmt")), "estimate": None, "award_amount": None}
        files = [item.get(f"specDocFileUrl{i}") for i in range(1, 6)]
        links = {"linked_bids": str(item.get("bidNtceNoList") or "").strip() or None, "prespec_no": notice_no}
    else:
        institution = str(item.get("dminsttNm") or "").strip()
        title = str(item.get("bidNtceNm") or "").strip()
        detail = str(item.get("dtilPrdctClsfcNoNm") or "").strip()
        detail_code = str(item.get("dtilPrdctClsfcNo") or "").strip() or None
        notice_no, order = str(item.get("bidNtceNo") or "").strip(), _order(item.get("bidNtceOrd"))
        if kind == "bid":
            posted, deadline = _day(item.get("bidNtceDt")), _day(item.get("bidClseDt"))
            amounts = {
                "budget": _amount(item.get("asignBdgtAmt")),
                "estimate": _amount(item.get("presmptPrce")),
                "award_amount": None,
            }
            files = [item.get(f"ntceSpecDocUrl{i}") for i in range(1, 11)]
            links = {"linked_bids": None, "prespec_no": str(item.get("bfSpecRgstNo") or "").strip() or None}
        else:
            posted, deadline = _day(item.get("fnlSucsfDate") or item.get("rlOpengDt")), None
            amounts = {"budget": None, "estimate": None, "award_amount": _amount(item.get("sucsfbidAmt"))}
            files, links = [], {"linked_bids": None, "prespec_no": None}
    inst = roster.get(normalize_supplier_name(institution))
    if inst is None or not notice_no:
        return None
    biggest = max((v for v in amounts.values() if v is not None), default=None)
    return {
        # 1만~2천만 원: kept until merge picks the newest 변경차수, then dropped (an older, bigger version
        # must not survive a newer, smaller one).
        "_drop": biggest is not None and biggest < MIN_AMOUNT,
        "kind": kind,
        "notice_no": notice_no,
        "notice_order": order,
        "title": title,
        "detail_name": detail,
        "detail_code": detail_code,
        "institution": inst.name,
        "institution_code": inst.code,
        "tier": inst.tier,
        "posted": posted,
        "deadline": deadline,
        **amounts,
        "amount_missing": int(biggest is None),
        "winner": str(item.get("bidwinnrNm") or "").strip() or None,
        "award_rate": str(item.get("sucsfbidRate") or "").strip() or None,
        "participants": str(item.get("prtcptCnum") or "").strip() or None,
        "spec_urls": json.dumps([u for u in files if u], ensure_ascii=False),
        "spec_files": "[]",
        **links,
        "category": classify_notice(title, detail),
    }


def merge(existing: Iterable[Mapping[str, Any]], fresh: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Union keyed by (kind, notice_no); a fresh row replaces an older or equal 변경차수."""

    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for row in existing:
        merged[(row["kind"], row["notice_no"])] = dict(row)
    for row in fresh:
        key = (row["kind"], row["notice_no"])
        if key not in merged or row["notice_order"] >= merged[key]["notice_order"]:
            kept = merged.get(key)
            merged[key] = dict(row)
            # Same version re-collected: keep the files already archived for it.
            if kept and kept["notice_order"] == row["notice_order"] and kept.get("spec_urls") == row.get("spec_urls"):
                merged[key]["spec_files"] = kept.get("spec_files") or "[]"
    kept = [row for row in merged.values() if not row.pop("_drop", False)]
    return sorted(kept, key=lambda r: (r["posted"] or "", r["kind"], r["notice_no"]), reverse=True)


COLUMNS = (
    "kind", "notice_no", "notice_order", "title", "detail_name", "detail_code", "institution", "institution_code",
    "tier", "posted", "deadline", "budget", "estimate", "award_amount", "amount_missing", "winner", "award_rate",
    "participants", "spec_urls", "linked_bids", "prespec_no", "category", "spec_files",
)


def write_sqlite(rows: Iterable[Mapping[str, Any]], path: Path, *, as_of: date) -> int:
    path.unlink(missing_ok=True)
    rows = list(rows)
    with sqlite3.connect(path) as db:
        db.execute(
            f"CREATE TABLE notices ({', '.join(COLUMNS)}, PRIMARY KEY (kind, notice_no))"
        )
        db.executemany(
            f"INSERT INTO notices VALUES ({', '.join('?' for _ in COLUMNS)})",
            # spec_files is missing from snapshots written before 규격서 보관 (2026-12-05).
            [tuple(row.get(c, "[]" if c == "spec_files" else None) for c in COLUMNS) for row in rows],
        )
        db.execute("CREATE INDEX notices_posted ON notices (posted)")
        db.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        db.executemany(
            "INSERT INTO meta VALUES (?, ?)",
            [("schema", RADAR_SCHEMA), ("data_as_of", as_of.isoformat()), ("rows", str(len(rows)))],
        )
    db.close()
    return len(rows)


def read_sqlite(path: Path) -> tuple[list[dict[str, Any]], dict[str, str]]:
    with sqlite3.connect(path) as db:
        db.row_factory = sqlite3.Row
        meta = {r["key"]: r["value"] for r in db.execute("SELECT key, value FROM meta")}
        if meta.get("schema") != RADAR_SCHEMA:
            raise ValueError(f"not an equipment radar snapshot: {meta.get('schema')}")
        rows = [dict(r) for r in db.execute("SELECT * FROM notices")]
    db.close()
    return rows, meta


def spec_candidates(rows: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Tier-1 equipment notices from SPEC_START with links but no archived file yet, newest first."""

    out = [
        row for row in rows
        if row.get("tier") == 1 and row["category"] == "equipment" and (row["posted"] or "") >= SPEC_START
        and json.loads(row.get("spec_urls") or "[]") and not json.loads(row.get("spec_files") or "[]")
    ]
    return sorted(out, key=lambda r: r["posted"] or "", reverse=True)


FileFetcher = Callable[[str], tuple[bytes, str] | None]  # url -> (content, file name) or None
FileStore = Callable[[bytes, str], dict[str, Any]]  # (content, file name) -> {"key", "name", "bytes", "sha256"}


def archive_specs(rows: list[dict[str, Any]], fetch: FileFetcher, store: FileStore, *, limit: int) -> dict[str, int]:
    """Archive spec files of eligible rows in place. A row gets `spec_files` only when every link worked,
    so a partly failed notice is tried again next run (stored files dedupe by content)."""

    stats = {"notices": 0, "files": 0, "failed": 0, "skipped_limit": 0}
    budget = limit
    for row in spec_candidates(rows):
        urls = json.loads(row["spec_urls"])
        if len(urls) > budget:
            stats["skipped_limit"] += 1
            continue
        saved = []
        for url in urls:
            budget -= 1
            got = fetch(url)
            if got is None:
                break
            saved.append(store(*got))
        if len(saved) == len(urls):
            row["spec_files"] = json.dumps(saved, ensure_ascii=False)
            stats["notices"] += 1
            stats["files"] += len(saved)
        else:
            stats["failed"] += 1
    return stats


def download_current(settings: Any, cache_dir: Path) -> tuple[Path, dict[str, Any]] | None:
    """Local copy of the snapshot the `equipment-radar-current` pointer names (None before the first run)."""

    from purchase_price.storage.r2_serving_index import R2ServingIndexRef, R2ServingIndexStore
    from purchase_price.storage.r2_state import R2OperationalStateStore

    pointer = R2OperationalStateStore.from_settings(settings).read_json(RADAR_STATE_NAME)
    if not pointer:
        return None
    sha256 = str(pointer["sha256"])
    destination = cache_dir / f"radar-{sha256}.sqlite"
    if not destination.exists():
        cache_dir.mkdir(parents=True, exist_ok=True)
        store = R2ServingIndexStore.from_settings(settings, prefix=RADAR_PREFIX, schema=RADAR_SCHEMA)
        store.download_sqlite(R2ServingIndexRef(str(pointer["key"]), sha256, 0, 0), destination)
        for stale in cache_dir.glob("radar-*.sqlite"):
            if stale != destination:
                try:
                    stale.unlink(missing_ok=True)
                except OSError:  # still open elsewhere (Windows): the next load removes it
                    pass
    return destination, pointer


def load_spec_file(settings: Any, key: str) -> bytes:
    """One archived 규격서 (the page offers it as a download)."""

    from purchase_price.storage.r2 import R2RawEvidenceStore

    if not key.startswith(f"{SPEC_PREFIX}/"):
        raise ValueError("not an archived 규격서 key")
    raw = R2RawEvidenceStore.from_settings(settings)
    return raw._client.get_object(Bucket=raw.bucket, Key=key)["Body"].read()
