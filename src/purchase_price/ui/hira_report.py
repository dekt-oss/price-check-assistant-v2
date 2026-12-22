"""「심평원 신고 사례」 표시 글자와 HTML. 화면은 이 함수를 부르기만 한다.

계획: docs/plans/2026-12-22-hira-report-lookup.md 6장. 다른 기관이 신고한 기록을 보여 줄 뿐, 신고해야 하는
장비인지 판정하지 않는다. 자료를 읽지 못한 것과 식약처 확인이 안 끝난 것은 "신고 사례 없음"으로 쓰지 않는다.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from purchase_price.services import hira_report as report
from purchase_price.services.hira_report import HiraReportDataError, ReportLookup, ReportStatus
from purchase_price.ui.theme import TONE_INFO, TONE_MUTED, TONE_WARN, esc, notice_html

SEARCH_LABEL = "허가번호 또는 장비 종류 이름"
SEARCH_PLACEHOLDER = "예: 제인 23-5024 호 / 인공호흡기"
SEARCH_BUTTON = "신고 사례 조회"

STATUS_TEXT = {
    ReportStatus.FOUND: "신고 사례 있음",
    ReportStatus.MIXED: "신고 사례 있음 · 분류 갈림",
    ReportStatus.FEW: "신고 사례 적음",
    ReportStatus.NOT_FOUND: "신고 사례 없음",
    ReportStatus.UNSUPPORTED: "확인할 허가번호 없음",
}
STATUS_NOTE_HTML = {
    ReportStatus.FOUND: "다른 기관이 이 허가번호를 신고한 기록입니다. 신고 대상 여부는 고시 별표 1에서 확인하세요.",
    ReportStatus.MIXED: "기관마다 다른 분류로 신고했습니다. 장비 용도에 맞는 분류를 고시 별표 1에서 확인하세요.",
    ReportStatus.FEW: "신고 기관이 1~2곳뿐이라 잘못 신고된 기록일 수 있습니다.",
    ReportStatus.NOT_FOUND: (
        "<b>신고 대상이 아니라는 뜻이 아닙니다.</b> "
        "새 제품이거나 신고가 빠졌을 수 있으니 장비 종류로 다시 찾아보세요."
    ),
    ReportStatus.UNSUPPORTED: "‘제인23-5024’ 같은 모양의 번호만 심평원 자료에서 찾을 수 있습니다.",
}
_STATUS_TONE = {
    ReportStatus.FOUND: TONE_INFO,
    ReportStatus.MIXED: TONE_WARN,
    ReportStatus.FEW: TONE_WARN,
    ReportStatus.NOT_FOUND: TONE_WARN,
    ReportStatus.UNSUPPORTED: TONE_MUTED,
}
NAME_NOT_FOUND_TEXT = "이 이름의 분류가 없습니다. 심평원은 다른 이름을 쓸 수 있습니다(예: 환자감시장치 → 심전도감시기)."
PERMIT_SHAPE_HINT = "허가번호로 찾으려면 ‘제인23-5024’처럼 번호 전체를 넣어 주세요."
NAME_RESULT_NOTE = "이 이름이 들어간 심평원 장비 분류입니다. 신고 대상 여부는 고시 별표 1에서 확인하세요."
DATA_ERROR_TEXT = "심평원 신고 자료를 읽지 못했습니다."
PENDING_TEXT = "확인 전"
# 위쪽 품목 조회(실시간)와 이 줄(전체 허가 목록)은 자료가 달라, 위에만 허가번호가 보일 수 있다.
TAB_HINT = "위 표에 허가번호가 보이면 ‘심평원 신고 사례’ 탭에서 직접 찾아보세요."

# 정확히 같은 제품으로 찾은 식약처 조회만 쓴다. 품목명이나 업체명으로 찾은 비슷한 후보의 번호는 쓰지 않는다.
_EXACT_MATCH_TYPES = {"model", "udi", "permit"}
_FINISHED_STATUSES = {"success", "success_0"}


@dataclass(frozen=True)
class ReportView:
    """탭 하나에 그릴 것: 안내 HTML, 표, 표 아래 출처 HTML."""

    notice: str
    rows: tuple[dict[str, object], ...] = ()
    source: str = ""


def data_error_html() -> str:
    return notice_html(
        f"<b>{DATA_ERROR_TEXT}</b> 신고 기록이 있는지 확인하지 못했습니다. 관리자에게 알려 주세요.", TONE_WARN
    )


def source_html() -> str:
    return (
        '<div class="pc-dev-hint">출처: 건강보험심사평가원 의료장비 상세 현황 · '
        f"기준일 {esc(report.load_meta().data_as_of)} · 이후 바뀐 내용은 반영되지 않음</div>"
    )


def search_view(text: str) -> ReportView:
    """허가번호 모양이면 허가번호로, 아니면 장비 종류 이름으로 찾는다."""

    try:
        return _permit_view(text) if report.permit_key(text) else _name_view(text)
    except HiraReportDataError:
        return ReportView(data_error_html())


def _permit_view(text: str) -> ReportView:
    lookup = report.lookup_permit(text)
    rows = tuple(
        {"대분류": c.major, "세분류": c.minor, "코드": c.minor_code, "신고 행 수": c.rows, "기관 수": c.institutions}
        for c in lookup.classes
    )
    html = notice_html(
        f"{_summary_html(lookup)}<br>{STATUS_NOTE_HTML[lookup.status]}", _STATUS_TONE[lookup.status], icon="i"
    )
    return ReportView(html, rows, source_html())


def _name_view(text: str) -> ReportView:
    # 분류 수만큼 받아 모두 보여 준다. 일부만 보여 주면 찾는 분류가 없는 것으로 읽힌다.
    found = report.search_classes(text, limit=report.load_meta().classes)
    if not found:
        html = notice_html(f"<b>‘{esc(text)}’ 0건.</b> {NAME_NOT_FOUND_TEXT}<br>{PERMIT_SHAPE_HINT}", TONE_MUTED, "i")
        return ReportView(html, source=source_html())
    rows = tuple(
        {"대분류": r.major, "세분류": r.minor, "코드": r.minor_code, "전국 기관 수": r.institutions, "전국 대수": r.devices}
        for r in found
    )
    return ReportView(
        notice_html(f"<b>‘{esc(text)}’ {len(found)}건.</b> {NAME_RESULT_NOTE}", TONE_INFO, "i"), rows, source_html()
    )


def confirmed_permits(identity: Any) -> tuple[str, ...] | None:
    """식약처에서 정확히 확인된 허가번호들. 조회가 실패했거나 안 끝났으면 None(확인 전)이다."""

    if str(getattr(identity, "status", "") or "") not in _FINISHED_STATUSES:
        return None
    if getattr(identity, "match_type", None) not in _EXACT_MATCH_TYPES:
        return ()
    unique: dict[str, str] = {}
    for permit in getattr(identity, "permit_numbers", ()) or ():
        unique.setdefault(report.permit_key(permit) or permit, permit)  # 띄어쓰기만 다른 번호는 하나로
    return tuple(unique.values())


def confirmed_permits_html(identity: Any, *, model_name: str) -> str:
    """확인된 허가번호마다 한 줄씩. 번호가 여러 개여도 한 결과로 합치지 않는다."""

    if not model_name.strip():
        return _plain_line_html(PENDING_TEXT, "모델명을 넣으면 허가번호를 확인해 신고 사례를 찾습니다.")
    permits = confirmed_permits(identity)
    if permits is None:
        return _plain_line_html(
            PENDING_TEXT, f"식약처 전체 허가 목록 자료를 읽지 못했습니다. 신고 사례가 없다는 뜻이 아닙니다. {TAB_HINT}"
        )
    if not permits:
        return _plain_line_html(
            STATUS_TEXT[ReportStatus.UNSUPPORTED], f"식약처 전체 허가 목록 자료에서 이 모델명을 찾지 못했습니다. {TAB_HINT}"
        )
    try:
        lookups = [report.lookup_permit(permit) for permit in permits]
        source = source_html()
    except HiraReportDataError:
        return data_error_html()
    lines = [_summary_html(lookup) for lookup in lookups]
    statuses = _in_order(lookup.status for lookup in lookups)
    notes = [
        f"{STATUS_TEXT[status]}: {STATUS_NOTE_HTML[status]}" if len(statuses) > 1 else STATUS_NOTE_HTML[status]
        for status in statuses
    ]
    tone = _STATUS_TONE[statuses[0]] if len(statuses) == 1 else TONE_WARN
    return notice_html("심평원 신고 사례<br>" + "<br>".join([*lines, *notes]), tone, icon="i") + source


def _in_order(statuses: Iterable[ReportStatus]) -> list[ReportStatus]:
    found = set(statuses)
    return [status for status in ReportStatus if status in found]


def _plain_line_html(status: str, detail: str) -> str:
    return notice_html(f"심평원 신고 사례 · <b>{status}</b><br>{detail}", TONE_MUTED, icon="i")


def _summary_html(lookup: ReportLookup) -> str:
    """'제허97-91호 · <b>신고 사례 있음 · 분류 갈림</b> · 신고 기관 6,087곳 · 적외선조사기 73.9% 외 1개 분류'"""

    parts = [esc(lookup.permit.strip()), f"<b>{STATUS_TEXT[lookup.status]}</b>"]
    if lookup.classes:
        first = lookup.classes[0]
        # 버림으로 적는다. 반올림하면 분류가 갈린 99.97%가 100%로, 89.96%가 90%로 보인다.
        share = first.rows * 1000 // sum(c.rows for c in lookup.classes) / 10
        others = len(lookup.classes) - 1
        parts.append(f"신고 기관 {lookup.institutions:,}곳")
        parts.append(esc(first.minor) + (f" {share}% 외 {others}개 분류" if others else ""))
    return " · ".join(parts)
