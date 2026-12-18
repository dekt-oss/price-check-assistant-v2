"""「신의료기술 고시」 첫 화면(표 한 장)의 순수 함수: 업체·제품 자료 읽기, 표 줄 만들기, 검색, 엑셀(CSV) 받기.

Streamlit 화면은 pages/23_의료기술_지도.py 다. 계약은 docs/plans/2026-12-17-medtech-map.md 의 Run 4 장을 따른다.
이미 떠 있는 프로세스는 services/medtech.py·ui/medtech_map.py 의 옛 모듈을 들고 있을 수 있다(Home.py 가 medtech_map 만 다시 읽는다).
그래서 Run 4 에서 새로 생긴 것은 이 새 모듈에만 둔다. 고시와 자료에서 온 글자는 모두 esc() 를 거친다.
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
from purchase_price.ui.theme import esc

TITLE = "최신 신의료기술 고시"
EYEBROW = "구매 업무"
SUBTITLE = (
    "보건복지부 고시로 새로 쓸 수 있게 된 의료기술과 업체·제품을 최신순으로 보여 줍니다. "
    "이 장비·검사가 고시된 기술인가, 어느 회사 제품인가를 확인할 때 쓰세요."
)
SEARCH_PLACEHOLDER = "기술 이름, 업체, 제품 이름으로 찾기"
SHOW_ENDED_LABEL = "기간 끝난 기술도 보기"
DOWNLOAD_LABEL = "엑셀로 받기"
DOWNLOAD_FILE_NAME = "신의료기술_고시.csv"
BACK_TEXT = "← 목록으로"
UNKNOWN = "확인 안 됨"
NO_PRODUCT = "고시에 제품 없음(병원 신고제)"
NO_COMPANY = "—"
COLUMN_TITLES = ("시작일", "기술", "업체", "제품")
OPEN_BUTTON = "›"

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


def company_cell(card: TechCard, makers: Mapping[str, Maker]) -> str:
    """겹치지 않는 업체 이름 가운데 첫 번째 + ' 외 k'. 제품 줄이 없으면 「—」, 업체를 모르면 「확인 안 됨」."""
    if not card.item.products:
        return NO_COMPANY
    names = _unique(product_company(p, makers) for p in card.item.products)
    if not names:
        return UNKNOWN
    return names[0] + (f" 외 {len(names) - 1}" if len(names) > 1 else "")


def product_cell(card: TechCard, makers: Mapping[str, Maker]) -> str:
    """첫 제품 + ' 외 n'(n = 나머지 제품 줄 수). 제품 줄이 없으면 「고시에 제품 없음(병원 신고제)」."""
    products = card.item.products
    if not products:
        return NO_PRODUCT
    first = product_label(products[0], makers, short=True) or UNKNOWN
    return first + (f" 외 {len(products) - 1}" if len(products) > 1 else "")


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


def table_row(card: TechCard, makers: Mapping[str, Maker], today: date) -> TableRow:
    item = card.item
    return TableRow(
        tech_id=item.tech_id,
        start=item.start,
        status=period_status(item, today),
        name=card.curation.easy_name if card.curation else item.title,
        track=medtech.TRACK_LABELS[item.track],
        original=item.title,
        company=company_cell(card, makers),
        product=product_cell(card, makers),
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
    rows.sort(key=lambda r: r.tech_id)
    rows.sort(key=lambda r: r.start, reverse=True)
    return rows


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
        if all(any(medtech._word_in_text(a, t) for a in alts for t in texts) for alts in alternatives):
            found.append(card)
    return found


# ---------------------------------------------------------------- HTML 조각과 엑셀(CSV)


def status_pill_html(status: PeriodStatus) -> str:
    text, tone = STATUS_TEXT[status]
    return f'<span class="pc-pill pc-{esc(tone)}">{esc(text)}</span>'


def start_cell_html(row: TableRow) -> str:
    return f'<div>{esc(date_dots(row.start))}</div><div>{status_pill_html(row.status)}</div>'


def tech_cell_html(row: TableRow) -> str:
    return f'<div><b>{esc(row.name)}</b></div><div class="pc-subtitle">{esc(row.sub)}</div>'


def plain_cell_html(text: str) -> str:
    return f"<div>{esc(text)}</div>"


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


def count_text(rows: Sequence[TableRow], *, include_ended: bool, query: str) -> str:
    scope = "전체" if include_ended else "기간 중·예정"
    return f"'{query}' 검색 결과 {len(rows)}건" if query else f"{scope} 기술 {len(rows)}건"


def empty_html(query: str) -> str:
    where = f"'{esc(query)}'을(를) " if query else ""
    return f"<div class='pc-subtitle'>{where}찾지 못했습니다. 다른 낱말로 찾거나 「{esc(SHOW_ENDED_LABEL)}」를 켜 보세요.</div>"


def csv_bytes(rows: Sequence[TableRow]) -> bytes:
    """지금 보이는 표를 그대로(열 이름·칸 글자 모두 화면과 같다). 엑셀에서 한글이 깨지지 않게 utf-8-sig."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(COLUMN_TITLES)
    for r in rows:
        writer.writerow([r.start_text, r.tech_text, r.company, r.product])
    return buffer.getvalue().encode("utf-8-sig")
