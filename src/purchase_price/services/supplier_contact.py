"""Read-only supplier contact snapshot (조달청 사용자정보 + 낙찰자료 보완) for price search screens.

Follows services/bid_detail.py's R2 SQLite snapshot + current-pointer pattern.
Only public corporate fields (tel, address, homepage) are stored; ceoNm is never stored or displayed.
Ambiguous homonymous names (multiple biznos) are marked status='ambiguous' and never guessed.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
from collections.abc import Iterable, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from purchase_price.services import equipment_radar as radar
from purchase_price.services.supplier_names import normalize_supplier_name

SCHEMA = "supplier-contact-sqlite-v1"
PREFIX = "derived/v1/supplier-contact"
STATE_NAME = "supplier-contact-current"
SUPPLIER_CONTACT_V1 = True
CLOSED_BADGE_V2 = True

SOURCE_USR_INFO = "조달청 사용자정보"
SOURCE_AWARD = "조달청 낙찰자료"

BIZ_STATUS = {"02": "휴업", "03": "폐업"}  # 국세청 b_stt_cd

_HOST_RE = re.compile(r"^[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_TEL_DIGIT_RE = re.compile(r"\d")


@dataclass(frozen=True)
class SupplierContact:
    norm_name: str
    status: str  # ok | ambiguous | unverified
    bizno: str = ""
    corp_name: str = ""
    tel: str = ""
    tel_source: str = ""
    tel_fetched_at: str = ""
    address: str = ""
    address_source: str = ""
    address_fetched_at: str = ""
    homepage: str = ""
    homepage_source: str = ""
    homepage_fetched_at: str = ""
    fetched_at: str = ""
    biz_status: str = ""  # 폐업 | 휴업 | ""
    biz_closed_on: str = ""
    biz_checked_at: str = ""


def is_masked_or_empty(value: object) -> bool:
    """True when the value is blank, has no digits/letters, or contains masking asterisks."""

    text = " ".join(str(value or "").split())
    if not text or "*" in text:
        return True
    return text in {"-", "--", "없음", "미등록", "해당없음"}


def clean_tel(value: object) -> str:
    """Return a clean public phone number, or empty string if blank/masked/no digits."""

    text = " ".join(str(value or "").split())
    if is_masked_or_empty(text) or len(_TEL_DIGIT_RE.findall(text)) < 7:
        return ""
    return text


def safe_homepage(value: object) -> str:
    """Return a safe http(s) URL for display/linking, or empty string if invalid/absent."""

    text = " ".join(str(value or "").split())
    if is_masked_or_empty(text) or " " in text:
        return ""
    if "://" not in text:
        if text.startswith("//") or ":" in text.split("/", 1)[0]:
            return ""
        candidate = "https://" + text
    else:
        candidate = text
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return ""
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    host = parsed.hostname or ""
    if not _HOST_RE.match(host):
        return ""
    return candidate


def _join_address(base: object, detail: object) -> str:
    parts = [p for p in (" ".join(str(base or "").split()), " ".join(str(detail or "").split())) if p and not is_masked_or_empty(p)]
    if len(parts) == 2 and parts[1] in parts[0]:
        return parts[0]
    return " ".join(parts)


@contextmanager
def _database(path: Path | str):
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if dict(db.execute("SELECT key, value FROM meta")).get("schema") != SCHEMA:
            raise ValueError("Invalid supplier contact schema")
        yield db


def _load_jsonl_by_bizno(path: Path | None) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    if path is None or not path.exists():
        return records
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            biz = str(obj.get("bizno") or "").strip()
            if biz and obj.get("status") == "ok" and isinstance(obj.get("data"), dict):
                records[biz] = obj
    return records


def _load_status(path: Path | None) -> dict[str, tuple[str, str, str]]:
    """bizno -> (biz_status, closed_on, checked_at) from collect_supplier_status output."""

    if path is None or not path.exists():
        return {}
    found: dict[str, tuple[str, str, str]] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            obj = json.loads(line)  # 수집기는 완성된 파일만 남기므로 깨진 줄은 오류다
            status = BIZ_STATUS.get(str(obj.get("status_code") or ""), "")
            if status:
                closed_on = str(obj.get("closed_on") or "") if status == "폐업" else ""
                found[str(obj.get("bizno") or "")] = (status, closed_on, str(obj.get("fetched_at") or ""))
    return found


def build(
    targets_json: Path,
    usr_info_jsonl: Path,
    output: Path,
    *,
    award_contacts_jsonl: Path | None = None,
    status_jsonl: Path | None = None,
) -> dict[str, Any]:
    """Build atomic read-only SQLite snapshot from verified bizno map and collected JSONLs.

    Priority: 조달청 사용자정보 first; missing or asterisk-masked tel/address filled from 조달청 낙찰자료.
    ceoNm is never read or stored.
    """

    targets_data = json.loads(targets_json.read_text(encoding="utf-8"))
    unique_map: Mapping[str, str] = targets_data.get("unique_norm_to_bizno") or {}
    ambig_set = {str(n).strip() for n in (targets_data.get("ambiguous_norm_names") or ()) if str(n).strip()}

    usr_by_biz = _load_jsonl_by_bizno(usr_info_jsonl)
    award_by_biz = _load_jsonl_by_bizno(award_contacts_jsonl)

    status_by_biz = _load_status(status_jsonl)

    output.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=output.name + ".", suffix=".tmp", dir=output.parent)
    os.close(fd)
    tmp = Path(name)
    try:
        rows_to_insert: list[tuple[str, ...]] = []
        latest_date = ""
        with_tel = 0
        with_addr = 0
        with_web = 0
        ok_count = 0
        closed = {"폐업": 0, "휴업": 0}

        for norm_name, bizno in sorted(unique_map.items()):
            if norm_name in ambig_set:
                continue
            usr = usr_by_biz.get(bizno)
            aw = award_by_biz.get(bizno)
            state = status_by_biz.get(bizno, ("", "", ""))
            if usr is None and aw is None and not state[0]:  # 연락처가 없어도 폐업·휴업은 남긴다
                continue
            usr_d = (usr or {}).get("data") or {}
            aw_d = (aw or {}).get("data") or {}
            usr_dt = str((usr or {}).get("fetched_at") or "")
            aw_dt = str((aw or {}).get("fetched_at") or "")

            corp_name = " ".join(str(usr_d.get("corpNm") or aw_d.get("bidwinnrNm") or "").split())

            tel = clean_tel(usr_d.get("telNo"))
            tel_src, tel_dt = (SOURCE_USR_INFO, usr_dt) if tel else ("", "")
            if not tel:
                aw_tel = clean_tel(aw_d.get("bidwinnrTelNo"))
                if aw_tel:
                    tel, tel_src, tel_dt = aw_tel, SOURCE_AWARD, aw_dt

            address = _join_address(usr_d.get("adrs"), usr_d.get("dtlAdrs"))
            addr_src, addr_dt = (SOURCE_USR_INFO, usr_dt) if address else ("", "")
            if not address:
                aw_addr = _join_address(aw_d.get("bidwinnrAdrs"), "")
                if aw_addr:
                    address, addr_src, addr_dt = aw_addr, SOURCE_AWARD, aw_dt

            homepage = safe_homepage(usr_d.get("hmpgAdrs"))
            web_src, web_dt = (SOURCE_USR_INFO, usr_dt) if homepage else ("", "")

            fetched = max(d for d in (usr_dt, aw_dt, "") if d is not None)
            if fetched > latest_date:
                latest_date = fetched
            ok_count += 1
            if state[0]:
                closed[state[0]] += 1
            if tel:
                with_tel += 1
            if address:
                with_addr += 1
            if homepage:
                with_web += 1

            rows_to_insert.append((
                norm_name, "ok", bizno, corp_name,
                tel, tel_src, tel_dt,
                address, addr_src, addr_dt,
                homepage, web_src, web_dt,
                fetched,
                *state,
            ))

        ambig_count = 0
        for norm_name in sorted(ambig_set):
            ambig_count += 1
            rows_to_insert.append((
                norm_name, "ambiguous", "", "",
                "", "", "",
                "", "", "",
                "", "", "",
                latest_date,
                "", "", "",
            ))

        with closing(sqlite3.connect(tmp)) as db:
            db.executescript(
                """
                CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE contacts(
                    norm_name TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    bizno TEXT,
                    corp_name TEXT,
                    tel TEXT,
                    tel_source TEXT,
                    tel_fetched_at TEXT,
                    address TEXT,
                    address_source TEXT,
                    address_fetched_at TEXT,
                    homepage TEXT,
                    homepage_source TEXT,
                    homepage_fetched_at TEXT,
                    fetched_at TEXT,
                    biz_status TEXT,
                    biz_closed_on TEXT,
                    biz_checked_at TEXT
                );
                """
            )
            db.executemany(
                "INSERT INTO contacts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                rows_to_insert,
            )
            meta = {
                "schema": SCHEMA,
                "data_as_of": latest_date,
                "suppliers_ok": str(ok_count),
                "suppliers_with_tel": str(with_tel),
                "suppliers_with_address": str(with_addr),
                "suppliers_with_homepage": str(with_web),
                "ambiguous_names": str(ambig_count),
                "suppliers_closed": str(closed["폐업"]),
                "suppliers_suspended": str(closed["휴업"]),
            }
            db.executemany("INSERT INTO meta VALUES (?,?)", list(meta.items()))
            db.commit()
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Supplier contact integrity check failed")
        os.replace(tmp, output)
        return {k: (int(v) if v.isdigit() else v) for k, v in meta.items()}
    finally:
        tmp.unlink(missing_ok=True)


def download_current(settings: Any, cache_dir: Path) -> tuple[Path, dict[str, Any]] | None:
    """Download the snapshot named by `supplier-contact-current` pointer in R2."""

    return radar.download_current(
        settings,
        cache_dir,
        state_name=STATE_NAME,
        prefix=PREFIX,
        schema=SCHEMA,
        stem="supplier-contact",
    )


def lookup(path: Path | str, names: Iterable[str]) -> dict[str, SupplierContact]:
    """Batch lookup by supplier name; returns mapping keyed by `normalize_supplier_name(name)`."""

    keys = sorted({k for name in names if (k := normalize_supplier_name(name))})
    if not keys:
        return {}
    with _database(path) as db:
        rows = db.execute(
            "SELECT * FROM contacts WHERE norm_name IN (SELECT value FROM json_each(?))",
            (json.dumps(keys, ensure_ascii=False),),
        )
        return {
            row["norm_name"]: SupplierContact(
                norm_name=row["norm_name"],
                status=row["status"],
                bizno=row["bizno"] or "",
                corp_name=row["corp_name"] or "",
                tel=row["tel"] or "",
                tel_source=row["tel_source"] or "",
                tel_fetched_at=row["tel_fetched_at"] or "",
                address=row["address"] or "",
                address_source=row["address_source"] or "",
                address_fetched_at=row["address_fetched_at"] or "",
                homepage=row["homepage"] or "",
                homepage_source=row["homepage_source"] or "",
                homepage_fetched_at=row["homepage_fetched_at"] or "",
                fetched_at=row["fetched_at"] or "",
                # 옛 자료에는 아래 열이 없다.
                **{k: row[k] or "" for k in ("biz_status", "biz_closed_on", "biz_checked_at") if k in row.keys()},
            )
            for row in rows
        }
