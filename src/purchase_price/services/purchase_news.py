"""구매 소식: 식약처 회수·나라장터 공고/낙찰·보건복지부 신의료기술 고시를 한 줄 형식으로 묶는다.

순수 함수만 둔다(streamlit import 금지). NAVER 뉴스 기사는 이 모듈에 절대 넣지 않는다.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from datetime import date
from typing import TYPE_CHECKING, Any

from purchase_price.services import mfds_recent_changes, purchase_notices

if TYPE_CHECKING:
    from purchase_price.services.medtech import TechCard
    from purchase_price.services.mfds_recall import MfdsRecallRecord

PURCHASE_NEWS_V1 = True
KINDS: tuple[str, ...] = ("회수", "공고", "낙찰", "고시")
_KIND_ORDER = {kind: idx for idx, kind in enumerate(KINDS)}
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _iso_date(value: object) -> str | None:
    """Return strict YYYY-MM-DD for a valid calendar date, else None."""

    if isinstance(value, date):
        return value.isoformat()
    text = str(value or "").strip()
    if not _ISO_DATE_RE.fullmatch(text):
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return None


def _recall_iso_date(value: object) -> str | None:
    text = str(value or "").strip()
    if len(text) in (8, 14) and text.isdigit():
        text = f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    return _iso_date(text)


def _safe_http_url(value: object) -> str | None:
    text = str(value or "").strip()
    if text.lower().startswith(("http://", "https://")):
        return text
    return None


def _int_or_none(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else round(value)
    text = str(value).replace(",", "").strip()
    if not text:
        return None
    try:
        return int(float(text))
    except ValueError:
        return None


def _model_summary(models: Iterable[str]) -> str:
    unique: list[str] = []
    seen: set[str] = set()
    for raw in models:
        name = raw.strip()
        if not name:
            continue
        key = name.casefold()
        if key not in seen:
            seen.add(key)
            unique.append(name)
    if not unique:
        return ""
    if len(unique) == 1:
        return unique[0]
    return f"{unique[0]} 외 {len(unique) - 1}개 모델"


def recall_events(
    records: Iterable[MfdsRecallRecord],
    since: str,
    *,
    url: str | None = None,
) -> list[dict[str, Any]]:
    """Group MFDS recall records by (date, product, state, reason)."""

    safe_url = _safe_http_url(url)
    grouped: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for record in records:
        day = _recall_iso_date(record.report_submit_date)
        if not day or day < since:
            continue
        product = str(record.product_name or record.classification_name or "").strip()
        state = str(record.report_state_name or "").strip()
        reason = str(record.reason or "").strip()
        key = (day, product, state, reason)
        bucket = grouped.get(key)
        if bucket is None:
            bucket = {"models": [], "makers": set()}
            grouped[key] = bucket
        model = str(record.model_name or "").strip()
        if model:
            bucket["models"].append(model)
        bucket["makers"].add(str(record.manufacturer_name or "").strip())

    events: list[dict[str, Any]] = []
    for (day, product, state, reason), bucket in grouped.items():
        makers: set[str] = bucket["makers"]
        who = next(iter(makers)) if len(makers) == 1 else ""
        detail_parts = [p for p in (_model_summary(bucket["models"]), state, reason) if p]
        events.append(
            {
                "date": day,
                "kind": "회수",
                "title": product,
                "who": who,
                "detail": " · ".join(detail_parts),
                "amount": None,
                "models": " ".join(dict.fromkeys(bucket["models"])),  # 찾기용: 「외 N개」로 접힌 모델도 찾는다
                "url": safe_url,
                "is_equipment": mfds_recent_changes.is_medical_equipment(product),
            }
        )
    return events


def notice_events(rows: Iterable[Mapping[str, Any]], since: str) -> list[dict[str, Any]]:
    """Turn purchase_notices.purchases() rows into 공고 and/or 낙찰 rows."""

    events: list[dict[str, Any]] = []
    for row in rows:
        title = str(row.get("title") or "").strip()
        who = str(row.get("institution") or "").strip()
        detail_name = str(row.get("detail_name") or "").strip()
        url = _safe_http_url(row.get("url"))
        is_equipment = (
            row.get("category") == "equipment"
            and not purchase_notices.NOT_DEVICE_PURCHASE.search(title)
        )

        posted = _iso_date(row.get("posted"))
        if posted and posted >= since:
            events.append(
                {
                    "date": posted,
                    "kind": "공고",
                    "title": title,
                    "who": who,
                    "detail": detail_name,
                    "amount": _int_or_none(row.get("budget")),
                    "url": url,
                    "is_equipment": is_equipment,
                }
            )

        award_date = _iso_date(row.get("award_date"))
        if row.get("awarded") and award_date and award_date >= since:
            winner = str(row.get("winner") or "").strip()
            detail = " · ".join(p for p in (detail_name, winner) if p)
            events.append(
                {
                    "date": award_date,
                    "kind": "낙찰",
                    "title": title,
                    "who": who,
                    "detail": detail,
                    "amount": _int_or_none(row.get("award_amount")),
                    "url": url,
                    "is_equipment": is_equipment,
                }
            )
    return events


def medtech_events(
    cards: Iterable[TechCard],
    since: str,
    today: str,
) -> list[dict[str, Any]]:
    """Turn medtech.load_catalog() cards into 고시 rows in [since, today]."""

    events: list[dict[str, Any]] = []
    for card in cards:
        day = _iso_date(card.item.start)
        if not day or day < since or day > today:
            continue
        easy = card.curation.easy_name.strip() if card.curation else ""
        title = easy or str(card.item.title or "").strip()
        notice_no = str(card.notice_no or "").strip()
        detail = " · ".join(p for p in ("신의료기술", notice_no) if p)
        events.append(
            {
                "date": day,
                "kind": "고시",
                "title": title,
                "who": "보건복지부",
                "detail": detail,
                "amount": None,
                "url": _safe_http_url(card.source_url),
                "is_equipment": True,
            }
        )
    return events


def merge(
    *groups: Iterable[dict[str, Any]],
    today: str | date | None = None,
) -> list[dict[str, Any]]:
    """Combine groups newest-first; tie-break by KINDS order, then title.

    Rows with missing/invalid dates or dates after ``today`` are dropped.
    """

    max_day = _iso_date(today) if today is not None else None
    merged: list[dict[str, Any]] = []
    for group in groups:
        for row in group:
            day = _iso_date(row.get("date"))
            if not day:
                continue
            if max_day is not None and day > max_day:
                continue
            merged.append(row if row.get("date") == day else {**row, "date": day})

    merged.sort(key=lambda r: (_KIND_ORDER.get(str(r.get("kind")), len(KINDS)), str(r.get("title") or "")))
    merged.sort(key=lambda r: str(r.get("date") or ""), reverse=True)
    return merged


def counts(events: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    """Count rows per kind in KINDS (missing kinds are 0)."""

    result = dict.fromkeys(KINDS, 0)
    for event in events:
        kind = event.get("kind")
        if kind in result:
            result[kind] += 1
    return result
