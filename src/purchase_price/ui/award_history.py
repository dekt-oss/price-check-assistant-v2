"""「이 품목의 공공 입찰 기록」 상자 (가격 조사 결과). 화면은 render 를 부르기만 한다.

정의: docs/metrics/price.md 8절. 같은 품목을 공공기관이 입찰로 산 기록을 참고로 보여 줄 뿐이다.
낙찰총액은 공고 한 건의 합계라서 같은 제품 가격 계산과 견적 판정에 쓰지 않는다. 가운데 값·단가를 만들지 않는다.
"""

from __future__ import annotations

import logging
import os
import string
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import streamlit as st

from purchase_price.config import get_settings
from purchase_price.services import award_history as history
from purchase_price.services import bid_detail
from purchase_price.ui.model_trace import safe_url
from purchase_price.ui.number_columns import number, number_column_config

NOTE = (
    "참고 · 견적 판정에 쓰지 않음 — 같은 품목(세부품명)을 공공기관이 입찰로 산 기록입니다. "
    "금액은 공고 한 건의 총액이라 수량·옵션·설치·유지보수가 섞여 있을 수 있고, 모델이 다를 수 있습니다. "
    "단가계약 공고는 총액 대신 단가가 적혀 있을 수 있습니다. "
    "자체 조달시스템으로 개찰한 공고(대학병원 대부분)는 나라장터에 낙찰 기록이 없습니다."
)
SPEC_LINK_V1 = True  # 표식: 규격서 칸은 이름으로 확인된 규격서만 연다
BID_DETAIL_V1 = True
BID_VALUES_V1 = True  # 표식: 낙찰률 열과 상세의 마감일·예산·추정가격 줄
FIVE_SECTIONS_V1 = True
QUOTE_TOP_V1 = True
LOOKUP_FAILED = "지금은 참여업체를 조회하지 못했습니다(하루 조회 한도일 수 있습니다). 나라장터 원문에서 확인하세요."
_CACHE_DIR = Path(tempfile.gettempdir()) / "price-check-award-history"


def enabled() -> bool:
    return os.environ.get("PRICE_CHECK_AWARD_HISTORY", "1").strip() != "0"


@st.cache_data(ttl=3600, show_spinner="공공 입찰 기록을 불러오는 중입니다...")
def snapshot_path() -> str | None:
    """Local snapshot file; the pointer is re-read hourly. A failure raises and is not cached."""

    found = history.download_current(get_settings(), _CACHE_DIR)
    return str(found[0]) if found else None


@st.cache_data(ttl=3600, show_spinner=False)
def detail_path() -> str | None:
    """Resolve the optional detail snapshot hourly; failures are not cached."""
    found = bid_detail.download_current(get_settings(), _CACHE_DIR)
    return str(found[0]) if found else None


@st.cache_data(ttl=86400, show_spinner=False)
def _live_bidders(notice_no: str, notice_order) -> list[dict]:
    """Cache successful responses only, including a publicly empty list."""
    service_key = get_settings().resolved_g2b_research_service_key
    if not service_key:
        raise ValueError('Missing research key')
    return bid_detail.live_bidders(service_key, notice_no, notice_order)


def _warn(exc):
    logging.getLogger(__name__).warning('%s', type(exc).__name__)


@st.cache_data(ttl=3600, show_spinner=False)
def notices(path: str, codes: tuple[str, ...]) -> tuple[list[dict[str, Any]], str, str]:
    """history.lookup, kept per snapshot file and 세부품명: the page reruns on every click (about 0.2 s a read)."""

    return history.lookup(path, codes)


def _award_won(row: Mapping[str, Any]) -> int | float | None:
    """낙찰총액 as shown: the 1만 원 이상 amount, else the raw figure the API gave (단가 입찰)."""

    return number(row.get("award_amount")) or number(row.get("award_raw")) or None


def _award_rate(row: Mapping[str, Any]) -> int | float | str | None:
    """낙찰률(%) to three decimals; text that is not a number stays as the API gave it."""

    value = number(row.get("award_rate"))
    return (row.get("award_rate") or None) if value is None else round(value, 3)


def _bid_values(row: Mapping[str, Any]) -> str:
    """The stored figures the notice has, marked as reference; "" when it has none."""

    parts = [f"입찰 마감일 {row['deadline']}"] if row.get("deadline") else []
    for label, key in (("배정예산", "budget"), ("추정가격", "estimate")):
        if (won := number(row.get(key))) is not None:
            parts.append(f"{label} {won:,.0f}원")
    if (rate := _award_rate(row)) is not None:
        parts.append(f"낙찰률 {rate}" if isinstance(rate, str) else f"낙찰률 {rate}%")
    return " · ".join([*parts, "참고 · 견적 판정에 쓰지 않음"]) if parts else ""


def _remark(row: Mapping[str, Any]) -> str:
    parts = []
    if not row.get("awarded"):
        parts.append("낙찰 기록 없음")
    elif (row.get("award_lots") or 1) > 1:
        parts.append(f"분할 {int(row['award_lots'])}건 합계")
    if row.get("notice_kind") in {"재공고", "변경공고"}:
        parts.append(str(row["notice_kind"]))
    return " · ".join(parts)


def _spec_url(row: Mapping[str, Any], counts) -> str | None:
    """The notice's only spec file; several files (often several devices) give none, never a guess."""

    count, url = (counts or {}).get(row.get("notice_no"), (0, None))
    return safe_url(url if count == 1 else None if count > 1 else row.get("spec_url"))


def with_spec_urls(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The notices with the same spec link as the 입찰 기록 table, for links outside that box."""

    counts: dict[str, Any] = {}
    try:
        path = detail_path()
        if path:
            counts = bid_detail.spec_counts(path, [row["notice_no"] for row in rows])
    except Exception as exc:  # noqa: BLE001 - optional snapshot
        _warn(exc)
    return [{**row, "spec_url": _spec_url(row, counts)} for row in rows]


def table_rows(rows: Sequence[Mapping[str, Any]], counts=None) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        count, _ = (counts or {}).get(row.get('notice_no'), (0, None))
        remark = _remark(row)
        if count > 1:
            remark = ' · '.join(p for p in (remark, f'규격서 {count}개') if p)
        out.append(
            {
                "공고일": row.get("posted") or "미확인",
                "기관": row.get("institution") or "",
                "공고명": row.get("title") or "",
                "세부품명": row.get("detail_name") or "",
                "수량": " ".join(str(part) for part in (row.get("quantity"), row.get("unit")) if part),
                "배정예산(원)": row.get("budget") or row.get("estimate"),
                "낙찰총액(원)": _award_won(row),
                "낙찰률(%)": _award_rate(row),
                "낙찰업체": row.get("winner") or "",
                "참여업체 수": number(row.get("participants")),
                "낙찰일": row.get("award_date") or "",
                "비고": remark,
                "규격서": _spec_url(row, counts),
                "원문": safe_url(row.get("url")),
            }
        )
    return out


def summary(rows: Sequence[Mapping[str, Any]]) -> dict[str, int | None]:
    """공고·낙찰 건수와 1만 원 이상 낙찰총액의 최저·최고. No median, no unit price (price.md 8절)."""

    amounts = [int(row["award_amount"]) for row in rows if row.get("awarded") and row.get("award_amount")]
    return {
        "notices": len(rows),
        "awards": sum(1 for row in rows if row.get("awarded")),
        "low": min(amounts) if amounts else None,
        "high": max(amounts) if amounts else None,
    }


def heading(rows: Sequence[Mapping[str, Any]], *, since: str) -> str:
    counts = summary(rows)
    period = f"{since} 이후" if since else "받은 기간 전체"
    return f"이 품목의 공공 입찰 기록 — 공고 {counts['notices']:,}건 · 낙찰 {counts['awards']:,}건 ({period}) · 공고 총액이며 제품 단가 아님"


def render_detail(path, row):
    st.text(row.get('title') or '공고명 미확인')
    amount = _award_won(row)
    won = f'{amount:,.0f}원' if amount is not None else '미확인'
    st.text(f"{row.get('institution') or '기관 미확인'} · 낙찰업체 {row.get('winner') or '미확인'} · 낙찰총액 {won}")
    if values := _bid_values(row):
        st.text(values)
    bidders, specs = [], []
    if path:
        try:
            bidders, specs = bid_detail.detail(path, row['notice_no'])
        except Exception as exc:  # noqa: BLE001 - optional snapshot
            _warn(exc)
    for spec in specs:
        if url := safe_url(spec.get('url')):
            label = spec.get('name') or '규격서'
            st.link_button(''.join('\\' + c if c in string.punctuation else c for c in label), url)
    if not bidders:
        if not row.get('awarded'):
            st.info('나라장터에 낙찰 기록이 없는 공고라 참여업체를 알 수 없습니다.')
            return
        try:
            with st.spinner('참여업체를 조회하는 중입니다...'):
                bidders = _live_bidders(row['notice_no'], row.get('notice_order'))
        except Exception as exc:  # noqa: BLE001 - keep failure distinct from empty
            _warn(exc)
            st.info(LOOKUP_FAILED)
            return
    if not bidders:
        st.info('나라장터에 공개된 참여업체 명단이 없습니다.')
        return
    has_lots = any(b.get('lot') for b in bidders)
    table = [{
        '순위': number(b.get('rank')), '업체': b.get('company'), '투찰금액(원)': number(b.get('amount')),
        '투찰률(%)': number(b.get('rate')), '비고': b.get('remark'),
        **({'분할': b.get('lot')} if has_lots else {}),
    } for b in bidders]
    st.dataframe(table, hide_index=True, row_height=36, placeholder='—', column_config=number_column_config(table))


@st.fragment
def _table_and_detail(rows, *, key):
    path, counts = None, {}
    try:
        path = detail_path()
        if path:
            counts = bid_detail.spec_counts(path, [r['notice_no'] for r in rows])
    except Exception as exc:  # noqa: BLE001 - preserve the original box on read failure
        _warn(exc)
        path = None
    table = table_rows(rows, counts)
    links = {
        "규격서": st.column_config.LinkColumn("규격서", display_text="열기"),
        "원문": st.column_config.LinkColumn("원문", display_text="나라장터"),
    }
    event = st.dataframe(table, hide_index=True, row_height=36, placeholder="—",
                         column_config=number_column_config(table, links), on_select='rerun',
                         selection_mode='single-row', key=key)
    selected = event.selection.rows
    if selected and 0 <= selected[0] < len(rows):
        render_detail(path, rows[selected[0]])


def render(rows: Sequence[Mapping[str, Any]], *, since: str, data_as_of: str, key: str, expanded: bool = False) -> None:
    counts = summary(rows)
    title = (f"입찰 기록 — 공고 {counts['notices']:,}건 · 낙찰 {counts['awards']:,}건"
             if expanded else heading(rows, since=since))
    with st.expander(title, expanded=expanded):
        if not expanded:
            st.caption(NOTE)
        st.caption('줄을 누르면 참여업체와 투찰금액, 규격서가 나옵니다')
        if counts["low"] is not None:
            st.markdown(f"낙찰총액 **{counts['low']:,}원 ~ {counts['high']:,}원** (1만 원 이상 낙찰 기준)")
            st.text(f"자료 기준일 {data_as_of or '미확인'}")
        _table_and_detail(rows, key=key)
        if expanded:
            period = f"{since} 이후" if since else "받은 기간 전체"
            st.caption(
                f"{period} · 낙찰총액은 제품 단가가 아니며 수량·옵션·설치·유지보수와 다른 모델이 섞일 수 있습니다. "
                "단가계약은 단가 표기일 수 있고, 자체 개찰 공고는 나라장터 낙찰 기록이 없습니다. 견적 판정에는 쓰지 않습니다."
            )
    # Hidden marker: what the box showed (read by browser checks).
    st.markdown(
        f'<span id="award-history-v1" data-notices="{counts["notices"]}" data-awards="{counts["awards"]}" '
        'style="display:none"></span>',
        unsafe_allow_html=True,
    )
