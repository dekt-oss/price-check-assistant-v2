"""의료기술 지도: 고시에 실린 신의료기술 자료를 읽고 검색한다. 네트워크 없음.

자료 파일은 ``data/medtech/`` 의 ``notices.json``(스크립트가 만듦), ``curation.csv``,
``synonyms.csv``(사람이 적음)다. 계약과 숫자의 뜻은 docs/plans/2026-12-17-medtech-map.md 5장과
docs/metrics/medtech.md 를 따른다. 오늘 날짜는 읽지 않고 호출한 쪽이 넘긴다.
"""

from __future__ import annotations

import csv
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from purchase_price.services.matching import normalize_text

Track = Literal["innovative_tech", "deferred"]
PeriodStatus = Literal["active", "ended", "upcoming"]
Kind = Literal["ai", "digital", "procedure", "test"]
MatchedOn = Literal["title", "product", "body"]

TRACK_LABELS = {"innovative_tech": "혁신의료기술", "deferred": "평가유예 신의료기술"}
KIND_LABELS = {
    "ai": "의료 AI",
    "digital": "디지털 치료·소프트웨어",
    "procedure": "시술·치료",
    "test": "검사",
}
AREA_LABELS = {
    "heart": "심장·혈관",
    "brain": "뇌·신경",
    "bone": "근골격·척추",
    "lung": "폐·호흡기",
    "eye": "눈",
    "mind": "정신건강",
    "digestive": "소화기",
    "breast_women": "유방·여성",
    "kidney_urology": "비뇨·신장",
    "infection": "감염",
    "ent": "귀·코·목",
    "etc": "기타",
}

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[3] / "data" / "medtech"
_MATCH_PLACES: tuple[MatchedOn, ...] = ("title", "product", "body")


class NoticeParseError(ValueError):
    """고시 원문을 정확히 읽지 못했다. 기존 notices.json 은 그대로 둔다."""


class MedtechDataError(ValueError):
    """data/medtech/ 의 자료가 규칙에 맞지 않는다. 화면은 0건이 아니라 오류로 보여 준다."""


@dataclass(frozen=True)
class NoticeProduct:
    raw_text: str  # 고시의 제품 줄. 줄바꿈만 정리한다
    model_name: str  # 모델명 하나가 확실할 때만. 아니면 ""
    permit_number: str  # "제허 24-530호", "D 제허 25-9호", "체외 제허 26-91호"


@dataclass(frozen=True)
class NoticeItem:
    tech_id: str  # "inno-11", "defer-58": 고시의 항목 번호
    track: Track
    number: int
    title: str
    purpose: str
    target: str
    method: str
    start: date
    end: date
    institution: str
    remarks: str
    products: tuple[NoticeProduct, ...]  # 혁신의료기술은 항상 ()


@dataclass(frozen=True)
class Curation:
    easy_name: str
    areas: tuple[str, ...]  # AREA_LABELS 의 키
    kind: Kind


@dataclass(frozen=True)
class TechCard:
    item: NoticeItem
    curation: Curation | None  # None 이면 「분류 전」. reviewed 가 true 가 아닌 줄도 None
    notice_no: str
    source_url: str
    data_as_of: date


@dataclass(frozen=True)
class SearchHit:
    card: TechCard
    matched_on: MatchedOn


# ---------------------------------------------------------------- 자료 읽기


def item_to_json(item: NoticeItem) -> dict:
    return {
        "tech_id": item.tech_id,
        "track": item.track,
        "number": item.number,
        "title": item.title,
        "purpose": item.purpose,
        "target": item.target,
        "method": item.method,
        "start": item.start.isoformat(),
        "end": item.end.isoformat(),
        "institution": item.institution,
        "remarks": item.remarks,
        "products": [
            {"raw_text": p.raw_text, "model_name": p.model_name, "permit_number": p.permit_number}
            for p in item.products
        ],
    }


def item_from_json(row: Mapping) -> NoticeItem:
    track = row["track"]
    if track not in TRACK_LABELS:
        raise MedtechDataError(f"알 수 없는 제도: {track!r}")
    return NoticeItem(
        tech_id=str(row["tech_id"]),
        track=track,
        number=int(row["number"]),
        title=str(row["title"]),
        purpose=str(row["purpose"]),
        target=str(row["target"]),
        method=str(row["method"]),
        start=date.fromisoformat(row["start"]),
        end=date.fromisoformat(row["end"]),
        institution=str(row["institution"]),
        remarks=str(row["remarks"]),
        products=tuple(
            NoticeProduct(str(p["raw_text"]), str(p["model_name"]), str(p["permit_number"]))
            for p in row["products"]
        ),
    )


_CURATION_HEADER = ["tech_id", "easy_name", "areas", "kind", "reviewed"]
_SYNONYMS_HEADER = ["term", "same_as"]


def _read_csv(path: Path, header: list[str]) -> list[dict[str, str]]:
    """헤더·구문·줄마다의 열 수가 기대와 다르면 일부만 읽지 말고 자료 오류로 올린다. 빈 줄은 건너뛴다."""
    if not path.is_file():
        raise MedtechDataError(f"자료 파일이 없습니다: {path.name}")
    rows: list[dict[str, str]] = []
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle, strict=True)
            if next(reader, None) != header:
                raise MedtechDataError(f"{path.name} 의 첫 줄(열 이름)이 {','.join(header)} 이어야 합니다")
            for values in reader:
                if not values:
                    continue
                if len(values) != len(header):
                    raise MedtechDataError(
                        f"{path.name} {reader.line_num}번째 줄: 열이 {len(values)}개입니다({len(header)}개여야 함)"
                    )
                rows.append(dict(zip(header, values)))
    except csv.Error as exc:
        raise MedtechDataError(f"{path.name} 을 읽지 못했습니다: {exc}") from exc
    return rows


def _load_notices(path: Path) -> list[tuple[dict, tuple[NoticeItem, ...]]]:
    if not path.is_file():
        raise MedtechDataError(f"자료 파일이 없습니다: {path.name}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return [
            (
                notice,
                tuple(item_from_json(row) for row in notice["items"]),
            )
            for notice in raw["notices"]
        ]
    except (KeyError, TypeError, ValueError) as exc:
        raise MedtechDataError(f"{path.name} 을 읽지 못했습니다: {exc}") from exc


def _load_curation(path: Path, known_ids: set[str]) -> dict[str, Curation | None]:
    result: dict[str, Curation | None] = {}
    for line_no, row in enumerate(_read_csv(path, _CURATION_HEADER), start=2):
        tech_id = (row.get("tech_id") or "").strip()
        where = f"curation.csv {line_no}번째 줄 {tech_id!r}"
        if tech_id not in known_ids:
            raise MedtechDataError(f"{where}: 고시에 없는 tech_id")
        if tech_id in result:
            raise MedtechDataError(f"{where}: tech_id 가 겹침")
        areas = tuple(a.strip() for a in (row.get("areas") or "").split("|") if a.strip())
        kind = (row.get("kind") or "").strip()
        bad_area = [a for a in areas if a not in AREA_LABELS]
        if bad_area:
            raise MedtechDataError(f"{where}: 없는 분야 코드 {bad_area}")
        if kind not in KIND_LABELS:
            raise MedtechDataError(f"{where}: 없는 종류 {kind!r}")
        easy_name = (row.get("easy_name") or "").strip()
        if (row.get("reviewed") or "").strip().casefold() != "true":
            result[tech_id] = None
        elif not easy_name or not areas:
            raise MedtechDataError(f"{where}: 확인된 줄인데 쉬운 이름이나 분야가 비었음")
        else:
            result[tech_id] = Curation(easy_name, areas, kind)  # type: ignore[arg-type]
    return result


def load_catalog(data_dir: Path = DEFAULT_DATA_DIR) -> tuple[TechCard, ...]:
    """notices.json 의 모든 항목을 카드로 만든다. 세 파일이 모두 있어야 한다."""
    data_dir = Path(data_dir)
    notices = _load_notices(data_dir / "notices.json")
    ids = [item.tech_id for _, items in notices for item in items]
    if len(ids) != len(set(ids)):
        raise MedtechDataError("notices.json 에 tech_id 가 겹침")
    curation = _load_curation(data_dir / "curation.csv", set(ids))
    _read_csv(data_dir / "synonyms.csv", _SYNONYMS_HEADER)  # 없거나 헤더가 깨지면 오류
    cards = []
    for notice, items in notices:
        try:
            as_of = date.fromisoformat(notice["data_as_of"])
            notice_no, source_url = str(notice["notice_no"]), str(notice["source_url"])
        except (KeyError, ValueError) as exc:
            raise MedtechDataError(f"notices.json 고시 정보 오류: {exc}") from exc
        cards.extend(
            TechCard(item, curation.get(item.tech_id), notice_no, source_url, as_of)
            for item in items
        )
    return tuple(cards)


def load_synonyms(data_dir: Path = DEFAULT_DATA_DIR) -> dict[str, tuple[str, ...]]:
    """한 줄 = 서로 같은 말의 묶음(`term` 과 `same_as`, 여러 값은 `|`). 어느 쪽으로 찾아도 통한다.

    돌려주는 값: ``normalize_text(말)`` → 그 말을 뺀 같은 묶음의 말들(원문 그대로).
    """
    groups: dict[str, list[str]] = {}
    for row in _read_csv(Path(data_dir) / "synonyms.csv", _SYNONYMS_HEADER):
        members = [(row.get("term") or "").strip()]
        members += [m.strip() for m in (row.get("same_as") or "").split("|")]
        members = [m for m in members if normalize_text(m)]
        for member in members:
            bucket = groups.setdefault(normalize_text(member), [])
            bucket.extend(m for m in members if m != member and m not in bucket)
    return {key: tuple(values) for key, values in groups.items()}


# ---------------------------------------------------------------- 기간과 집계


def period_status(item: NoticeItem, today: date) -> PeriodStatus:
    """시작일과 종료일 당일을 포함한다."""
    if today < item.start:
        return "upcoming"
    return "active" if today <= item.end else "ended"


def _active(cards: Iterable[TechCard], today: date) -> list[TechCard]:
    return [c for c in cards if period_status(c.item, today) == "active"]


def area_counts(cards: Iterable[TechCard], today: date) -> dict[str, int]:
    """분야마다 고시 기간 중인 항목 수. 두 분야에 걸친 항목은 양쪽에서 센다. 「분류 전」은 뺀다."""
    counts = dict.fromkeys(AREA_LABELS, 0)
    for card in _active(cards, today):
        for area in card.curation.areas if card.curation else ():
            counts[area] += 1
    return counts


def ending_soon(
    cards: Iterable[TechCard], today: date, *, days: int = 90
) -> tuple[TechCard, ...]:
    """기간 중이면서 종료일까지 days 일 이하. 종료일이 빠른 순."""
    soon = [c for c in _active(cards, today) if (c.item.end - today).days <= days]
    return tuple(sorted(soon, key=lambda c: (c.item.end, c.item.tech_id)))


def recently_started(
    cards: Iterable[TechCard], today: date, *, limit: int = 5
) -> tuple[TechCard, ...]:
    """기간 중인 항목을 시작일 최신순으로. 시작일이 같으면 기술명 순."""
    active = sorted(_active(cards, today), key=lambda c: c.item.title)
    return tuple(sorted(active, key=lambda c: c.item.start, reverse=True)[:limit])


# ---------------------------------------------------------------- 검색

_TOKEN = re.compile(r"[0-9A-Za-z]+")


def _word_in_text(word: str, text: str) -> bool:
    """낱말 하나를 비교하는 유일한 함수. 검색어의 낱말과 동의어에 똑같이 쓴다.

    로마자·숫자로만 된 3글자 이하(CT, AI)는 원문의 로마자·숫자 덩어리와 통째로 같아야 맞다.
    그 밖에는 normalize_text 한 글자가 들어 있으면 맞다.
    """
    needle = normalize_text(word)
    if not needle:
        return False
    if len(needle) <= 3 and needle.isascii():
        return needle in {t.casefold() for t in _TOKEN.findall(text)}
    return needle in normalize_text(text)


def _permit_key(value: str) -> str:
    key = normalize_text(value)
    return key[:-1] if key.endswith("호") else key


_PERMIT_NUMBER = re.compile(r"(\d+)\s*-\s*(\d+)")
# 검색어 전체(공백 제거)가 허가번호 모양일 때만 허가번호 검색이다: [체외|D] + 제허·수허·제인·수인·제신·수신(원문 오타 체신 포함), 번호, 끝의 호.
_PERMIT_QUERY = re.compile(
    r"(?:(?:체외|d)?(?:제허|수허|제인|수인|제신|수신|체신))?\d+-\d+호?", re.IGNORECASE
)


def _is_permit_query(query: str) -> bool:
    return _PERMIT_QUERY.fullmatch(re.sub(r"\s+", "", query)) is not None


def _permit_hit(card: TechCard, query: str, query_key: str) -> bool:
    """허가번호 모양 검색어는 `숫자-숫자` 가 제품 번호의 것과 똑같고 앞말(제허, D)이 있으면 번호의 끝과 같아야 맞다.

    허가번호 모양이 아닌 검색어 가운데 `-` 가 든 것(모델명 `GT-BC2-1`)은 여기서 맞지 않는다. `-` 가 없고 숫자가 든 검색어
    (`제허24530호`)는 정리한 글자가 번호에 들어 있으면 맞다.
    """
    shaped = _is_permit_query(query)
    number = _PERMIT_NUMBER.search(re.sub(r"\s+", "", query))  # 판정과 같은 공백 제거 글자로 번호를 뽑는다
    if number and not shaped:
        return False
    for product in card.item.products:
        key = _permit_key(product.permit_number)
        if not number:
            if re.search(r"\d", query_key) and query_key in key:
                return True
            continue
        own = _PERMIT_NUMBER.search(product.permit_number)
        if own and own.groups() == number.groups() and key.endswith(query_key):
            return True
    return False


def _place_texts(card: TechCard) -> dict[MatchedOn, tuple[str, ...]]:
    item = card.item
    title = (item.title, card.curation.easy_name) if card.curation else (item.title,)
    return {
        "title": title,
        "product": tuple(p.raw_text for p in item.products),
        "body": (item.purpose, item.target, item.method),
    }


def _match_place(
    card: TechCard, alternatives: Sequence[Sequence[str]], query: str, query_key: str
) -> MatchedOn | None:
    permit_hit = _permit_hit(card, query, query_key)
    if _is_permit_query(query):  # 허가번호 검색은 제품 줄 원문의 부분 일치로 다시 맞게 하지 않는다
        return "product" if permit_hit else None
    places = _place_texts(card)

    def all_words_in(texts: Iterable[str]) -> bool:
        texts = tuple(texts)
        return all(any(_word_in_text(a, t) for a in alts for t in texts) for alts in alternatives)

    for place in _MATCH_PLACES:
        if (place == "product" and permit_hit) or all_words_in(places[place]):
            return place
    # 자리 하나로는 안 되고 여러 자리를 합쳐야 맞으면 body
    return "body" if all_words_in(t for texts in places.values() for t in texts) else None


def _has_whole_query(card: TechCard, place: MatchedOn, query_key: str) -> bool:
    """맞은 자리의 글에 공백 뺀 검색어 전체가 그대로 있나. body 는 모든 자리를 본다."""
    places = _place_texts(card)
    texts = places[place] if place != "body" else [t for ts in places.values() for t in ts]
    return any(query_key in normalize_text(t) for t in texts)


def search(
    cards: Iterable[TechCard],
    query: str,
    synonyms: Mapping[str, Sequence[str]],
    *,
    today: date,
) -> tuple[SearchHit, ...]:
    """허가번호 한 갈래 + 낱말 AND(낱말마다 자기 자신이나 동의어 OR) 한 갈래. 빈 검색어는 빈 결과.

    순서: 맞은 자리(제목·제품·본문) → 검색어 전체가 그대로 든 것 → 고시 기간 중 → 시작일 최신순.
    띄어 쓴 낱말은 각각 찾으므로 `좌심실 기능부전` 은 낱말이 따로 흩어진 항목도 찾는다.
    """
    words = [w for w in query.split() if normalize_text(w)]
    if not words:
        return ()
    alternatives = [(w, *synonyms.get(normalize_text(w), ())) for w in words]
    query_key = _permit_key(query)
    whole_key = normalize_text(query)
    hits = []
    for card in cards:
        place = _match_place(card, alternatives, query, query_key)
        if place:
            hits.append(SearchHit(card, place))
    hits.sort(key=lambda h: h.card.item.tech_id)
    hits.sort(key=lambda h: h.card.item.start, reverse=True)
    hits.sort(key=lambda h: period_status(h.card.item, today) != "active")
    hits.sort(key=lambda h: not _has_whole_query(h.card, h.matched_on, whole_key))
    hits.sort(key=lambda h: _MATCH_PLACES.index(h.matched_on))
    return tuple(hits)
