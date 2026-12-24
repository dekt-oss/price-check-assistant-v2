"""「신의료기술 고시」 첫 화면(표 한 장)의 순수 함수: 업체·제품 자료 읽기, 표 줄 만들기, 검색, 거르기·정렬, 엑셀(CSV) 받기.

Streamlit 화면은 pages/23_의료기술_지도.py 다. 계약은 docs/plans/2026-12-17-medtech-map.md 의 Run 4·5 장을 따른다.
이미 떠 있는 프로세스는 services/medtech.py·ui/medtech_map.py 의 옛 모듈을 들고 있을 수 있다(Home.py 가 medtech_map 만 다시 읽는다).
그래서 Run 4·5 에서 새로 생긴 것은 이 새 모듈에만 둔다. 고시와 자료에서 온 글자는 모두 esc() 를 거친다.
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from purchase_price.services import medtech
from purchase_price.services.matching import normalize_text
from purchase_price.services.medtech import (
    MedtechDataError,
    NoticeProduct,
    PeriodStatus,
    TechCard,
    period_status,
)
from purchase_price.ui.theme import BoardCell, esc, pill_html

TITLE = "최신 신의료기술 고시"
EYEBROW = "구매 업무"
SUBTITLE = (
    "보건복지부 고시로 새로 쓸 수 있게 된 의료기술과 업체·제품을 최신순으로 보여 줍니다. "
    "이 장비·검사가 고시된 기술인가, 어느 회사 제품인가를 확인할 때 쓰세요."
)
SEARCH_PLACEHOLDER = "기술 이름, 업체, 제품 이름으로 찾기"
DOWNLOAD_LABEL = "엑셀로 받기"
DOWNLOAD_FILE_NAME = "신의료기술_고시.csv"
BACK_TEXT = "← 목록으로"
UNKNOWN = "확인 안 됨"
NO_PRODUCT = "고시에 제품 없음(병원 신고제)"
NO_COMPANY = "—"
COLUMN_TITLES = ("시작일", "기술", "업체", "제품", "도입 병원")
OPEN_BUTTON = "›"
MAKERS_WARNING = "업체·제품 자료(makers.csv)를 읽지 못해 이 화면에서는 고시 글만으로 업체·제품을 보여 줍니다."

STATUS_TEXT: dict[PeriodStatus, tuple[str, str]] = {
    "active": ("기간 중", "ok"),
    "upcoming": ("예정", "info"),
    "ended": ("기간 끝남", "muted"),
}

MAKERS_FILE = "makers.csv"
_MAKERS_HEADER = ["permit_number", "company", "product_name", "source", "checked_on"]


# ---------------------------------------------------------------- 자료 읽기


@dataclass(frozen=True)
class Maker:
    """허가번호 하나의 식약처 조회 결과. 못 채운 값은 빈 글자."""

    company: str
    product_name: str
    source: str
    checked_on: str


@dataclass(frozen=True)
class NoticeMeta:
    track: str
    notice_no: str
    effective_date: date
    source_url: str
    data_as_of: date


def permit_key(value: str) -> str:
    """공백을 뺀 허가번호('제허 21-709호' 와 식약처의 '제허 21-709 호' 가 같은 열쇠)."""
    return "".join(str(value or "").split()).casefold()


def makers_stamp(data_dir: Path) -> int | None:
    """makers.csv 의 수정 시각(없으면 None). 자료 캐시 열쇠에 data_stamp 와 함께 넣는다."""
    try:
        return (Path(data_dir) / MAKERS_FILE).stat().st_mtime_ns
    except OSError:
        return None


def load_makers(data_dir: Path = medtech.DEFAULT_DATA_DIR) -> dict[str, Maker]:
    """허가번호 열쇠(permit_key) → Maker. 파일이 없으면 빈 표(업체는 모두 「확인 안 됨」), 깨졌으면 MedtechDataError."""
    path = Path(data_dir) / MAKERS_FILE
    if not path.is_file():
        return {}
    makers: dict[str, Maker] = {}
    for line_no, row in enumerate(medtech._read_csv(path, _MAKERS_HEADER), start=2):
        key = permit_key(row["permit_number"])
        if not key:
            raise MedtechDataError(f"{MAKERS_FILE} {line_no}번째 줄: 허가번호가 비었음")
        if key in makers:
            raise MedtechDataError(f"{MAKERS_FILE} {line_no}번째 줄 {row['permit_number']!r}: 허가번호가 겹침")
        makers[key] = Maker(
            row["company"].strip(), row["product_name"].strip(), row["source"].strip(), row["checked_on"].strip()
        )
    return makers


def load_makers_safe(data_dir: Path = medtech.DEFAULT_DATA_DIR) -> tuple[dict[str, Maker], str | None]:
    """load_makers 가 깨진 파일 때문에 실패하면 (빈 표, 경고 글). 화면 전체를 멈추지 않는다(st.* 는 부르지 않는다)."""
    try:
        return load_makers(data_dir), None
    except (MedtechDataError, OSError, UnicodeDecodeError, csv.Error):
        return {}, MAKERS_WARNING


ADOPTERS_FILE = "adopters.csv"
_ADOPTERS_HEADER = ["tech_id", "kind", "name", "detail", "since", "source", "checked_on"]
ADOPTERS_WARNING = "제품·도입 병원 조사 자료(adopters.csv)를 읽지 못해 이 화면에서는 고시 내용만 보여 줍니다."
REPORTED = "보도 기준"


@dataclass(frozen=True)
class Adopter:
    """기사·보도자료로 확인한 실제 제품(kind=product, detail=회사) 또는 도입 병원(kind=hospital, detail=병원 종류)."""

    kind: str
    name: str
    detail: str
    since: str
    source: str
    checked_on: str


def adopters_stamp(data_dir: Path) -> int | None:
    try:
        return (Path(data_dir) / ADOPTERS_FILE).stat().st_mtime_ns
    except OSError:
        return None


def load_adopters(data_dir: Path = medtech.DEFAULT_DATA_DIR) -> dict[str, tuple[Adopter, ...]]:
    """tech_id → 조사 줄들(파일 순서). 파일이 없으면 빈 표. 근거 주소(http/https)가 없는 줄은 자료 오류."""
    path = Path(data_dir) / ADOPTERS_FILE
    if not path.is_file():
        return {}
    found: dict[str, list[Adopter]] = {}
    for line_no, row in enumerate(medtech._read_csv(path, _ADOPTERS_HEADER), start=2):
        values = {k: v.strip() for k, v in row.items()}
        if values["kind"] not in ("product", "hospital") or not values["tech_id"] or not values["name"]:
            raise MedtechDataError(f"{ADOPTERS_FILE} {line_no}번째 줄: tech_id·kind(product|hospital)·name 이 필요함")
        if not values["source"].lower().startswith(("https://", "http://")):
            raise MedtechDataError(f"{ADOPTERS_FILE} {line_no}번째 줄: 근거 주소가 없음")
        found.setdefault(values["tech_id"], []).append(
            Adopter(values["kind"], values["name"], values["detail"], values["since"], values["source"], values["checked_on"])
        )
    return {k: tuple(v) for k, v in found.items()}


def load_adopters_safe(
    data_dir: Path = medtech.DEFAULT_DATA_DIR,
) -> tuple[dict[str, tuple[Adopter, ...]], str | None]:
    try:
        return load_adopters(data_dir), None
    except (MedtechDataError, OSError, UnicodeDecodeError, csv.Error):
        return {}, ADOPTERS_WARNING


def adopters_of(adopters: Mapping[str, Sequence[Adopter]], tech_id: str, kind: str) -> list[Adopter]:
    """같은 이름은 한 번만(먼저 적힌 줄). 병원은 이름에 「대학」이 든 곳을 앞에(그 안에서는 파일 순서)."""
    seen: set[str] = set()
    out = []
    for a in adopters.get(tech_id, ()):
        key = company_key(a.name)
        if a.kind == kind and key not in seen:
            seen.add(key)
            out.append(a)
    if kind == "hospital":
        out.sort(key=lambda a: "대학" not in a.name)
    return out


def load_notice_meta(data_dir: Path = medtech.DEFAULT_DATA_DIR) -> tuple[NoticeMeta, ...]:
    """notices.json 의 고시마다 고시번호·시행일·원문 주소·자료 기준일."""
    path = Path(data_dir) / "notices.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return tuple(
            NoticeMeta(
                track=str(n["track"]),
                notice_no=str(n["notice_no"]),
                effective_date=date.fromisoformat(n["effective_date"]),
                source_url=str(n["source_url"]),
                data_as_of=date.fromisoformat(n["data_as_of"]),
            )
            for n in raw["notices"]
        )
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise MedtechDataError(f"notices.json 고시 정보를 읽지 못했습니다: {exc}") from exc


# ---------------------------------------------------------------- 업체·제품 이름 정하기

_COMPANY_MARK = re.compile(r"㈜|\(주\)|주식회사|\(유\)|유한회사")
_LEGAL_MARK = re.compile(r"㈜|\(주\)|주식회사|\(유\)|유한회사|\(재\)|재단법인|\(사\)|사단법인|\(합\)|합자회사")
_PERMIT_TAIL = re.compile(r"\s*\(\s*(?:D\s*)?(?:체외\s*)?(?:제허|수허|제인|수인|제신|수신|체신)")
_FIRST_SEGMENT = re.compile(r"[ㆍ,]|\.\s")


def _split_line(raw_text: str) -> tuple[str, str, str]:
    """고시 제품 줄을 (맨 앞 덩어리, 그 뒤 나머지, 허가번호 꼬리를 뗀 전체)로. 끝의 「(허가번호, 날짜)」는 먼저 뗀다."""
    text = " ".join(raw_text.split())
    tail = _PERMIT_TAIL.search(text)
    if tail:
        text = text[: tail.start()]
    parts = _FIRST_SEGMENT.split(text, maxsplit=1)
    rest = text[len(parts[0]) :].lstrip("ㆍ,. ").strip() if len(parts) > 1 else ""
    return parts[0].strip(), rest, text.strip()


def notice_company(raw_text: str) -> str:
    """고시 글의 업체. 맨 앞 덩어리에 ㈜·(주)·주식회사·(유)·유한회사가 있을 때만 업체로 본다. 아니면 「」(모름)."""
    head = _split_line(raw_text)[0]
    return head if _COMPANY_MARK.search(head) else ""


def notice_product_text(raw_text: str) -> str:
    """고시 글에서 허가번호를 떼고, 업체가 맨 앞에 있으면 업체도 뗀 나머지(제품·품목 이름). 남는 것이 없으면 「」."""
    head, rest, whole = _split_line(raw_text)
    return rest if _COMPANY_MARK.search(head) else whole


def product_company(product: NoticeProduct, makers: Mapping[str, Maker]) -> str:
    """식약처 조회 값 → 고시 글의 업체 → 「」."""
    maker = makers.get(permit_key(product.permit_number))
    return (maker.company if maker and maker.company else "") or notice_company(product.raw_text)


def product_label(product: NoticeProduct, makers: Mapping[str, Maker], *, short: bool) -> str:
    """식약처 제품명 → 고시 글의 제품 부분 → 「」. short 면 식약처 제품명의 첫 이름만."""
    maker = makers.get(permit_key(product.permit_number))
    if maker and maker.product_name:
        return maker.product_name.split(", ")[0].strip() if short else maker.product_name
    return notice_product_text(product.raw_text)


def company_key(name: str) -> str:
    """같은 회사인지 보는 열쇠: 법인 표시((주)·㈜·주식회사 …)와 공백을 뺀다. 화면에는 쓰지 않는다."""
    bare = "".join(_LEGAL_MARK.sub("", name).split()).casefold()
    return bare or "".join(name.split()).casefold()


def _unique(values: Iterable[str]) -> list[str]:
    """겹치지 않는 값(company_key 기준). 처음 쓴 모양 그대로 남긴다."""
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        if value and company_key(value) not in seen:
            seen.add(company_key(value))
            out.append(value)
    return out


def _first_and_rest(names: Sequence[str]) -> str:
    return names[0] + (f" 외 {len(names) - 1}" if len(names) > 1 else "")


def company_cell(
    card: TechCard, makers: Mapping[str, Maker], adopters: Mapping[str, Sequence[Adopter]] | None = None
) -> str:
    """겹치지 않는 업체 이름 가운데 첫 번째 + ' 외 k'. 제품 줄이 없으면 보도로 확인한 회사(「(보도 기준)」), 그것도 없으면 「—」.
    업체를 모르면 「확인 안 됨」."""
    names = company_names(card, makers, adopters)
    if not card.item.products:
        return f"{_first_and_rest(names)} ({REPORTED})" if names else NO_COMPANY
    if not names:
        return UNKNOWN
    return _first_and_rest(names)


def company_names(
    card: TechCard, makers: Mapping[str, Maker], adopters: Mapping[str, Sequence[Adopter]] | None = None
) -> list[str]:
    """업체 칸의 모든 이름: 고시 업체, 고시에 제품이 없으면 보도로 확인한 회사."""
    if not card.item.products:
        return _unique(a.detail for a in adopters_of(adopters or {}, card.item.tech_id, "product") if a.detail)
    return notice_companies(card, makers)


def notice_company_count(card: TechCard, makers: Mapping[str, Maker]) -> int:
    """고시 업체 수. 업체를 모르는 제품 줄이 하나라도 있으면 0(셀 수 없음): 1곳이라고 단정하지 않는다."""
    if any(not product_company(p, makers).strip() for p in card.item.products):
        return 0
    return len(notice_companies(card, makers))


def notice_companies(card: TechCard, makers: Mapping[str, Maker]) -> list[str]:
    """고시 제품 줄에 적힌 업체(겹치지 않게). 보도로 찾은 회사는 넣지 않는다."""
    # 한 허가번호에 업체가 여럿이면 makers.csv 에 " / " 로 이어 적혀 있다: 회사마다 한 번씩 센다
    return _unique(
        part.strip() for p in card.item.products for part in product_company(p, makers).split(" / ")
    )


def product_cell(
    card: TechCard, makers: Mapping[str, Maker], adopters: Mapping[str, Sequence[Adopter]] | None = None
) -> str:
    """첫 제품 + ' 외 n'(n = 나머지 제품 줄 수). 제품 줄이 없으면 보도로 확인한 제품(「(보도 기준)」),
    그것도 없으면 「고시에 제품 없음(병원 신고제)」."""
    names = product_names(card, makers, adopters)
    if not card.item.products:
        return f"{_first_and_rest(names)} ({REPORTED})" if names else NO_PRODUCT
    return _first_and_rest(names)


def product_names(
    card: TechCard, makers: Mapping[str, Maker], adopters: Mapping[str, Sequence[Adopter]] | None = None
) -> list[str]:
    """제품 칸의 모든 이름: 고시 제품 줄마다 하나(모르면 「확인 안 됨」), 고시에 없으면 보도로 확인한 제품."""
    if not card.item.products:
        return [a.name for a in adopters_of(adopters or {}, card.item.tech_id, "product")]
    return [product_label(p, makers, short=True) or UNKNOWN for p in card.item.products]


def hospital_cell(tech_id: str, adopters: Mapping[str, Sequence[Adopter]] | None) -> str:
    """보도로 확인한 도입 병원 첫 곳 + ' 외 k'. 없으면 「—」."""
    names = hospital_names(tech_id, adopters)
    return _first_and_rest(names) if names else NO_COMPANY


def hospital_names(tech_id: str, adopters: Mapping[str, Sequence[Adopter]] | None) -> list[str]:
    return [a.name for a in adopters_of(adopters or {}, tech_id, "hospital")]


# ---------------------------------------------------------------- 표 줄


@dataclass(frozen=True)
class TableRow:
    tech_id: str
    start: date
    status: PeriodStatus
    name: str  # 쉬운 이름, 없으면 고시 기술명
    track: str  # 제도 이름
    original: str  # 고시 기술명 원문
    company: str
    product: str
    end: date | None = None  # 종료일 정렬용. 화면 표 첫 칸에 작은 글로 보이고, CSV 에는 쓰지 않는다
    hospitals: str = NO_COMPANY  # 도입 병원 칸(보도 기준)
    notice_company_count: int = 0  # 고시에 적힌 업체 수(0 = 고시에 업체 없음 또는 확인 안 됨)
    # 「외 k」를 눌러 펼칠 때 보이는 전체 이름(화면 전용, CSV 에는 쓰지 않는다)
    company_list: tuple[str, ...] = ()
    product_list: tuple[str, ...] = ()
    hospital_list: tuple[str, ...] = ()

    @property
    def start_text(self) -> str:
        """시작일 칸의 글: 날짜와 상태."""
        return f"{date_dots(self.start)} {STATUS_TEXT[self.status][0]}"

    @property
    def tech_text(self) -> str:
        """기술 칸의 글: 쉬운 이름과 그 아래 작은 글을 줄바꿈으로 이은 것(화면 칸과 같다)."""
        return f"{self.name}\n{self.sub}"

    @property
    def sub(self) -> str:
        """기술 칸의 작은 글: 제도 이름 · 원래 이름(쉬운 이름이 없어 이름이 곧 원래 이름이면 제도 이름만)."""
        return self.track if self.name == self.original else f"{self.track} · {self.original}"


def date_dots(value: date) -> str:
    return f"{value.year}.{value.month:02d}.{value.day:02d}"


def table_row(
    card: TechCard, makers: Mapping[str, Maker], today: date, adopters: Mapping[str, Sequence[Adopter]] | None = None
) -> TableRow:
    item = card.item
    return TableRow(
        tech_id=item.tech_id,
        start=item.start,
        status=period_status(item, today),
        name=card.curation.easy_name if card.curation else item.title,
        track=medtech.TRACK_LABELS[item.track],
        original=item.title,
        company=company_cell(card, makers, adopters),
        product=product_cell(card, makers, adopters),
        end=item.end,
        hospitals=hospital_cell(item.tech_id, adopters),
        notice_company_count=notice_company_count(card, makers),
        company_list=tuple(company_names(card, makers, adopters)),
        product_list=tuple(product_names(card, makers, adopters)),
        hospital_list=tuple(hospital_names(item.tech_id, adopters)),
    )


def table_rows(
    cards: Iterable[TechCard], makers: Mapping[str, Maker], today: date, *, include_ended: bool
) -> list[TableRow]:
    """시작일 최신순(같으면 tech_id 순). include_ended 가 거짓이면 기간 중·예정만."""
    rows = [
        table_row(card, makers, today)
        for card in cards
        if include_ended or period_status(card.item, today) != "ended"
    ]
    return sort_rows(rows, DEFAULT_SORT)


# ---------------------------------------------------------------- 거르기·정렬 (Run 5)

NONE_CODE = "none"
NONE_LABEL = "분류 전"
FILTER_KEYS = ("track", "kind", "area", "status")  # 화면에 나오는 순서
FILTER_TITLES = {"track": "제도", "kind": "종류", "area": "분야", "status": "기간"}
AREA_EXPANDER = "분야 고르기"
DEFAULT_OFF = {"status": ("ended",)}  # 처음에는 꺼 두는 선택지(기간 끝남): 전의 화면과 같다
SORT_LABELS = {
    "start_desc": "시작일 최신순",
    "start_asc": "시작일 오래된순",
    "end_asc": "종료일 가까운순",
    "name": "기술 이름순",
}
DEFAULT_SORT = "start_desc"
SORT_LABEL = "정렬"
RESET_LABEL = "조건 초기화"
_KIND_ORDER = ("ai", "test", "procedure", "digital")


@dataclass(frozen=True)
class FilterGroup:
    key: str
    title: str
    codes: tuple[str, ...]
    labels: Mapping[str, str]  # 코드 → 「AI (44)」: 건수는 전체 기술 기준(거른 결과로 다시 세지 않는다)


def card_codes(card: TechCard, today: date) -> dict[str, tuple[str, ...]]:
    """카드 하나가 갖는 그룹별 코드. 분류(curation)가 없으면 종류·분야는 「분류 전」."""
    cur = card.curation
    return {
        "track": (card.item.track,),
        "kind": (cur.kind,) if cur else (NONE_CODE,),
        "area": cur.areas if cur else (NONE_CODE,),
        "status": (period_status(card.item, today),),
    }


def filter_groups(cards: Sequence[TechCard], today: date) -> tuple[FilterGroup, ...]:
    """네 그룹의 선택지와 건수. 「분류 전」은 그런 카드가 있을 때만 종류·분야에 붙는다."""
    coded = [card_codes(c, today) for c in cards]
    names: dict[str, dict[str, str]] = {
        "track": dict(medtech.TRACK_LABELS),
        "kind": {k: medtech.KIND_LABELS[k] for k in _KIND_ORDER},
        "area": dict(medtech.AREA_LABELS),
        "status": {k: text for k, (text, _tone) in STATUS_TEXT.items()},
    }
    groups = []
    for key in FILTER_KEYS:
        labels = names[key]
        if key in ("kind", "area") and any(NONE_CODE in c[key] for c in coded):
            labels[NONE_CODE] = NONE_LABEL
        counts = {code: sum(code in c[key] for c in coded) for code in labels}
        groups.append(
            FilterGroup(key, FILTER_TITLES[key], tuple(labels), {c: f"{n} ({counts[c]})" for c, n in labels.items()})
        )
    return tuple(groups)


def default_selection(groups: Iterable[FilterGroup]) -> dict[str, list[str]]:
    """처음 화면: 모두 켬, 다만 기간 끝남은 끔."""
    return {g.key: [c for c in g.codes if c not in DEFAULT_OFF.get(g.key, ())] for g in groups}


def filter_cards(
    cards: Iterable[TechCard], today: date, groups: Iterable[FilterGroup], selection: Mapping[str, Sequence[str]]
) -> list[TechCard]:
    """그룹마다 고른 코드 가운데 하나라도 카드에 있으면 맞다(그룹끼리는 AND). 선택지를 모두 켠 그룹은 거르지 않는다."""
    narrowed = {
        g.key: set(selection.get(g.key, ())) for g in groups if not set(g.codes) <= set(selection.get(g.key, ()))
    }
    return [c for c in cards if all(set(card_codes(c, today)[k]) & chosen for k, chosen in narrowed.items())]


def sort_rows(rows: Iterable[TableRow], sort: str) -> list[TableRow]:
    """모르는 sort 는 시작일 최신순. 같으면 tech_id 순."""
    items = list(rows)
    if sort == "start_asc":
        items.sort(key=lambda r: (r.start, r.tech_id))
    elif sort == "end_asc":  # 기간 끝난 줄과 종료일 없는 줄은 뒤로
        items.sort(key=lambda r: (r.status == "ended", r.end is None, r.end or date.max, r.tech_id))
    elif sort == "name":
        items.sort(key=lambda r: (r.name.casefold(), r.tech_id))
    else:
        items.sort(key=lambda r: r.tech_id)
        items.sort(key=lambda r: r.start, reverse=True)
    return items


def select_rows(
    cards: Iterable[TechCard],
    makers: Mapping[str, Maker],
    today: date,
    groups: Sequence[FilterGroup],
    selection: Mapping[str, Sequence[str]],
    sort: str,
    adopters: Mapping[str, Sequence[Adopter]] | None = None,
) -> list[TableRow]:
    """검색을 거친 카드에 선택을 적용해 정렬한 표 줄."""
    return sort_rows(
        (table_row(c, makers, today, adopters) for c in filter_cards(cards, today, groups, selection)), sort
    )


def unknown_company_count(rows: Iterable[TableRow]) -> int:
    return sum(1 for r in rows if r.company == UNKNOWN)


# ---------------------------------------------------------------- 검색


def search_cards(
    cards: Sequence[TechCard],
    query: str,
    synonyms: Mapping[str, Sequence[str]],
    makers: Mapping[str, Maker],
    *,
    today: date,
    adopters: Mapping[str, Sequence[Adopter]] | None = None,
) -> list[TechCard]:
    """기술명·제품·본문 검색(medtech.search)에 식약처에서 받은 업체·제품명도 대상으로 더한다. 빈 검색어는 전체.

    낱말마다 자기 자신이나 동의어가 기술 글·제품 줄·업체·제품명 가운데 어딘가에 있으면 맞다(낱말은 AND).
    허가번호 모양의 검색어는 medtech.search 의 규칙만 따른다.
    """
    if not query.strip():
        return list(cards)
    hit_ids = {h.card.item.tech_id for h in medtech.search(cards, query, synonyms, today=today)}
    words = [w for w in query.split() if normalize_text(w)]
    alternatives = [(w, *synonyms.get(normalize_text(w), ())) for w in words]
    found: list[TechCard] = []
    for card in cards:
        if card.item.tech_id in hit_ids:
            found.append(card)
            continue
        if not words or medtech._is_permit_query(query):
            continue
        texts = [t for ts in medtech._place_texts(card).values() for t in ts]
        for product in card.item.products:
            maker = makers.get(permit_key(product.permit_number))
            if maker:
                texts.extend(t for t in (maker.company, maker.product_name) if t)
        for a in (adopters or {}).get(card.item.tech_id, ()):  # 병원 줄의 detail(병원 종류)은 찾지 않는다
            texts.extend(t for t in ((a.name, a.detail) if a.kind == "product" else (a.name,)) if t)
        if all(any(medtech._word_in_text(a, t) for a in alts for t in texts) for alts in alternatives):
            found.append(card)
    return found


# ---------------------------------------------------------------- HTML 조각과 엑셀(CSV)


def status_pill_html(status: PeriodStatus) -> str:
    text, tone = STATUS_TEXT[status]
    return f'<span class="pc-pill pc-{esc(tone)}">{esc(text)}</span>'


def start_cell_html(row: TableRow) -> str:
    end = f'<div class="pc-subtitle">~ {esc(date_dots(row.end))}</div>' if row.end else ""
    return f'<div>{esc(date_dots(row.start))}</div><div>{status_pill_html(row.status)}</div>{end}'


_ALL_NOTICES = "전체 고시 기준"
_RECENT_LI = "list-style:none;white-space:nowrap;overflow:hidden;text-overflow:ellipsis"


def answer_board_cells(cards: Sequence[TechCard], today: date) -> list[BoardCell]:
    """목록 위쪽 답 세 칸. 검색·거르기와 상관없이 넘겨받은 전체 고시 자료로만 센다."""
    soon = medtech.ending_soon(cards, today, days=90)
    if soon:
        first = BoardCell(
            "곧 끝나는 기술", f"{len(soon)}건", "90일 안에 실시 기간 종료",
            note=f"가장 빠른 종료일 {date_dots(soon[0].item.end)} · 종료일이 지나면 고시 기준으로는 실시할 수 없습니다 · {_ALL_NOTICES}",
        )
    else:
        first = BoardCell("곧 끝나는 기술", "0건", "90일 안에 실시 기간 종료", note=f"90일 안에 끝나는 기술이 없습니다 · {_ALL_NOTICES}")

    recent = medtech.recently_started(cards, today, limit=4)
    if recent:
        lines = "".join(
            f'<li style="{_RECENT_LI}">{c.item.start.month:02d}.{c.item.start.day:02d} · '
            f"{esc(c.curation.easy_name if c.curation else c.item.title)}</li>"
            for c in recent
        )
        second = BoardCell(
            "최근에 시작한 기술", date_dots(recent[0].item.start), "가장 최근 시작",
            body_html=f'<ul style="margin:.25rem 0;padding:0">{lines}</ul>', note=_ALL_NOTICES,
        )
    else:
        second = BoardCell("최근에 시작한 기술", "—", note=f"고시 기간 중인 기술이 없습니다 · {_ALL_NOTICES}")

    counts = {"active": 0, "upcoming": 0, "ended": 0}
    for card in cards:
        counts[period_status(card.item, today)] += 1
    third = BoardCell(
        "고시상 실시 기간 중인 기술", f"{counts['active']}건",
        note=f"시작 예정 {counts['upcoming']}건 · 기간 끝남 {counts['ended']}건 · 기관·대상 조건은 상세에서 · {_ALL_NOTICES}",
    )
    return [first, second, third]


def tech_cell_html(row: TableRow) -> str:
    return f'<div><b>{esc(row.name)}</b></div><div class="pc-subtitle">{esc(row.sub)}</div>'


# 폭 640px 이하에서 Streamlit 은 열을 세로로 쌓는다: 머리줄은 숨기고 칸마다 이름을 붙인다
_TABLE_CSS = (
    "<style>.mt-thead{display:grid;gap:1rem;font-size:.875rem;opacity:.6}"
    ".mt-label{display:none}"
    ".mt-more{display:inline}.mt-more summary{cursor:pointer;color:var(--pc-primary)}"
    ".mt-more ul{margin:.25rem 0 0 1rem;padding:0}"
    "@media (max-width:640px){.mt-thead{display:none}"
    ".mt-label{display:inline;font-size:.8rem;opacity:.6}}</style>"
)


def table_head_html(widths: Sequence[float]) -> str:
    """표 머리줄. st.columns 와 같은 비율의 격자라 넓은 화면에서 칸과 줄이 맞는다."""
    if len(widths) != len(COLUMN_TITLES) + 1:  # 마지막은 열기 버튼 칸
        raise ValueError("widths must have one entry per column plus the open button")
    grid = " ".join(f"{w}fr" for w in widths)
    cells = "".join(f"<div>{esc(t)}</div>" for t in (*COLUMN_TITLES, ""))
    return f'{_TABLE_CSS}<div class="mt-thead" style="grid-template-columns:{grid}">{cells}</div>'


SOLE_COMPANY_TAG = "고시 업체 1곳"


def company_cell_html(row: TableRow, label: str = "") -> str:
    """업체 칸. 고시에 업체가 한 곳뿐이면 작은 표시를 붙이고, 여럿이면 눌러서 모두 본다."""
    tag = " " + pill_html(SOLE_COMPANY_TAG, "info") if row.notice_company_count == 1 else ""
    return list_cell_html(row.company, row.company_list, label, tag)


def list_cell_html(text: str, names: Sequence[str], label: str = "", tail_html: str = "") -> str:
    """「첫 이름 외 k」 칸. 이름이 둘 이상이면 눌러서 나머지를 펼친다(HTML details, 다시 그리지 않음)."""
    if len(names) < 2:
        return plain_cell_html(text, label, tail_html)
    head = f'<span class="mt-label">{esc(label)} · </span>' if label else ""
    items = "".join(f"<li>{esc(n)}</li>" for n in names)
    return (
        f'<div>{head}<details class="mt-more"><summary>{esc(text)}</summary>'
        f"<ul>{items}</ul></details>{tail_html}</div>"
    )


def plain_cell_html(text: str, label: str = "", tail_html: str = "") -> str:
    """tail_html 은 이 모듈이 만든 HTML 만 받는다(이스케이프하지 않음)."""
    head = f'<span class="mt-label">{esc(label)} · </span>' if label else ""
    return f"<div>{head}{esc(text)}{tail_html}</div>"


def maker_html(product: NoticeProduct, makers: Mapping[str, Maker]) -> str:
    """상세의 제품 줄 아래: 식약처에서 받은 업체·제품명. 못 받았으면 못 받았다고 쓴다."""
    maker = makers.get(permit_key(product.permit_number))
    lines = []
    if maker and maker.company:
        lines.append(f"업체(식약처) · {esc(maker.company)}")
    if maker and maker.product_name:
        lines.append(f"제품명(식약처) · {esc(maker.product_name)}")
    if not lines:
        lines.append("식약처 자료에서 업체·제품명을 찾지 못했습니다.")
    return '<div class="pc-subtitle">' + "<br>".join(lines) + "</div>"


def source_html(metas: Sequence[NoticeMeta]) -> str:
    """출처 줄: 고시마다 고시번호 · 시행일 · 원문 링크, 끝에 자료 기준일. 원문 주소는 http(s) 일 때만 링크로 만든다."""
    parts = []
    for meta in metas:
        url = meta.source_url.strip()
        link = (
            f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">원문 보기</a>'
            if url.lower().startswith(("https://", "http://"))
            else esc(url)
        )
        label = medtech.TRACK_LABELS.get(meta.track, meta.track)
        parts.append(
            f"{esc(label)} 고시 {esc(meta.notice_no)} · 시행 {esc(date_dots(meta.effective_date))} · {link}"
        )
    as_of = max((m.data_as_of for m in metas), default=None)
    if as_of:
        parts.append(f"자료 기준일 {esc(date_dots(as_of))}")
    return '<div class="pc-subtitle">' + "<br>".join(parts) + "</div>"


TRACK_HELP_TITLE = "혁신의료기술 · 평가유예 신의료기술이란? (청구·업체 표시 기준)"
_TRACK_HELP = (
    (
        "혁신의료기술",
        (
            "안전성은 확인됐지만 효과를 입증할 임상 근거가 아직 부족한 기술 가운데, 가치가 커서 먼저 쓰도록 허용한 기술입니다.",
            "고시에 정한 기간 동안, 신청인이 한국보건의료연구원에 신고·접수한 병원에서만 씁니다(기술에 따라 종합병원·상급종합병원만).",
            "쓰는 동안 근거를 모으고 기간이 끝나면 다시 평가받습니다. 고시에 제품 이름이 없어, 일부만 언론 보도로 회사·제품을 확인했습니다.",
            "청구(인공지능 기반 기술): 급여·비급여는 업체가 골라 정하고, 결정신청은 병원이 합니다(업체가 병원을 모아 한꺼번에 낼 수도 있음). "
            "병원은 처음 쓴 날부터 30일 안에 결정신청을 해야 하며, 그 안에 신청하면 수가가 고시될 때까지 한시적 비급여로 받습니다. "
            "심평원 평가 뒤 급여·비급여 목록에 올라갑니다.",
            "비급여로 정해진 인공지능 기술은 병원이 적용 금액을 심평원에 신고하고(바뀌면 다시 신고), "
            "청구서에는 비급여 코드를 금액 0원으로 적어 냅니다. 인공지능이 아닌 기술의 청구 기준은 여기서 확인하지 못했습니다.",
        ),
    ),
    (
        "평가유예 신의료기술",
        (
            "식약처 허가를 받은 의료기기를 쓰는 기술을, 신의료기술평가를 받기 전에 먼저 쓰게 한 제도입니다.",
            "병원은 처음 쓴 날부터 30일 안에 요양급여 결정을 신청해야 하고, 환자에게 미리 설명하고 비급여 비용을 알린 뒤 문서로 동의를 받아야 합니다.",
            "유예 기간은 고시마다 다르고 연장되기도 합니다. 고시에 제품(허가번호)이 적혀 있어 업체를 바로 알 수 있습니다.",
            "청구: 유예 기간에는 비급여로 받고, 결정신청 결과에 따라 급여 여부가 정해집니다.",
        ),
    ),
    (
        "고시에 업체·제품이 적히는 기준",
        (
            "평가유예 신의료기술은 특정 의료기기를 쓰는 기술이라, 고시 별표의 「평가 유예 대상 의료기기 목록」에 업체·제품·허가번호가 적힙니다.",
            "같은 기술에 다른 회사 제품이 나중에 함께 오르기도 합니다(예: 심정지 위험 감시 기술에 두 회사 제품).",
            "혁신의료기술 고시는 기술·목적·대상·방법·기간·실시기관만 정하고 제품은 적지 않습니다. "
            "실시기관이 신청인이 신고한 병원이라, 실제로는 신청한 회사 제품을 쓰는 경우가 많은 것으로 보입니다(추정).",
            "표의 「고시 업체 1곳」은 고시 목록에 업체가 한 곳뿐이라는 뜻입니다. 「단독 공급」이라는 공식 제도는 찾지 못했으니, "
            "다른 제품도 쓸 수 있는지는 고시 원문과 업체에 확인하세요.",
        ),
    ),
)
_TRACK_HELP_SOURCES = (
    ("고시 원문(위 「원문 보기」)의 실시기관·비고", ""),
    ("보건복지부 보도자료(2022.1.27, 평가유예 제도 개선)", "https://m.korea.kr/briefing/pressReleaseView.do?newsId=156493684"),
    ("한국보건의료연구원 「한눈에 보는 선진입 의료기술」", "https://www.neca.re.kr/download.do?uuid=a6dbb8e6-1de3-48c6-b51e-b0d62490387c.pdf"),
    (
        "심평원 「혁신의료기술의 요양급여 여부 평가 가이드라인 – 인공지능 기반」(2023.8)",
        "https://www.hira.or.kr/bbs/157/2023/08/BZ202308259003306.pdf",
    ),
    ("평가유예 신의료기술 고시 별표(법제처)", "https://www.law.go.kr/LSW/flDownload.do?flSeq=170546073"),
    ("평가유예 고시 전문(법제처, 여러 업체가 함께 오른 예)", "https://www.law.go.kr/LSW/flDownload.do?flSeq=170520357"),
)


def _link(text: str, url: str) -> str:
    if url.lower().startswith(("https://", "http://")):
        return f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(text)}</a>'
    return esc(text)


def track_help_html() -> str:
    """목록 위 접는 칸: 두 제도의 뜻과 출처."""
    parts = []
    for name, lines in _TRACK_HELP:
        items = "".join(f"<li>{esc(line)}</li>" for line in lines)
        parts.append(f"<p><b>{esc(name)}</b></p><ul>{items}</ul>")
    sources = " · ".join(_link(text, url) for text, url in _TRACK_HELP_SOURCES)
    parts.append(f'<div class="pc-subtitle">출처: {sources}</div>')
    return "".join(parts)


ADOPTERS_TITLE = "실제 제품·도입 병원 (언론 보도 기준)"
ADOPTERS_NOTE = "언론 보도·보도자료로 확인한 것만 적었습니다. 지금도 쓰는지, 다른 병원도 쓰는지는 업체에 확인하세요."
ADOPTERS_EMPTY = "언론 보도에서 확인한 제품·도입 병원이 아직 없습니다."


def adopters_html(tech_id: str, adopters: Mapping[str, Sequence[Adopter]]) -> str:
    """상세 화면: 보도로 확인한 제품과 도입 병원, 줄마다 출처 링크."""
    products = adopters_of(adopters, tech_id, "product")
    hospitals = adopters_of(adopters, tech_id, "hospital")
    body = []
    if products:
        items = "".join(
            f"<li>{esc(a.name)}{' — ' + esc(a.detail) if a.detail else ''} · {_link('출처', a.source)}</li>"
            for a in products
        )
        body.append(f"<p><b>제품</b></p><ul>{items}</ul>")
    if hospitals:
        items = "".join(
            f"<li>{esc(a.name)}"
            + (f" ({esc(', '.join(x for x in (a.detail, a.since and a.since + ' 보도') if x))})" if a.detail or a.since else "")
            + f" · {_link('출처', a.source)}</li>"
            for a in hospitals
        )
        body.append(f"<p><b>도입 병원</b></p><ul>{items}</ul>")
    if not body:
        body.append(f"<p>{esc(ADOPTERS_EMPTY)}</p>")
    checked = max((a.checked_on for a in (*products, *hospitals)), default="")
    note = ADOPTERS_NOTE + (f" (확인일 {checked})" if checked else "")
    return (
        f'<div class="pc-section-title">{esc(ADOPTERS_TITLE)}</div>'
        + "".join(body)
        + f'<div class="pc-subtitle">{esc(note)}</div>'
    )


def count_text(shown: int, total: int, query: str) -> str:
    text = f"조건에 맞는 기술 {shown}건 / 전체 {total}건"
    return f"{text} · '{query}' 검색 결과 {shown}건" if query else text


def empty_html(query: str) -> str:
    where = f"'{esc(query)}'을(를) " if query else ""
    return f"<div class='pc-subtitle'>{where}찾지 못했습니다. 다른 낱말로 찾거나 「{esc(RESET_LABEL)}」를 눌러 보세요.</div>"


def _csv_cell(text: str) -> str:
    """엑셀이 수식으로 읽는 글자(= + - @)로 시작하는 칸은 앞에 '를 붙인다."""
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def csv_bytes(rows: Sequence[TableRow]) -> bytes:
    """지금 보이는 표를 그대로(열 이름·칸 글자 모두 화면과 같다, 수식 방지 ' 만 예외). 엑셀에서 한글이 깨지지 않게 utf-8-sig."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(COLUMN_TITLES)
    for r in rows:
        writer.writerow([_csv_cell(c) for c in (r.start_text, r.tech_text, r.company, r.product, r.hospitals)])
    return buffer.getvalue().encode("utf-8-sig")


# 이 모듈을 바꿀 때마다 1 올린다(페이지의 숫자도 같이). 재시작 없이 배포된 앱의 페이지가 옛 사본을 보고 다시 읽는다.
# 맨 끝에 둔다: 다시 읽는 도중에는 아직 옛 값이라 다른 세션도 끝까지 다시 읽힌 뒤에만 새 값으로 본다.
VIEW_VERSION = 11
