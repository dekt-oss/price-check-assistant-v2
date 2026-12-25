"""Shared look for every page: colours, sizes and small HTML building blocks.

The values come from docs/design/DESIGN_DECISIONS.md: the C-design green/gray palette (2026-12-23) and GPT's component sizes,
Claude Design's layout. Streamlit's own widgets get their colours from .streamlit/config.toml;
this module only styles the HTML cards the pages draw themselves (class prefix ``pc-``), so a
Streamlit upgrade that renames its internal classes cannot break the layout.
"""

from __future__ import annotations

import html
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import streamlit as st

APP_NAME = "병원 구매정보 도우미"
THEME_MARKER = "app-theme-v1"
# Runtime marker (C안 PR 2a): board_html / rank_html / checks_html / flow_html exist.
THEME_RESULT_BOARD_V1 = True
# 표식: sheet() (흰 종이 상자)가 있다. Home.py 가 옛 사본인지 이 값으로 가린다.
THEME_SHEET_V1 = True

PRIMARY = "#0b6b55"
NAVY = "#1b1f1c"
TEAL = "#0b6b55"
SUCCESS = "#16734b"
WARNING = "#9a5b00"
DANGER = "#b42318"
BACKGROUND = "#f2f2ef"
SURFACE = "#ffffff"
SUBTLE = "#f7f7f4"
BORDER = "#e3e3dd"
TEXT = "#1b1f1c"
MUTED = "#667069"

# Status dot / pill tones. Colour never carries meaning alone: every pill also has a word.
TONE_OK = "ok"
TONE_INFO = "info"
TONE_WARN = "warn"
TONE_DANGER = "danger"
TONE_MUTED = "muted"
TONES = (TONE_OK, TONE_INFO, TONE_WARN, TONE_DANGER, TONE_MUTED)

THEME_CSS = f"""
<style>
:root {{
  --pc-primary:{PRIMARY}; --pc-navy:{NAVY}; --pc-teal:{TEAL}; --pc-success:{SUCCESS};
  --pc-warning:{WARNING}; --pc-danger:{DANGER}; --pc-bg:{BACKGROUND}; --pc-surface:{SURFACE};
  --pc-subtle:{SUBTLE}; --pc-border:{BORDER}; --pc-text:{TEXT}; --pc-muted:{MUTED};
  --pc-text-2:#4a524c; --pc-border-strong:#cfcfc7; --pc-primary-bg:#e7f2ee; --pc-success-bg:#e8f4ee;
  --pc-warning-bg:#fff6dd; --pc-warning-border:#f0dda6; --pc-danger-bg:#fdeeec; --pc-danger-border:#f3c7c1;
}}
.block-container {{max-width:1240px; padding-top:3.25rem; padding-bottom:4rem;}}
@media (min-width:768px) {{.block-container {{padding-left:2.5rem; padding-right:2.5rem;}}}}
h1 {{letter-spacing:-0.9px; color:var(--pc-navy);}}
h2, h3 {{letter-spacing:-0.4px; color:var(--pc-navy);}}
/* 회색 책상 위 흰 종이. 테두리 상자는 Streamlit 화면 구조에 구별할 이름이 없어, sheet() 가 붙인 key 로 칠한다. */
[data-testid="stApp"] {{background:var(--pc-bg); word-break:keep-all; font-variant-numeric:tabular-nums;}}
[data-testid="stHeader"] {{background:transparent;}}
[class*="st-key-pc_sheet_"] {{background:var(--pc-surface); border-color:var(--pc-border); border-radius:10px; padding:22px 26px;}}
[data-testid="stExpander"] details {{background:var(--pc-surface); border-color:var(--pc-border);}}
/* Streamlit 이 본문 목록(li)에 주는 왼쪽 여백·글자 크기를 이 부품들에서는 없앤다. */
.pc-flow li, .pc-rank li, .pc-checks li, .pc-list li, .pc-board li {{margin:0; padding:0; font-size:inherit;}}
.st-key-pc_sheet_medtech_filters [role="toolbar"] {{flex-wrap:wrap; mask-image:none;}}
[data-testid="stAlertContainer"] {{border:1px solid var(--pc-border);}}
[data-testid="stSidebar"] {{border-right:1px solid var(--pc-border);}}
.pc-brand {{display:flex; align-items:center; gap:10px; font-weight:750; font-size:16px;
  color:var(--pc-navy); margin:0 0 0 8px; padding-bottom:26px; letter-spacing:-0.3px;}}
.pc-brandmark {{width:24px; height:24px; border-radius:6px; flex:none; color:#fff; font-size:13px;
  display:grid; place-items:center; background:var(--pc-primary);}}
.pc-navgroup {{color:#667069; font-size:13px; font-weight:600; margin:0 0 0 10px; padding:14px 0 18px;}}
[data-testid="stSidebar"] [data-testid="stVerticalBlock"] {{gap:4px;}}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] {{min-height:38px; padding:0 10px; border-radius:8px; gap:10px;}}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] p {{color:var(--pc-text-2); font-weight:500;}}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] [data-testid="stIconMaterial"] {{color:var(--pc-text-2); font-size:19px;}}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"]:hover {{background:#e9e9e4;}}
/* 지금 화면: 흰 바탕 + 굵은 글자 + 초록 아이콘 */
[data-testid="stSidebar"] [class*="_current"] [data-testid="stPageLink-NavLink"] {{background:var(--pc-surface); box-shadow:inset 0 0 0 1px var(--pc-border);}}
[data-testid="stSidebar"] [class*="_current"] [data-testid="stPageLink-NavLink"] p {{color:var(--pc-text); font-weight:700;}}
[data-testid="stSidebar"] [class*="_current"] [data-testid="stPageLink-NavLink"] [data-testid="stIconMaterial"] {{color:var(--pc-primary);}}
.pc-sidefoot {{color:#667069; font-size:12.5px; line-height:1.6; margin:26px 6px 0; padding-top:14px; border-top:1px solid var(--pc-border);}}
.pc-card {{background:var(--pc-surface); border:1px solid var(--pc-border); border-radius:13px;
  box-shadow:0 2px 11px rgba(27,31,28,.035); padding:16px 18px;}}
.pc-eyebrow {{color:var(--pc-teal); font-weight:800; font-size:12px; margin-bottom:8px;}}
.pc-eyebrow.pc-muted {{color:var(--pc-muted);}}
.pc-title {{font-size:28px; line-height:1.35; font-weight:750; letter-spacing:-0.8px; color:var(--pc-navy); margin:0 0 6px 0;}}
.pc-subtitle {{font-size:15px; color:var(--pc-text-2); margin:0 0 10px 0;}}
.pc-section-title {{font-size:17px; font-weight:700; color:var(--pc-navy); margin:0 0 12px 0;}}
.pc-metrics {{display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:12px; margin:0 0 14px 0;}}
.pc-metric {{position:relative; min-height:99px; padding:16px 18px;}}
.pc-metric .pc-label {{font-size:12px; color:#667069;}}
.pc-metric .pc-value {{font-size:22px; font-weight:800; margin:8px 0 5px 0; color:var(--pc-navy);
  line-height:1.25; word-break:keep-all;}}
.pc-metric .pc-sub {{font-size:11px; color:#667069; line-height:1.5;}}
.pc-dot {{position:absolute; top:16px; right:16px; width:9px; height:9px; border-radius:50%;}}
.pc-dot.pc-ok {{background:{SUCCESS};}} .pc-dot.pc-info {{background:var(--pc-text-2);}}
.pc-dot.pc-warn {{background:#9a5b00;}} .pc-dot.pc-danger {{background:{DANGER};}}
.pc-dot.pc-muted {{background:var(--pc-border-strong);}}
.pc-chips {{display:flex; flex-wrap:wrap; gap:7px; margin:8px 0 12px 0;}}
.pc-chip {{display:inline-block; background:var(--pc-subtle); color:var(--pc-text-2); border-radius:6px;
  padding:5px 9px; font-size:12.5px; line-height:1.4;}}
.pc-chip b {{color:var(--pc-text);}}
.pc-pill {{display:inline-block; border-radius:4px; padding:3px 9px; font-size:13px; font-weight:600;}}
.pc-pill.pc-ok {{background:var(--pc-success-bg); color:#16734b;}}
.pc-pill.pc-info {{background:#ffffff; color:var(--pc-text-2); box-shadow:inset 0 0 0 1px var(--pc-border-strong);}}
.pc-pill.pc-warn {{background:var(--pc-warning-bg); color:#9a5b00;}}
.pc-pill.pc-danger {{background:var(--pc-danger-bg); color:{DANGER};}}
.pc-pill.pc-muted {{background:#f7f7f4; color:#667069;}}
.pc-notice {{display:flex; gap:10px; align-items:flex-start; border-radius:9px; padding:12px 16px;
  font-size:14px; line-height:1.6; margin:0 0 14px 0; border:1px solid;}}
.pc-notice.pc-warn {{background:var(--pc-warning-bg); border-color:var(--pc-warning-border); color:#9a5b00;}}
.pc-notice.pc-danger {{background:var(--pc-danger-bg); border-color:var(--pc-danger-border); color:#b42318;}}
.pc-notice.pc-info {{background:#f7f7f4; border-color:var(--pc-border-strong); color:var(--pc-text-2);}}
.pc-notice.pc-muted {{background:#f7f7f4; border-color:var(--pc-border); color:var(--pc-text-2);}}
.pc-table {{width:100%; border-collapse:collapse; font-size:14px; text-align:left;}}
.pc-table th {{color:var(--pc-muted); background:#f7f7f4; font-size:13px; font-weight:600; white-space:nowrap;}}
.pc-table th, .pc-table td {{padding:11px 10px; border-bottom:1px solid #e3e3dd;}}
.pc-table td.pc-num, .pc-table th.pc-num {{text-align:right; font-variant-numeric:tabular-nums;}}
.pc-feature h4 {{font-size:17px; font-weight:800; color:var(--pc-navy); margin:2px 0 6px 0;}}
.pc-feature p {{font-size:14px; color:#667069; line-height:1.6; margin:0 0 10px 0;}}
.pc-split {{margin-top:6px; padding-top:18px; border-top:1px solid var(--pc-border);}}
.pc-bignum {{font-size:26px; font-weight:800; color:var(--pc-navy); line-height:1.2;}}
.pc-bignum-label {{font-size:12px; color:var(--pc-muted); margin-top:4px;}}
@media (max-width: 900px) {{ .pc-metrics {{grid-template-columns:repeat(2,minmax(0,1fr));}} }}
/* 순서 띠 · 답 세 칸 · 순위 막대 · 확인할 점 띠 (품목 검토 화면) */
/* 채우지 않은 st.empty 자리(순서 띠 자리 등)가 빈 여백을 만들지 않게 한다. */
[data-testid="stElementContainer"]:has(> [data-testid="stEmpty"]) {{display:none;}}
.pc-flow {{list-style:none; margin:0 0 12px 0; padding:0; display:grid; grid-template-columns:repeat(4,minmax(0,1fr));
  counter-reset:pcs; background:var(--pc-surface); border:1px solid var(--pc-border); border-radius:10px;}}
.pc-flow li {{counter-increment:pcs; min-width:0; display:grid; grid-template-columns:26px minmax(0,1fr);
  column-gap:10px; align-items:center; padding:9px 16px;}}
.pc-flow li + li {{border-left:1px solid var(--pc-border);}}
.pc-flow li::before {{content:counter(pcs); grid-row:span 2; width:26px; height:26px; border-radius:50%;
  border:1px solid var(--pc-border-strong); color:var(--pc-text-2); font-size:13px; font-weight:700;
  display:grid; place-items:center;}}
.pc-flow b {{font-size:14px; line-height:20px; color:var(--pc-text);}}
.pc-flow span {{color:var(--pc-text-2); font-size:13px; line-height:20px; word-break:keep-all;}}
.pc-flow li.pc-ok::before {{background:var(--pc-success-bg); border-color:var(--pc-success-bg); color:var(--pc-success);}}
.pc-flow li.pc-warn::before {{background:var(--pc-warning-bg); border-color:var(--pc-warning-border); color:var(--pc-warning);}}
.pc-flow li.pc-warn span {{color:var(--pc-warning); font-weight:600;}}
.pc-board {{display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); background:var(--pc-surface);
  border:1px solid var(--pc-border); border-radius:10px; margin:0 0 12px 0;}}
.pc-board > div {{min-width:0; padding:22px 26px 20px;}}
.pc-board > div + div {{border-left:1px solid var(--pc-border);}}
.pc-board h4 {{margin:0; padding:0; font-size:14px; font-weight:600; letter-spacing:0; color:var(--pc-text-2);}}
.pc-board .pc-big {{display:flex; flex-wrap:wrap; align-items:baseline; gap:0 8px; margin:4px 0 0 0; font-size:28px; font-weight:750; letter-spacing:-0.8px; line-height:1.35; color:var(--pc-navy); word-break:keep-all;}}
.pc-board .pc-big small {{font-size:14px; font-weight:400; letter-spacing:0; color:var(--pc-text-2);}}
.pc-board .pc-one {{margin:12px 0 0 0; font-size:14px; line-height:1.6; color:var(--pc-text-2);}}
.pc-rank {{list-style:none; margin:12px 0 0 0; padding:0; display:grid; gap:4px; font-size:14px;}}
.pc-rank li {{display:grid; grid-template-columns:minmax(0,1.1fr) minmax(0,1fr) auto auto; gap:10px; align-items:center; min-height:26px;}}
/* 이름은 두 줄까지: 한 줄로 자르면 앞이 같은 모델 이름끼리 구별되지 않는다 */
.pc-rank span {{overflow:hidden; display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:2; line-height:1.4; word-break:keep-all; overflow-wrap:anywhere;}}
.pc-rank i {{display:block; height:8px; border-radius:4px; background:var(--pc-border-strong);}}
.pc-rank b {{font-weight:600;}}
.pc-rank em {{font-style:normal; font-size:13px; color:var(--pc-muted); text-align:right;}}
.pc-rank em.pc-down {{color:var(--pc-primary); font-weight:600;}}
.pc-rank li.pc-me span, .pc-rank li.pc-me b {{font-weight:800;}}
.pc-rank li.pc-me i {{background:var(--pc-navy);}}
.pc-hist {{position:relative; display:flex; align-items:flex-end; gap:3px; height:66px; margin:22px 2px 0 2px;
  border-bottom:2px solid var(--pc-border-strong);}}
.pc-hist i {{position:relative; flex:1 1 0; min-width:0; background:var(--pc-border-strong); border-radius:2px 2px 0 0;}}
.pc-hist i u {{position:absolute; bottom:100%; left:50%; transform:translateX(-50%); text-decoration:none;
  font-size:12px; font-weight:600; font-style:normal; color:var(--pc-text); white-space:nowrap;}}
.pc-hist .pc-band {{position:absolute; top:0; bottom:0; background:var(--pc-success-bg); border-radius:3px 3px 0 0; z-index:0;}}
.pc-hist i {{z-index:1;}}
.pc-hist .pc-me {{position:absolute; top:0; bottom:-8px; border-left:2px dashed var(--pc-warning); z-index:2;}}
.pc-hist .pc-me.pc-ok {{border-color:var(--pc-success);}}
.pc-hist .pc-me b {{position:absolute; top:-18px; left:4px; font-size:12px; white-space:nowrap; color:var(--pc-warning);}}
.pc-hist .pc-me.pc-ok b {{color:var(--pc-success);}}
.pc-hist .pc-me.pc-end b {{left:auto; right:4px;}}
.pc-axis {{display:flex; justify-content:space-between; margin:4px 2px 0 2px; font-size:12px; color:var(--pc-muted);}}
.pc-checks {{list-style:none; margin:0 0 14px 0; padding:0; display:grid; grid-template-columns:repeat(auto-fit,minmax(260px,1fr));
  background:var(--pc-warning-bg); border:1px solid var(--pc-warning-border); border-radius:10px;
  font-size:13.5px; line-height:1.6; color:var(--pc-text);}}
.pc-checks li {{display:flex; gap:8px; padding:10px 20px;}}
.pc-checks li b {{color:var(--pc-warning);}}
.pc-checks li.pc-info b {{color:var(--pc-text-2);}}
.pc-judge {{padding:10px 0 8px; border-top:1px solid var(--pc-border);}}
.pc-judge .pc-judge-line {{font-size:20px; font-weight:600; line-height:1.6; letter-spacing:-0.4px; color:var(--pc-navy);}}
.pc-judge .pc-judge-line em {{font-style:normal; font-weight:750; padding:0 2px;
  background:linear-gradient(transparent 60%, #ffd7a8 60%, #ffd7a8 94%, transparent 94%);}}
.pc-judge .pc-judge-line em.rl-down {{background:linear-gradient(transparent 60%, #ffec8a 60%, #ffec8a 94%, transparent 94%);}}
.pc-judge .pc-judge-line .pc-pill {{margin-left:10px; vertical-align:3px; letter-spacing:0;}}
.pc-judge .pc-judge-sub {{font-size:14px; line-height:1.6; color:var(--pc-text-2);}}
.pc-list {{list-style:none; margin:12px 0 0 0; padding:0; font-size:14px;}}
.pc-list li {{display:flex; gap:12px; padding:6px 0; border-bottom:1px solid var(--pc-border);}}
.pc-list li:last-child {{border-bottom:0;}}
.pc-list b {{flex:none; font-weight:600; color:var(--pc-text);}}
.pc-list span {{flex:1 1 auto; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; color:var(--pc-text-2);}}
.pc-basis {{margin:0 4px 8px; font-size:13px; line-height:1.7; color:var(--pc-muted);}}
.pc-basis .rl-chiprow {{margin-top:6px;}}
@media (max-width: 1100px) {{
  .pc-board {{grid-template-columns:1fr;}}
  .pc-board > div + div {{border-left:0; border-top:1px solid var(--pc-border);}}
  .pc-flow {{grid-template-columns:repeat(2,minmax(0,1fr));}}
}}
</style>
<span id="{THEME_MARKER}" style="display:none">{THEME_MARKER}</span>
"""


def sheet(key: str, **kwargs):
    """흰 종이 한 장(테두리 상자). ``key`` 는 한 화면에서 겹치지 않아야 한다."""

    return st.container(border=True, key=f"pc_sheet_{key}", **kwargs)


def apply_app_theme() -> None:
    """Inject the shared CSS once per page run (the entry script calls this before page.run())."""

    st.markdown(THEME_CSS, unsafe_allow_html=True)


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _tone(tone: str) -> str:
    return tone if tone in TONES else TONE_MUTED


def pill_html(text: str, tone: str = TONE_MUTED) -> str:
    return f'<span class="pc-pill pc-{_tone(tone)}">{esc(text)}</span>'


def chips_html(chips: Iterable[str]) -> str:
    """One row of small grey chips. Items are already-safe HTML fragments or plain text."""

    items = [f'<span class="pc-chip">{chip}</span>' for chip in chips if chip]
    if not items:
        return ""
    return '<div class="pc-chips">' + "".join(items) + "</div>"


def metric_card_html(label: str, value: str, sub: str = "", tone: str | None = None) -> str:
    dot = f'<span class="pc-dot pc-{_tone(tone)}"></span>' if tone else ""
    sub_html = f'<div class="pc-sub">{esc(sub)}</div>' if sub else ""
    return (
        f'<div class="pc-card pc-metric">{dot}<div class="pc-label">{esc(label)}</div>'
        f'<div class="pc-value">{esc(value)}</div>{sub_html}</div>'
    )


def metric_row_html(cards: Iterable[str]) -> str:
    return '<div class="pc-metrics">' + "".join(cards) + "</div>"


def notice_html(text_html: str, tone: str = TONE_WARN, icon: str = "!") -> str:
    """A full-width notice strip. ``text_html`` must already be escaped by the caller."""

    return f'<div class="pc-notice pc-{_tone(tone)}"><b>{esc(icon)}</b><div>{text_html}</div></div>'


def page_header_html(title: str, subtitle: str = "", eyebrow: str = "") -> str:
    parts = []
    if eyebrow:
        parts.append(f'<div class="pc-eyebrow pc-muted">{esc(eyebrow)}</div>')
    parts.append(f'<div class="pc-title">{esc(title)}</div>')
    if subtitle:
        parts.append(f'<div class="pc-subtitle">{esc(subtitle)}</div>')
    return "".join(parts)


def sidebar_brand_html() -> str:
    return f'<div class="pc-brand"><span class="pc-brandmark">✚</span>{esc(APP_NAME)}</div>'


def sidebar_group_html(label: str) -> str:
    return f'<div class="pc-navgroup">{esc(label)}</div>'


# ── 품목 검토 화면 부품 (C안): 값은 모두 이스케이프하고, body_html 만 이미 안전한 조각을 받는다 ──


@dataclass(frozen=True)
class FlowStep:
    name: str
    note: str
    tone: str = ""  # "ok" (정상) · "warn" (주의) · "" (색 없음)


def flow_html(steps: Sequence[FlowStep]) -> str:
    """순서 띠: 단계 이름과 지금 상태 한 줄. 화면에 붙박지 않는다."""

    if not steps:
        return ""
    items = "".join(
        f'<li class="pc-{step.tone}"><b>{esc(step.name)}</b><span>{esc(step.note)}</span></li>'
        if step.tone in {TONE_OK, TONE_WARN}
        else f"<li><b>{esc(step.name)}</b><span>{esc(step.note)}</span></li>"
        for step in steps
    )
    return f'<ol class="pc-flow" aria-label="검토 순서">{items}</ol>'


@dataclass(frozen=True)
class BoardCell:
    question: str
    big: str
    big_note: str = ""
    body_html: str = ""  # 이미 만들어진 안전한 HTML(rank_html 등)
    note: str = ""


def board_html(cells: Sequence[BoardCell]) -> str:
    """답 칸: 질문 · 큰 글자 · 그림 · 한 줄 설명."""

    if not cells:
        return ""
    parts = []
    for cell in cells:
        small = f"<small>{esc(cell.big_note)}</small>" if cell.big_note else ""
        note = f'<p class="pc-one">{esc(cell.note)}</p>' if cell.note else ""
        parts.append(
            f'<div><h4>{esc(cell.question)}</h4><p class="pc-big">{esc(cell.big)}{small}</p>'
            f"{cell.body_html}{note}</div>"
        )
    return f'<div class="pc-board" id="purchase-answer-board-v1">{"".join(parts)}</div>'


@dataclass(frozen=True)
class RankRow:
    label: str
    width: float  # 0~100 (%), 밖의 값은 잘라 낸다
    value: str
    delta: str = ""
    delta_down: bool = False
    highlight: bool = False


def _clamp_width(width: float) -> float:
    try:
        number = float(width)
    except (TypeError, ValueError):
        return 0.0
    if number != number:  # NaN
        return 0.0
    return min(max(number, 0.0), 100.0)


def rank_html(rows: Sequence[RankRow]) -> str:
    """순위 막대: 이름 · 막대 · 값 · (차이)."""

    if not rows:
        return ""
    items = []
    for row in rows:
        delta = ""
        if row.delta:
            delta = f'<em class="pc-down">{esc(row.delta)}</em>' if row.delta_down else f"<em>{esc(row.delta)}</em>"
        else:
            delta = "<em></em>"
        me = ' class="pc-me"' if row.highlight else ""
        items.append(
            f"<li{me}><span>{esc(row.label)}</span>"
            f'<i style="width:{_clamp_width(row.width):.1f}%"></i><b>{esc(row.value)}</b>{delta}</li>'
        )
    return f'<ul class="pc-rank">{"".join(items)}</ul>'


def checks_html(items: Sequence[tuple[str, str]]) -> str:
    """확인할 점 띠: (tone, text) 한 줄씩. 항목이 없으면 그리지 않는다."""

    if not items:
        return ""
    rows = "".join(
        f'<li class="pc-{_tone(tone)}"><b>{"!" if tone in {TONE_WARN, TONE_DANGER} else "i"}</b>'
        f"<span>{esc(text)}</span></li>"
        for tone, text in items
    )
    return f'<ul class="pc-checks" id="purchase-check-strip-v1" aria-label="판단 전에 확인할 점">{rows}</ul>'
