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
from streamlit.errors import StreamlitPageNotFoundError

APP_NAME = "병원 구매정보 도우미"
THEME_MARKER = "app-theme-v1"
REFERENCE_BANNER_V1 = True
# Runtime marker (C안 PR 2a): board_html / rank_html / checks_html exist.
THEME_RESULT_BOARD_V1 = True
# 표식: sheet() (흰 종이 상자)가 있다. Home.py 가 옛 사본인지 이 값으로 가린다.
THEME_SHEET_V1 = True
# 표식: 화면 안 위치 띠(spy_html)와 넓은 답 구역(.pc-ans) CSS 가 있다. Home.py 는 이 값으로 옛 사본을 가린다.
THEME_SECTIONS_V1 = True
PRICE_BINS_V5 = True
# 표식: 확인할 점 띠(.pc-checks)를 배경 상자 없는 작은 경고 줄로 바꿨다.
THEME_COMPACT_CHECKS_V1 = True
# 표식: filter_bar()·switch_links()·section_title_html() 이 있다. Home.py 는 이 값으로 옛 사본을 가린다.
THEME_FILTER_BAR_V1 = True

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

TRADE_LEDGER_V4 = True
LEDGER_CSS = """
<style>
.pc-ledger {display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr);border:1px solid var(--pc-border);border-radius:8px;margin-bottom:12px;background:var(--pc-surface);font-size:13px;line-height:1.5;color:var(--pc-text);word-break:keep-all;overflow-wrap:anywhere}
.pc-ledger-list {min-width:0;container-type:inline-size}
.pc-ledger-row,.pc-ledger-head {position:relative;display:grid;grid-template-columns:82px minmax(120px,1fr) 46px 100px 112px;gap:12px;align-items:center;padding:6px 10px;border-bottom:1px solid var(--pc-border)}
.pc-ledger-head {background:var(--pc-subtle);border-radius:8px 0 0 0;color:var(--pc-muted);font-weight:600}
.pc-ledger-row>span:nth-of-type(3),.pc-ledger-row>span:nth-of-type(4),.pc-ledger-head>span:nth-of-type(3),.pc-ledger-head>span:nth-of-type(4) {text-align:right}
.pc-ledger-row {cursor:pointer}
.pc-ledger-row:hover {background:var(--pc-subtle)}
.pc-ledger-row>span:first-of-type {color:var(--pc-primary);text-decoration:underline;text-underline-offset:3px;white-space:nowrap}
.pc-ledger-row b {font-weight:650}
.pc-ledger input {position:absolute;width:1px;height:1px;margin:0;padding:0;overflow:hidden;clip-path:inset(50%)}
.pc-ledger-row small {display:block;font-size:12px;color:var(--pc-muted);overflow-wrap:anywhere}
.pc-ledger-row:has(input:checked),.pc-ledger:not(:has(input[type=radio]:checked)) .pc-ledger-row[data-index="0"] {background:var(--pc-primary-bg)}
.pc-ledger-row:has(input:focus-visible),.pc-ledger-more:has(input:focus-visible) {outline:2px solid var(--pc-primary);outline-offset:-2px}
.pc-ledger-details {border-left:1px solid var(--pc-border);padding:12px 16px;min-width:0;overflow-wrap:anywhere}
.pc-ledger-detail {display:none;position:sticky;top:8rem}
.pc-ledger:not(:has(input[type=radio]:checked)) .pc-ledger-detail[data-index="0"] {display:block}
.pc-ledger-detail>strong {font-size:24px;font-weight:750;letter-spacing:-.5px;color:var(--pc-navy)}
.pc-ledger-detail p {margin:0 0 6px;font-size:13px;color:var(--pc-muted)}
.pc-ledger-detail dl {margin:0 0 8px}
.pc-ledger-detail dl>div {display:grid;grid-template-columns:72px minmax(0,1fr);gap:8px;margin:0;padding:5px 0;border-bottom:1px solid var(--pc-border)}
.pc-ledger-detail dt {font-size:13px;font-weight:400;color:var(--pc-muted)}
.pc-ledger-detail dd {margin:0;font-size:13px}
.pc-ledger-detail a {font-size:14px;color:var(--pc-primary)}
.pc-ledger small.pc-ledger-out {display:block;font-size:12px;font-weight:700;color:var(--pc-warning)}
.pc-ledger:not(:has(.pc-ledger-more input:checked)) .pc-ledger-extra:not(:has(input:checked)) {display:none}
.pc-ledger-more {position:relative;display:inline-block;margin:8px;padding:4px 12px;border:1px solid var(--pc-border-strong);border-radius:8px;cursor:pointer;font-size:13px}
.pc-ledger-more b,.pc-ledger-more:has(input:checked) span {display:none}
.pc-ledger-more:has(input:checked) b {display:inline;font-weight:400}
.pc-ledger-limit {display:inline-block;margin:0 8px 8px;font-size:13px;color:var(--pc-muted)}
@media(max-width:1100px) {
.pc-ledger {grid-template-columns:minmax(0,1fr)}
.pc-ledger-details {border-left:0;border-top:1px solid var(--pc-border)}
}
@container (max-width:540px) {
.pc-ledger-row,.pc-ledger-head {grid-template-columns:82px minmax(0,1fr) auto;column-gap:10px;row-gap:2px}
.pc-ledger-head>span:nth-of-type(3),.pc-ledger-head>span:nth-of-type(5) {display:none}
.pc-ledger-row>span:nth-of-type(4) {grid-column:3;grid-row:1}
.pc-ledger-row>span:nth-of-type(3) {grid-column:1;grid-row:2;text-align:left;font-size:12px;color:var(--pc-muted)}
.pc-ledger-row>span:nth-of-type(5) {grid-column:2/4;grid-row:2;font-size:12px;color:var(--pc-muted);overflow-wrap:anywhere}
.pc-ledger-row>span:nth-of-type(3)::before {content:"수량 "}
.pc-ledger-row>span:nth-of-type(5)::before {content:"납품 "}
}
</style>
"""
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
[class*="st-key-pc_sheet_"] {{background:var(--pc-surface); border-color:var(--pc-border); border-radius:8px; padding:20px 22px;}}
[data-testid="stExpander"] details {{background:var(--pc-surface); border-color:var(--pc-border); border-radius:8px;}}
/* 조회 조건 상자: 라벨 13px, 입력·선택·버튼 높이 40px. */
[class*="st-key-pc_filter_"] {{background:var(--pc-surface); border-color:var(--pc-border); border-radius:8px; padding:14px 18px;}}
[class*="st-key-pc_filter_"] [data-testid="stWidgetLabel"] p {{font-size:13px;}}
[class*="st-key-pc_filter_"] [data-testid="stTextInputRootElement"] {{height:40px;}}
[class*="st-key-pc_filter_"] [data-baseweb="select"] > div {{min-height:40px;}}
[class*="st-key-pc_filter_"] [data-testid="stSelectbox"] [role="group"] {{height:40px;}}
[class*="st-key-pc_filter_"] [data-testid="stButtonGroup"] button,
[class*="st-key-pc_filter_"] [data-testid="stPopover"] button,
[class*="st-key-pc_filter_"] [data-testid="stButton"] button,
[class*="st-key-pc_filter_"] [data-testid="stDownloadButton"] button {{min-height:40px;}}
[class*="st-key-pc_filter_"] [data-testid="stCheckbox"] {{min-height:40px; display:flex; align-items:center;}}
/* 탭: 44px, 15px, 고른 탭은 굵게 + 초록 밑줄, 아래 전체 선. */
[data-testid="stTabs"] [role="tablist"] {{border-bottom:1px solid var(--pc-border); gap:8px;}}
[data-testid="stTabs"] [role="tab"] {{height:44px; padding:0 14px;}}
[data-testid="stTabs"] [role="tab"] p {{font-size:15px;}}
[data-testid="stTabs"] [role="tab"][aria-selected="true"] p {{font-weight:700;}}
[data-testid="stTabs"] [data-baseweb="tab-highlight"] {{height:2px; background:var(--pc-primary);}}
/* 두 화면 전환: 붙어 있는 두 칸 버튼 */
.st-key-pc_switch {{gap:0;}}
@media (max-width:1100px) {{
  .st-key-pc_ledger_filters [data-testid="stHorizontalBlock"] {{flex-wrap:wrap;}}
  .st-key-pc_ledger_filters [data-testid="stColumn"] {{flex:1 1 140px; min-width:140px;}}
  .st-key-pc_ledger_filters [data-testid="stColumn"]:first-child {{flex-basis:100%;}}
}}
@media (max-width:900px) {{
  .st-key-pc_result_search [data-testid="stHorizontalBlock"] {{flex-wrap:wrap;}}
  .st-key-pc_result_search [data-testid="stColumn"] {{flex:1 1 140px; min-width:140px;}}
  .st-key-pc_result_search [data-testid="stColumn"]:first-child {{flex-basis:100%;}}
  [data-testid="stColumn"]:has([class*="st-key-workspace_market_survey_export"]) {{min-width:150px;}}
}}
.st-key-pc_switch [data-testid="stPageLink-NavLink"] {{margin:0; padding:7px 18px; border:1px solid var(--pc-border); background:var(--pc-surface); border-radius:0;}}
.st-key-pc_switch_0 [data-testid="stPageLink-NavLink"], .st-key-pc_switch_0_on [data-testid="stPageLink-NavLink"] {{border-radius:6px 0 0 6px;}}
.st-key-pc_switch_1 [data-testid="stPageLink-NavLink"], .st-key-pc_switch_1_on [data-testid="stPageLink-NavLink"] {{border-radius:0 6px 6px 0; margin-left:-1px;}}
.st-key-pc_switch [class*="_on"] [data-testid="stPageLink-NavLink"] {{background:var(--pc-primary-bg); border-color:var(--pc-primary); position:relative;}}
.st-key-pc_switch [data-testid="stPageLink-NavLink"] p {{font-size:14px; color:var(--pc-text-2);}}
.st-key-pc_switch [class*="_on"] [data-testid="stPageLink-NavLink"] p {{color:var(--pc-primary); font-weight:700;}}
/* Streamlit 이 본문 목록(li)에 주는 왼쪽 여백·글자 크기를 이 부품들에서는 없앤다. */
.pc-rank li, .pc-checks li, .pc-list li, .pc-board li {{margin:0; padding:0; font-size:inherit;}}
.st-key-pc_filter_medtech [role="toolbar"] {{flex-wrap:wrap; mask-image:none;}}
[data-testid="stAlertContainer"] {{border:1px solid var(--pc-border);}}
[data-testid="stSidebar"] {{border-right:1px solid var(--pc-border);}}
/* 메뉴는 업무 시스템처럼: 그림 없이 글자만, 묶음 사이는 가는 선, 지금 화면은 왼쪽 초록 막대. */
[data-testid="stSidebar"] {{background:var(--pc-surface);}}
.pc-brand {{font-weight:750; font-size:16px; color:var(--pc-navy); margin:0; padding:0 12px 28px; letter-spacing:-0.3px;}}
.pc-navgroup {{color:var(--pc-muted); font-size:12.5px; font-weight:600; margin:10px 0 0; padding:14px 12px 22px; border-top:1px solid var(--pc-border);}}
[data-testid="stSidebar"] [data-testid="stVerticalBlock"] {{gap:0;}}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] {{min-height:36px; padding:0 12px 0 9px; border-radius:0; border-left:3px solid transparent;}}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] p {{color:var(--pc-text-2); font-size:14.5px; font-weight:500;}}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"]:hover {{background:var(--pc-subtle);}}
[data-testid="stSidebar"] [class*="_current"] [data-testid="stPageLink-NavLink"] {{background:var(--pc-primary-bg); border-left-color:var(--pc-primary);}}
[data-testid="stSidebar"] [class*="_current"] [data-testid="stPageLink-NavLink"] p {{color:var(--pc-primary); font-weight:700;}}
/* Streamlit Cloud 가 붙이는 공유·별표·수정·GitHub 버튼. 업무 화면에 필요 없어 보이지 않게만 한다(저장소 공개 여부와는 무관). */
[data-testid="stToolbarActions"] {{display:none;}}
.pc-sidefoot {{color:#667069; font-size:12.5px; line-height:1.6; margin:10px 0 0; padding:14px 12px 0; border-top:1px solid var(--pc-border);}}
.pc-card {{background:var(--pc-surface); border:1px solid var(--pc-border); border-radius:8px; padding:16px 18px;}}
.pc-eyebrow {{color:var(--pc-teal); font-weight:800; font-size:12px; margin-bottom:8px;}}
.pc-eyebrow.pc-muted {{color:var(--pc-muted);}}
.pc-title {{font-size:28px; line-height:1.35; font-weight:750; letter-spacing:-0.8px; color:var(--pc-navy); margin:0 0 6px 0;}}
.pc-subtitle {{font-size:15px; color:var(--pc-text-2); margin:0 0 10px 0;}}
/* 제목 묶음 아래에 바로 상자·버튼이 와도 붙지 않게, 모든 메뉴가 같은 간격 */
.pc-title:last-child, .pc-subtitle:last-child {{margin-bottom:12px;}}
.pc-section-title {{font-size:17px; font-weight:700; color:var(--pc-navy); margin:0 0 12px 0;}}
.pc-section-title small {{margin-left:8px; font-size:13px; font-weight:400; color:var(--pc-muted);}}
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
/* 답 칸 · 순위 막대 · 확인할 점 띠 (품목 검토 화면) */
/* 채우지 않은 st.empty 자리가 빈 여백을 만들지 않게 한다. */
[data-testid="stElementContainer"]:has(> [data-testid="stEmpty"]) {{display:none;}}
/* 가격 조사의 숨은 실행 표식도 마찬가지(제목 높이를 다른 메뉴와 맞춘다). */
[data-testid="stElementContainer"]:has(#unified-search-runtime-v3) {{display:none;}}
.pc-board {{display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); background:var(--pc-surface);
  border:1px solid var(--pc-border); border-radius:8px; margin:0 0 16px 0;}}
.pc-board > div {{min-width:0; padding:22px 26px 20px;}}
.pc-board > div + div {{border-left:1px solid var(--pc-border);}}
.pc-board h4 {{margin:0; padding:0; font-size:15px; font-weight:600; letter-spacing:0; color:var(--pc-text-2);}}
.pc-board .pc-big {{display:flex; flex-wrap:wrap; align-items:baseline; gap:0 8px; margin:4px 0 0 0; font-size:28px; font-weight:750; letter-spacing:-0.8px; line-height:1.35; color:var(--pc-navy); word-break:keep-all;}}
.pc-board .pc-big small {{font-size:15px; font-weight:400; letter-spacing:0; color:var(--pc-text-2);}}
.pc-board .pc-one {{margin:12px 0 0 0; font-size:14px; line-height:1.6; color:var(--pc-text-2);}}
.pc-rank {{list-style:none; margin:12px 0 0 0; padding:0; display:grid; gap:6px; font-size:15px;}}
/* 글이 먼저다: 막대는 좁은 칸에 두고 남는 자리를 이름에 준다 */
.pc-rank li {{display:grid; grid-template-columns:minmax(0,1fr) 84px auto auto; gap:10px; align-items:center; min-height:26px;}}
/* 이름은 두 줄까지: 한 줄로 자르면 앞이 같은 모델 이름끼리 구별되지 않는다 */
.pc-rank span {{overflow:hidden; display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:2; line-height:1.4; word-break:keep-all; overflow-wrap:anywhere;}}
.pc-rank i {{display:block; height:6px; border-radius:4px; background:var(--pc-border-strong);}}
/* 답 칸이 넷이면 칸이 좁다: 막대를 빼고 업체 이름에 자리를 준다. */
.pc-board:has(> div:nth-child(4)) .pc-rank li {{grid-template-columns:minmax(0,1fr) auto auto;}}
.pc-board:has(> div:nth-child(4)) .pc-rank i {{display:none;}}
.pc-board:has(> div:nth-child(4)) .pc-rank b {{min-width:0;}}
.pc-rank b {{font-weight:600; min-width:76px; text-align:right;}}
.pc-rank em {{font-style:normal; font-size:13px; color:var(--pc-muted); text-align:right;}}
.pc-rank em.pc-down {{color:var(--pc-primary); font-weight:600;}}
.pc-rank li.pc-me span, .pc-rank li.pc-me b {{font-weight:800;}}
.pc-rank li.pc-me i {{background:var(--pc-navy);}}
/* 화면 안 위치 띠: 위에 붙어 다니며, 지금 보고 있는 구역의 칸이 켜진다(스크롤에 묶인 CSS 애니메이션, 자바스크립트 없음). */
[data-testid="stApp"]:has(.pc-spy) {{timeline-scope:--pc-s0, --pc-s1, --pc-s2, --pc-s3, --pc-s4, --pc-s5;}}
[data-testid="stApp"]:has(.pc-spy) [data-testid="stHeader"] {{background:var(--pc-bg);}}
[data-testid="stLayoutWrapper"]:has(> .st-key-rl_nav) {{position:sticky; top:3.75rem; z-index:90;}}
[data-testid="stLayoutWrapper"]:has(> .st-key-rl_nav):not(:has(.pc-spy)) {{display:none;}}
.pc-spy {{display:flex; background:var(--pc-surface); border:1px solid var(--pc-border); border-radius:10px;
  box-shadow:0 6px 14px -10px rgba(27,31,28,.35); overflow:hidden;}}
.pc-spy a {{flex:1 1 auto; min-width:0; display:flex; flex-wrap:wrap; align-items:baseline; gap:0 8px; padding:10px 16px;
  color:var(--pc-text-2) !important; text-decoration:none !important; font-size:14px; line-height:1.45; box-shadow:inset 0 -3px 0 transparent;}}
.pc-spy a + a {{border-left:1px solid var(--pc-border);}}
.pc-spy a:hover {{background:var(--pc-subtle);}}
.pc-spy a:focus-visible {{outline:2px solid var(--pc-primary); outline-offset:-3px;}}
.pc-spy b {{font-size:15px; font-weight:700; color:var(--pc-text); white-space:nowrap;}}
.pc-spy a.pc-warn b {{color:var(--pc-warning);}} .pc-spy a.pc-ok b {{color:var(--pc-success);}}
@keyframes pc-spy-on {{from, to {{background:var(--pc-primary-bg); box-shadow:inset 0 -3px 0 var(--pc-primary); color:var(--pc-text);}}}}
@supports (animation-timeline: view()) and (timeline-scope: --a) {{
  .pc-spy:not(.pc-spy-reference) a:nth-child(1) {{animation:pc-spy-on linear, pc-spy-on linear; animation-timeline:--pc-s0, --pc-s1;}}
  .pc-spy:not(.pc-spy-reference) a:nth-child(2) {{animation:pc-spy-on linear; animation-timeline:--pc-s2;}}
  .pc-spy:not(.pc-spy-reference) a:nth-child(3) {{animation:pc-spy-on linear; animation-timeline:--pc-s3;}}
  .pc-spy:not(.pc-spy-reference) a:nth-child(4) {{animation:pc-spy-on linear; animation-timeline:--pc-s4;}}
  .pc-spy:not(.pc-spy-reference) a:nth-child(5) {{animation:pc-spy-on linear; animation-timeline:--pc-s5;}}
  [data-testid="stApp"]:not(:has(.pc-spy-reference)) .st-key-rl_settings, [data-testid="stApp"]:not(:has(.pc-spy-reference)) #rl-price, [data-testid="stApp"]:not(:has(.pc-spy-reference)) #rl-who, [data-testid="stApp"]:not(:has(.pc-spy-reference)) #rl-models, [data-testid="stApp"]:not(:has(.pc-spy-reference)) .st-key-rl_result {{view-timeline-inset:26% 73%;}}
  [data-testid="stApp"]:not(:has(.pc-spy-reference)) [data-testid="stElementContainer"]:has(.pi-title) {{view-timeline-name:--pc-s0; view-timeline-inset:15% 73%;}} [data-testid="stApp"]:not(:has(.pc-spy-reference)) .st-key-rl_settings {{view-timeline-name:--pc-s1;}}
  [data-testid="stApp"]:not(:has(.pc-spy-reference)) #rl-price {{view-timeline-name:--pc-s2;}} [data-testid="stApp"]:not(:has(.pc-spy-reference)) #rl-who {{view-timeline-name:--pc-s3;}}
  [data-testid="stApp"]:not(:has(.pc-spy-reference)) #rl-models {{view-timeline-name:--pc-s4;}} [data-testid="stApp"]:not(:has(.pc-spy-reference)) .st-key-rl_result {{view-timeline-name:--pc-s5;}}
  .pc-spy-reference a:nth-child(1) {{animation:pc-spy-on linear, pc-spy-on linear; animation-timeline:--pc-s5, --pc-s0;}}
  .pc-spy-reference a:nth-child(2) {{animation:pc-spy-on linear; animation-timeline:--pc-s1;}}
  .pc-spy-reference a:nth-child(3) {{animation:pc-spy-on linear; animation-timeline:--pc-s2;}}
  .pc-spy-reference a[href="#cm-reference-awards"] {{animation:pc-spy-on linear; animation-timeline:--pc-s3;}}
  .pc-spy-reference a[href="#cm-reference-safety"] {{animation:pc-spy-on linear; animation-timeline:--pc-s4;}}
  #cm-model-trades, .st-key-cm_reference_price, .st-key-cm_reference_models,
  .st-key-rl_reference_safety, .st-key-rl_reference_awards {{view-timeline-inset:26% 73%;}}
  [data-testid="stApp"]:has(.pc-spy-reference) [data-testid="stElementContainer"]:has(.pi-title) {{view-timeline-name:--pc-s5; view-timeline-inset:15% 73%;}}
  #cm-model-trades {{view-timeline-name:--pc-s0;}}
  .st-key-cm_reference_price {{view-timeline-name:--pc-s1;}}
  .st-key-cm_reference_models {{view-timeline-name:--pc-s2;}}
  .st-key-rl_reference_safety {{view-timeline-name:--pc-s4;}}
  .st-key-rl_reference_awards {{view-timeline-name:--pc-s3;}}
}}
#rl-price, #rl-who, #rl-models, #rl-trades {{scroll-margin-top:8.5rem;}} #purchase-judge-v1 {{scroll-margin-top:16rem;}}
.pc-spy-reference a {{padding:8px; flex:1 1 0; display:block; font-size:12px;}}
.pc-spy-reference a span, .pc-spy-reference a b {{display:block; white-space:nowrap;}}
.pc-spy-reference a b {{font-size:13px;}}
#cm-model-trades, #cm-reference-price, #cm-reference-models, #cm-reference-safety, #cm-reference-awards {{scroll-margin-top:9rem;}}
.st-key-rl_reference {{background:var(--pc-subtle); border:1px solid var(--pc-warning-border); border-left-width:4px; border-radius:8px; padding:16px;}}
.cm-reference-heading {{display:flex; flex-wrap:wrap; align-items:center; gap:8px; padding:14px 16px;
  background:var(--pc-warning-bg); border:1px solid var(--pc-warning-border); border-radius:8px; overflow-wrap:anywhere;}}
.cm-reference-heading strong {{flex-basis:100%; min-width:0; font-size:19px; font-weight:800; line-height:1.5; color:var(--pc-warning);}}
.cm-reference-product {{flex-basis:100%; min-width:0; font-size:14px; color:var(--pc-text);}}
.st-key-rl_reference .pc-metrics > :first-child .pc-value {{color:var(--pc-text-2); font-size:20px; font-weight:500;}}
/* 넓은 답 구역: 가격 그림 한 장, 그 아래 납품업체 · 비슷한 모델 표 */
.pc-ans {{display:grid; grid-template-columns:minmax(0,58fr) minmax(0,42fr); gap:16px; margin:0 0 16px; word-break:keep-all; overflow-wrap:anywhere;}}
.pc-ans:has(.pc-answer-side:empty) {{grid-template-columns:1fr;}}
.pc-price-col, .pc-answer-side {{display:flex; flex-direction:column; gap:12px; min-width:0;}}
.pc-ans section {{min-width:0; background:var(--pc-surface); border:1px solid var(--pc-border); border-radius:8px; padding:20px 22px;}}
.pc-answer-side > section {{padding:14px 20px 10px;}}
.pc-answer-side > section:last-child {{flex:1;}}
.pc-ans h4 {{margin:0 0 8px; padding:0; font-size:18px; font-weight:750; letter-spacing:-0.4px; color:var(--pc-navy);}}
.pc-ans h4 small {{margin-left:8px; font-size:14px; font-weight:400; letter-spacing:0; color:var(--pc-muted);}}
.pc-ans .pc-one {{margin:14px 0 0; font-size:13.5px; line-height:1.6; color:var(--pc-muted);}}
.pc-ans a {{color:var(--pc-primary); text-underline-offset:3px;}}
.pc-ans details {{margin-top:16px;}}
.pc-ans summary {{cursor:pointer; color:var(--pc-text-2);}}
.pc-price {{display:grid; grid-template-columns:230px minmax(0,1fr); gap:32px; align-items:center;}}
.pc-market-price .pc-big {{margin:0; font-size:32px; font-weight:750; letter-spacing:-1px; line-height:1.25; color:var(--pc-navy); white-space:nowrap;}}
.pc-market-price .pc-unit {{margin:2px 0 16px; font-size:13.5px; color:var(--pc-muted);}}
.pc-price-col .pc-unit {{margin-bottom:0;}}
.pc-ans .pc-explain {{margin:4px 0; font-size:14px; color:var(--pc-text-2);}}
.pc-price-col .pc-checks {{font-size:13.5px; margin:4px 0;}}
.pc-chart {{container-type:inline-size;}}
.pc-chart-tools {{display:flex; align-items:center; justify-content:space-between; gap:8px; margin:12px 0 10px;}}
.pc-view-switch {{display:flex;}}
.pc-chart-tools label {{position:relative; cursor:pointer; font-size:13px; padding:4px 12px; border:1px solid var(--pc-border-strong); border-radius:6px; color:var(--pc-text-2);}}
.pc-view-switch label:first-child {{border-radius:6px 0 0 6px;}}
.pc-view-switch label:last-child {{border-radius:0 6px 6px 0; margin-left:-1px;}}
.pc-chart input {{position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden; clip-path:inset(50%); white-space:nowrap;}}
.pc-chart-tools label:has(input:focus-visible) {{outline:2px solid var(--pc-primary); outline-offset:2px;}}
.pc-view-switch:not(:has(input:checked)) .pc-view-bins, .pc-view-switch label:has(input:checked) {{background:var(--pc-primary-bg); border-color:var(--pc-primary); color:var(--pc-primary); font-weight:700; z-index:1;}}
.pc-chart-fold {{margin-left:auto;}}
.pc-fold-open, .pc-chart-period {{display:none;}}
.pc-chart-period.pc-only {{display:block;}}
.pc-chart:has(.pc-view-period input:checked) .pc-chart-bins {{display:none;}}
.pc-chart:has(.pc-view-period input:checked) .pc-chart-period {{display:block;}}
.pc-chart:has(.pc-chart-fold input:checked) .pc-chart-body, .pc-chart:has(.pc-chart-fold input:checked) .pc-view-switch, .pc-chart:has(.pc-chart-fold input:checked) .pc-fold-close {{display:none;}}
.pc-chart:has(.pc-chart-fold input:checked) .pc-fold-open {{display:inline;}}
.pc-bins {{position:relative; height:210px;}}
.pc-bin-base, .pc-bin-band, .pc-bin-bar, .pc-bin-count, .pc-bin-tick, .pc-bin-line, .pc-bin-tag {{position:absolute;}}
.pc-bin-base {{bottom:24px; border-top:1px solid var(--pc-border-strong);}}
.pc-bin-band {{top:36px; bottom:24px; background:var(--pc-primary-bg);}}
.pc-bin-bar {{bottom:24px; background:var(--pc-primary); opacity:.35; border-radius:3px 3px 0 0;}}
.pc-bin-bar::before {{content:""; position:absolute; inset:-22px 0 0;}}
.pc-bin-bar:hover, .pc-bin-bar:focus-visible {{opacity:.65; outline:2px solid var(--pc-primary); outline-offset:2px;}}
.pc-bin-count {{z-index:3; transform:translateX(-50%); font-size:12px; line-height:16px; font-weight:700; background:var(--pc-surface); padding:0 2px; white-space:nowrap; pointer-events:none;}}
.pc-bin-tick {{bottom:2px; transform:translateX(-50%); font-size:12px; line-height:16px; color:var(--pc-muted); white-space:nowrap;}}
.pc-tail-tick {{text-align:center; white-space:nowrap;}}
.pc-bins:has(.pc-tail-low) .pc-tick-start, .pc-bins:has(.pc-tail-high) .pc-tick-end {{visibility:hidden;}}
.pc-bin-line {{bottom:24px; border-left:2px solid var(--pc-primary); z-index:2; pointer-events:none;}}
.pc-bin-line.pc-bin-quote {{border-left:2px dashed var(--pc-warning);}}
.pc-bin-tag {{left:clamp(100px,var(--bin-at),calc(100% - 100px)); transform:translateX(-50%); z-index:4; font-size:13px; line-height:17px; font-weight:700; white-space:nowrap; background:var(--pc-surface); padding:0 3px; color:var(--pc-primary);}}
.pc-bin-tag.pc-bin-quote {{color:var(--pc-warning);}}
.pc-ans .pc-bin-note {{margin:10px 0 0; font-size:13.5px; line-height:1.6; color:var(--pc-text-2);}}
.pc-bin-note span {{white-space:nowrap;}}
.pc-chart .pc-plot {{height:180px; margin-top:20px;}}
.pc-plot .pc-out {{position:absolute; left:22px; top:2px; font-size:12px; line-height:20px; font-weight:700; color:var(--pc-text); text-decoration:none; white-space:nowrap;}}
.pc-plot .pc-left .pc-out {{left:auto; right:22px;}}
@container (max-width: 480px) {{
  .pc-bin-tick.pc-tick-1, .pc-gx-mid u {{visibility:hidden;}}
  .pc-bin-tag.pc-bin-quote {{top:18px !important;}}
  .pc-bin-line.pc-bin-quote {{top:36px !important;}}
}}
.pc-facts {{margin:0; border-top:1px solid var(--pc-border); font-size:15px;}}
.pc-facts div {{display:flex; justify-content:space-between; gap:12px; padding:7px 0; border-bottom:1px solid var(--pc-border);}}
.pc-facts dt {{color:var(--pc-text-2); font-weight:400;}} .pc-facts dd {{margin:0; font-weight:650; color:var(--pc-text);}}
.pc-plot {{position:relative; height:250px; margin:8px 92px 30px 58px; border-bottom:1px solid var(--pc-border-strong);}}
.pc-plot > span, .pc-plot > em, .pc-plot > i {{position:absolute; font-style:normal;}}
.pc-plot .pc-gy {{left:0; right:0; border-top:1px solid var(--pc-border);}}
.pc-plot .pc-gy u {{position:absolute; right:calc(100% + 10px); top:-10px; font-size:13px; line-height:20px; color:var(--pc-muted); text-decoration:none; white-space:nowrap;}}
.pc-plot .pc-gx {{top:0; bottom:0; border-left:1px dashed var(--pc-border);}}
.pc-plot .pc-gx u {{position:absolute; top:calc(100% + 7px); left:0; transform:translateX(-50%); font-size:13px; line-height:20px; color:var(--pc-muted); text-decoration:none; white-space:nowrap;}}
.pc-plot .pc-zone {{left:0; right:0; background:var(--pc-primary-bg);}}
.pc-plot .pc-mid {{left:0; right:0; border-top:2px solid var(--pc-primary);}}
.pc-plot .pc-quote {{left:0; right:0; border-top:2px dashed var(--pc-warning);}}
.pc-plot .pc-quote.pc-ok {{border-color:var(--pc-success);}}
.pc-plot .pc-tag {{left:calc(100% + 8px); transform:translateY(50%); font-size:13px; line-height:1.3; white-space:nowrap; color:var(--pc-primary);}}
.pc-plot .pc-tag b {{display:block; font-weight:700;}}
.pc-plot .pc-tag.pc-q {{color:var(--pc-warning);}} .pc-plot .pc-tag.pc-q.pc-ok {{color:var(--pc-success);}}
/* 점은 12px, 누르는 자리는 24px */
.pc-plot .pc-pt {{position:absolute; width:24px; height:24px; margin:0 0 -12px -12px; display:grid; place-items:center; z-index:2;}}
.pc-plot .pc-pt::before {{content:""; width:12px; height:12px; border-radius:50%; background:#4a524c; box-shadow:0 0 0 2px var(--pc-surface); opacity:.85;}}
.pc-plot .pc-pt:hover, .pc-plot .pc-pt:focus-visible {{z-index:5; outline:none;}}
.pc-plot .pc-pt:hover::before, .pc-plot .pc-pt:focus-visible::before {{background:var(--pc-primary); opacity:1; box-shadow:0 0 0 2px var(--pc-surface), 0 0 0 5px var(--pc-primary-bg);}}
.pc-plot .pc-tip {{display:none; position:absolute; bottom:26px; left:0; width:max-content; max-width:260px; padding:10px 13px; border-radius:8px;
  background:var(--pc-navy); color:#fff; font-size:13px; line-height:1.55; text-align:left; pointer-events:none;}}
.pc-plot .pc-tip b {{display:block; font-size:15px; color:#fff;}}
.pc-plot .pc-pt.pc-left .pc-tip {{left:auto; right:0;}} .pc-plot .pc-pt.pc-low .pc-tip {{bottom:auto; top:26px;}}
.pc-plot .pc-pt:hover .pc-tip, .pc-plot .pc-pt:focus-visible .pc-tip {{display:block;}}
.pc-ans table {{width:100%; border-collapse:collapse; margin:0; font-size:15px;}}
.pc-ans th, .pc-ans td {{border:0; border-bottom:1px solid var(--pc-border); padding:10px 0 10px 12px; text-align:right; vertical-align:middle; white-space:nowrap;}}
.pc-ans th {{padding-top:0; font-size:13px; font-weight:500; color:var(--pc-muted);}}
.pc-ans th:first-child, .pc-ans td:first-child {{padding-left:0; text-align:left; white-space:normal; word-break:keep-all; overflow-wrap:anywhere;}}
.pc-ans tr:last-child td {{border-bottom:0;}}
.pc-ans td a {{font-weight:650;}}
.pc-ans td small {{display:block; font-size:13px; line-height:1.5; font-weight:400; color:var(--pc-muted);}}
.pc-ans td b {{font-weight:700;}}
.pc-answer-side th, .pc-answer-side td {{padding:3px 0 3px 10px; font-size:14px; line-height:1.35;}}
.pc-answer-side th {{font-size:12.5px;}}
.pc-answer-side td small {{font-size:12px; line-height:1.35;}}
.pc-answer-side .pc-one {{margin-top:6px; font-size:12.5px;}}
.pc-ans tr.pc-mine td {{background:var(--pc-subtle);}} .pc-ans tr.pc-mine td:first-child {{padding-left:10px;}}
@media (max-width: 1100px) {{
  .pc-ans {{grid-template-columns:1fr;}}
  .pc-price {{grid-template-columns:200px minmax(0,1fr); gap:20px;}} .pc-market-price .pc-big {{font-size:28px;}}
}}
@media (max-width: 800px) {{.pc-price {{grid-template-columns:1fr;}} .pc-spy a {{flex:1 1 auto; flex-direction:column; align-items:center; gap:0; padding:8px 4px; text-align:center;}} .pc-spy a span {{font-size:12px; white-space:nowrap;}} .pc-spy a b {{font-size:13px; white-space:nowrap;}}}}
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
.pc-checks {{list-style:none; margin:0 0 12px 0; padding:0; display:grid; gap:4px;
  font-size:14px; line-height:1.55; color:var(--pc-text);}}
.pc-checks li {{display:flex; gap:7px; padding:2px 0;}}
.pc-checks li b {{color:var(--pc-warning); font-weight:800;}}
.pc-checks li.pc-danger b {{color:var(--pc-danger);}}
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
.pc-issues {{list-style:none; margin:8px 0 0; padding:0;}}
.pc-issues li {{display:grid; grid-template-columns:minmax(0,1fr) 44px 74px; gap:12px; align-items:center; margin:0; padding:11px 0; border-bottom:1px solid var(--pc-border);}}
.pc-issues li:last-child {{border-bottom:0;}}
.pc-issues span {{font-size:16px; line-height:1.5; color:var(--pc-text); word-break:keep-all; overflow-wrap:anywhere;}}
.pc-issues a {{color:inherit; text-decoration:none;}} .pc-issues a:hover {{color:var(--pc-primary); text-decoration:underline; text-underline-offset:3px;}}
.pc-issues b {{font-weight:750;}}
.pc-issues i {{display:block; height:4px; border-radius:2px; background:var(--pc-border);}} .pc-issues i u {{display:block; height:4px; border-radius:2px; background:var(--pc-primary);}}
.pc-issues em {{font-style:normal; font-size:13.5px; color:var(--pc-text-2); text-align:right; white-space:nowrap;}}
.pc-basis {{margin:0 4px 8px; font-size:13px; line-height:1.7; color:var(--pc-muted);}}
.pc-basis .rl-chiprow {{margin-top:6px;}}
@media (max-width: 1100px) {{
  .pc-board {{grid-template-columns:1fr;}}
  .pc-board > div + div {{border-left:0; border-top:1px solid var(--pc-border);}}
}}
</style>
<span id="{THEME_MARKER}" style="display:none">{THEME_MARKER}</span>
"""


def sheet(key: str, **kwargs):
    """흰 종이 한 장(테두리 상자). ``key`` 는 한 화면에서 겹치지 않아야 한다."""

    return st.container(border=True, key=f"pc_sheet_{key}", **kwargs)


def filter_bar(key: str, **kwargs):
    """조회 조건을 담는 흰 상자. ``key`` 는 한 화면에서 겹치지 않아야 한다."""

    return st.container(border=True, key=f"pc_filter_{key}", **kwargs)


def switch_links(tabs: Sequence[tuple[str, str]], current: str) -> None:
    """붙어 있는 화면 전환 버튼. ``tabs`` 는 (화면 경로, 글자), ``current`` 는 지금 화면 경로."""

    with st.container(key="pc_switch", horizontal=True, gap=None):
        for index, (path, label) in enumerate(tabs):
            with st.container(key=f"pc_switch_{index}{'_on' if path == current else ''}", width="content"):
                try:
                    st.page_link(path, label=label)
                except StreamlitPageNotFoundError:  # 이 화면만 따로 실행될 때(시작 시험): 글자로만
                    st.caption(label)


def section_title_html(title: str, hint: str = "") -> str:
    small = f"<small>{esc(hint)}</small>" if hint else ""
    return f'<div class="pc-section-title">{esc(title)}{small}</div>'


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
    return f'<div class="pc-brand">{esc(APP_NAME)}</div>'


def sidebar_group_html(label: str) -> str:
    return f'<div class="pc-navgroup">{esc(label)}</div>'


# ── 품목 검토 화면 부품 (C안): 값은 모두 이스케이프하고, body_html 만 이미 안전한 조각을 받는다 ──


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


@dataclass(frozen=True)
class SpyItem:
    anchor: str
    name: str
    value: str = ""
    tone: str = ""  # "ok" · "warn" · ""


THEME_REFERENCE_V1 = True


def spy_html(items: Sequence[SpyItem], *, reference: bool = False) -> str:
    """화면 안 위치 띠: 구역 이름과 그 구역의 답 한 마디. 누르면 그 구역으로 간다. 켜지는 순서는 CSS 의 --pc-s1~s5 와 같다."""

    links = "".join(
        f'<a href="#{esc(item.anchor)}"{f" class=pc-{item.tone}" if item.tone in {TONE_OK, TONE_WARN} else ""}>'
        f"<span>{esc(item.name)}</span>{f'<b>{esc(item.value)}</b>' if item.value else ''}</a>"
        for item in items
    )
    return f'<nav class="pc-spy{" pc-spy-reference" if reference else ""}" aria-label="화면 안 이동">{links}</nav>'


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


ONE_MARKET_PRICE_V1 = True
