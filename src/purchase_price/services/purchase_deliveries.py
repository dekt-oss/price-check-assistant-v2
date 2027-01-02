"""병원 장비 납품요구 자료: 나라장터 서빙 인덱스(track_b_delivery_lines)에서 모델·1대 가격을 읽는다.

정의: docs/metrics/price.md 9절. 올해와 작년 의료기기(세부품명번호 42) 중 병원·장비·모델명이 있는
납품요구 줄만 남긴다. 같은 납품요구번호·품목순번은 가장 큰 변경차수 하나만 쓰며, 최신 차수 수량이
0 이하(취소)면 뺀다. 가격 조사·견적 판정에는 쓰지 않는다.
"""

from __future__ import annotations

import csv
import math
import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

from purchase_price.config import Settings
from purchase_price.services import (
    equipment_classify,
    equipment_trends,
    purchase_notices,
)
from purchase_price.services.matching import normalize_text
from purchase_price.services.supplier_names import same_supplier
from purchase_price.services.track_b_model_stats import ModelStat

UNNAMED_DELIVERIES_V1 = True
HOSPITAL_SNAPSHOT_V1 = True  # 표식: load_deliveries 가 snapshot 인자를 받는다(옛 모듈이 남아 있으면 화면이 다시 읽는다)
EQUIPMENT_LINKS_V1 = True  # 표식: equipment_codes 가 data/equipment_links.csv 를 우선 적용한다
_EQUIPMENT_LINKS_PATH = Path(__file__).resolve().parents[3] / "data" / "equipment_links.csv"
MIN_UNIT_PRICE = 1_000_000  # 100만원 미만은 소모품·부품 비중이 커서 제외
MIN_QUANTITY = 1
PERIOD_UNIT = re.compile(r"\d*\s*(?:개월|월|년|일)")  # 사용료: 장비를 산 값이 아니다
_LUMP_UNIT = re.compile(r"(?:\d+|일)?\s*식\s*(?:\(.*\))?")  # 「식」「일식」「1식」「식(set)」

_NON_MODEL_EXACT = frozenset(
    {
        "",
        "-",
        "--",
        "none",
        "null",
        "na",
        "없음",
        "해당없음",
        "미기재",
        "기재없음",
        "미정",
        "모델없음",
        "모델명없음",
        "수요기관규격",
        "기타물품포함",
        "규격서참조",
        "시방서참조",
        "사양서참조",
        "내역서참조",
        "별도규격",
        "자체규격",
        "표준규격",
        "품목규격",
        # 모델 칸에 적힌 용도·방식·규격
        "병원용",
        "병원수술용",
        "외과용",
        "치과용",
        "세극용",
        "이동용",
        "섬유광학식",
        "피스톤식",
        "주변시야계",
        "길이접힘알루미늄",
        "1000병상",
    }
)
_NON_MODEL_CONTAINS = (
    "수요기관규격",
    "기타물품포함",
    "해당없음",
    "규격서참조",
    "사양서참조",
    "시방서참조",
    "내역서참조",
)
_COMPACT_STRIP = re.compile(r"[\s()\[\]·,._/\-–—]+")

_QUERY = (
    "SELECT transaction_date, demand_institution, product_class, manufacturer, model_name, "
    "unit_price, quantity, unit, supplier, business_name, "
    "delivery_request_number, product_sequence, change_order_number, detail_code "
    "FROM track_b_delivery_lines "
    "WHERE detail_code>='42' AND detail_code<'43' "
    "AND transaction_date>=? "
    "AND identity_conflict=0"
)
_CODE_QUERY = _QUERY.replace("detail_code>='42' AND detail_code<'43' AND transaction_date>=? ", "detail_code=? ")
# 빌리거나 고친 값은 1대 가격이 아니다. 「리스」(내자리스)와 「핸드피스」는 실제 구매에도 있어 넣지 않는다.
NOT_UNIT_PRICE_NAME = re.compile(r"임대|임차|수리|유지\s*보수|부품\s*(?:\([^)]*\))?\s*교체")
SAME_PRICE_MODELS = 3  # 한 계약에서 이만큼 다른 모델이 같은 단가면 총액을 나눠 적은 값으로 본다
MIN_PRICE_RATIO = 0.1
MIN_MODEL_KEY = 3  # 「E8」 같은 두 글자 이름은 다른 물건과 겹친다
MIN_CODE_MODELS = 3
MIN_CODE_SHARE = 2 / 3
MIN_CODE_COVERAGE = 0.2


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split())


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _change_order(value: Any) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def has_model(model_name: str | None) -> bool:
    """실제 모델명이 적힌 줄인지 가린다. 규격 안내 문구나 '없음'은 모델 없음으로 본다."""

    raw = _clean(model_name)
    if not raw:
        return False
    compact = _COMPACT_STRIP.sub("", raw).casefold()
    if not compact or compact in _NON_MODEL_EXACT:
        return False
    return not any(word in compact for word in _NON_MODEL_CONTAINS)


def since_date_for(today: date | None = None) -> str:
    """올해와 작년만 읽기 위한 시작일(YYYY-01-01)."""

    ref = today or datetime.now(ZoneInfo("Asia/Seoul")).date()
    return f"{ref.year - 1}-01-01"


def _latest_lines(path: Path | str, query: str, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
    """같은 납품요구번호·품목순번은 가장 큰 변경차수 한 줄만."""

    # 변경차수 정리를 먼저 해야 취소(수량 0 이하)된 최신 차수가 이전 차수를 가린다.
    latest: dict[tuple[str, str], tuple[int, tuple[Any, ...]]] = {}
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for index, row in enumerate(db.execute(query, params)):
            req_no = _clean(row[10])
            seq = _clean(row[11])
            key = (req_no, seq) if (req_no or seq) else ("__row__", str(index))
            order = _change_order(row[12])
            prev = latest.get(key)
            if prev is None or order >= prev[0]:
                latest[key] = (order, row)
    return [row for _, row in latest.values()]


def _hospital_equipment(lines: Iterable[tuple[Any, ...]]) -> list[dict[str, Any]]:
    """병원이 산 장비 줄만(취소·100만원 미만·소모품·월 사용료 제외) 최신순으로."""

    out: list[dict[str, Any]] = []
    for row in lines:
        (
            tx_date,
            institution,
            product_class,
            manufacturer,
            model_name,
            unit_price,
            quantity,
            unit,
            supplier,
            business_name,
            req_no,
            seq,
            change_order,
            detail_code,
        ) = row
        qty = _number(quantity)
        if qty is None or qty < MIN_QUANTITY or PERIOD_UNIT.fullmatch(_clean(unit)):
            continue
        price = _number(unit_price)
        if price is None or price < MIN_UNIT_PRICE:
            continue
        inst = _clean(institution)
        if not purchase_notices.is_hospital(inst):
            continue
        item_name = _clean(product_class)
        biz = _clean(business_name)
        if equipment_classify.classify_notice(biz, item_name) != equipment_classify.EQUIPMENT:
            continue
        out.append(
            {
                "date": _clean(tx_date)[:10],
                "institution": inst,
                "product_class": item_name,
                "manufacturer": _clean(manufacturer),
                "model_name": _clean(model_name),
                "unit_price": round(price),
                "quantity": int(qty) if qty.is_integer() else qty,
                "unit": _clean(unit),
                "supplier": _clean(supplier),
                "business_name": biz,
                "delivery_request_number": _clean(req_no),
                "product_sequence": _clean(seq),
                "change_order_number": _change_order(change_order),
                "detail_code": _clean(detail_code),
            }
        )
    return sorted(
        out,
        key=lambda r: (r["date"], r["delivery_request_number"], r["product_sequence"]),
        reverse=True,
    )


def _is_unit_price(row: Mapping[str, Any]) -> bool:
    """단가를 1대 가격으로 읽어도 되는 단위인가. 「1대」「대(규격서 참조)」는 「대」로 본다."""

    unit = re.sub(r"^1(?=\D)|\(.*\)$", "", row["unit"]).strip()
    if unit.isdigit():  # 나라장터 단위 번호(181·034…): 뜻을 몰라 사업명의 대수가 수량과 다르면 총액으로 본다
        return all(int(count) == row["quantity"] for count in purchase_notices.TITLE_COUNT.findall(row["business_name"]))
    return unit in ("", "점") or bool(purchase_notices.COUNT_UNIT.fullmatch(unit))


def _without_split_prices(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """한 계약에서 서로 다른 모델 3개 이상이 같은 단가면 그 단가만 비운다(None). 산 사실은 남긴다."""

    def key(row: Mapping[str, Any]) -> tuple[Any, ...]:
        contract = row["delivery_request_number"] or (row["institution"], row["date"], row["business_name"])
        return contract, row["unit_price"]

    models: dict[tuple[Any, ...], set[str]] = defaultdict(set)
    for row in rows:
        models[key(row)].add(normalize_text(row["model_name"]))
    return [{**row, "unit_price": None} if len(models[key(row)]) >= SAME_PRICE_MODELS else row for row in rows]


def read_deliveries(path: Path | str, *, today: date | None = None) -> list[dict[str, Any]]:
    """SQLite 서빙 인덱스에서 병원 장비 납품요구 줄을 읽기 전용으로 읽어 최신순으로 돌려준다.

    임대·임차·수리·유지보수·부품 교체 계약과 단위 「식」은 금액이 1대 가격이 아니므로 뺀다.
    셀 수 없는 단위(군, 단위 칸에 적힌 제품 이름)는 산 기록만 남기고 단가를 비운다."""

    rows = _hospital_equipment(_latest_lines(path, _QUERY, (since_date_for(today),)))
    rows = _without_split_prices([
        row
        for row in rows
        if not _LUMP_UNIT.fullmatch(row["unit"])
        and has_model(row["model_name"])
        and not NOT_UNIT_PRICE_NAME.search(row["business_name"])
    ])
    return [row if _is_unit_price(row) else {**row, "unit_price": None} for row in rows]


def equipment_codes(trends_path: Path, stats: Iterable[ModelStat] | None) -> dict[str, dict[str, Any]]:
    """{심평원 대분류 이름: 나라장터 세부품명 {detail_code, product_class[, models, share]}}. 근거가 약한 장비는 없다.

    표본 거래를 보고 고른 연결표(data/equipment_links.csv)를 자동 투표보다 우선 적용하며, 애매한 장비는 표에 일부러
    넣지 않았다. 표로 이은 항목에는 models·share 가 없고, 도입 추세 자료에 없는 대분류는 넣지 않는다.

    표에 없는 대분류는 같은 모델이 나라장터에서 실제로 거래된 의료기기(42) 코드를 모델 수로 센다(거래 수로 세면 흔한 이름 하나가 뒤집는다).
    모델이 3개 이상이고 3분의 2 이상이 한 코드에 모일 때만 쓴다. 코드가 장비보다 넓으면 버린다: 그 코드의 모델이 다른
    대분류에 더 많거나(간헐적양압흡입기 → 인공호흡기), 그 코드에서 거래된 모델의 5분의 1도 안 될 때(초고속혈액주입기 → 의약품주입펌프)."""

    by_key = {stat.model_key: stat for stat in stats or () if stat.detail_code.startswith("42")}
    traded = Counter(stat.detail_code for stat in by_key.values())
    votes: dict[str, Counter[str]] = defaultdict(Counter)
    majors: dict[str, Counter[str]] = defaultdict(Counter)
    names: dict[str, Counter[str]] = defaultdict(Counter)
    pairs = {
        (row["major"], normalize_text(row["model"]))
        for row in equipment_trends.query(trends_path, "SELECT DISTINCT major, model FROM trends")
    }
    for major, key in pairs:
        stat = by_key.get(key)
        if stat is not None and len(key) >= MIN_MODEL_KEY:
            votes[major][stat.detail_code] += 1
            majors[stat.detail_code][major] += 1
            names[stat.detail_code][stat.product_class] += 1
    out = {}
    for major, counts in votes.items():
        code, models = counts.most_common(1)[0]
        share = models / counts.total()
        too_broad = models < max(majors[code].values()) or models < traded[code] * MIN_CODE_COVERAGE
        if models >= MIN_CODE_MODELS and share >= MIN_CODE_SHARE and not too_broad:
            name = names[code].most_common(1)[0][0]
            out[major] = {"detail_code": code, "product_class": name, "models": models, "share": share}
    trend_majors = {major for major, _ in pairs}
    with _EQUIPMENT_LINKS_PATH.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            major = row["major"].strip()
            if major in trend_majors:
                out[major] = {
                    "detail_code": row["detail_code"].strip(),
                    "product_class": row["product_class"].strip(),
                }
    return out


def unnamed_deliveries(path: Path | str, detail_code: str, registered_company: str = "") -> list[dict[str, Any]]:
    """모델명이 안 적힌 같은 장비 납품(전체 기간). 공급사가 허가업체와 같은 줄(same_company) 먼저, 그 안에서 최신순.

    어느 모델인지는 모른다. 단위 「식」도 남긴다(대형 장비는 절반이 「식」). 수리·용역·임대처럼 장비값이 아닌 줄은 사업명으로 빼고,
    남은 줄 1대 가격 가운데 값의 10분의 1보다 싼 줄도 뺀다."""

    rows = [
        row
        for row in _hospital_equipment(_latest_lines(path, _CODE_QUERY, (detail_code,)))
        if not has_model(row["model_name"]) and not purchase_notices.NOT_DEVICE_PURCHASE.search(row["business_name"])
    ]
    if not rows:
        return []
    floor = median(row["unit_price"] for row in rows) * MIN_PRICE_RATIO
    found = [
        {**row, "same_company": same_supplier(row["supplier"], registered_company)}
        for row in rows
        if row["unit_price"] >= floor
    ]
    return sorted(found, key=lambda row: not row["same_company"])


def load_deliveries(
    settings: Settings | None = None,
    *,
    snapshot: Callable[[], tuple[Path | None, Mapping[str, Any] | None]],
    today: date | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """(병원 장비 납품 목록, 자료 기준일). R2 설정이나 스냅샷이 없으면 「납품 없음」과 헷갈리지 않게 실패한다.

    ``snapshot`` 은 track_b_hospital_index.hospital_snapshot 을 감싼 것이다(화면이 한 번만 받게 캐시한다)."""

    cfg = settings or Settings()
    if not cfg.r2_configured:
        raise RuntimeError("R2 is not configured")
    path, pointer = snapshot()
    if path is None:
        raise RuntimeError("no delivery index snapshot")
    rows = read_deliveries(path, today=today)
    as_of = str((pointer or {}).get("data_as_of") or "").strip()
    if not as_of and rows:
        as_of = max((r["date"] for r in rows if r["date"]), default="")
    return rows, as_of


def for_item(deliveries: Iterable[Mapping[str, Any]], item_name: str) -> list[Mapping[str, Any]]:
    """품목 이름(product_class)이 같은 납품 줄만 고른다."""

    target = _clean(item_name)
    if not target:
        return []
    return [row for row in deliveries if _clean(row.get("product_class")) == target]


MIXED_PRICE_RATIO = 5


def by_model(deliveries: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """모델별 가격을 아는 납품 수·1대 가격 가운데 값·최저·최고·최근 날짜. 가격을 아는 납품이 많은 순.

    가격을 아는 납품이 없는 모델은 값이 None 이다(산 사실은 남긴다).

    mixed: 최고가 최저의 5배 이상이라 여러 대 묶음 가격이 섞였을 수 있다. 어느 줄이 묶음인지는 자료로 알 수 없다."""

    groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in deliveries:
        model = _clean(row.get("model_name"))
        if model:
            groups[model].append(row)
    out: list[dict[str, Any]] = []
    for model, group in groups.items():
        prices = [int(row["unit_price"]) for row in group if row.get("unit_price") is not None]
        makers = Counter(_clean(row.get("manufacturer")) for row in group if _clean(row.get("manufacturer")))
        latest = max((_clean(row.get("date")) for row in group if _clean(row.get("date"))), default="")
        out.append(
            {
                "model_name": model,
                "manufacturer": makers.most_common(1)[0][0] if makers else "",
                "count": len(prices),
                "median": round(median(prices)) if prices else None,
                "low": min(prices, default=None),
                "high": max(prices, default=None),
                "mixed": bool(prices) and max(prices) >= min(prices) * MIXED_PRICE_RATIO,
                "latest": latest,
            }
        )
    return sorted(out, key=lambda r: (-r["count"], r["model_name"]))
