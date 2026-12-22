"""신의료기술 고시 화면의 순수 함수: 스위치, 화면 상태, 자료 읽기 열쇠, HTML 조각, 의료기기 화면으로 넘기는 값.

Streamlit 화면은 pages/23_의료기술_지도.py 다. 계약은 docs/plans/2026-12-17-medtech-map.md 6장 Run 2 와
docs/metrics/medtech.md 를 따른다. 고시와 자료에서 온 글자는 모두 theme.esc() 를 거친다.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, MutableMapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import quote
from zoneinfo import ZoneInfo

import streamlit as st

from purchase_price.services.medical_lookup_handoff import (
    MEDICAL_LOOKUP_APPLIED_KEY,
    MEDICAL_LOOKUP_HANDOFF_KEY,
    WIDGET_MANUFACTURER,
    WIDGET_MODEL,
    WIDGET_PRODUCT,
    WIDGET_SAFETY_COMPANY,
    WIDGET_SAFETY_MODEL,
    WIDGET_SAFETY_PERMITS,
    WIDGET_UDI,
    MedicalLookupHandoff,
)
from purchase_price.services.medtech import (
    AREA_LABELS,
    KIND_LABELS,
    TRACK_LABELS,
    NoticeProduct,
    PeriodStatus,
    SearchHit,
    TechCard,
    period_status,
)
from purchase_price.ui.theme import esc, notice_html

SWITCH = "PRICE_CHECK_MEDTECH_MAP"
# 표식: 이 값이 없는 옛 모듈(값이 1 일 때만 켜지는 enabled)이 운영 프로세스에 남아 있으면 Home.py 가 다시 읽는다.
MEDTECH_MAP_DEFAULT_ON_V1 = True
# 2026-12-22: 의료기기 화면으로 제품을 넘길 때 「심평원 신고 사례」 탭의 옛 결과도 지운다.
MEDTECH_MAP_HIRA_REPORT_SLOT_V1 = True
HANDOFF_SOURCE = "신의료기술 고시"
LOAD_ERROR_TEXT = "자료를 읽지 못했습니다"
OFF_TEXT = "신의료기술 고시 화면은 아직 공개되지 않았습니다."
UNCLASSIFIED = "분류 전"
ALL_KINDS = "전체"

PERIOD_TEXT: dict[PeriodStatus, tuple[str, str]] = {
    "active": ("고시 기간 중", "ok"),
    "ended": ("고시상 종료일 지남 · 현재 상태 확인 필요", "warn"),
    "upcoming": ("시작 전", "info"),
}
NO_PRODUCT_TEXT = "고시에 제품명이 없습니다. 해당 여부는 업체에 고시번호를 확인해 주세요."
NO_MODEL_TEXT = "모델명을 입력해 조회해 주세요."
LOOKUP_GUIDE_TEXT = "허가 조회는 품목명을 넣어야 하고, 회수 확인은 '안전·공급사' 탭에서 합니다."
FOOTER_TEXTS = (
    "고시에 실린 기술 기준이며 국내 전체 목록이 아닙니다.",
    "공개 자료를 모은 화면입니다. 성능 비교나 도입 판단 자료가 아닙니다.",
)

# pages/4_의료기기_조회.py 안에 글자로만 있고 상수가 없는 입력칸(안전 탭의 품목명, 심평원 신고 사례 탭). 그 화면이 바뀌면 같이 고친다.
_SAFETY_PRODUCT_WIDGET = "medical_safety_product"
_HIRA_REPORT_WIDGET = "medical_hira_report_text"
_LOOKUP_INPUT_KEYS = (
    WIDGET_PRODUCT,
    WIDGET_MODEL,
    WIDGET_MANUFACTURER,
    WIDGET_SAFETY_MODEL,
    WIDGET_SAFETY_PERMITS,
    WIDGET_SAFETY_COMPANY,
    WIDGET_UDI,
    _SAFETY_PRODUCT_WIDGET,
    _HIRA_REPORT_WIDGET,
    MEDICAL_LOOKUP_APPLIED_KEY,
)
# 같은 화면의 조회 결과 저장칸(허가·시장조사, 안전 회수, 공급사, UDI, 심평원 신고 사례)과 각 칸의 「다시 시도」 표시. 시험이 화면의 *_SLOT 과 견준다.
_RESULT_SLOTS = (
    "device_market_v1", "device_recall_v1", "device_company_v1", "device_udi_v1", "device_hira_report_v1",
)
_LOOKUP_RESULT_KEYS = tuple(k for slot in _RESULT_SLOTS for k in (slot, f"{slot}::retry"))


# ---------------------------------------------------------------- 스위치와 화면 상태


def enabled() -> bool:
    """기본은 켬. `PRICE_CHECK_MEDTECH_MAP` 값(앞뒤 공백 뺀)이 `0` 일 때만 꺼진다(TOML 숫자 0 도).

    Streamlit 설정값(st.secrets)에 키가 있으면 빈 값·공백이어도 그 값을 쓰고(빈 값은 켬), 키가 없거나 설정 파일이 없을 때만
    환경변수를 본다. Streamlit 이 설정 파일의 최상위 값을 환경변수에 덮어쓰므로(secrets.py) 빈 값일 때 환경변수는 이미 지워져 있다.
    다른 스위치와 같은 관례다(ui/equipment_radar.py).
    """
    value: object
    try:
        value = st.secrets.get(SWITCH)
    except (FileNotFoundError, KeyError):
        value = None
    if value is None:
        value = os.environ.get(SWITCH)
    return value is None or str(value).strip() != "0"


@dataclass(frozen=True)
class Screen:
    kind: Literal["home", "area", "search", "tech"]
    value: str = ""


def screen_state(params: dict[str, str]) -> Screen:
    """주소의 값 가운데 하나만 쓴다: tech > q > area > 첫 화면. 없는 분야 코드는 첫 화면이다."""
    tech = (params.get("tech") or "").strip()
    if tech:
        return Screen("tech", tech)
    query = (params.get("q") or "").strip()
    if query:
        return Screen("search", query)
    area = (params.get("area") or "").strip()
    if area in AREA_LABELS:
        return Screen("area", area)
    return Screen("home")


def today_kst() -> date:
    """오늘(한국 시간). services/news_radar_budget.kst_today 는 뉴스(Track H) 모듈이라 가격 쪽 화면이 가져오지 못한다."""
    return datetime.now(ZoneInfo("Asia/Seoul")).date()


def data_stamp(data_dir: Path) -> tuple[int | None, ...]:
    """세 자료 파일의 수정 시각. 자료 캐시 열쇠에 넣어 매달 바꾼 자료가 옛 값으로 남지 않게 한다."""
    stamp: list[int | None] = []
    for name in ("notices.json", "curation.csv", "synonyms.csv"):
        try:
            stamp.append((Path(data_dir) / name).stat().st_mtime_ns)
        except OSError:
            stamp.append(None)
    return tuple(stamp)


# ---------------------------------------------------------------- 거르기와 묶기


def kind_matches(card: TechCard, kind: str | None) -> bool:
    """종류 거르기는 분류된 항목에만 걸린다. kind 가 None(전체)이 아니면 「분류 전」은 빠진다."""
    return kind is None or (card.curation is not None and card.curation.kind == kind)


def filter_kind(cards: Iterable[TechCard], kind: str | None) -> list[TechCard]:
    return [c for c in cards if kind_matches(c, kind)]


def filter_hits(hits: Iterable[SearchHit], kind: str | None) -> list[SearchHit]:
    return [h for h in hits if kind_matches(h.card, kind)]


def unclassified(cards: Iterable[TechCard], today: date) -> list[TechCard]:
    """분류 전 항목. 고시 기간 중인 것을 먼저, 그다음 시작일 최신순."""
    rows = sorted((c for c in cards if c.curation is None), key=lambda c: c.item.tech_id)
    rows.sort(key=lambda c: c.item.start, reverse=True)
    rows.sort(key=lambda c: period_status(c.item, today) != "active")
    return rows


def area_cards(cards: Iterable[TechCard], area: str, today: date) -> list[TechCard]:
    rows = sorted(
        (c for c in cards if c.curation and area in c.curation.areas), key=lambda c: c.item.tech_id
    )
    rows.sort(key=lambda c: c.item.start, reverse=True)
    rows.sort(key=lambda c: period_status(c.item, today) != "active")
    return rows


def area_button_label(area: str, count: int) -> str:
    return f"{AREA_LABELS[area]} · {count}건"


def area_order(counts: dict[str, int]) -> list[str]:
    """많은 순. 같으면 분야 목록의 순서."""
    order = list(AREA_LABELS)
    return sorted(order, key=lambda a: (-counts.get(a, 0), order.index(a)))


def display_name(card: TechCard) -> str:
    """확인된 쉬운 이름, 없으면 고시 기술명 그대로."""
    return card.curation.easy_name if card.curation else card.item.title


# ---------------------------------------------------------------- 의료기기 화면으로 넘기기


def product_handoff(product: NoticeProduct) -> MedicalLookupHandoff:
    """누른 제품 하나의 모델명과 번호만 넘긴다. 다른 제품·품목명·업체는 넣지 않는다."""
    permits = (product.permit_number,) if product.permit_number.strip() else ()
    return MedicalLookupHandoff(
        model_name=product.model_name, permit_numbers=permits, source=HANDOFF_SOURCE
    )


def stage_handoff(session_state: MutableMapping, handoff: MedicalLookupHandoff) -> None:
    """의료기기 화면의 입력칸과 저장된 조회 결과·재시도 표시를 먼저 비운 뒤 넘김 값을 둔다.

    비우지 않으면 앞서 본 제품의 값이 남고, 「다시 시도」 가 이전 모델로 조회해 새 허가번호를 붙인다.
    """
    for key in (*_LOOKUP_INPUT_KEYS, *_LOOKUP_RESULT_KEYS):
        session_state.pop(key, None)
    session_state[MEDICAL_LOOKUP_HANDOFF_KEY] = handoff.to_state()


def handoff_note(product: NoticeProduct) -> str:
    """단추 옆 안내. 「확인했다」로 읽히는 말은 쓰지 않는다."""
    return f"{NO_MODEL_TEXT} {LOOKUP_GUIDE_TEXT}" if not product.model_name else LOOKUP_GUIDE_TEXT


# ---------------------------------------------------------------- HTML 조각 (모든 글자는 esc)


def date_text(value: date) -> str:
    return f"{value.year}년 {value.month}월 {value.day}일"


def _pill(text: str, tone: str) -> str:
    return f'<span class="pc-pill pc-{esc(tone)}">{esc(text)}</span>'


def period_pill_html(card: TechCard, today: date) -> str:
    text, tone = PERIOD_TEXT[period_status(card.item, today)]
    return _pill(text, tone)


def _tags(card: TechCard) -> str:
    tags = [TRACK_LABELS[card.item.track]]
    if card.curation:
        tags.append(KIND_LABELS[card.curation.kind])
        tags.extend(AREA_LABELS[a] for a in card.curation.areas)
    else:
        tags.append(UNCLASSIFIED)
    return "".join(f'<span class="pc-chip">{esc(t)}</span>' for t in tags)


def row_html(card: TechCard, today: date, matched_on: str = "") -> str:
    """목록의 한 줄: 이름, 제도 이름, 기간 상태, 제품 수."""
    products = len(card.item.products)
    product_text = f"제품 {products}개" if products else "제품 없음"
    where = {"title": "기술명", "product": "제품", "body": "본문"}.get(matched_on, "")
    found = f'<span class="pc-chip">맞은 곳 · {esc(where)}</span>' if where else ""
    return (
        f'<div><b>{esc(display_name(card))}</b></div>'
        f'<div class="pc-chips">{_tags(card)}{found}'
        f'<span class="pc-chip">{esc(product_text)}</span></div>'
        f'<div>{period_pill_html(card, today)}'
        f' <span class="pc-subtitle">{esc(date_text(card.item.start))} ~ {esc(date_text(card.item.end))}</span></div>'
    )


def card_head_html(card: TechCard) -> str:
    """① 이름, 분야, 종류, 고시 기술명 원문."""
    return (
        f'<div class="pc-eyebrow">{esc(TRACK_LABELS[card.item.track])}</div>'
        f'<div class="pc-title">{esc(display_name(card))}</div>'
        f'<div class="pc-chips">{_tags(card)}</div>'
        f'<div class="pc-subtitle">고시 기술명 원문 · {esc(card.item.title)}</div>'
    )


def _multiline(value: str) -> str:
    """고시의 줄바꿈을 <br> 로. 빈 줄이 들어 있어도 마크다운이 HTML 덩어리를 끊지 못한다."""
    return "<br>".join(esc(line.rstrip()) for line in value.strip().splitlines())


def _section(title: str, body_html: str) -> str:
    return f'<div class="pc-section-title">{esc(title)}</div>{body_html}'


def card_use_html(card: TechCard) -> str:
    """② 사용목적과 사용대상."""
    item = card.item
    rows = (("사용목적", item.purpose), ("사용대상", item.target), ("사용방법", item.method))
    body = "".join(
        f'<p><b>{esc(label)}</b><br>{_multiline(text)}</p>' for label, text in rows if text.strip()
    )
    return _section("쓰임새", body)


def card_products_title_html() -> str:
    return f'<div class="pc-section-title">{esc("고시에 실린 제품")}</div>'


def no_product_html() -> str:
    return notice_html(esc(NO_PRODUCT_TEXT), "info", "i")


def product_html(product: NoticeProduct) -> str:
    """③ 제품 줄 원문. 허가번호는 따로 보인다."""
    permit = (
        f'<span class="pc-chip">허가번호 · {esc(product.permit_number)}</span>'
        if product.permit_number
        else ""
    )
    model = f'<span class="pc-chip">모델명 · {esc(product.model_name)}</span>' if product.model_name else ""
    return (
        f'<div class="pc-card"><div>{_multiline(product.raw_text)}</div>'
        f'<div class="pc-chips">{permit}{model}</div></div>'
    )


def handoff_note_html(product: NoticeProduct) -> str:
    return f'<div class="pc-subtitle">{esc(handoff_note(product))}</div>'


def card_period_html(card: TechCard, today: date) -> str:
    """④ 제도와 기간, 기간 상태."""
    item = card.item
    body = (
        f"<p>{esc(TRACK_LABELS[item.track])} · {esc(date_text(item.start))} ~ {esc(date_text(item.end))}</p>"
        f"<p>{period_pill_html(card, today)}</p>"
    )
    if item.remarks.strip():
        body += f"<p><b>비고</b><br>{_multiline(item.remarks)}</p>"
    return _section("제도와 기간", body)


def card_institution_html(card: TechCard) -> str:
    """⑤ 실시기관 원문."""
    return _section("실시기관", f"<p>{_multiline(card.item.institution)}</p>")


def card_source_html(card: TechCard) -> str:
    """⑥ 고시번호, 원문 링크, 자료 기준일. 원문 주소는 http(s) 일 때만 링크로 만든다."""
    url = card.source_url.strip()
    link = (
        f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">고시 원문 보기</a>'
        if url.lower().startswith(("https://", "http://"))
        else esc(url)
    )
    return _section(
        "출처",
        f"<p>{esc(card.notice_no)} · {link}<br>자료 기준일 · {esc(date_text(card.data_as_of))}</p>",
    )


def not_found_html(query: str, as_of: date) -> str:
    """찾지 못함. 기준일이 들어간다."""
    return notice_html(
        f"{esc(date_text(as_of))}까지 모은 자료에서 '{esc(query)}'을(를) 찾지 못했습니다. "
        "고시에 실린 기술 기준이며, 다른 낱말로도 찾아 보세요.",
        "muted",
        "?",
    )


def confirming_html() -> str:
    """확인된 항목이 하나도 없을 때 분야 판 대신 보여 주는 한 줄."""
    return notice_html(
        esc("이름과 분야를 확인하는 중입니다. 확인이 끝나기 전에는 고시 기술명 그대로 보여 드립니다."), "info", "i"
    )


def unknown_tech_html(tech_id: str) -> str:
    return notice_html(f"'{esc(tech_id)}' 번호의 기술을 찾지 못했습니다. 목록으로 돌아가 다시 골라 주세요.", "warn")


def price_search_link_html(query: str) -> str:
    """검색 결과 아래의 「가격 조사에서 찾기」 링크. 다른 화면으로 가므로 HTML 링크다."""
    return (
        f'<a href="./?q={esc(quote(query, safe=""))}">가격 조사에서 \'{esc(query)}\' 찾기</a>'
    )


def load_error_html(error_name: str) -> str:
    return notice_html(
        f"{esc(LOAD_ERROR_TEXT)} ({esc(error_name)}). 잠시 뒤 다시 열어 주세요. 같은 안내가 계속 나오면 담당자에게 알려 주세요.",
        "danger",
    )


def footer_html(as_of: date) -> str:
    """맨 아래 안내. 누락 신고 연락처 줄은 소유자 결정(2026-12-18)으로 넣지 않는다."""
    lines = (f"자료 기준일 · {date_text(as_of)}", *FOOTER_TEXTS)
    return '<div class="pc-sidefoot">' + "<br>".join(esc(line) for line in lines) + "</div>"
