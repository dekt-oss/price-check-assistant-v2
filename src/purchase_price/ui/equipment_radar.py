"""주요장비 레이더 화면 helpers (plan 2026-12-03 R2): filtering and table rows, no Streamlit calls."""

from __future__ import annotations

import json
import os
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from statistics import median
from typing import Any

from purchase_price.services.equipment_trends import UNKNOWN_MODEL
from purchase_price.ui import model_links, theme

PERIOD_QUARTERS_V1 = True  # 무재시작 배포 때 페이지가 옛 모듈을 다시 읽게 하는 표식
AWARD_BUDGET_V1 = True
HOLDINGS_V1 = True
FEED_BOARD_V1 = True

KIND_LABELS = {"prespec": "사전규격", "bid": "입찰공고", "award": "낙찰"}
CATEGORY_LABELS = {"equipment": "장비", "supply": "소모품·시약", "other": "기타"}
CAPTION = (
    "나라장터에 공고된 대학병원 구매만 보입니다. 금액은 배정예산·추정가격·낙찰총액이며 같은 제품의 단가가 아닙니다. "
    "가격 판정에 쓰지 않습니다. 장비 구분은 규칙으로 붙인 표시이므로 '소모품·시약'·'기타'도 켜서 확인해 주세요."
)


# 메뉴 한 줄 「의료장비 최신동향」 아래 두 화면. 두 화면 맨 위에 같은 순서의 탭 버튼으로 보인다.
INSIGHT_TITLE = "의료장비 최신동향"
INSIGHT_TABS = (
    ("pages/22_주요장비_Radar.py", "공고·도입 동향"),
    ("pages/4_의료기기_조회.py", "허가·안전 조회"),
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
    until: date | None = None,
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
        if since or until:  # 기간이 걸리면 날짜가 없거나 날짜가 아닌 행은 뺀다
            posted = _posted(row)
            if posted is None or (since and posted < since) or (until and posted > until):
                continue
        if needle and needle not in f"{row['title']} {row['detail_name']}".casefold():
            continue
        out.append(row)
    return out


def _posted(row: Mapping[str, Any]) -> date | None:
    try:
        return date.fromisoformat(str(row.get("posted") or ""))
    except ValueError:
        return None


PERIOD_ALL: tuple = ("all",)  # 기간 선택지 키: ("all",) · ("year", 연도) · ("quarter", 연도, 분기)


def period_options(rows: Iterable[Mapping[str, Any]]) -> list[tuple]:
    """전체, 연도(최신순), 분기(최신순). 공고 날짜가 실제로 있는 연도·분기만."""

    dates = {d for r in rows if (d := _posted(r))}
    years = sorted({d.year for d in dates}, reverse=True)
    quarters = sorted({(d.year, (d.month - 1) // 3 + 1) for d in dates}, reverse=True)
    return [PERIOD_ALL, *(("year", y) for y in years), *(("quarter", y, q) for y, q in quarters)]


def period_label(key: tuple) -> str:
    if key[0] == "year":
        return f"{key[1]}년"
    return f"{key[1]}년 {key[2]}분기" if key[0] == "quarter" else "전체"


def period_range(key: tuple) -> tuple[date | None, date | None]:
    """선택한 기간의 (시작일, 끝일), 둘 다 포함. 달력 분기."""

    if key[0] == "year":
        return date(key[1], 1, 1), date(key[1], 12, 31)
    if key[0] == "quarter":
        year, month = key[1], 3 * key[2] - 2
        after = date(year + 1, 1, 1) if month == 10 else date(year, month + 3, 1)
        return date(year, month, 1), after - timedelta(days=1)
    return None, None


def default_period(options: list[tuple], today: date) -> tuple:
    """올해가 선택지에 있으면 올해, 없으면 가장 최근 연도, 그것도 없으면 전체."""

    years = [o for o in options if o[0] == "year"]
    return ("year", today.year) if ("year", today.year) in years else (years[0] if years else PERIOD_ALL)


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
                "구분": CATEGORY_LABELS.get(row["category"], row["category"]),
            }
        )
    return out


def closing_soon(rows: Iterable[Mapping[str, Any]], *, today: date, days: int = 7) -> list[Mapping[str, Any]]:
    """사전규격 whose 의견 등록 마감 is within `days` from today, soonest first."""

    last = (today + timedelta(days=days)).isoformat()
    soon = [r for r in rows if r["kind"] == "prespec" and r.get("deadline") and today.isoformat() <= r["deadline"] <= last]
    return sorted(soon, key=lambda r: r["deadline"])


def with_price_links(table: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """도입 추세 표 행마다 가격 조사 화면(`./?q=모델`) 링크 열을 붙인다. 모델명 미기재 행은 링크 없음."""

    out = []
    for entry in table:
        url = None if entry["모델"] == UNKNOWN_MODEL else model_links.model_search_url(str(entry["모델"])) or None
        out.append({"모델": entry["모델"], model_links.LINK_COLUMN: url, **{k: v for k, v in entry.items() if k != "모델"}})
    return out


TREND_KINDS = ["상급종합병원", "종합병원", "병원", "요양병원", "의원", "치과병원", "치과의원", "한방병원", "한의원", "보건소"]


def trend_caption(meta: Mapping[str, str]) -> str:
    return (
        f"출처: {meta.get('source', '건강보험심사평가원 의료장비 상세 현황')} · 기준 연도 {meta.get('years', '')}. "
        "요양기관이 신고한 보유 대수(연 1회)이며 구입 시점이나 가격이 아닙니다. "
        "허가업체는 식약처 허가번호로 이은 허가업체(수입사·제조사)이며 해외 제조사와 다를 수 있습니다. "
        "증감은 세 해 모두 자료가 있는 같은 기관만 센 값이라, 새로 생기거나 빠진 기관 때문에 생기는 변화는 들어가지 않습니다."
    )


FEW_AWARDS = 5  # 이보다 적은 세부품명은 「참고용」
AWARD_BUDGET_CAPTION = (
    "낙찰액을 같은 공고번호 입찰공고의 배정예산으로 나눈 값이며, 나라장터 낙찰률(예정가격 대비)과 다릅니다. "
    "배정예산이 없거나 입찰공고가 목록에 없는 낙찰(예산 2천만 원 미만 공고 등)은 빠집니다. "
    "품목을 나눠 낙찰한 공고는 비율이 낮게 나올 수 있어 가운데 값만 보여 줍니다. "
    f"{FEW_AWARDS}건 미만인 세부품명은 참고용입니다."
)


def with_bid_detail_names(awards: Iterable[Mapping[str, Any]], rows: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """낙찰 자료에는 세부품명이 비어 있는 일이 많아, 같은 공고번호 입찰공고의 세부품명으로 채운다."""

    names = {r["notice_no"]: r["detail_name"] for r in rows if r["kind"] == "bid" and r.get("detail_name")}
    return [a if a.get("detail_name") else {**a, "detail_name": names.get(a.get("notice_no"))} for a in awards]


def award_budget_ratios(awards: Iterable[Mapping[str, Any]], rows: Iterable[Mapping[str, Any]]) -> list[tuple[str, float]]:
    """낙찰마다 (세부품명, 낙찰액 ÷ 같은 공고번호 입찰공고의 배정예산). 예산이나 낙찰액이 없으면 뺀다."""

    bids = {r["notice_no"]: r for r in rows if r["kind"] == "bid" and r.get("budget")}
    out = []
    for award in awards:
        bid = bids.get(award["notice_no"])
        if award["kind"] == "award" and bid and award.get("award_amount"):
            name = bid.get("detail_name") or award.get("detail_name") or "세부품명 미기재"
            out.append((name, award["award_amount"] / bid["budget"]))
    return out


def award_budget_table(pairs: Iterable[tuple[str, float]]) -> list[dict[str, Any]]:
    groups: dict[str, list[float]] = defaultdict(list)
    for name, ratio in pairs:
        groups[name].append(ratio)
    table = [
        {
            "세부품명": name,
            "건수": len(values),
            "예산 대비 낙찰액(가운데 값, %)": round(median(values) * 100, 1),
            "참고": "참고용(건수 적음)" if len(values) < FEW_AWARDS else "",
        }
        for name, values in groups.items()
    ]
    return sorted(table, key=lambda r: (-r["건수"], r["세부품명"]))


BIG_MAX = 10  # 큰 글자는 공백 포함 이 글자 수까지만
RANK_ROWS = 4


def feed_board_cells(
    awards: Iterable[Mapping[str, Any]], pairs: list[tuple[str, float]], soon: list[Mapping[str, Any]]
) -> list[theme.BoardCell]:
    """공고 피드 위쪽 답 세 칸. 표와 같은 목록(awards·pairs·soon)만 받아 세므로 표와 숫자가 어긋나지 않는다."""

    awards = list(awards)
    counts = Counter(name for name in (str(a.get("detail_name") or "").strip() for a in awards) if name)
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:RANK_ROWS]
    blank = len(awards) - sum(counts.values())
    if not awards:
        first = theme.BoardCell("무엇이 많이 낙찰되나", "—", note="이 조건의 낙찰이 없습니다")
    else:
        note = f"이 조건의 낙찰 {len(awards):,}건" + (f" · 세부품명 없는 낙찰 {blank:,}건 제외" if blank else "")
        if ranked:
            name, top = ranked[0]
            big, big_note = (f"{name} {top:,}건", "") if len(f"{name} {top:,}건") <= BIG_MAX else (f"{top:,}건", name)
            body = theme.rank_html([theme.RankRow(n, c / top * 100, f"{c:,}건") for n, c in ranked])
        else:
            big, big_note, body = "—", "", ""
        first = theme.BoardCell("무엇이 많이 낙찰되나", big, big_note=big_note, body_html=body, note=note)
    if pairs:
        second = theme.BoardCell(
            "예산의 몇 %에 낙찰되나",
            f"{median(ratio for _, ratio in pairs):.1%}",
            big_note=f"{len(pairs):,}건의 가운데 값",
            note="낙찰액 ÷ 같은 공고의 배정예산 · 나라장터 낙찰률(예정가격 대비)과 다른 값",
        )
    else:
        why = "이 조건의 낙찰 중 배정예산과 이어지는 공고가 없습니다" if awards else "이 조건의 낙찰이 없습니다"
        second = theme.BoardCell("예산의 몇 %에 낙찰되나", "—", note=why)
    if soon:
        third_note = f"가장 빠른 마감 {soon[0]['deadline']} · 표는 화면 아래에 있습니다"
    else:
        third_note = "이 조건에서 7일 안에 마감하는 사전규격이 없습니다"
    third = theme.BoardCell(
        "의견 마감이 가까운 사전규격", f"{len(soon):,}건", big_note="7일 안에 의견 마감", note=third_note
    )
    return [first, second, third]


def holdings_caption(meta: Mapping[str, str]) -> str:
    return (
        f"장비: 건강보험심사평가원 의료장비 상세 현황 {meta.get('holdings_year', '')}년 신고 대수(대분류). "
        f"병상: {meta.get('holdings_beds_source', '전국 병의원 및 약국 현황 시설정보')}의 입원 병상(일반·중환자·정신·격리·무균) 합이며, 장비 신고 연도와 시점이 다릅니다. "
        "비교 병원은 같은 종별이며, 가운데 값은 그 장비를 가진 병원만 셉니다. 우리 병원이 없는 장비는 비교 병원 절반 이상이 가진 것만 보입니다. "
        "보유 대수는 기관이 신고한 값이라 실제와 다를 수 있습니다."
    )
