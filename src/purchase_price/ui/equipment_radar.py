"""주요장비 레이더 화면 helpers (plan 2026-12-03 R2): filtering and table rows, no Streamlit calls."""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from typing import Any

KIND_LABELS = {"prespec": "사전규격", "bid": "입찰공고", "award": "낙찰"}
CATEGORY_LABELS = {"equipment": "장비", "supply": "소모품·시약", "other": "기타"}
CAPTION = (
    "나라장터에 공고된 대학병원 구매만 보입니다. 금액은 배정예산·추정가격·낙찰총액이며 같은 제품의 단가가 아닙니다. "
    "가격 판정에 쓰지 않습니다. 장비 구분은 규칙으로 붙인 표시이므로 '소모품·시약'·'기타'도 켜서 확인해 주세요."
)


def enabled() -> bool:
    return os.environ.get("PRICE_CHECK_EQUIPMENT_RADAR", "1").strip() != "0"


def filter_rows(
    rows: Iterable[Mapping[str, Any]],
    *,
    categories: Iterable[str],
    kinds: Iterable[str],
    institutions: Iterable[str] = (),
    since: date | None = None,
    text: str = "",
) -> list[Mapping[str, Any]]:
    categories, kinds, institutions = set(categories), set(kinds), set(institutions)
    needle = text.strip().casefold()
    out = []
    for row in rows:
        if row["category"] not in categories or row["kind"] not in kinds:
            continue
        if institutions and row["institution"] not in institutions:
            continue
        if since and (row["posted"] or "") < since.isoformat():
            continue
        if needle and needle not in f"{row['title']} {row['detail_name']}".casefold():
            continue
        out.append(row)
    return out


def _amount(row: Mapping[str, Any]) -> str:
    for column, label in (("award_amount", "낙찰총액"), ("budget", "배정예산"), ("estimate", "추정가격")):
        if row.get(column):
            return f"{label} {int(row[column]):,}원"
    return "금액 미기재"


def table_rows(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        urls = json.loads(row.get("spec_urls") or "[]")
        out.append(
            {
                "공고일": row["posted"] or "미확인",
                "단계": KIND_LABELS.get(row["kind"], row["kind"]),
                "기관": row["institution"],
                "공고명": row["title"],
                "세부품명": row["detail_name"] or "",
                "금액": _amount(row),
                "낙찰업체": row.get("winner") or "",
                "마감": row.get("deadline") or "",
                "규격서": urls[0] if urls else None,
                "보관본": f"{len(json.loads(row.get('spec_files') or '[]'))}개" if json.loads(row.get("spec_files") or "[]") else "",
                "구분": CATEGORY_LABELS.get(row["category"], row["category"]),
            }
        )
    return out


def closing_soon(rows: Iterable[Mapping[str, Any]], *, today: date, days: int = 7) -> list[Mapping[str, Any]]:
    """사전규격 whose 의견 등록 마감 is within `days` from today, soonest first."""

    last = (today + timedelta(days=days)).isoformat()
    soon = [r for r in rows if r["kind"] == "prespec" and r.get("deadline") and today.isoformat() <= r["deadline"] <= last]
    return sorted(soon, key=lambda r: r["deadline"])


TREND_KINDS = ["상급종합병원", "종합병원", "병원", "요양병원", "의원", "치과병원", "치과의원", "한방병원", "한의원", "보건소"]


def trend_caption(meta: Mapping[str, str]) -> str:
    return (
        f"출처: {meta.get('source', '건강보험심사평가원 의료장비 상세 현황')} · 기준 연도 {meta.get('years', '')}. "
        "요양기관이 신고한 보유 대수(연 1회)이며 구입 시점이나 가격이 아닙니다. "
        "증감은 세 해 모두 자료가 있는 같은 기관만 센 값이라, 새로 생기거나 빠진 기관 때문에 생기는 변화는 들어가지 않습니다."
    )


def archived_files(rows: Iterable[Mapping[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """(label, file) for every archived 규격서 of the given rows, for the download picker."""

    out = []
    for row in rows:
        for file in json.loads(row.get("spec_files") or "[]"):
            out.append((f"{row['posted'] or ''} · {row['institution']} · {row['title'][:40]} · {file['name']}", file))
    return out
