"""거래 탭 전용 조건과 장부. 가격 판정은 전달받은 summary 그대로 쓴다."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from purchase_price.ui import result_board, result_summary, table_actions, theme

TRADE_LEDGER_V5 = True  # 배포 표식: 이 모듈의 화면이 바뀌면 올린다
CLOSED_BADGE_V2 = True
MAX_ROWS = 300
FIRST_ROWS = 10
SORTS = ("최신순", "싼 순", "비싼 순")
MISSING = "원문에서 확인"


def name(value: object) -> str:
    return " ".join(str(value or "").split())


def buyer_group(value: object) -> str:
    text = name(value)
    if "대학" in text and ("병원" in text or "의료원" in text) and "동물" not in text:
        return "대학병원"
    if any(word in text for word in ("병원", "의료원", "보건소", "보건지소", "보건진료", "적십자", "요양원", "국립재활원", "국립정신건강센터", "국립암센터")):
        return "병원·보건"
    if "의원" in re.sub(r"위원|의원회", "", text):
        return "병원·보건"
    if "소방" in text or re.search(r"119\s*(안전|구조|구급|특수)", text):  # 숫자만 보면 "제1191부대"가 섞인다
        return "소방"
    return "그 밖"


def amount(value: object) -> Decimal | None:
    try:
        number = Decimal(str(value).replace(",", "").replace("원", "").strip())
        return number if number.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def _day(row: Mapping[str, object]) -> int:
    try:
        return date.fromisoformat(str(row.get("거래일") or "")[:10]).toordinal()
    except ValueError:
        return 0


def sort_rows(rows: Sequence[Mapping[str, object]], order: str) -> list[Mapping[str, object]]:
    def key(row: Mapping[str, object]) -> tuple:
        price = amount(row.get("가격"))
        if order == "최신순":
            return (-_day(row),)
        return (price is None, (-price if order == "비싼 순" else price) if price is not None else 0, -_day(row))

    return sorted(rows, key=key)  # 같은 가격·날짜는 원본 순서 유지, 빈 값은 끝


def price_ranges(summary: Any, quote: Decimal | None) -> dict[str, tuple[Decimal | None, Decimal | None]]:
    bins = result_board.build_price_bins(summary, quote=quote if quote and quote > 0 else None) if summary else None
    if bins is None:
        return {}
    money = result_board._bin_money
    ranges = {}
    if bins.below or (quote is not None and quote > 0 and quote < bins.start):
        ranges[f"{money(bins.start)} 미만 ({bins.below})"] = (None, bins.start)
    for i, count in enumerate(bins.counts):
        low = bins.start + i * bins.step
        ranges[f"{money(low)}~{money(low + bins.step)} 원 ({count})"] = (low, low + bins.step)
    if bins.above or (quote is not None and quote >= bins.end):
        ranges[f"{money(bins.end)} 이상 ({bins.above})"] = (bins.end, None)
    return ranges


def select_rows(rows, trade_filter, *, group="", bounds=None, priced_ids=frozenset(), order="최신순"):
    selected = table_actions.filter_rows(rows, trade_filter)
    if group:
        selected = [r for r in selected if buyer_group(r.get("구매처")) == group]
    if bounds is not None:
        low, high = bounds
        selected = [r for r in selected if r.get("원천기록") in priced_ids
                    and (p := amount(r.get("가격"))) is not None
                    and (low is None or p >= low) and (high is None or p < high)]
    return sort_rows(selected, order)


def render_conditions(rows, *, summary, quote, quote_key, period_label):
    import streamlit as st

    # Existing new-search reset clears every trade_filter:: state, including ledger widgets.
    prefix = f"{table_actions.filter_key(quote_key)}::ledger::{period_label}::"
    groups = Counter(buyer_group(r.get("구매처")) for r in rows)
    suppliers = Counter(name(r.get("판매처")) for r in rows if name(r.get("판매처")))
    ranges = price_ranges(summary, quote)
    options = {
        "group": [""] + [g for g in ("대학병원", "병원·보건", "소방", "그 밖") if groups[g]],
        "supplier": [""] + sorted(suppliers, key=lambda s: (-suppliers[s], s)),
        "range": [""] + list(ranges),
        "sort": list(SORTS),
    }
    flt = table_actions.get_filter(quote_key)
    if flt.supplier not in options["supplier"] or (flt.year and flt.year not in {table_actions.trade_year(r.get("거래일")) for r in rows}):
        flt = table_actions.set_filter(quote_key, supplier=flt.supplier if flt.supplier in suppliers else "",
                                       year=flt.year if flt.year in {table_actions.trade_year(r.get("거래일")) for r in rows} else "")
    # TradeFilter is the single supplier source; a supplier-table callback updates it before this run.
    st.session_state[prefix + "supplier"] = flt.supplier
    for field, values in options.items():
        if st.session_state.get(prefix + field) not in values:
            st.session_state[prefix + field] = values[0]

    def changed(field):
        if st.session_state[prefix + field] is None:  # 고른 버튼을 다시 누르면 전체로
            st.session_state[prefix + field] = options[field][0]
        if field == "supplier":
            table_actions.set_filter(quote_key, supplier=st.session_state[prefix + field])
        table_actions.show_trade_tab(quote_key)

    cols = st.container(key="pc_ledger_filters").columns([2.4, 1.5, 1.4, .8])
    for col, field, label in zip(cols, options, ("구매 기관", "납품업체", "가격대", "정렬"), strict=True):
        def display(value, field=field):
            if not value:
                return "전체"
            if field == "group":
                return f"{value} {groups[value]}"
            if field == "supplier":
                return f"{value} ({suppliers[value]})"
            return value
        pick = col.segmented_control if field == "group" else col.selectbox
        pick(label, options[field], key=prefix + field, format_func=display, on_change=changed, args=(field,))

    def clear():
        table_actions.clear_filter(quote_key)
        for field, values in options.items():
            st.session_state[prefix + field] = values[0]
        table_actions.show_trade_tab(quote_key)

    ids = frozenset(t.record_id for t in summary.priced_trades) if summary else frozenset()
    order = st.session_state[prefix + "sort"]
    shown = select_rows(rows, flt, group=st.session_state[prefix + "group"],
                        bounds=ranges.get(st.session_state[prefix + "range"]), priced_ids=ids, order=order)
    narrowed = flt.active or any(st.session_state[prefix + f] != options[f][0] for f in ("group", "range"))
    year = f" · {flt.year}{'년' if flt.year.isdigit() else ''} 거래만" if flt.year else ""
    note = "이 조건은 거래 내역에만 적용됩니다. 위 시장단가·그래프는 바뀌지 않습니다. 구매 기관은 이름으로 나눠, 이름에 '대학'이 없는 대학병원은 병원·보건에 들어갑니다."
    if narrowed:
        text_col, clear_col = st.columns([5, 1], vertical_alignment="center")
        text_col.caption(f"{note} ({len(rows):,}건 중 {len(shown):,}건{year})")
        clear_col.button(table_actions.CLEAR_LABEL, key=prefix + "clear", on_click=clear, use_container_width=True)
    else:
        st.caption(note)
    return shown, ids, order


def ledger_html(rows, *, priced_ids, key, order="최신순", main_unit=None, contacts=None) -> str:
    if not rows:
        return '<p class="pc-ledger-empty">이 조건에 맞는 거래가 없습니다.</p>'
    from purchase_price.ui import supplier_contact as contact_ui

    token = "ledger-" + hashlib.sha256(key.encode()).hexdigest()[:16]
    priced_units = {result_summary.unit_key(row.get("단위")) for row in rows if row.get("원천기록") in priced_ids}
    priced_units.add(result_summary.unit_key(main_unit))  # 걸러 보면 가격에 쓴 거래가 목록에 없을 수 있다
    priced_units.discard("")
    shown = sort_rows(rows, order)[:MAX_ROWS]
    lines, details = [], []

    def text(value):
        raw = " ".join(str(value).split()) if value is not None else ""  # 빈 줄이 남으면 표가 마크다운으로 깨진다
        return theme.esc(raw if raw not in {"", "미확인", "확인 안 됨"} else MISSING)

    def won(value):
        number = amount(value)
        return f"{number:,.0f}원" if number is not None else MISSING

    for i, row in enumerate(shown):
        unit = name(row.get("단위"))
        unit = unit if unit and unit != "미확인" else "단위 미확인"
        price = text(won(row.get("가격")))
        qty = text(row.get("수량")) + ("" if unit == "대" else " " + text(unit))
        reason = "가격 계산에서 뺌"
        unit_id = result_summary.unit_key(row.get("단위"))
        if priced_units and unit_id and unit_id not in priced_units:
            reason = f"단위가 달라({unit}) 가격 계산에서 뺌"
        excluded = f'<small class="pc-ledger-out">{text(reason)}</small>' if row.get("원천기록") not in priced_ids else ""
        badge = contact_ui.closed_badge_html(contact_ui.get_contact(contacts, name(row.get("판매처"))))
        badge = f" {badge}" if badge else ""
        lines.append(
            f'<label class="pc-ledger-row{" pc-ledger-extra" if i >= FIRST_ROWS else ""}" data-index="{i}">'
            f'<input type="radio" name="{token}" value="{i}" aria-label="{text(row.get("거래일"))} {text(row.get("구매처"))} 거래 상세">'
            f'<span>{text(row.get("거래일"))}</span><span><b>{text(row.get("구매처"))}</b>'
            f'<small>{text(row.get("사업명"))}</small></span><span>{qty}</span><span><b>{price}</b>{excluded}</span>'
            f'<span style="display:flex;align-items:center;gap:5px"><span>{text(row.get("판매처"))}</span>{badge}</span></label>'
        )
        fields = [("거래일", row.get("거래일")), ("기관", row.get("구매처")), ("사업명", row.get("사업명")),
                  ("납품업체", row.get("판매처")),
                  ("수량·총액", f'{row.get("수량") if row.get("수량") is not None else MISSING}{"" if unit == "대" else " "}{unit} · {won(row.get("총액"))}'),
                  ("거래조건", row.get("거래조건"))]
        url = result_summary._g2b_url(row.get("원천기록"))
        details.append(f'<article class="pc-ledger-detail" data-index="{i}"><strong>{price}</strong>'
                       f'<p>1{text(unit)} 기준{excluded}</p><dl>'
                       + "".join(f'<div><dt>{label}</dt><dd>{text(value)}{badge if label == "납품업체" else ""}</dd></div>'
                                  for label, value in fields)
                       + '</dl>' + (f'<a href="{theme.esc(url)}" target="_blank" rel="noopener">나라장터 원문 ↗</a>' if url else "") + '</article>')
    rules = "".join(f'#{token}:has(.pc-ledger-row[data-index="{i}"] input:checked) .pc-ledger-detail[data-index="{i}"]{{display:block}}' for i in range(len(shown)))
    more = (f'<label class="pc-ledger-more"><input type="checkbox" aria-label="거래 더 보기">'
            f'<span>더 보기 ({len(shown) - FIRST_ROWS}줄)</span><b>접기</b></label>') if len(shown) > FIRST_ROWS else ""
    limit = ""
    if len(rows) > MAX_ROWS:
        wording = {"최신순": "최근 300건만", "싼 순": "단가가 낮은 순 300건만", "비싼 순": "단가가 높은 순 300건만"}[order]
        limit = f'<span class="pc-ledger-limit">{wording} 표시합니다. 나머지는 아래 표와 Excel에 있습니다.</span>'
    return (theme.LEDGER_CSS + f'<style>{rules}</style><div class="pc-ledger" id="{token}"><div class="pc-ledger-list">'
            '<div class="pc-ledger-head"><span>거래일</span><span>구매 기관 · 사업명</span><span>수량</span><span>1단위당 단가</span><span>납품업체</span></div>'
            + "".join(lines) + more + limit + '</div><div class="pc-ledger-details">' + "".join(details) + '</div></div>')
