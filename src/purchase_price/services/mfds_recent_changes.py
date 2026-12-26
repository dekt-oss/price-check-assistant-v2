"""Recent MFDS item-status changes (cancellations/withdrawals & new permits) for the 허가·안전 page.

Reads the R2-cached item-status SQLite (``mfds_item_status_r2._snapshot``) for the last 12 weeks
(84 days, excluding future/placeholder dates such as 9999-12-31) and joins model/company/grade
from the MFDS identity SQLite (``mfds_identity_r2._local_index_path``) on indexed ``permit_key``.

Fail-closed rules:
- When ``verified_cycles == 0``, cancelled items are hidden because an unseen page may still hold
  an active model for the same item.
- ``cancellation_status`` codes are never split into 취소 vs 취하 (no official code table); every
  cancelled row is labelled 「취소·취하」.
- Unmatched permits keep model/company/grade blank and are never invented.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from purchase_price.config import Settings
from purchase_price.services import mfds_identity_r2, mfds_item_status_r2
from purchase_price.services.matching import normalize_text

MFDS_RECENT_CHANGES_V1 = True
# 2026-12-26: 수동식 손기구·소모품을 기본 목록에서 빼고, 심전계·내시경·진료대 같은 병원 장비는 넣는다.
MFDS_RECENT_CHANGES_EQUIPMENT_V3 = True

DEFAULT_WEEKS = 12
WINDOW_DAYS = DEFAULT_WEEKS * 7  # 84 days
_SQLITE_IN_CHUNK = 500

KIND_CANCELLED = "cancelled"
KIND_NEW_PERMIT = "new_permit"

try:
    _SEOUL = ZoneInfo("Asia/Seoul")
except ZoneInfoNotFoundError:  # bare Windows without tzdata; Korea has no DST
    _SEOUL = timezone(timedelta(hours=9), name="KST")

# MFDS product-name classifier for 「의료장비」 default view.
# Excludes dental, eyewear/lenses, reagents/IVD consumables, implants/orthopedic hardware,
# hand instruments (「수동식…」 names), dressings/splints/bands, hearing aids, condoms, gloves, catheters, materials.
# _KEEP_EQUIPMENT wins over the exclusions: equipment whose name merely contains an excluded word.
_KEEP_EQUIPMENT = re.compile(
    r"^카테터형초음파프로브|카테터제어장치|검체(?:전)?처리기$|전해질분석장치$|근육전기자극장치$|^호흡보조기$|^레이저채혈기$|"
    r"^전동식의료용(?:천공기|천자기)$|^(?:전동식)?의료용석고절단기$|"
    r"^수동식(?:의료용침대|환자운반기|인공호흡기|수술대|방사선치료대|전자혈압계|시야계|지각계|검안용굴절력측정기|"
    r"정형용운동장치|흉벽진동기|근접치료용방사선조사장치|의료용필름판독장치|.*진료대|.*진료용의자)$"
)
_EXCLUDE_EQUIPMENT = re.compile(
    r"치과|치아|의치|보철|교정용|근관|치주|인상재|"
    r"안경|콘택트|렌즈|인공수정체|"
    r"시약|검체|배지|진단키트|검사키트|검사지|시험지|스트립|카트리지|정도관리|보정물질|대조물질|"
    r"임플란트|골대체|골충진|골시멘트|인공관절|스텐트|봉합사|봉합침|나사|스크류|금속판|플레이트|고정핀|와이어|메쉬|지혈재|유착방지|"
    r"겸자|가위|핀셋|집게|포셉|메스|칼날|주사침|천자침|채혈침|란셋|주사기|투관침|큐렛|견인기|개구기|절골기|"
    r"부목|밴드|붕대|거즈|드레싱|피복재|반창고|테이프|패치|압박대|보조기|"
    r"보청기|콘돔|장갑|마스크|드레이프|카테터|캐뉼라|도관|튜브|수액세트|수혈세트|배액|필터|전극|패드|윤활|필러|조직수복|"
    r"재료|레진|아말감|왁스|석고|합금|세라믹|일회용|"
    r"^수동식|봉합|결찰|확장기|채혈기|천자기|천공기|개안기|도포기|수송기|표시기$|시멘트|접착|인상채득|교정장치|"
    r"비멸균|비가열식|(?<!비)이식형|방어용|그리드|연결기|저장용기|주입여과기|핸드피스|혈관내혈압계|색조표시식체온계|지침기"
)
_INCLUDE_EQUIPMENT = re.compile(
    r"(?:기|장치|시스템|침대|소프트웨어|모니터|스캐너|펌프|내시경|현미경|수술대|무영등|보육기|분석계|측정계|감시계)(?:\s*\([^)]*\))?$|"
    r"장치|시스템|침대|소프트웨어|초음파|레이저|인공호흡|마취|투석|방사선|엑스선|X선|CT|MRI|심전도|제세동|심장충격|멸균|원심분리|로봇|"
    r"(?:심전|뇌파|근전도|혈압|체온|안압|시야|폐활량|안진|심박수|맥박수|맥파|동공|지각|혈류|방광내압|망막전위|"
    r"뇌자|심자|심동도|점도|심박출량|호흡저항|풍속|색도|순응|악력)계$|옥시미터|"
    r"^(?:재사용)?(?:비디오)?(?:연성|경성).*경$|(?:십이지장|결장|담도|췌장|관절|절제)경$|콜포스코프|"
    r"(?:진료|분만|치료)대$|진료용의자$|환자리프트$|휠체어$|매트리스$|욕조$|"
    r"범용프로브$|의료용카메라|안저카메라|감마카메라|감마카운터|조명등$|헤드램프$|(?:냉장|냉동)고$|"
    r"고압산소챔버|격리챔버|^공압식지혈대|게이트웨이$|검사기[ⅠⅡ]$|장비$|전동식(?:기능회복|의약품혼합)용기구$",
    re.IGNORECASE,
)


def today_kst() -> date:
    return datetime.now(_SEOUL).date()


def is_medical_equipment(product_name: str | None) -> bool:
    """True when an MFDS product name looks like hospital medical equipment or software."""

    text = "".join(str(product_name or "").split())  # 같은 품목이 띄어쓰기만 다르게 등록돼 있다
    text = re.sub(r"\[[^\]]*\]$", "", text)  # 끝의 등급 표시: 「흡인기[수동식-1,전동식-2]」
    if not text:
        return False
    if _KEEP_EQUIPMENT.search(text):
        return True
    if _EXCLUDE_EQUIPMENT.search(text):
        return False
    return bool(_INCLUDE_EQUIPMENT.search(text))


def _parse_iso_date(value: object) -> date | None:
    text = str(value or "").strip()
    if not text:
        return None
    if len(text) == 8 and text.isdigit():
        text = f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


@dataclass(frozen=True)
class MfdsChangeItem:
    kind: str  # KIND_CANCELLED | KIND_NEW_PERMIT
    change_date: str  # YYYY-MM-DD
    item_number: str
    product_name: str
    permission_type: str = ""
    permit_date: str = ""
    cancellation_date: str = ""
    models: tuple[str, ...] = ()
    company: str = ""
    grade: str = ""
    trade_name: str = ""
    is_equipment: bool = False

    @property
    def model_summary(self) -> str:
        if not self.models:
            return ""
        if len(self.models) == 1:
            return self.models[0]
        return f"{self.models[0]} 외 {len(self.models) - 1}개"


@dataclass(frozen=True)
class MfdsRecentChangesSnapshot:
    status: str  # ok | not_ingested | unavailable
    as_of: date
    window_start: date
    window_end: date
    verified_cycles: int = 0
    item_count: int = 0
    cancelled: tuple[MfdsChangeItem, ...] = ()
    new_permits: tuple[MfdsChangeItem, ...] = ()
    identity_linked: bool = False
    error_note: str = ""

    @property
    def cancelled_verified(self) -> bool:
        return self.verified_cycles > 0


@dataclass(frozen=True)
class WeeklyBucket:
    week_start: str  # YYYY-MM-DD
    week_end: str  # YYYY-MM-DD
    label: str  # MM/DD
    range_text: str  # YYYY-MM-DD ~ YYYY-MM-DD
    count: int


def _connect_ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)


def _fetch_identity_by_permits(
    identity_path: Path | None,
    permit_keys: Sequence[str],
) -> tuple[dict[str, dict[str, object]], bool]:
    """Batch-read model/company/grade from mfds_identity for all permit keys at once."""

    keys = tuple(dict.fromkeys(key for key in permit_keys if key))
    if identity_path is None or not identity_path.exists():
        return {}, False
    if not keys:
        return {}, True

    by_key: dict[str, dict[str, object]] = {}
    try:
        conn = _connect_ro(identity_path)
    except sqlite3.Error:
        return {}, False
    try:
        for start in range(0, len(keys), _SQLITE_IN_CHUNK):
            chunk = keys[start : start + _SQLITE_IN_CHUNK]
            placeholders = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"""
                SELECT permit_key, product_name, grade, model_name, trade_name, registered_company
                FROM mfds_identity
                WHERE permit_key IN ({placeholders})
                """,
                chunk,
            ).fetchall()
            for permit_key, product_name, grade, model_name, trade_name, company in rows:
                entry = by_key.setdefault(
                    str(permit_key),
                    {
                        "product_name": "",
                        "grade": "",
                        "company": "",
                        "trade_name": "",
                        "models": [],
                        "_model_seen": set(),
                    },
                )
                p_text = str(product_name or "").strip()
                if p_text and not entry["product_name"]:
                    entry["product_name"] = p_text
                g_text = str(grade or "").strip()
                if g_text and not entry["grade"]:
                    entry["grade"] = g_text
                c_text = str(company or "").strip()
                if c_text and not entry["company"]:
                    entry["company"] = c_text
                t_text = str(trade_name or "").strip()
                if t_text and not entry["trade_name"]:
                    entry["trade_name"] = t_text
                m_text = str(model_name or "").strip()
                if m_text:
                    seen: set[str] = entry["_model_seen"]  # type: ignore[assignment]
                    m_key = m_text.casefold()
                    if m_key not in seen:
                        seen.add(m_key)
                        models: list[str] = entry["models"]  # type: ignore[assignment]
                        models.append(m_text)
    except sqlite3.Error:
        return {}, False
    finally:
        conn.close()
    return by_key, True


def load_recent_changes_from_sqlite(
    item_status_path: Path,
    identity_path: Path | None,
    *,
    verified_cycles: int,
    item_count: int = 0,
    today: date | None = None,
    days: int = WINDOW_DAYS,
) -> MfdsRecentChangesSnapshot:
    """Read cancelled/withdrawn items and new permits in [today - days, today] from SQLite."""

    end_date = today or today_kst()
    start_date = end_date - timedelta(days=max(1, int(days)))
    start_iso = start_date.isoformat()
    end_iso = end_date.isoformat()

    conn = _connect_ro(item_status_path)
    try:
        raw_cancelled: list[tuple[object, ...]] = []
        if verified_cycles > 0:
            raw_cancelled = conn.execute(
                """
                SELECT item_number, product_name, permission_type, permit_date, cancellation_date
                FROM mfds_item_status
                WHERE domestic_active = 0
                  AND cancellation_status IS NOT NULL
                  AND TRIM(cancellation_status) <> ''
                  AND cancellation_date IS NOT NULL
                  AND cancellation_date >= ?
                  AND cancellation_date <= ?
                ORDER BY cancellation_date DESC, item_number ASC
                """,
                (start_iso, end_iso),
            ).fetchall()

        raw_new_permits = conn.execute(
            """
            SELECT item_number, product_name, permission_type, permit_date, cancellation_date
            FROM mfds_item_status
            WHERE domestic_active = 1
              AND permit_date IS NOT NULL
              AND permit_date >= ?
              AND permit_date <= ?
            ORDER BY permit_date DESC, item_number ASC
            """,
            (start_iso, end_iso),
        ).fetchall()
    finally:
        conn.close()

    def _keep_in_window(
        rows: Sequence[tuple[object, ...]], *, date_col: int
    ) -> list[tuple[str, tuple[object, ...]]]:
        kept: list[tuple[str, tuple[object, ...]]] = []
        for row in rows:
            parsed = _parse_iso_date(row[date_col])
            if parsed is None or parsed < start_date or parsed > end_date:
                continue
            kept.append((parsed.isoformat(), row))
        kept.sort(key=lambda pair: (pair[0], str(pair[1][0] or "")), reverse=True)
        return kept

    valid_cancelled = _keep_in_window(raw_cancelled, date_col=4)
    valid_new = _keep_in_window(raw_new_permits, date_col=3)

    all_permit_keys = [
        normalize_text(str(row[0] or ""))
        for _, row in (*valid_cancelled, *valid_new)
        if str(row[0] or "").strip()
    ]
    identity_map, identity_linked = _fetch_identity_by_permits(identity_path, all_permit_keys)

    def _build_items(
        pairs: Sequence[tuple[str, tuple[object, ...]]], kind: str
    ) -> tuple[MfdsChangeItem, ...]:
        items: list[MfdsChangeItem] = []
        for change_iso, row in pairs:
            item_number = str(row[0] or "").strip()
            p_key = normalize_text(item_number)
            ident = identity_map.get(p_key) or {}
            product_name = str(row[1] or "").strip() or str(ident.get("product_name") or "")
            permit_date_parsed = _parse_iso_date(row[3])
            cancel_date_parsed = _parse_iso_date(row[4])
            models = tuple(ident.get("models") or ())  # type: ignore[arg-type]
            items.append(
                MfdsChangeItem(
                    kind=kind,
                    change_date=change_iso,
                    item_number=item_number,
                    product_name=product_name,
                    permission_type=str(row[2] or "").strip(),
                    permit_date=permit_date_parsed.isoformat() if permit_date_parsed else "",
                    cancellation_date=cancel_date_parsed.isoformat() if cancel_date_parsed else "",
                    models=models,
                    company=str(ident.get("company") or ""),
                    grade=str(ident.get("grade") or ""),
                    trade_name=str(ident.get("trade_name") or ""),
                    is_equipment=is_medical_equipment(product_name),
                )
            )
        return tuple(items)

    return MfdsRecentChangesSnapshot(
        status="ok",
        as_of=end_date,
        window_start=start_date,
        window_end=end_date,
        verified_cycles=verified_cycles,
        item_count=item_count,
        cancelled=_build_items(valid_cancelled, KIND_CANCELLED),
        new_permits=_build_items(valid_new, KIND_NEW_PERMIT),
        identity_linked=identity_linked,
    )


def load_recent_changes(
    *,
    settings: Settings | None = None,
    today: date | None = None,
    days: int = WINDOW_DAYS,
) -> MfdsRecentChangesSnapshot:
    """Load recent 12-week MFDS item changes using R2-backed local SQLite snapshots."""

    end_date = today or today_kst()
    start_date = end_date - timedelta(days=max(1, int(days)))
    resolved = settings or Settings()
    try:
        status_path, verified_cycles, item_count = mfds_item_status_r2._snapshot(resolved)
    except Exception as exc:  # noqa: BLE001 - feed failure must not break the lookup tabs
        return MfdsRecentChangesSnapshot(
            status="unavailable",
            as_of=end_date,
            window_start=start_date,
            window_end=end_date,
            error_note=type(exc).__name__,
        )

    if status_path is None:
        return MfdsRecentChangesSnapshot(
            status="not_ingested",
            as_of=end_date,
            window_start=start_date,
            window_end=end_date,
            verified_cycles=verified_cycles,
            item_count=item_count,
        )

    identity_path: Path | None = None
    try:
        identity_path = mfds_identity_r2._local_index_path(resolved)
    except Exception:  # noqa: BLE001 - optional enrichment; keep model/company blank on error
        identity_path = None

    try:
        return load_recent_changes_from_sqlite(
            status_path,
            identity_path,
            verified_cycles=verified_cycles,
            item_count=item_count,
            today=end_date,
            days=days,
        )
    except Exception as exc:  # noqa: BLE001
        return MfdsRecentChangesSnapshot(
            status="unavailable",
            as_of=end_date,
            window_start=start_date,
            window_end=end_date,
            verified_cycles=verified_cycles,
            item_count=item_count,
            error_note=type(exc).__name__,
        )


def filter_equipment(
    items: Iterable[MfdsChangeItem], *, show_all: bool = False
) -> tuple[MfdsChangeItem, ...]:
    if show_all:
        return tuple(items)
    return tuple(item for item in items if item.is_equipment)


def weekly_buckets(
    dates: Iterable[str | None],
    *,
    today: date,
    weeks: int = DEFAULT_WEEKS,
) -> tuple[WeeklyBucket, ...]:
    """Group dates in [today - weeks*7, today] into ``weeks`` contiguous buckets (oldest -> newest).

    Every date inside the window falls into exactly one bucket, so the bar heights always sum to
    the table count and clicking a bar shows the exact same count of rows.
    """

    total_weeks = max(1, int(weeks))
    window_start = today - timedelta(days=total_weeks * 7)
    ranges: list[tuple[date, date]] = []
    for k in range(total_weeks - 1, -1, -1):
        end = today - timedelta(days=7 * k)
        start = window_start if k == total_weeks - 1 else end - timedelta(days=6)
        ranges.append((start, end))

    counts = [0] * total_weeks
    for raw in dates:
        parsed = _parse_iso_date(raw)
        if parsed is None or parsed < window_start or parsed > today:
            continue
        age_days = (today - parsed).days
        from_latest = min(total_weeks - 1, age_days // 7)
        bucket_idx = (total_weeks - 1) - from_latest
        counts[bucket_idx] += 1

    return tuple(
        WeeklyBucket(
            week_start=start.isoformat(),
            week_end=end.isoformat(),
            label=f"{start.month}/{start.day}",
            range_text=f"{start.isoformat()} ~ {end.isoformat()}",
            count=count,
        )
        for (start, end), count in zip(ranges, counts, strict=True)
    )


def filter_items_by_bucket(
    items: Sequence[MfdsChangeItem],
    bucket: WeeklyBucket | None,
) -> tuple[MfdsChangeItem, ...]:
    if bucket is None:
        return tuple(items)
    return tuple(
        item
        for item in items
        if bucket.week_start <= item.change_date <= bucket.week_end
    )


def recall_date_iso(raw: str | None) -> str:
    parsed = _parse_iso_date(raw)
    return parsed.isoformat() if parsed else ""


def filter_recalls_by_bucket(
    records: Sequence[object],
    bucket: WeeklyBucket | None,
) -> tuple[object, ...]:
    if bucket is None:
        return tuple(records)
    return tuple(
        record
        for record in records
        if (iso := recall_date_iso(getattr(record, "report_submit_date", None)))
        and bucket.week_start <= iso <= bucket.week_end
    )
