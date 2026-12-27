"""병원 구매 현황: 전국 병원이 나라장터에 올린 구매 공고 한 건을 한 줄로 (의료장비 최신동향 화면).

정의: docs/metrics/price.md 9절. 낙찰 이력 스냅샷(전국 의료기기, 주 1회)이 바탕이고, 레이더 스냅샷(대학병원, 매일)에만
있는 공고를 더한다. 사전규격은 쓰지 않는다. 1대당 낙찰가는 참고값이며 가격 조사·견적 판정에는 쓰지 않는다.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from contextlib import closing
from datetime import date
from pathlib import Path
from statistics import mean
from typing import Any

from purchase_price.services import award_history

_HOSPITAL = re.compile(r"병원|의료원|의료재단|의료법인|암센터|의학원|재활원|의원$|보훈복지의료공단|근로복지공단|의무사령부")
_NOT_HOSPITAL = re.compile(r"동물|산학협력단|보건의료재단|장례식장")
# 한 공고에 여러 물건이 섞였거나 물건값이 아닌 것: 낙찰총액을 수량으로 나눠도 1대 값이 아니다.
_MIXED_TITLE = re.compile(
    r"외\s*\d|\d+\s*(?:종|품목|건|그룹)|단가|임대|임차|리스|유지보수|수리|부품|구성품|일회용|회로|소모품|재료|및|,|일괄|통합|공동구매|중앙구매|지원|사업|구축"
)
# 「식」은 침대 50개도 1식으로 적으므로 뺀다.
COUNT_UNIT = re.compile(r"(?:대|개|세트|조|set|sets|ea|sys|system|unit)", re.IGNORECASE)
TITLE_COUNT = re.compile(r"(\d+)\s*(?:대|개|세트|조|점|식|sets?|ea|sys)(?![가-힣a-z])", re.IGNORECASE)
# 장비 세부품명으로 적혔지만 장비 본체를 산 것이 아닌 공고·납품. 「리스」는 금융리스 구매와 「내자리스」라서 넣지 않는다.
NOT_DEVICE_PURCHASE = re.compile(
    r"임대|임차|유지\s*보수|수리|용역|점검|판독|부품|소모품|소프트웨어|업그레이드|upgrade|핸드피스|applicator", re.IGNORECASE
)
_REPOST_WORDS = re.compile(r"\d*\s*차?\s*재\s*공고|긴급|\W|_")
REPOST_DAYS = 120  # 낙찰 없이 이 안에 같은 이름으로 다시 올라온 공고는 같은 구매로 본다
MIN_PRICED = 3  # 이보다 적으면 평균을 내지 않는다


def is_hospital(institution: str) -> bool:
    return bool(_HOSPITAL.search(institution)) and not _NOT_HOSPITAL.search(institution)


def unit_award(row: Mapping[str, Any]) -> int | None:
    """낙찰총액 ÷ 수량. 한 가지 장비를 대수로 산 것이 분명한 공고만, 아니면 None."""

    if row["category"] != "equipment" or not row.get("award_amount") or row.get("award_lots") != 1:
        return None
    if _MIXED_TITLE.search(row["title"] or "") or not COUNT_UNIT.fullmatch(str(row.get("unit") or "").strip()):
        return None
    try:
        quantity = float(str(row.get("quantity") or "").replace(",", ""))
    except ValueError:
        return None
    if any(int(count) != quantity for count in TITLE_COUNT.findall(row["title"])):
        return None  # 제목은 "109 set" 인데 수량 칸은 1
    return round(row["award_amount"] / quantity) if quantity >= 1 else None


def _without_reposts(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """최신순 목록에서, 유찰 뒤 다시 올린 공고는 마지막 것만 남긴다.

    재공고의 절반 이상이 새 번호의 「등록공고」로 올라와 notice_kind 로는 알 수 없다. 낙찰된 공고 뒤의 같은 이름은 새 구매다.
    shortcut: 낙찰 기록이 없는 대학병원이 같은 물건을 120일 안에 두 번 사면 하나로 센다."""

    kept: list[dict[str, Any]] = []
    later: dict[tuple[str, str, str], date] = {}
    for row in rows:
        try:
            posted = date.fromisoformat(row["posted"] or "")
        except ValueError:
            kept.append(row)
            continue
        key = (row["institution"], _REPOST_WORDS.sub("", row["title"]).casefold(), row["detail_name"])
        following = later.get(key)
        later[key] = posted
        if row["awarded"] or following is None or (following - posted).days > REPOST_DAYS:
            kept.append(row)
    return kept


def read_history(path: Path | str) -> list[dict[str, Any]]:
    """Every bid and award row of the award-history snapshot."""

    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        meta = dict(db.execute("SELECT key, value FROM meta").fetchall())
        if meta.get("schema") != award_history.SCHEMA:
            raise ValueError(f"not a {award_history.SCHEMA} snapshot: {meta.get('schema')}")
        return [dict(row) for row in db.execute("SELECT * FROM notices")]


def purchases(history: Iterable[Mapping[str, Any]], radar_rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """구매 한 건에 한 줄, 최신순. 같은 공고가 두 자료에 있으면 수량이 있는 낙찰 이력 쪽을 쓴다."""

    bids: dict[str, Mapping[str, Any]] = {}
    awards: dict[str, Mapping[str, Any]] = {}
    for row in (*history, *radar_rows):
        target = {"bid": bids, "award": awards}.get(row["kind"])
        if target is not None and is_hospital(row["institution"] or ""):
            target.setdefault(row["notice_no"], row)
    out = []
    for notice_no in bids.keys() | awards.keys():
        award = awards.get(notice_no) or {}
        bid = bids.get(notice_no) or award
        if bid.get("notice_kind") == "취소공고":
            continue
        urls = json.loads(bid.get("spec_urls") or "[]")
        row = {
            "notice_no": notice_no,
            "posted": bid.get("posted"),
            "institution": bid["institution"],
            "title": bid.get("title") or "",
            "detail_name": (bid.get("detail_name") or award.get("detail_name") or "").strip(),
            "detail_code": bid.get("detail_code") or award.get("detail_code") or "",
            "category": bid["category"],
            "quantity": bid.get("quantity"),
            "unit": bid.get("unit"),
            "budget": bid.get("budget") or bid.get("estimate"),
            "awarded": bool(award),
            "award_date": award.get("posted"),
            "award_amount": award.get("award_amount"),
            "award_lots": award.get("award_lots"),
            "winner": award.get("winner"),
            "url": bid.get("url"),
            "spec_url": urls[0] if urls else None,
        }
        out.append({**row, "unit_award": unit_award(row)})
    return _without_reposts(sorted(out, key=lambda r: (r["posted"] or "", r["notice_no"]), reverse=True))


def for_detail_code(rows: Iterable[dict[str, Any]], detail_code: str) -> list[dict[str, Any]]:
    """purchases() 가운데 같은 세부품명번호의 장비 구매(최신순 그대로). 이름은 자료마다 조금씩 달라 번호로 고른다.

    임대·수리·부품·소모품·업그레이드처럼 본체를 산 것이 아닌 공고는 뺀다."""

    return [
        row
        for row in rows
        if detail_code
        and row["detail_code"] == detail_code
        and row["category"] == "equipment"
        and not NOT_DEVICE_PURCHASE.search(row["title"])
    ]


def by_item(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """세부품명마다 구매 수와 1대당 낙찰가의 평균·최저·최고. 공고가 많은 순."""

    notices: Counter[str] = Counter()
    prices: dict[str, list[int]] = defaultdict(list)
    for row in rows:
        name = row["detail_name"]
        if not name:
            continue
        notices[name] += 1
        if row["unit_award"]:
            prices[name].append(row["unit_award"])
    out = []
    for name, count in notices.items():
        paid = prices[name]
        enough = len(paid) >= MIN_PRICED
        out.append(
            {
                "name": name,
                "notices": count,
                "priced": len(paid),
                "average": round(mean(paid)) if enough else None,
                "low": min(paid) if enough else None,
                "high": max(paid) if enough else None,
            }
        )
    return sorted(out, key=lambda r: (-r["notices"], r["name"]))
