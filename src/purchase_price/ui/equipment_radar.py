"""주요장비 레이더 화면 helpers (plan 2026-12-03 R2): filtering and table rows, no Streamlit calls."""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from typing import Any

from purchase_price.services import purchase_notices
from purchase_price.services.equipment_trends import UNKNOWN_MODEL
from purchase_price.ui import model_links, theme

HOLDINGS_V1 = True
PURCHASE_BOARD_V1 = True  # 무재시작 배포 때 페이지가 옛 모듈을 다시 읽게 하는 표식

CATEGORY_LABELS = {"equipment": "장비", "supply": "소모품·시약", "other": "기타"}
CAPTION = (
    "다른 병원들이 어떤 의료기기를 얼마에 샀는지 나라장터 구매 공고로 보여 줍니다. "
    "자체 조달시스템으로 개찰한 공고(대학병원 대부분)는 낙찰 금액과 업체가 비어 있습니다."
)
AVERAGE_CAPTION = (
    "평균은 낙찰총액을 수량으로 나눈 1대 값의 평균입니다. 여러 장비를 묶은 공고, 단가계약·임대·지원사업, "
    "수량이 「식」이거나 제목과 다른 공고는 뺐습니다. 모델과 사양이 섞여 있어 참고용이며, 가격 조사와 견적 판정에는 쓰지 않습니다. "
    f"1대 값을 아는 낙찰이 {purchase_notices.MIN_PRICED}건보다 적으면 평균을 내지 않습니다."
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
    institutions: Iterable[str] = (),
    awarded_only: bool = False,
    since: date | None = None,
    until: date | None = None,
    text: str = "",
) -> list[Mapping[str, Any]]:
    categories, institutions = set(categories), set(institutions)
    needle = "".join(text.split()).casefold()
    out = []
    for row in rows:
        if row["category"] not in categories or (awarded_only and not row["awarded"]):
            continue
        if institutions and row["institution"] not in institutions:
            continue
        if since or until:  # 기간이 걸리면 날짜가 없거나 날짜가 아닌 행은 뺀다
            posted = _posted(row)
            if posted is None or (since and posted < since) or (until and posted > until):
                continue
        if needle and needle not in "".join(f"{row['title']} {row['detail_name']} {row['institution']}".split()).casefold():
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


def table_rows(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "공고일": row["posted"] or "미확인",
            "병원": row["institution"],
            "품목": row["detail_name"],
            "수량": " ".join(str(part) for part in (row["quantity"], row["unit"]) if part),
            "예산(원)": row["budget"],
            "낙찰총액(원)": row["award_amount"],
            "1대당(원)": row["unit_award"],
            "낙찰업체": row["winner"] or "",
            "구매 건": row["title"],
            "공고": row["url"],
            "규격서": row["spec_url"],
        }
        for row in rows
    ]


def item_table(items: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "품목": item["name"],
            "구매 건수": item["notices"],
            "1대 평균(원)": item["average"],
            "최저(원)": item["low"],
            "최고(원)": item["high"],
            "평균에 쓴 낙찰": item["priced"],
        }
        for item in items
    ]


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


RANK_ROWS = 5


def short_won(value: float) -> str:
    return f"{value / 100_000_000:,.1f}억원" if value >= 99_950_000 else f"{value / 10_000:,.0f}만원"


def _recent_html(rows: Iterable[Mapping[str, Any]]) -> str:
    lines = []
    for row in rows:
        url = str(row["url"] or "")
        name = theme.esc(row["institution"])
        if url.startswith(("https://", "http://")):
            name = f'<a href="{theme.esc(url)}" target="_blank" rel="noopener">{name}</a>'
        lines.append(f"<li><span>{name}<br>{theme.esc(row['detail_name'] or row['title'])}</span><b>{short_won(row['award_amount'])}</b></li>")
    return f'<ul class="pc-list">{"".join(lines)}</ul>'


def purchase_board_cells(rows: Iterable[Mapping[str, Any]], items: list[Mapping[str, Any]]) -> list[theme.BoardCell]:
    """답 세 칸: 무엇을 많이 사나 · 1대에 평균 얼마 · 최근 산 병원. 아래 표와 같은 목록만 받아 센다."""

    top = [item for item in items if item["notices"]][:RANK_ROWS]
    if top:
        first = theme.BoardCell(
            "병원들이 많이 사는 품목",
            f"{top[0]['notices']:,}건",
            big_note=top[0]["name"],
            body_html=theme.rank_html(
                [theme.RankRow(i["name"], i["notices"] / top[0]["notices"] * 100, f"{i['notices']:,}건") for i in top]
            ),
            note="구매 건수 · 다시 올린 공고는 한 건으로 셉니다",
        )
    else:
        first = theme.BoardCell("병원들이 많이 사는 품목", "—", note="이 조건의 구매 공고가 없습니다")
    priced = [item for item in items if item["average"]][:RANK_ROWS]
    if priced:
        widest = max(item["average"] for item in priced)
        second = theme.BoardCell(
            "1대에 평균 얼마에 샀나",
            short_won(priced[0]["average"]),
            big_note=priced[0]["name"],
            body_html=theme.rank_html(
                [theme.RankRow(f"{i['name']} ({i['priced']}건)", i["average"] / widest * 100, short_won(i["average"])) for i in priced]
            ),
            note="낙찰총액 ÷ 수량 · 괄호는 평균에 쓴 낙찰 수 · 모델과 사양이 섞인 참고값",
        )
    else:
        second = theme.BoardCell("1대에 평균 얼마에 샀나", "—", note="이 조건에는 1대 값을 셀 낙찰이 부족합니다")
    recent = sorted(
        (row for row in rows if row["award_amount"]), key=lambda row: (row["award_date"] or "", row["notice_no"]), reverse=True
    )[: RANK_ROWS - 1]
    if recent:
        third = theme.BoardCell(
            "최근 산 병원", recent[0]["award_date"] or "—", big_note="가장 최근 낙찰", body_html=_recent_html(recent),
            note="금액은 낙찰총액 · 병원을 누르면 공고가 열립니다",
        )
    else:
        third = theme.BoardCell("최근 산 병원", "—", note="이 조건의 낙찰이 없습니다")
    return [first, second, third]


def holdings_caption(meta: Mapping[str, str]) -> str:
    return (
        f"장비: 건강보험심사평가원 의료장비 상세 현황 {meta.get('holdings_year', '')}년 신고 대수(대분류). "
        f"병상: {meta.get('holdings_beds_source', '전국 병의원 및 약국 현황 시설정보')}의 입원 병상(일반·중환자·정신·격리·무균) 합이며, 장비 신고 연도와 시점이 다릅니다. "
        "비교 병원은 같은 종별이며, 가운데 값은 그 장비를 가진 병원만 셉니다. 우리 병원이 없는 장비는 비교 병원 절반 이상이 가진 것만 보입니다. "
        "보유 대수는 기관이 신고한 값이라 실제와 다를 수 있습니다."
    )
