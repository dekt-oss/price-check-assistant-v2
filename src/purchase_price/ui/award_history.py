"""「이 품목의 공공 입찰 기록」 상자 (가격 조사 결과). 화면은 render 를 부르기만 한다.

정의: docs/metrics/price.md 8절. 같은 품목을 공공기관이 입찰로 산 기록을 참고로 보여 줄 뿐이다.
낙찰총액은 공고 한 건의 합계라서 같은 제품 가격 계산과 견적 판정에 쓰지 않는다. 가운데 값·단가를 만들지 않는다.
"""

from __future__ import annotations

import html
import json
import os
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import streamlit as st

from purchase_price.config import get_settings
from purchase_price.services import award_history as history
from purchase_price.ui.number_columns import number, number_column_config

NOTE = (
    "참고 · 견적 판정에 쓰지 않음 — 같은 품목(세부품명)을 공공기관이 입찰로 산 기록입니다. "
    "금액은 공고 한 건의 총액이라 수량·옵션·설치·유지보수가 섞여 있을 수 있고, 모델이 다를 수 있습니다. "
    "단가계약 공고는 총액 대신 단가가 적혀 있을 수 있습니다. "
    "자체 조달시스템으로 개찰한 공고(대학병원 대부분)는 나라장터에 낙찰 기록이 없습니다."
)
_CACHE_DIR = Path(tempfile.gettempdir()) / "price-check-award-history"


def enabled() -> bool:
    return os.environ.get("PRICE_CHECK_AWARD_HISTORY", "1").strip() != "0"


@st.cache_data(ttl=3600, show_spinner="공공 입찰 기록을 불러오는 중입니다...")
def snapshot_path() -> str | None:
    """Local snapshot file; the pointer is re-read hourly. A failure raises and is not cached."""

    found = history.download_current(get_settings(), _CACHE_DIR)
    return str(found[0]) if found else None


@st.cache_data(ttl=3600, show_spinner=False)
def notices(path: str, codes: tuple[str, ...]) -> tuple[list[dict[str, Any]], str, str]:
    """history.lookup, kept per snapshot file and 세부품명: the page reruns on every click (about 0.2 s a read)."""

    return history.lookup(path, codes)


def _award_won(row: Mapping[str, Any]) -> int | float | None:
    """낙찰총액 as shown: the 1만 원 이상 amount, else the raw figure the API gave (단가 입찰)."""

    return number(row.get("award_amount")) or number(row.get("award_raw")) or None


def _remark(row: Mapping[str, Any]) -> str:
    parts = []
    if not row.get("awarded"):
        parts.append("낙찰 기록 없음")
    elif (row.get("award_lots") or 1) > 1:
        parts.append(f"분할 {int(row['award_lots'])}건 합계")
    if row.get("notice_kind") in {"재공고", "변경공고"}:
        parts.append(str(row["notice_kind"]))
    return " · ".join(parts)


def table_rows(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        urls = json.loads(row.get("spec_urls") or "[]")
        out.append(
            {
                "공고일": row.get("posted") or "미확인",
                "기관": row.get("institution") or "",
                "공고명": row.get("title") or "",
                "세부품명": row.get("detail_name") or "",
                "수량": " ".join(str(part) for part in (row.get("quantity"), row.get("unit")) if part),
                "배정예산(원)": row.get("budget") or row.get("estimate"),
                "낙찰총액(원)": _award_won(row),
                "낙찰업체": row.get("winner") or "",
                "낙찰일": row.get("award_date") or "",
                "비고": _remark(row),
                "규격서": urls[0] if urls else None,
                "원문": row.get("url"),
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
    return f"이 품목의 공공 입찰 기록 — 공고 {counts['notices']:,}건 · 낙찰 {counts['awards']:,}건 ({period})"


def reference_html(rows: Sequence[Mapping[str, Any]], *, since: str) -> str:
    """Grey line inside the conclusion card: the same counts and range as the box, never as the answer."""

    counts = summary(rows)
    period = f"{since} 이후" if since else "받은 기간 전체"
    found = f"입찰공고 <b>{counts['notices']:,}건</b> · 낙찰 <b>{counts['awards']:,}건</b>"
    if counts["low"] is None:
        found += "이고 1만 원 이상 낙찰 금액은 없습니다"
    else:
        found += f", 낙찰총액 <b>{counts['low']:,}원 ~ {counts['high']:,}원</b>(1만 원 이상 기준)입니다"
    return (
        '<div class="rl-category-ref rl-keep" id="purchase-award-reference-v1">'
        f"공공 입찰 기록(참고) · 같은 품목을 공공기관이 입찰로 산 기록은 {html.escape(period)} {found}. "
        "공고 한 건의 총액(단가계약 공고는 단가)이라 같은 제품의 가격이 아니며 견적 판정에 쓰지 않습니다. "
        "아래 '이 품목의 공공 입찰 기록' 표에서 공고를 확인하세요.</div>"
    )


def render(rows: Sequence[Mapping[str, Any]], *, since: str, data_as_of: str, expanded: bool) -> None:
    counts = summary(rows)
    with st.expander(heading(rows, since=since), expanded=expanded):
        st.caption(NOTE)
        if counts["low"] is not None:
            st.markdown(
                f"낙찰총액 **{counts['low']:,}원 ~ {counts['high']:,}원** "
                f"(1만 원 이상 낙찰 기준 · 자료 기준일 {data_as_of or '미확인'})"
            )
        table = table_rows(rows)
        links = {
            "규격서": st.column_config.LinkColumn("규격서", display_text="열기"),
            "원문": st.column_config.LinkColumn("원문", display_text="나라장터"),
        }
        st.dataframe(table, hide_index=True, column_config=number_column_config(table, links))
    # Hidden marker: what the box showed (read by browser checks).
    st.markdown(
        f'<span id="award-history-v1" data-notices="{counts["notices"]}" data-awards="{counts["awards"]}" '
        'style="display:none"></span>',
        unsafe_allow_html=True,
    )
