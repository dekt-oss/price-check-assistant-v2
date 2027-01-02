"""주요장비 레이더 화면 helpers (plan 2026-12-03 R2): filtering, charts and table rows, no Streamlit calls."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping, MutableMapping, Sequence
from datetime import date, timedelta
from typing import Any

from purchase_price.services import purchase_notices
from purchase_price.services.equipment_trends import UNKNOWN_MODEL
from purchase_price.ui import model_links, theme

HOLDINGS_V1 = True
PURCHASE_FEED_V7 = True  # 무재시작 배포 때 페이지가 옛 모듈을 다시 읽게 하는 표식

CATEGORY_LABELS = {"equipment": "장비", "supply": "소모품·시약", "other": "기타"}
TOP_ITEMS_LIMIT = 8
RECENT_DELIVERIES_LIMIT = 8
NO_DELIVERY_TEXT = "모델이 적힌 납품 기록이 없습니다"
MIXED_PRICE_TEXT = "묶음 가격 섞임 가능"
# 장비를 무상으로 빌리고 소모품을 사는 단가계약: 자료에는 장비로 분류돼 있다.
_SUPPLY_CONTRACT = re.compile(r"(?=.*(?:소모품|무상\s*임대)).*단가")
_DIALOG_STATE_KEY = "_radar_feed_dialog_sel"

# 메뉴 한 줄 「의료장비 최신동향」 아래 두 화면. 두 화면 맨 위에 같은 순서의 탭 버튼으로 보인다.
INSIGHT_TITLE = "의료장비 최신동향"
INSIGHT_TABS = (
    ("pages/22_주요장비_Radar.py", "공고·도입 동향"),
    ("pages/4_의료기기_조회.py", "허가·안전 조회"),
)


def enabled() -> bool:
    return os.environ.get("PRICE_CHECK_EQUIPMENT_RADAR", "1").strip() != "0"


def _safe_url(value: Any) -> str | None:
    text = str(value or "").strip()
    return text if text.startswith(("https://", "http://")) else None


def _parse_date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value or "").strip()[:10])
    except ValueError:
        return None


def _posted(row: Mapping[str, Any]) -> date | None:
    return _parse_date(row.get("posted"))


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
    categories_set, institutions_set = set(categories), set(institutions)
    needle = "".join(text.split()).casefold()
    out = []
    for row in rows:
        category = row["category"]
        if category == "equipment" and _SUPPLY_CONTRACT.search(row["title"]):
            category = "supply"
        if category not in categories_set or (awarded_only and not row["awarded"]):
            continue
        if institutions_set and row["institution"] not in institutions_set:
            continue
        if since or until:  # 기간이 걸리면 날짜가 없거나 날짜가 아닌 행은 뺀다
            posted = _posted(row)
            if posted is None or (since and posted < since) or (until and posted > until):
                continue
        if needle and needle not in "".join(f"{row['title']} {row['detail_name']} {row['institution']}".split()).casefold():
            continue
        out.append(row)
    return out


def filter_deliveries(
    rows: Iterable[Mapping[str, Any]],
    *,
    categories: Iterable[str] = ("equipment",),
    institutions: Iterable[str] = (),
    since: date | None = None,
    until: date | None = None,
    text: str = "",
) -> list[Mapping[str, Any]]:
    """납품요구 목록을 화면 조건(구분·병원·기간·찾기 글)에 맞춰 거른다."""

    if "equipment" not in set(categories):
        return []
    institutions_set = set(institutions)
    needle = "".join(text.split()).casefold()
    out = []
    for row in rows:
        if institutions_set and row["institution"] not in institutions_set:
            continue
        if since or until:
            tx_date = _parse_date(row.get("date"))
            if tx_date is None or (since and tx_date < since) or (until and tx_date > until):
                continue
        if needle:
            hay = "".join(
                f"{row.get('product_class', '')} {row.get('institution', '')} "
                f"{row.get('model_name', '')} {row.get('manufacturer', '')} {row.get('business_name', '')}".split()
            ).casefold()
            if needle not in hay:
                continue
        out.append(row)
    return out


PERIOD_ALL: tuple = ("all",)  # 기간 선택지 키: ("recent",) · ("all",) · ("year", 연도) · ("quarter", 연도, 분기)
PERIOD_RECENT: tuple = ("recent",)


def period_options(rows: Iterable[Mapping[str, Any]], today: date) -> list[tuple]:
    """최근 12개월, 전체, 연도(최신순), 분기(최신순). 공고 날짜가 실제로 있는 기간만(전체는 항상)."""

    dates = {d for r in rows if (d := _posted(r))}
    years = sorted({d.year for d in dates}, reverse=True)
    quarters = sorted({(d.year, (d.month - 1) // 3 + 1) for d in dates}, reverse=True)
    since, until = period_range(PERIOD_RECENT, today)
    recent = [PERIOD_RECENT] if any(since <= d <= until for d in dates) else []
    return [*recent, PERIOD_ALL, *(("year", y) for y in years), *(("quarter", y, q) for y, q in quarters)]


def period_label(key: tuple) -> str:
    if key == PERIOD_RECENT:
        return "최근 12개월"
    if key[0] == "year":
        return f"{key[1]}년"
    return f"{key[1]}년 {key[2]}분기" if key[0] == "quarter" else "전체"


def period_range(key: tuple, today: date) -> tuple[date | None, date | None]:
    """선택한 기간의 (시작일, 끝일), 둘 다 포함. 달력 분기."""

    if key == PERIOD_RECENT:  # 2월 29일의 1년 전은 2월 28일
        day = 28 if (today.month, today.day) == (2, 29) else today.day
        return date(today.year - 1, today.month, day), today
    if key[0] == "year":
        return date(key[1], 1, 1), date(key[1], 12, 31)
    if key[0] == "quarter":
        year, month = key[1], 3 * key[2] - 2
        after = date(year + 1, 1, 1) if month == 10 else date(year, month + 3, 1)
        return date(year, month, 1), after - timedelta(days=1)
    return None, None


def default_period(options: list[tuple]) -> tuple:
    """최근 12개월이 선택지에 있으면 그것, 없으면 가장 최근 연도, 그것도 없으면 전체."""

    if PERIOD_RECENT in options:
        return PERIOD_RECENT
    return next((o for o in options if o[0] == "year"), PERIOD_ALL)


def short_won(value: float) -> str:
    return f"{value / 100_000_000:,.1f}억원" if value >= 99_950_000 else f"{value / 10_000:,.0f}만원"


def table_rows(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """병원 구매 목록 표 행. 구매 건 이름·업체·공고 링크는 줄을 누르면 나오는 창에 있다."""

    return [
        {
            "날짜": row["posted"] or "미확인",
            "병원": row["institution"],
            "품목": row["detail_name"],
            "공고 종류": "낙찰" if row["awarded"] else "입찰",
            "낙찰금액(원)": row["award_amount"],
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


def top_items_frame(items: Iterable[Mapping[str, Any]], *, limit: int = TOP_ITEMS_LIMIT) -> Any:
    """「많이 산 품목」 가로 막대 그림용 표(건수 내림차순)."""

    import pandas as pd

    records = []
    for item in [item for item in items if item.get("notices")][:limit]:
        average = item.get("average")
        records.append(
            {
                "품목": item["name"],
                "건수": int(item["notices"]),
                "공고": f"{item['notices']:,}건",
                "평균": short_won(average) if average else "—",
            }
        )
    return pd.DataFrame(records, columns=["품목", "건수", "공고", "평균"])


_TOP_HEAD, _TOP_ROW = 26, 32
# 그림 폭이 480 미만이면 이름을 줄 윗단에 전체 폭으로 두고 막대·숫자를 아랫단에 그린다.
_TOP_NARROW, _TOP_NARROW_ROW = 480, 50


def top_items_chart(items: Iterable[Mapping[str, Any]], *, limit: int = TOP_ITEMS_LIMIT) -> Any | None:
    """「많이 산 품목」 Altair 가로 막대. 이름·막대·수치·빈칸 어디를 눌러도 그 품목이 선택된다."""

    frame = top_items_frame(items, limit=limit)
    if frame.empty:
        return None
    import altair as alt
    import pandas as pd

    bottom = _TOP_HEAD + len(frame) * _TOP_ROW

    def by_width(narrow: object, wide: object) -> Any:
        return alt.ExprRef(f"width < {_TOP_NARROW} ? {narrow} : {wide}")

    # 왼쪽 190px 은 이름, 오른쪽 230px 은 「공고」「1대 평균 낙찰가」 두 숫자 칸이다. 값이 옆에 있어 눈금은 없다.
    x = alt.X(
        "건수:Q",
        title=None,
        axis=None,
        scale=alt.Scale(
            domain=[0, int(frame["건수"].max())],
            nice=False,
            range=[by_width(0, 190), by_width("width - 170", "width - 230")],
        ),
    )
    count_at, average_at = by_width("width - 110", "width - 140"), alt.ExprRef("width - 4")
    stretched = by_width(_TOP_HEAD + len(frame) * _TOP_NARROW_ROW, bottom)
    y = alt.Y("품목:N", sort=list(frame["품목"]), title=None, axis=None, scale=alt.Scale(range=[_TOP_HEAD, stretched]))
    base = alt.Chart(frame).encode(y=y)
    bars = base.mark_bar(size=14, cornerRadiusEnd=3, color=theme.PRIMARY).encode(x=x)
    names = base.mark_text(
        align="left", fontSize=13, limit=by_width("width", 184), dy=by_width(-14, 0), color=theme.TEXT
    ).encode(x=alt.value(0), text="품목:N")
    counts = base.mark_text(align="right", fontSize=13, color=theme.TEXT).encode(x=alt.value(count_at), text="공고:N")
    averages = base.mark_text(align="right", fontSize=13, color=theme.TEXT).encode(
        x=alt.value(average_at), text="평균:N"
    )
    heads = [
        alt.Chart(pd.DataFrame([{"t": title}]))
        .mark_text(align="right", fontSize=13, fontWeight=600, color=theme.MUTED)
        .encode(x=alt.value(at), y=alt.value(10), text="t:N")
        for title, at in (("공고", count_at), ("1대 평균 낙찰가", average_at))
    ]
    hit = (
        base.mark_bar(size=by_width(_TOP_NARROW_ROW, _TOP_ROW), opacity=0, cursor="pointer")
        .encode(
            x=alt.value(0),
            x2=alt.value("width"),
            tooltip=[
                alt.Tooltip("품목:N"),
                alt.Tooltip("공고:N"),
                alt.Tooltip("평균:N", title="1대 평균 낙찰가"),
            ],
        )
        .add_params(alt.selection_point(name="item_pick", fields=["품목"], toggle=False))
    )
    # fit-x: 좁은 폭에서 줄이 늘어나면 그림이 그만큼 아래로 자란다. padding 0 은 넓은 폭 높이를 bottom + 4 로 둔다.
    return (
        alt.layer(bars, names, counts, averages, *heads, hit)
        .properties(height=bottom + 4, padding={"left": 0, "top": 0, "right": 0, "bottom": 0}, autosize=alt.AutoSizeParams(type="fit-x", contains="padding"))
        .configure_view(stroke=None)
    )


def recent_delivery_rows(
    deliveries: Iterable[Mapping[str, Any]],
    *,
    limit: int = RECENT_DELIVERIES_LIMIT,
) -> list[dict[str, Any]]:
    """「최근 산 병원」 표 행(최신순 8건)."""

    return [
        {
            "날짜": row["date"] or "미확인",
            "병원": row["institution"],
            "품목": row["product_class"],
            "모델": row["model_name"],
            "1대 가격(원)": row["unit_price"],
        }
        for row in list(deliveries)[:limit]
    ]


def selected_chart_item(event: object) -> str | None:
    """st.altair_chart(on_select='rerun') 결과에서 선택한 품목 이름을 꺼낸다."""

    if event is None:
        return None
    selection = event.get("selection") if isinstance(event, Mapping) else getattr(event, "selection", None)
    if not selection:
        return None
    candidates: list[Any] = []
    if isinstance(selection, Mapping):
        if "item_pick" in selection:
            candidates.append(selection["item_pick"])
        candidates.extend(selection.values())
    else:
        picked = getattr(selection, "item_pick", None)
        if picked is not None:
            candidates.append(picked)
    for picked in candidates:
        if isinstance(picked, list) and picked:
            first = picked[0]
            name = first.get("품목") if isinstance(first, Mapping) else getattr(first, "품목", None)
            if name:
                return str(name).strip() or None
    return None


def selected_table_row(event: object) -> int | None:
    """st.dataframe(on_select='rerun') 결과에서 선택한 줄 번호를 꺼낸다."""

    if event is None:
        return None
    selection = event.get("selection") if isinstance(event, Mapping) else getattr(event, "selection", None)
    rows = selection.get("rows") if isinstance(selection, Mapping) else getattr(selection, "rows", None)
    picked = list(rows or [])
    return int(picked[0]) if picked else None


def resolve_dialog_trigger(
    state: MutableMapping[str, Any],
    *,
    chart_item: str | None,
    recent_index: int | None,
    recent_rows: Sequence[Mapping[str, Any]],
    listing_index: int | None,
    listing_rows: Sequence[Mapping[str, Any]],
    filter_key: object,
) -> tuple[str, Mapping[str, Any] | None] | None:
    """직전에 연 선택값과 비교해 새로 바뀐 선택이 있을 때만 (품목, 누른 납품·공고)를 돌려준다."""

    prev = state.get(_DIALOG_STATE_KEY)
    current = {
        "chart": chart_item,
        "recent": recent_index,
        "listing": listing_index,
        "filter": filter_key,
    }
    state[_DIALOG_STATE_KEY] = current
    if not isinstance(prev, Mapping) or prev.get("filter") != filter_key:
        return None
    if recent_index != prev.get("recent") and recent_index is not None:
        if 0 <= recent_index < len(recent_rows):
            row = recent_rows[recent_index]
            item = str(row.get("product_class") or "").strip()
            if item:
                return item, row
    if listing_index != prev.get("listing") and listing_index is not None:
        if 0 <= listing_index < len(listing_rows):
            row = listing_rows[listing_index]
            item = str(row.get("detail_name") or "").strip()
            if item:
                return item, row
    if chart_item != prev.get("chart") and chart_item is not None:
        item = str(chart_item).strip()
        if item:
            return item, None
    return None


def _quantity(row: Mapping[str, Any]) -> str:
    return " ".join(str(part) for part in (row.get("quantity"), row.get("unit")) if part)


def record_detail_html(record: Mapping[str, Any], *, mixed: bool = False) -> str:
    """누른 납품 또는 공고 한 건. 1대 가격을 모르면 「1대 가격 미확인」."""

    def won(value: Any) -> str:
        return f"{value:,.0f}원" if value else "미확인"

    if "model_name" in record:
        unit_price = record["unit_price"]
        price = won(unit_price) + (f" · {MIXED_PRICE_TEXT}" if mixed else "") if unit_price else "1대 가격 미확인"
        fields = [
            ("병원", record["institution"]),
            ("모델", record["model_name"]),
            ("1대 가격", price),
            ("총액(1대 가격 × 수량)", won(unit_price and unit_price * record["quantity"])),
            ("수량", _quantity(record)),
            ("공급사", record.get("supplier")),
            ("납품 날짜", record["date"]),
        ]
    else:
        fields = [
            ("병원", record["institution"]),
            ("구매 건", record["title"]),
            ("1대 가격", won(record["unit_award"]) if record["unit_award"] else "1대 가격 미확인"),
            ("낙찰금액", won(record["award_amount"])),
            ("수량", _quantity(record)),
            ("낙찰업체", record["winner"]),
            ("공고 날짜", record["posted"]),
        ]
    cells = "".join(
        f'<span style="font-size:13px;color:{theme.MUTED}">{theme.esc(name)}</span>'
        f'<b style="font-size:15px;overflow-wrap:anywhere">{theme.esc(value or "미확인")}</b>'
        for name, value in fields
    )
    return f'<div style="display:grid;grid-template-columns:max-content 1fr;gap:6px 16px;align-items:baseline;margin-bottom:12px">{cells}</div>'


def record_source(record: Mapping[str, Any]) -> tuple[str, str | None]:
    """「원문 정보」에 넣을 (출처·문서번호, 원문 주소)."""

    if "model_name" in record:
        number = record.get("delivery_request_number") or "미확인"
        return f"나라장터 납품요구\n납품요구번호 {number}\n{record.get('business_name') or ''}".strip(), None
    return f"나라장터 입찰공고\n공고번호 {record['notice_no']}", _safe_url(record["url"])


def item_dialog_header_html(
    summary: Mapping[str, Any] | None,
    *,
    notice_count: int,
    highlight_model: str | None = None,
) -> str:
    """품목 상세 창 위쪽 큰 숫자 줄(구매 건수 · 1대 평균 · 최저~최고)과 '모델·사양 혼합' 표식."""

    total = int(summary["notices"]) if summary and summary.get("notices") is not None else notice_count
    priced = int(summary["priced"]) if summary and summary.get("priced") is not None else 0
    average = summary.get("average") if summary else None
    low = summary.get("low") if summary else None
    high = summary.get("high") if summary else None

    if average is not None:
        avg_value = short_won(average)
        avg_sub = f"낙찰 {priced:,}건"
    else:
        avg_value = "평균 없음"
        avg_sub = f"낙찰 {priced:,}건 ({purchase_notices.MIN_PRICED}건 미만)"
    range_value = f"{short_won(low)} ~ {short_won(high)}" if (low is not None and high is not None) else "—"

    cards = [
        theme.metric_card_html("구매 건수", f"{total:,}건"),
        theme.metric_card_html("1대 평균", avg_value, avg_sub),
        theme.metric_card_html("최저 ~ 최고", range_value),
    ]
    pills = [theme.pill_html("모델·사양 혼합", theme.TONE_MUTED)]
    if highlight_model:
        pills.append(theme.pill_html(f"선택한 모델 · {highlight_model}", theme.TONE_OK))
    return (
        f'<div class="pc-metrics" style="grid-template-columns:repeat(3,minmax(0,1fr));">{"".join(cards)}</div>'
        f'<div class="pc-chips">{"".join(pills)}</div>'
    )


def model_summary_table(
    models: Iterable[Mapping[str, Any]],
    *,
    highlight_model: str | None = None,
) -> list[dict[str, Any]]:
    """품목 상세 창 「모델별 1대 가격」 표 행. 모델마다 가격 조사 새 탭 링크를 붙인다."""

    ordered = list(models)
    if highlight_model:
        ordered.sort(key=lambda m: m["model_name"] != highlight_model)
    out = []
    for entry in ordered:
        model = str(entry["model_name"])
        display = f"{model} (선택)" if highlight_model and model == highlight_model else model
        price_range = None
        if entry["count"]:
            low, high = short_won(entry["low"]), short_won(entry["high"])
            price_range = low if low == high else f"{low.removesuffix('원')}~{high}"
        out.append(
            {
                "모델": display,
                "가격 확인": entry["count"],
                "가운데 값(원)": None if entry["mixed"] else entry["median"],
                "가격 범위": f"{price_range} · {MIXED_PRICE_TEXT}" if entry["mixed"] else price_range,
                model_links.LINK_COLUMN: model_links.model_search_url(model) or None,
            }
        )
    return out


def delivery_detail_table(
    deliveries: Iterable[Mapping[str, Any]],
    *,
    highlight_model: str | None = None,
) -> list[dict[str, Any]]:
    """품목 상세 창 납품 표 행(병원·모델·1대 가격·수량·업체·날짜)."""

    ordered = list(deliveries)
    if highlight_model:
        ordered.sort(key=lambda r: r["model_name"] != highlight_model)
    out = []
    for row in ordered:
        model = str(row["model_name"])
        display = f"{model} (선택)" if highlight_model and model == highlight_model else model
        out.append(
            {
                "병원": row["institution"],
                "모델": display,
                "1대 가격(원)": row["unit_price"],
                "수량": _quantity(row),
                "업체": row.get("supplier") or "",
                "날짜": row["date"] or "미확인",
            }
        )
    return out


def notice_detail_table(notices: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """품목 상세 창 입찰·낙찰 표 행(병원·구매 건·1대당·총액·업체·공고)."""

    return [
        {
            "병원": row["institution"],
            "구매 건": row["title"],
            "1대당(원)": row["unit_award"],
            "총액(원)": row["award_amount"],
            "업체": row["winner"] or "",
            "공고": _safe_url(row["url"]),
        }
        for row in notices
    ]


def data_notes_markdown(as_of: str, delivery_as_of: str = "") -> str:
    """화면 맨 아래 「자료 설명」 팝오버에 넣을 짧은 정의."""

    lines = [
        f"- **출처·기준일**: 입찰·낙찰은 나라장터 전국 의료기기·대학병원 공고({as_of or '미확인'}), 납품 기록은 나라장터 납품요구 자료({delivery_as_of or '미확인'}).",
        f"- **평균에서 빼는 것**: 여러 장비 묶음, 단가계약·임대·지원사업, 단위 「식」, 제목과 수량이 다른 공고는 1대당 값에서 뺍니다. 1대 값을 아는 낙찰이 {purchase_notices.MIN_PRICED}건 미만이면 평균을 내지 않으며, 모델·사양이 섞인 참고값입니다.",
        "- **대학병원 낙찰 금액**: 자체 조달시스템으로 개찰한 공고(대학병원 대부분)는 나라장터에 낙찰 금액과 업체가 남지 않습니다.",
        "- **납품 자료 범위**: 지난해 1월 이후 의료장비(단위 「식」 제외, 단가 100만 원 이상, 최신 변경차수 기준)만 보입니다.",
        "- **모델 표시 기준**: 「수요기관규격」「기타물품포함」「해당없음」「없음」처럼 모델명이 없는 납품 줄은 뺐습니다.",
    ]
    return "\n".join(lines)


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
