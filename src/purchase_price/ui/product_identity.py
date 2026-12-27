"""What product this is: one labelled grid shared by 가격 조사, 견적서 검토 and the device page.

Before 2026-10-10 the result title glued 품목명 and 모델명 together ("가스 마취기 Flow-c") with a grey
line of company and permit under it, so a reader could not tell which word was the model, which
the item and which the company. This block names every part in the same place for every product:

    모델명 | 품목명(식약처) | 제조·수입업체 | 식약처 허가번호 | 등급 | 나라장터 세부품명(코드) | 검색어

The model is the large value, labels are small and grey, and a field without data shows "확인 전"
or "—" instead of disappearing, so the grid keeps its shape. Each field can carry a status word
(``pc-pill``: colour never carries meaning alone). The same grid draws the values read from a
quote ("견적서에 적힌 값") next to the product the app matched ("확인된 제품").

Pure functions over plain values; class prefix ``pi-``. New module, so a Streamlit process that
keeps older modules after a deploy never mixes it up.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from typing import Any

from purchase_price.ui.theme import TONE_MUTED, TONE_OK, TONE_WARN, esc, pill_html

PRODUCT_IDENTITY_V1 = True
# 2026-10-10: a bare model name shared by several permits is narrowed to the quote's / trades'
# maker, else shown as "허가 N건 — 확인 필요" without merging makers.
PRODUCT_IDENTITY_V2 = True
# Runtime marker (2026-11): official names as rows, each a search link (OfficialRow).
OFFICIAL_NAME_ROWS_V1 = True
PRODUCT_HEADER_SAFETY_V1 = True
STATUS_TO_CHECK_V1 = True  # 「상태 확인 필요」(취소일 없는 코드 6)

NOT_CHECKED = "확인 전"
NONE = "—"

CSS = """
<style>
.pi-sr {position:absolute !important; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden;
  clip:rect(0,0,0,0); white-space:nowrap; border:0;}
.pi-cq {container-type:inline-size; min-width:0;}
.pi-block {margin:0 0 4px 0;}
.pi-title {display:flex; align-items:center; gap:8px; font-size:12px; font-weight:800; color:var(--pc-muted);
  margin:0 0 7px 2px; letter-spacing:-0.1px;}
/* Each cell draws its left and top line; the grid is pulled 1px up-left inside a clipped frame so
   the outer edge shows only the frame, and a short last row leaves white space, not a grey block. */
.pi-frame {border:1px solid #e3e3dd; border-radius:11px; overflow:hidden; background:#FFFFFF;}
.pi-grid {display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:0; margin:-1px 0 0 -1px;}
.pi-cell {background:#FFFFFF; padding:10px 14px 11px 14px; min-width:0; border-left:1px solid #e3e3dd;
  border-top:1px solid #e3e3dd;}
.pi-cell.pi-span2 {grid-column:span 2;}
.pi-cell.pi-main {background:#f7f7f4;}
.pi-label {display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:3px 6px;
  font-size:11px; color:#667069; line-height:1.4; min-height:20px;}
.pi-label .pc-pill {padding:2px 7px; font-size:10.5px; flex:none; margin:0 !important;}
.pi-value {font-size:14px; font-weight:700; color:var(--pc-navy); line-height:1.4; margin-top:3px;
  word-break:keep-all; overflow-wrap:anywhere;}
.pi-main .pi-value {font-size:22px; font-weight:800; letter-spacing:-0.6px; line-height:1.25; margin-top:2px;}
.pi-value.pi-empty {color:#667069; font-weight:600;}
.pi-main .pi-value.pi-empty {font-size:17px;}
.pi-note {font-size:11px; color:#667069; line-height:1.45; margin-top:2px; word-break:keep-all;}
.pi-pair {display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr); gap:12px;}
.pi-pair .pi-grid {grid-template-columns:repeat(2,minmax(0,1fr));}
.pi-pair .pi-main .pi-value {font-size:18px;}
.pi-pair .pi-cell {padding:8px 11px 9px 11px;}
.pi-pair .pi-cell.pi-span2 {grid-column:auto;}
.pi-pair .pi-value {font-size:13px;}
.pi-pair .pi-note {display:none;}
#product-identity-v1 {margin:0 0 12px 0;}
/* 1024px window (sidebar open): three columns keep the grid at two rows. */
@container (max-width: 640px) {
  .pi-grid {grid-template-columns:repeat(3,minmax(0,1fr));}
  .pi-cell.pi-span2 {grid-column:auto;}
  .pi-pair {grid-template-columns:1fr; gap:14px;}
}
@container (max-width: 420px) {
  .pi-grid {grid-template-columns:repeat(2,minmax(0,1fr));}
}
@container (max-width: 250px) {
  .pi-grid, .pi-pair .pi-grid {grid-template-columns:1fr;}
  .pi-cell.pi-span2 {grid-column:auto;}
}
</style>
"""


@dataclass(frozen=True)
class IdentityField:
    """One labelled value. An empty ``value`` shows ``empty_text`` in grey; it never disappears."""

    key: str
    label: str
    value: str = ""
    status: str = ""
    tone: str = TONE_MUTED
    note: str = ""
    empty_text: str = NOT_CHECKED
    main: bool = False
    span: int = 1


def _text(value: object) -> str:
    return " ".join(str(value or "").split())


def _unique(values: Iterable[object]) -> list[str]:
    return list(dict.fromkeys(text for text in (_text(value) for value in values) if text))


def first_with_more(values: Iterable[object], counter: str) -> str:
    """'(주)메디아나 외 2곳' / '제인 20-5001 호 외 1건' / ''."""

    items = _unique(values)
    if not items:
        return ""
    return items[0] + (f" 외 {len(items) - 1}{counter}" if len(items) > 1 else "")


def grade_text(grade: object) -> str:
    text = _text(grade)
    if not text:
        return ""
    return text if text.endswith("등급") else f"{text}등급"


def detail_class_text(name: object, code: object) -> str:
    """'가스마취기 (4211180701)' with whichever half is known."""

    name_text, code_text = _text(name), _text(code)
    if name_text and code_text:
        return f"{name_text} ({code_text})"
    return name_text or code_text


def most_common(values: Iterable[object]) -> str:
    counts: dict[str, int] = {}
    for text in (_text(value) for value in values):
        if text:
            counts[text] = counts.get(text, 0) + 1
    if not counts:
        return ""
    return max(counts, key=lambda key: (counts[key], -list(counts).index(key)))


def detail_class_of(candidates: Iterable[Any]) -> tuple[str, str]:
    """(세부품명, 코드) most of the same-product 나라장터 trades were booked under.

    The 세부품명 is the first part of the 나라장터 title ("가스마취기, 드래거, Fabius, ...")
    of the trades under the most common code.
    """

    rows = [
        (_text(getattr(candidate, "detail_code", "")), _text(getattr(candidate, "product_title", "")))
        for candidate in candidates
    ]
    code = most_common(code for code, _title in rows)
    if not code:
        return most_common(title.split(",")[0] for _code, title in rows), ""
    name = most_common(title.split(",")[0] for row_code, title in rows if row_code == code)
    return name, code


def model_status(
    *,
    identity_status: str = "",
    identity_match: str = "",
    ambiguous: bool = False,
    direct_count: int = 0,
) -> tuple[str, str]:
    """(word, tone) for the model: what confirmed that this model exists as named."""

    if identity_status == "success" and identity_match in {"model", "udi", "permit"}:
        if ambiguous:
            return "허가 여러 건", TONE_WARN
        return "식약처 확인", TONE_OK
    if direct_count:
        return "나라장터 거래 확인", TONE_OK
    if identity_status == "success_0":
        return "식약처 목록에 없음", TONE_WARN
    return NOT_CHECKED, TONE_MUTED


def permit_status(*, permit: str, status_label: str = "", found: bool = False) -> tuple[str, str]:
    """(word, tone) for the 허가번호: 판매 가능/취소됨 when the item-status index knows, else 확인됨."""

    label = _text(status_label)
    if label:
        if "확인 필요" in label:
            return "상태 확인 필요", TONE_WARN
        if "취소" in label:
            return "취소됨", "danger"
        if "수출" in label:
            return "수출 전용", TONE_WARN
        if "정상" in label or "판매" in label:
            return "판매 가능", TONE_OK
        return label, TONE_MUTED
    if permit and found:
        return "확인됨", TONE_OK
    if permit:
        return "", TONE_MUTED
    return NOT_CHECKED, TONE_MUTED


def product_fields(
    *,
    model: str,
    model_state: tuple[str, str] = (NOT_CHECKED, TONE_MUTED),
    mfds_product: str = "",
    companies: Sequence[str] = (),
    procurement_maker: str = "",
    permit_numbers: Sequence[str] = (),
    permit_type: str = "",
    permit_state: tuple[str, str] = ("", TONE_MUTED),
    permit_note: str = "",
    grade: str = "",
    detail_name: str = "",
    detail_code: str = "",
    detail_note: str = "",
    search_text: str = "",
) -> list[IdentityField]:
    """The fixed field list for a product, in the fixed order. 검색어 only when it differs."""

    company = first_with_more(companies, "곳")
    company_note = "식약처 등록" if company else ""
    if not company and _text(procurement_maker):
        company = _text(procurement_maker)
        company_note = "나라장터 거래에 적힌 제조사"
    permit = first_with_more(permit_numbers, "건")
    permit_label = f"식약처 {_text(permit_type)}번호" if _text(permit_type) in {"허가", "인증", "신고"} else "식약처 허가번호"
    detail = detail_class_text(detail_name, detail_code)
    fields = [
        IdentityField(
            "model", "모델명", _text(model), status=model_state[0], tone=model_state[1], main=True
        ),
        IdentityField("mfds_product", "품목명(식약처)", _text(mfds_product)),
        IdentityField("company", "제조·수입업체", company, note=company_note, span=2),
        IdentityField(
            "permit",
            permit_label,
            permit,
            status=permit_state[0],
            tone=permit_state[1],
            note=_text(permit_note),
        ),
        IdentityField("grade", "등급", grade_text(grade), empty_text=NONE if permit else NOT_CHECKED),
        IdentityField(
            "detail_class",
            "나라장터 세부품명(코드)",
            detail,
            note=_text(detail_note),
            empty_text=NONE,
            span=2,
        ),
    ]
    search = _text(search_text)
    if search and _normal(search) != _normal(model):
        fields[-1] = IdentityField(**{**fields[-1].__dict__, "span": 1})
        fields.append(IdentityField("search", "검색어", search))
    return fields


def _normal(value: str) -> str:
    return "".join(value.split()).casefold()


def _permit_type(permit: object) -> str:
    text = "".join(str(permit or "").split())
    if text.startswith(("제허", "수허")):
        return "허가"
    if text.startswith(("제인", "수인")):
        return "인증"
    if text.startswith(("제신", "수신")):
        return "신고"
    return ""


_COMPANY_NOISE = ("주식회사", "(주)", "㈜", "(유)", "유한회사", "(합)", "co.,ltd", "co.", "ltd", "inc.", "inc")


def _company_core(name: object) -> str:
    text = _text(name).casefold()
    for noise in _COMPANY_NOISE:
        text = text.replace(noise, "")
    return "".join(ch for ch in text if ch.isalnum())


def _maker_matches(company: object, makers: Iterable[object]) -> bool:
    """Same maker by name, ignoring 주식회사/(주) and spacing; either name may contain the other."""

    core = _company_core(company)
    if len(core) < 2:
        return False
    for maker in makers:
        other = _company_core(maker)
        if len(other) >= 2 and (core in other or other in core):
            return True
    return False


def _distinct_identities(records: Sequence[Any]) -> int:
    return len(
        {
            (_normal(_text(getattr(r, "permit_number", ""))), _normal(_text(getattr(r, "registered_company", ""))),
             _normal(_text(getattr(r, "product_name", ""))))
            for r in records
        }
    )


def matched_product_fields(
    *,
    identity: Any = None,
    workspace: Any = None,
    candidates: Sequence[Any] = (),
    fallback_model: str = "",
    status_labels: Mapping[str, str] | None = None,
    prefer_makers: Sequence[object] = (),
) -> list[IdentityField]:
    """The product the app matched, from the 식약처 identity index (``MfdsIdentityLookup``), the
    식약처 search (``MfdsWorkspaceResult``) and the same-product 나라장터 trades. Read with getattr
    so a cached older result class still draws."""

    status = _text(getattr(identity, "status", ""))
    match = _text(getattr(identity, "match_type", ""))
    # A 품목- or 업체-level hit names other models' permits: only a model-level hit fills the grid.
    model_level = status == "success" and match in {"model", "udi", "permit"}
    records = tuple(getattr(identity, "records", ()) or ()) if model_level else ()
    ambiguous = _text(getattr(getattr(identity, "identity_status", ""), "value", "")).upper() == "AMBIGUOUS"
    exact = tuple(getattr(workspace, "exact_records", ()) or ()) if workspace is not None else ()
    if not records and exact and getattr(workspace, "exact_confirmed", False):
        status, match = "success", "model"
    maker = most_common(getattr(candidate, "manufacturer", "") for candidate in candidates)
    narrowed = False
    if len(records) > 1 and _distinct_identities(records) > 1:
        # The same bare model name sits under several permits (often other makers'): keep the permit
        # of the maker named on the quote or on the trades that were actually used.
        keep = tuple(r for r in records if _maker_matches(getattr(r, "registered_company", ""), [*prefer_makers, maker]))
        if keep and len(keep) < len(records):
            records, narrowed = keep, True
        ambiguous = _distinct_identities(records) > 1
    first = records[0] if records else (exact[0] if exact else None)

    model = _text(getattr(first, "model_name", "")) or _text(fallback_model)
    permits = _unique(getattr(record, "permit_number", "") for record in (records or exact))
    companies = _unique(getattr(record, "registered_company", "") for record in records)
    if candidates:
        detail_name, detail_code = detail_class_of(candidates)
    else:
        detail_name, detail_code = "", ""
    label = ""
    for permit in permits:
        label = (status_labels or {}).get("".join(permit.split()), "")
        if label:
            break
    models = _unique(getattr(record, "model_name", "") for record in records)
    if ambiguous and len(records) > 1:
        return _ambiguous_fields(records, model=model, candidates=candidates, maker=maker)
    permit_note = f"이 허가의 모델 {len(models)}개" if len(models) > 1 else ""
    if narrowed:
        permit_note = "같은 모델명 허가가 여러 건이라 견적서·거래의 업체와 같은 허가만 보여줍니다"
    return product_fields(
        model=model,
        model_state=model_status(
            identity_status=status, identity_match=match, ambiguous=ambiguous, direct_count=len(candidates)
        ),
        mfds_product=_text(getattr(first, "product_name", "")),
        companies=companies,
        procurement_maker=maker,
        permit_numbers=permits,
        permit_type=_permit_type(permits[0]) if permits else "",
        permit_state=permit_status(
            permit=permits[0] if permits else "", status_label=label, found=bool(permits) and status == "success"
        ),
        permit_note=permit_note,
        grade=_text(getattr(first, "grade", "")),
        detail_name=detail_name,
        detail_code=detail_code,
        detail_note=f"같은 제품 거래 {len(candidates)}건 기준" if candidates else "같은 제품 거래 0건",
    )


def _ambiguous_fields(records: Sequence[Any], *, model: str, candidates: Sequence[Any], maker: str) -> list[IdentityField]:
    """Several permits share the model name and none matches the quote's maker: say so, merge nothing."""

    permits = _unique(getattr(record, "permit_number", "") for record in records)
    companies = _unique(getattr(record, "registered_company", "") for record in records)
    products = _unique(getattr(record, "product_name", "") for record in records)
    grades = _unique(getattr(record, "grade", "") for record in records)
    detail_name, detail_code = detail_class_of(candidates) if candidates else ("", "")
    fields = product_fields(
        model=model,
        model_state=("허가 여러 건", TONE_WARN),
        mfds_product=products[0] if len(products) == 1 else "",
        companies=companies if len(companies) == 1 else (),
        procurement_maker=maker,
        grade=grades[0] if len(grades) == 1 else "",
        detail_name=detail_name,
        detail_code=detail_code,
        detail_note=f"같은 제품 거래 {len(candidates)}건 기준" if candidates else "같은 제품 거래 0건",
    )
    shown = " · ".join(permits[:3]) + (f" 외 {len(permits) - 3}건" if len(permits) > 3 else "")
    out = []
    for field in fields:
        if field.key == "permit":
            field = replace(
                field, value=f"같은 모델명 허가 {len(permits)}건 — 확인 필요", note=shown,
                status="확인 필요", tone=TONE_WARN,
            )
        elif field.key == "company" and len(companies) > 1:
            field = replace(
                field, value=f"업체 {len(companies)}곳 — 확인 필요", note=" · ".join(companies[:3]),
            )
        elif field.key == "mfds_product" and not field.value:
            field = replace(field, empty_text="품목이 여러 개 — 확인 필요")
        elif field.key == "grade" and not field.value:
            field = replace(field, empty_text="확인 필요")
        out.append(field)
    return out


# ── 견적서에 적힌 값 ──


def _number(value: object) -> str:
    if value is None or value == "":
        return ""
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return _text(value)
    if not number.is_finite():
        return ""
    return f"{number:,.0f}" if number == number.to_integral_value() else f"{number.normalize():,}"


def quote_fields(item: Any) -> list[IdentityField]:
    """What the quote file says, as read: 모델, 품명, 제조사, 규격, 수량, 단위, 견적 단가."""

    def get(name: str) -> str:
        return _text(getattr(item, name, ""))

    price = _number(getattr(item, "unit_price", None))
    quantity = _number(getattr(item, "quantity", None))
    unit = get("unit")
    missing = "견적서에 없음"
    return [
        IdentityField("model", "모델", get("model_name"), empty_text=missing, main=True),
        IdentityField("product", "품명", get("product_name"), empty_text=missing),
        IdentityField("maker", "제조사", get("manufacturer"), empty_text=missing),
        IdentityField("spec", "규격", get("specification"), empty_text=missing),
        # One cell so "2 대" reads as one thing; a missing half says so in the note.
        IdentityField(
            "quantity",
            "수량 · 단위",
            " ".join(part for part in (quantity, unit) if part),
            note="" if (quantity and unit) or not (quantity or unit) else ("단위 없음" if quantity else "수량 없음"),
            empty_text=missing,
        ),
        IdentityField("price", "견적 단가", f"{price}원" if price else "", empty_text=missing),
    ]


# ── HTML ──


def _cell_html(field: IdentityField) -> str:
    classes = ["pi-cell"]
    if field.main:
        classes.append("pi-main")
    if field.span >= 2:
        classes.append("pi-span2")
    status = pill_html(field.status, field.tone) if field.status else ""
    value = field.value or field.empty_text
    value_class = "pi-value" if field.value else "pi-value pi-empty"
    note = f'<div class="pi-note">{esc(field.note)}</div>' if field.note else ""
    return (
        f'<div class="{" ".join(classes)}" data-field="{esc(field.key)}">'
        f'<div class="pi-label"><span>{esc(field.label)}</span>{status}</div>'
        f'<div class="{value_class}">{esc(value)}</div>{note}</div>'
    )


def grid_html(fields: Sequence[IdentityField], *, title: str = "") -> str:
    head = f'<div class="pi-title">{esc(title)}</div>' if title else ""
    cells = "".join(_cell_html(field) for field in fields)
    return f'<div class="pi-block">{head}<div class="pi-frame"><div class="pi-grid">{cells}</div></div></div>'


def identity_html(
    fields: Sequence[IdentityField],
    *,
    marker_heading: str = "",
    element_id: str = "product-identity-v1",
    include_css: bool = True,
) -> str:
    """The product grid. ``marker_heading`` is a visually hidden <h2> (the production smoke and
    screen readers read "DFM100 거래가격")."""

    heading = f'<div class="pi-sr"><h2>{esc(marker_heading)}</h2></div>' if marker_heading else ""
    return (
        (CSS if include_css else "")
        + f'<div class="pi-cq" id="{esc(element_id)}">{heading}{grid_html(fields)}</div>'
    )


def pair_html(
    left: Sequence[IdentityField],
    right: Sequence[IdentityField],
    *,
    left_title: str = "견적서에 적힌 값",
    right_title: str = "확인된 제품",
    include_css: bool = True,
) -> str:
    """Two grids side by side (stacked when narrow): what the file says next to what was matched."""

    return (
        (CSS if include_css else "")
        + '<div class="pi-cq" id="product-identity-pair-v1"><div class="pi-pair">'
        + grid_html(left, title=left_title)
        + grid_html(right, title=right_title)
        + "</div></div>"
    )


def field_map(fields: Iterable[IdentityField]) -> Mapping[str, IdentityField]:
    return {field.key: field for field in fields}


# ── Official names (가격 조사 result, 2026-11) ──
# One row per official name (식약처 품목명 · 나라장터 세부품명 · 허가번호 · 업체): the name opens a
# search for it in a new tab, and the row says what that whole name costs or holds.

ROWS_CSS = """
<style>
.pi-rows {display:grid; grid-template-columns:minmax(0,1fr);}
.pi-row {display:grid; grid-template-columns:132px minmax(0,1.05fr) minmax(0,1.25fr); gap:4px 14px; align-items:baseline;
  padding:9px 16px; border-top:1px solid #e3e3dd; min-width:0;}
.pi-row:first-child {border-top:0;}
.pi-row-main {background:#f7f7f4; padding:12px 16px;}
.pi-rlabel {font-size:11.5px; color:#667069; line-height:1.4;}
.pi-rvalue {display:flex; flex-wrap:wrap; align-items:center; gap:4px 8px; font-size:14px; font-weight:700;
  color:var(--pc-navy); line-height:1.4; min-width:0; overflow-wrap:anywhere; word-break:keep-all;}
.pi-rvalue .pc-pill {padding:2px 7px; font-size:10.5px; margin:0 !important;}
.pi-row-main .pi-rvalue {font-size:22px; font-weight:800; letter-spacing:-0.6px;}
.pi-rvalue a {color:#0b6b55; text-decoration:underline; text-underline-offset:3px;}
.pi-rvalue a:hover {color:var(--pc-teal);}
.pi-rvalue.pi-empty {color:#667069; font-weight:600;}
.pi-rline {font-size:12.5px; color:#4a524c; line-height:1.5; min-width:0; overflow-wrap:anywhere; word-break:keep-all;}
.pi-rline b {color:var(--pc-navy);}
.pi-title {display:flex; flex-wrap:wrap; align-items:baseline; gap:4px 8px; margin:0; font-size:28px; font-weight:750;
  line-height:1.35; letter-spacing:-0.8px; color:var(--pc-navy); word-break:keep-all; overflow-wrap:anywhere;}
.pi-product {margin-top:4px; font-size:16px; font-weight:500; color:var(--pc-text-2);}
.pi-sub {margin-top:4px; font-size:14px; color:var(--pc-muted);}
.pi-status {display:flex; flex-wrap:wrap; align-items:baseline; gap:4px 8px; margin-top:8px;}
.pi-status .pc-pill {margin:0;}
.pi-safety {max-width:100%; color:var(--pc-warning);}
.pi-safety > summary {cursor:pointer; width:fit-content; padding:3px 9px; border-radius:4px;
  background:var(--pc-warning-bg); font-size:13px; font-weight:600; line-height:1.6;}
.pi-safety.pi-danger {flex-basis:100%; color:var(--pc-danger);}
.pi-safety.pi-danger > summary {border-radius:6px; background:var(--pc-danger-bg); white-space:normal;}
.pi-safety-body {margin-top:8px; padding:16px; background:var(--pc-surface); border:1px solid var(--pc-border);
  border-radius:8px; color:var(--pc-text); font-size:14px;}
.pi-safety-scroll {overflow:auto; max-height:360px; margin:8px 0;}
.pi-safety-scroll td {min-width:72px;} .pi-safety-scroll td:not(:last-child) {white-space:nowrap;}
.pi-safety-body p {margin:4px 0 8px;}
.pi-fold {margin:6px 0 10px;}
.pi-fold > summary {width:fit-content; cursor:pointer; font-size:14px; font-weight:600; color:var(--pc-primary);}
.pi-fold[open] > summary {margin-bottom:8px;}
.pi-rows-note {font-size:11.5px; color:#667069; margin:6px 2px 0 2px; line-height:1.5;}
@container (max-width: 640px) {
  .pi-row {grid-template-columns:minmax(0,1fr); padding:9px 12px;}
  .pi-row-main .pi-rvalue {font-size:19px;}
}
</style>
"""


@dataclass(frozen=True)
class OfficialRow:
    """One official name. ``href`` makes the name a new-tab search; ``line`` is its price or count."""

    key: str
    label: str
    value: str = ""
    href: str = ""
    status: str = ""
    tone: str = TONE_MUTED
    line: str = ""
    empty_text: str = NONE
    main: bool = False
    title_line: str | None = None  # 제목에 쓸 이미 이스케이프한 등급·허가 메모


def _row_html(row: OfficialRow) -> str:
    status = pill_html(row.status, row.tone) if row.status else ""
    if not row.value:
        value = f'<div class="pi-rvalue pi-empty">{esc(row.empty_text)}{status}</div>'
    elif row.href:
        value = (
            f'<div class="pi-rvalue"><a href="{esc(row.href)}" target="_blank" rel="noopener" '
            f'title="{esc(row.value)}(으)로 검색 (새 탭)">{esc(row.value)} ›</a>{status}</div>'
        )
    else:
        value = f'<div class="pi-rvalue">{esc(row.value)}{status}</div>'
    main = " pi-row-main" if row.main else ""
    return (
        f'<div class="pi-row{main}" data-field="{esc(row.key)}"><div class="pi-rlabel">{esc(row.label)}</div>'
        f'{value}<div class="pi-rline">{row.line}</div></div>'
    )


def official_rows_html(
    rows: Sequence[OfficialRow],
    *,
    marker_heading: str = "",
    note: str = "",
    include_css: bool = True,
) -> str:
    """The product as official names, one per row. ``OfficialRow.line`` is trusted HTML (callers
    escape their values); everything else is escaped here."""

    heading = f'<div class="pi-sr"><h2>{esc(marker_heading)}</h2></div>' if marker_heading else ""
    foot = f'<div class="pi-rows-note">{esc(note)}</div>' if note else ""
    body = "".join(_row_html(row) for row in rows)
    return (
        (CSS + ROWS_CSS if include_css else "")
        + f'<div class="pi-cq" id="product-identity-v1">{heading}'
        f'<div class="pi-frame"><div class="pi-rows" id="product-official-names-v1">{body}</div></div>{foot}</div>'
    )


def titled_rows_html(
    rows: Sequence[OfficialRow], *, marker_heading: str = "", note: str = "", safety_html: str = ""
) -> str:
    """모델명 아래 품목명, 업체·허가·등급, 상태를 보인다. 이름별 자료는 접어 둔다."""

    by_key = {row.key: row for row in rows}

    def value(key: str) -> str:
        row = by_key.get(key)
        return row.value if row else ""

    product = value("mfds_product") or re.sub(r"\s*\(\d{6,}\)\s*$", "", value("detail_class"))
    name = value("model") or product
    product_html = f'<div class="pi-product">{esc(product)}</div>' if value("model") and product else ""
    permit = by_key.get("permit")
    permit_text = ""
    if permit:  # 허가를 확인하지 못했으면 접힌 칸에 숨기지 않고 제목 아래에 그대로 적는다
        permit_text = esc(permit.value or f"{permit.label} {permit.empty_text}")
    # ``line`` 은 official_rows_html 과 같이 이미 이스케이프된 HTML 이다(등급·허가 메모·심평원 신고 사례).
    facts = " · ".join(text for text in (esc(value("company")), permit_text, (permit.title_line if permit.title_line is not None else permit.line) if permit else "") if text)
    pills = "".join(
        pill_html(row.status, row.tone) for row in (permit, by_key.get("model")) if row and row.status
    )
    heading = f'<div class="pi-sr"><h2>{esc(marker_heading)}</h2></div>' if marker_heading else ""
    sub = f'<div class="pi-sub"><span>{facts}</span></div>' if facts else ""
    statuses = f'<div class="pi-status">{pills}{safety_html}</div>' if pills or safety_html else ""
    foot = f'<div class="pi-rows-note">{esc(note)}</div>' if note else ""
    return (
        CSS + ROWS_CSS + heading + f'<div class="pi-title">{esc(name)}</div>{product_html}{sub}{statuses}{foot}'
        f'<details class="pi-fold"><summary>제품 정보 · 이름별 시세</summary>'
        + official_rows_html(rows, note="이름을 누르면 그 이름으로 새 탭에서 검색합니다.", include_css=False)
        + "</details>"
    )


def safety_details_html(*, status: str, value: str, message: str, records: Sequence[object] | None, recall_url: str) -> str:
    """제목의 안전정보 알약. RED 경고는 닫혀 있어도 summary 전체에 남긴다."""

    if status not in {"AMBER", "RED"}:
        return ""
    count = len(records) if records is not None else None
    label = f"{value} · {message}" if status == "RED" else (
        f"관련 안전정보 {count}건" if count else "관련 안전정보 있음"
    )
    columns = (("model_name", "모델"), ("product_name", "제품명"), ("manufacturer_name", "제조원"),
               ("report_state_name", "보고 상태"), ("report_kind_name", "회수 구분"),
               ("report_submit_date", "보고일"), ("reason", "사유"))
    # API 파서가 보고일을 YYYY-MM-DD 로 정리한다. 아래 안전정보 표와 같은 값을 그대로 쓴다.
    ordered = sorted(records or (), key=lambda r: "".join(
        c for c in str(getattr(r, "report_submit_date", "") or "") if c.isdigit()
    ), reverse=True)
    shown = ordered[:20]
    # 자료에 아예 없는 칸은 빼서 보고일이 잘리지 않게 하고, 사유가 없다는 것은 글로 알린다.
    present = [(field, text) for field, text in columns if any(getattr(record, field, None) for record in shown)]
    rows = "".join("<tr>" + "".join(
        f"<td>{esc(' '.join(str(getattr(record, field, None) or '—').split()))}</td>" for field, _ in present
    ) + "</tr>" for record in shown)
    headers = "".join(f"<th>{esc(text)}</th>" for _, text in present)
    table = f'<div class="pi-safety-scroll"><table class="pc-table"><thead><tr>{headers}</tr></thead><tbody>{rows}</tbody></table></div>' if rows else ""
    limited = f"<p>받은 기록 {count}건 중 최근 20건</p>" if count is not None and count > 20 else ""
    if shown and not any(field == "reason" for field, _ in present):
        limited += "<p>회수 사유는 받은 자료에 없습니다.</p>"
    return (
        f'<details class="pi-safety{" pi-danger" if status == "RED" else ""}"><summary>{esc(label)}</summary>'
        f'<div class="pi-safety-body"><p>{esc(message)}</p>{table}{limited}'
        '<p>회수 기록에는 허가번호가 없어 살 제품이 해당하는지는 식약처 원문에서 확인하세요</p>'
        f'<a href="{esc(recall_url)}" target="_blank" rel="noopener noreferrer">식약처 회수·판매중지 원문</a></div></details>'
    )
