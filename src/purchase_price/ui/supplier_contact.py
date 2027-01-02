"""UI rendering and cached snapshot lookup for supplier contact details on price search screens.

Uses only --pc-* CSS variables from ui/theme.py. No emojis, no ceoNm, no guessed contacts.
"""

from __future__ import annotations

import logging
import os
import re
import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path
from urllib.parse import urlparse

import streamlit as st

from purchase_price.config import get_settings
from purchase_price.services import supplier_contact as svc
from purchase_price.services.supplier_contact import SupplierContact
from purchase_price.services.supplier_names import normalize_supplier_name
from purchase_price.ui import theme

SUPPLIER_CONTACT_V1 = True
SUPPLIER_CONTACT_V2 = True
CLOSED_BADGE_V2 = True
_CACHE_DIR = Path(tempfile.gettempdir()) / "price-check-supplier-contact"
_TEL_HREF_RE = re.compile(r"[^0-9+]")

CONTACT_CSS = """
<style>
details.pc-contact {display:inline-block;max-width:100%;vertical-align:top}
details.pc-contact>summary {list-style:none;cursor:pointer;color:var(--pc-primary);font-weight:600;display:inline-flex;align-items:center;gap:4px;white-space:nowrap}
details.pc-contact>summary::-webkit-details-marker {display:none}
details.pc-contact>summary::after {content:"▾";font-size:11px;color:var(--pc-muted);font-weight:400}
details.pc-contact[open]>summary::after {content:"▴"}
details.pc-contact>summary.pc-contact-muted {color:var(--pc-muted);font-weight:400}
details.pc-contact-inline {display:block;margin-top:2px}
details.pc-contact-inline>summary {font-size:12px;font-weight:500;white-space:normal}
.pc-contact-box {margin-top:6px;padding:10px 12px;background:var(--pc-subtle);border:1px solid var(--pc-border);border-radius:6px;font-size:12px;line-height:1.5;color:var(--pc-text);min-width:240px;max-width:440px;text-align:left;white-space:normal}
.pc-contact-card {margin:8px 0 4px;padding:12px 14px;background:var(--pc-subtle);border:1px solid var(--pc-border);border-radius:8px;font-size:13px;line-height:1.55;color:var(--pc-text)}
.pc-contact-head {display:flex;justify-content:space-between;align-items:baseline;gap:8px;flex-wrap:wrap;margin-bottom:6px}
.pc-contact-head strong {font-size:14px;color:var(--pc-navy)}
.pc-contact-grid {display:grid;grid-template-columns:64px minmax(0,1fr);gap:4px 10px;margin:0}
.pc-contact-grid dt {color:var(--pc-muted);font-weight:400;margin:0}
.pc-contact-grid dd {margin:0;color:var(--pc-text);overflow-wrap:anywhere}
.pc-contact-grid a {color:var(--pc-primary);text-decoration:none}
.pc-contact-grid a:hover {text-decoration:underline;text-underline-offset:3px}
.pc-contact-src {color:var(--pc-muted);font-size:11px;margin-left:6px}
.pc-contact-empty {color:var(--pc-muted)}
.pc-contact-warn {padding:6px 10px;background:var(--pc-warning-bg);border:1px solid var(--pc-warning-border);border-radius:4px;color:var(--pc-warning);font-size:12px}
.pc-contact-foot {margin-top:6px;padding-top:6px;border-top:1px solid var(--pc-border);font-size:11px;color:var(--pc-muted);display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px}
.pc-contact-foot a {color:var(--pc-primary);text-decoration:none}
.pc-contact-foot a:hover {text-decoration:underline}
#rl-who table.pc-who-contacts {width:100%;table-layout:fixed;border-collapse:collapse;margin-top:4px}
#rl-who table.pc-who-contacts th {padding:10px 12px;font-size:13.5px;font-weight:700;color:var(--pc-text);background:var(--pc-subtle);border-top:1px solid var(--pc-border);border-bottom:1px solid var(--pc-border);vertical-align:middle}
#rl-who table.pc-who-contacts td {padding:12px;vertical-align:top;border-bottom:1px solid var(--pc-border)}
#rl-who table.pc-who-contacts th:nth-child(1),#rl-who table.pc-who-contacts td:nth-child(1) {width:28%;text-align:left;padding-left:12px;white-space:normal}
#rl-who table.pc-who-contacts th:nth-child(2),#rl-who table.pc-who-contacts td:nth-child(2) {width:44%;text-align:left;white-space:normal}
#rl-who table.pc-who-contacts th:nth-child(3),#rl-who table.pc-who-contacts td:nth-child(3) {width:10%;text-align:right;white-space:nowrap}
#rl-who table.pc-who-contacts th:nth-child(4),#rl-who table.pc-who-contacts td:nth-child(4) {width:18%;text-align:right;white-space:nowrap;padding-right:12px}
#rl-who table.pc-who-contacts details.pc-contact {margin-top:0;display:block}
#rl-who table.pc-who-contacts .pc-contact-box {max-width:none;width:100%;min-width:0}
@media (max-width: 720px) {
  #rl-who table.pc-who-contacts {table-layout:auto}
  #rl-who table.pc-who-contacts th,#rl-who table.pc-who-contacts td {padding:8px 6px}
}
</style>
"""


def enabled() -> bool:
    return os.environ.get("PRICE_CHECK_SUPPLIER_CONTACT", "1").strip() != "0"


@st.cache_data(ttl=3600, show_spinner=False)
def snapshot_path() -> str | None:
    """Local cached SQLite path; pointer is re-read hourly."""

    found = svc.download_current(get_settings(), _CACHE_DIR)
    return str(found[0]) if found else None


@st.cache_data(ttl=3600, show_spinner=False)
def _cached_lookup(path: str, names: tuple[str, ...]) -> dict[str, SupplierContact]:
    return svc.lookup(path, names)


def lookup_contacts(names: Iterable[str]) -> dict[str, SupplierContact]:
    """Best-effort contact lookup keyed by normalize_supplier_name(name). Never raises to break search."""

    found = lookup_contacts_if_available(names)
    return found if found is not None else {}


def lookup_contacts_if_available(names: Iterable[str]) -> dict[str, SupplierContact] | None:
    """Return mapping when the contact snapshot is available, or None when disabled/unavailable."""

    if not enabled():
        return None
    unique = tuple(sorted({str(n or "").strip() for n in names if str(n or "").strip()}))
    if not unique:
        return None
    try:
        path = snapshot_path()
        if not path:
            return None
        return _cached_lookup(path, unique)
    except Exception as exc:
        logging.getLogger(__name__).warning("supplier_contact lookup failed: %s", type(exc).__name__)
        return None


def get_contact(contacts: Mapping[str, SupplierContact] | None, name: str) -> SupplierContact | None:
    if not contacts or not name:
        return None
    return contacts.get(normalize_supplier_name(name))


def tel_summary_text(contact: SupplierContact | None) -> str:
    """Short cell text for st.dataframe '대표전화' column."""

    if contact is None or contact.status != "ok":
        return "—"
    return contact.tel if contact.tel else "공개된 번호 없음"


def biz_status(contact: SupplierContact | None) -> str:
    """"폐업"/"휴업" for a verified supplier, else "". getattr: 배포 전 캐시 객체에는 속성이 없다."""

    if contact is None or contact.status != "ok":
        return ""
    status = getattr(contact, "biz_status", "")
    return status if status in ("폐업", "휴업") else ""


def closed_badge_html(contact: SupplierContact | None) -> str:
    status = biz_status(contact)
    if not status:
        return ""
    closed_on = getattr(contact, "biz_closed_on", "")
    checked = getattr(contact, "biz_checked_at", "")
    title = " · ".join(part for part in (
        "국세청 기준",
        f"폐업일 {closed_on}" if closed_on else "",
        f"{checked} 확인" if checked else "",
    ) if part)
    tone = "danger" if status == "폐업" else "warn"
    return f'<span class="pc-pill pc-{tone}" style="padding:1px 5px;font-size:11px;white-space:nowrap" title="{theme.esc(title)}">{status}</span>'


def _source_tag(source: str, fetched_at: str) -> str:
    parts = [p for p in (source, fetched_at) if p]
    return f'<span class="pc-contact-src">{theme.esc(" · ".join(parts))}</span>' if parts else ""


def _homepage_html(url: str) -> str:
    safe = svc.safe_homepage(url)
    if not safe:
        return '<span class="pc-contact-empty">미등록</span>'
    host = urlparse(safe).netloc or safe
    if host.startswith("www."):
        host = host[4:]
    return f'<a href="{theme.esc(safe)}" target="_blank" rel="noopener">{theme.esc(host)}&nbsp;↗</a>'


def _tel_html(tel: str) -> str:
    cleaned = svc.clean_tel(tel)
    if not cleaned:
        return '<span class="pc-contact-empty">공개된 번호 없음</span>'
    href_num = _TEL_HREF_RE.sub("", cleaned)
    if not href_num:
        return theme.esc(cleaned)
    return f'<a href="tel:{theme.esc(href_num)}">{theme.esc(cleaned)}</a>'


def _safe_link_url(url: str) -> str:
    """Allow only relative app links (?... or /...) or http(s) URLs; reject javascript: etc."""

    text = str(url or "").strip()
    if not text:
        return ""
    if text.startswith(("?", "/")) and not text.startswith("//"):
        return text
    try:
        parsed = urlparse(text)
    except ValueError:
        return ""
    return text if parsed.scheme in {"http", "https"} and parsed.netloc else ""


def _detail_inner_html(
    contact: SupplierContact | None,
    *,
    performance: str = "",
    history_url: str = "",
) -> str:
    safe_history = _safe_link_url(history_url)
    if contact is None or contact.status != "ok":
        msg = (
            "동명 업체로 사업자번호를 특정할 수 없어 연락처를 표시하지 않습니다."
            if contact is not None and contact.status == "ambiguous"
            else "사업자번호가 확인되지 않아 연락처를 표시하지 않습니다."
        )
        perf_row = (
            f'<dl class="pc-contact-grid" style="margin-top:6px"><dt>납품 실적</dt><dd>{theme.esc(performance)}</dd></dl>'
            if performance
            else ""
        )
        foot = (
            f'<div class="pc-contact-foot"><span></span><a href="{theme.esc(safe_history)}" target="_blank" rel="noopener">납품 이력 새 탭&nbsp;↗</a></div>'
            if safe_history
            else ""
        )
        return f'<div class="pc-contact-warn">{theme.esc(msg)}</div>{perf_row}{foot}'

    tel_val = _tel_html(contact.tel) + _source_tag(contact.tel_source, contact.tel_fetched_at)
    addr_val = (
        theme.esc(contact.address) + _source_tag(contact.address_source, contact.address_fetched_at)
        if contact.address
        else '<span class="pc-contact-empty">미등록</span>'
    )
    web_val = _homepage_html(contact.homepage) + (
        _source_tag(contact.homepage_source, contact.homepage_fetched_at) if svc.safe_homepage(contact.homepage) else ""
    )
    rows = [
        f"<dt>대표전화</dt><dd>{tel_val}</dd>",
        f"<dt>주소</dt><dd>{addr_val}</dd>",
        f"<dt>홈페이지</dt><dd>{web_val}</dd>",
    ]
    if performance:
        rows.append(f"<dt>납품 실적</dt><dd>{theme.esc(performance)}</dd>")

    used_sources: list[str] = []
    for src, dt in (
        (contact.tel_source, contact.tel_fetched_at),
        (contact.address_source, contact.address_fetched_at),
        (contact.homepage_source, contact.homepage_fetched_at),
    ):
        if src:
            label = f"{src} ({dt})" if dt else src
            if label not in used_sources:
                used_sources.append(label)
    src_note = ("출처: " + " · ".join(used_sources)) if used_sources else (
        f"조회일: {contact.fetched_at}" if contact.fetched_at else ""
    )
    hist_link = (
        f'<a href="{theme.esc(safe_history)}" target="_blank" rel="noopener">납품 이력 새 탭&nbsp;↗</a>'
        if safe_history
        else ""
    )
    return (
        f'<dl class="pc-contact-grid">{"".join(rows)}</dl>'
        f'<div class="pc-contact-foot"><span>{theme.esc(src_note)}</span>{hist_link}</div>'
    )


def contact_cell_html(
    contact: SupplierContact | None,
    *,
    performance: str = "",
    history_url: str = "",
) -> str:
    """Compact inline expandable cell for result_board.suppliers_section_html."""

    if contact is not None and contact.status == "ok":
        if contact.tel:
            summary_text = contact.tel
            muted_cls = ""
        else:
            summary_text = "공개된 번호 없음"
            muted_cls = ' class="pc-contact-muted"'
    else:
        summary_text = "미확인"
        muted_cls = ' class="pc-contact-muted"'

    inner = _detail_inner_html(contact, performance=performance, history_url=history_url)
    return (
        f'<details class="pc-contact"><summary{muted_cls}>{theme.esc(summary_text)}</summary>'
        f'<div class="pc-contact-box">{inner}</div></details>'
    )


def recent_seller_html(
    name: str,
    contact: SupplierContact | None,
    *,
    performance: str = "",
) -> str:
    """Inline expandable '판매사 OOO' line for category_market.recent_html."""

    if not name:
        return ""
    if contact is None:
        return f'<small class="cm-seller">판매사 {theme.esc(name)}</small>'
    if contact.status == "ok" and contact.tel:
        label = f"판매사 {name} · {contact.tel}"
        muted_cls = ""
    elif contact.status == "ok":
        label = f"판매사 {name} · 공개된 번호 없음"
        muted_cls = ' class="pc-contact-muted"'
    else:
        label = f"판매사 {name}"
        muted_cls = ' class="pc-contact-muted"'
    inner = _detail_inner_html(contact, performance=performance)
    badge = closed_badge_html(contact)
    badge = f" {badge}" if badge else ""
    return (
        f'<details class="pc-contact pc-contact-inline"><summary{muted_cls}>{theme.esc(label)}{badge}</summary>'
        f'<div class="pc-contact-box">{inner}</div></details>'
    )


def contact_card_html(
    name: str,
    contact: SupplierContact | None,
    *,
    performance: str = "",
    note: str = "",
) -> str:
    """Selected-supplier card rendered below the table in category_market._render_suppliers."""

    sub = f'<span class="pc-contact-src">{theme.esc(note)}</span>' if note else ""
    inner = _detail_inner_html(contact, performance=performance)
    badge = closed_badge_html(contact)
    badge = f" {badge}" if badge else ""
    return (
        f'<div class="pc-contact-card" id="supplier-contact-card-v1">'
        f'<div class="pc-contact-head"><strong>{theme.esc(name)}{badge}</strong>{sub}</div>'
        f"{inner}</div>"
    )
