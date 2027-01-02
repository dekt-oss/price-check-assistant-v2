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
QUOTE_TOP_V1 = True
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

# 표식: 모든 화면에 LOADING_CSS 를 넣고, 의료장비 최신동향의 큰 탭 CSS 가 있다. Home.py 는 이 값으로 옛 사본을 가린다.
THEME_LOADING_V2 = True
# 화면이 도는 동안 위 가운데에 띄우는 「불러오는 중…」. apply_app_theme 이 모든 화면에 넣는다. 0.2초 안에 끝나면 보이지 않는다.
LOADING_CSS = """
<style>
[data-testid="stApp"][data-test-script-state="running"]::before, [data-testid="stApp"][data-test-script-state="running"]::after {
  position:fixed; z-index:1000100; pointer-events:none; opacity:0; animation:pc-loading-show 0s .2s forwards;}
[data-testid="stApp"][data-test-script-state="running"]::after {content:"불러오는 중…"; top:12px; left:50%; transform:translateX(-50%);
  height:44px; line-height:44px; padding:0 20px 0 48px; border-radius:22px; background:#0b6b55; color:#fff; font-size:16px;
  font-weight:700; white-space:nowrap; box-shadow:0 4px 14px rgba(0,0,0,.25);}
[data-testid="stApp"][data-test-script-state="running"]::before {content:""; z-index:1000101; top:24px; left:calc(50% - 50px);
  width:14px; height:14px; border-radius:50%; border:3px solid rgba(255,255,255,.4); border-top-color:#fff;
  animation:pc-loading-show 0s .2s forwards, pc-loading-spin .8s linear infinite;}
@keyframes pc-loading-show {to {opacity:1;}}
@keyframes pc-loading-spin {to {transform:rotate(360deg);}}
@media (prefers-reduced-motion:reduce) {
  [data-testid="stApp"][data-test-script-state="running"]::before {animation:pc-loading-show 0s .2s forwards;}
}
</style>
"""

# Status dot / pill tones. Colour never carries meaning alone: every pill also has a word.
TONE_OK = "ok"
TONE_INFO = "info"
TONE_WARN = "warn"
TONE_DANGER = "danger"
TONE_MUTED = "muted"
TONES = (TONE_OK, TONE_INFO, TONE_WARN, TONE_DANGER, TONE_MUTED)

TRADE_LEDGER_V5 = True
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
@container (max-width:528px) {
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
# 다섯 탭 안의 구역(제목·카드·펼친 상자) 가운데 앞에 보이는 내용이 있는 것. 이 앞에 회색 띠를 긋는다.
_SECTION = (
    '.st-key-rl_result [role="tabpanel"] > .stVerticalBlock > :not(:has(.stEmpty))'
    ':not(:has([data-testid="stMarkdownContainer"] > style:only-child)):not(:has(> [class*="st-key-rl_sec_"]:empty))'
    ' ~ :is(.stElementContainer:has([data-testid="stHeadingWithActionElements"], .pc-card, .pc-ans),'
    ' :has(> [class*="st-key-rl_sec_"]:not(:empty)))'
)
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
.st-key-pc_filter_medtech [role="toolbar"], [class*="st-key-cmp_"] [role="radiogroup"] {{flex-wrap:wrap; mask-image:none;}}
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
/* Five result tabs and the single price answer. */
.pc-price-line {{display:block; background:var(--pc-surface); border:1px solid var(--pc-border); border-radius:8px;
  padding:20px 24px; margin:8px 0 8px;}}
.pc-price-line .pc-price-grid {{display:grid; gap:0; grid-template-columns:minmax(0,1.7fr) minmax(0,1.15fr) minmax(0,1.15fr) minmax(0,.7fr); margin:0;}}
.pc-price-line .pc-price-grid > div {{padding:2px 0 2px 24px; border-left:1px solid var(--pc-border); display:flex; flex-direction:column; justify-content:space-between; gap:6px;}}
.pc-price-line .pc-price-grid > div:first-child {{padding-left:0; border-left:0;}}
.pc-price-line .pc-price-grid dt {{font-size:13px; line-height:1.4; font-weight:500; color:var(--pc-muted);}}
.pc-price-line .pc-price-grid dd {{margin:0; font-size:18px; font-weight:600; line-height:30px; letter-spacing:-.3px; color:var(--pc-text-2); white-space:nowrap; font-variant-numeric:tabular-nums;}}
.pc-price-line .pc-price-grid > div:first-child dt {{color:var(--pc-text-2);}}
.pc-price-line .pc-price-grid > div:first-child dd {{font-size:32px; font-weight:800; line-height:36px; letter-spacing:-1px; color:var(--pc-text);}}
.pc-price-line small {{display:block; margin-top:8px; font-size:13px; color:var(--pc-muted);}}
.pc-price-group {{margin-bottom:16px; padding-bottom:14px; border-bottom:1px solid var(--pc-border); font-size:19px; font-weight:700;
  line-height:1.4; letter-spacing:-.3px; overflow-wrap:anywhere;}}
.pc-price-line .pc-price-group small {{display:block; margin-top:2px; font-weight:400; letter-spacing:0; color:var(--pc-warning);}}
@media (max-width:600px) {{
  .pc-price-line {{padding:16px;}}
  .pc-price-line .pc-price-grid {{grid-template-columns:1.1fr 1.1fr .6fr; row-gap:14px;}}
  .pc-price-line .pc-price-grid > div:first-child {{grid-column:1/-1; padding-bottom:14px; border-bottom:1px solid var(--pc-border);}}
  .pc-price-line .pc-price-grid > div:nth-child(2) {{padding-left:0; border-left:0;}}
  .pc-price-line .pc-price-grid > div {{padding-left:12px;}}
  .pc-price-line .pc-price-grid dd {{font-size:15px; line-height:22px;}}
  .pc-price-line .pc-price-grid > div:first-child dd {{font-size:28px;}}
}}
.st-key-radar_tab [role="tablist"], .st-key-rl_result [role="tablist"] {{position:sticky; top:3.75rem; z-index:90;
  background:var(--pc-bg) !important; gap:6px !important; padding-top:8px !important; border-bottom:3px solid var(--pc-primary) !important; flex-wrap:nowrap;}}
.st-key-radar_tab [role="tab"], .st-key-rl_result [role="tab"] {{flex:1 1 0 !important; min-width:0; justify-content:center; height:auto !important; min-height:52px !important;
  padding:12px 6px !important; margin:0 !important; background:var(--pc-surface) !important; border:1px solid var(--pc-border-strong) !important;
  border-bottom:0 !important; border-radius:10px 10px 0 0 !important; white-space:nowrap; cursor:pointer;}}
.st-key-radar_tab [role="tab"] p, .st-key-rl_result [role="tab"] p {{font-size:17px !important; font-weight:600 !important; color:var(--pc-text-2) !important; white-space:nowrap;}}
.st-key-radar_tab [role="tab"]:hover, .st-key-rl_result [role="tab"]:hover {{background:var(--pc-primary-bg) !important;}}
.st-key-radar_tab [role="tab"]:focus-visible, .st-key-rl_result [role="tab"]:focus-visible {{outline:2px solid var(--pc-navy) !important; outline-offset:-4px !important;}}
.st-key-radar_tab [role="tab"][aria-selected="true"], .st-key-rl_result [role="tab"][aria-selected="true"] {{background:var(--pc-primary) !important; border-color:var(--pc-primary) !important;}}
.st-key-radar_tab [role="tab"][aria-selected="true"]:focus-visible, .st-key-rl_result [role="tab"][aria-selected="true"]:focus-visible {{outline-color:var(--pc-surface) !important;}}
.st-key-radar_tab [role="tab"][aria-selected="true"] p, .st-key-rl_result [role="tab"][aria-selected="true"] p {{color:var(--pc-surface) !important; font-weight:800 !important;}}
.st-key-rl_result [role="tabpanel"] {{border:1px solid var(--pc-border-strong) !important; border-top:0 !important; border-radius:0 0 10px 10px !important;
  background:var(--pc-surface) !important; padding:24px 24px 28px !important;}}
.st-key-rl_result [role="tabpanel"] :is(h4, h5) {{margin:0 0 10px !important; padding:0; font-size:18px !important; font-weight:750; line-height:28px; letter-spacing:-.4px;}}
.st-key-rl_result .pc-ans {{margin:0;}}
.st-key-rl_result .pc-ans section {{position:relative; border:0; border-radius:0; padding:0; background:none;}}
.st-key-rl_result .pc-chart-tools {{position:absolute; top:0; right:0; margin:0; gap:12px;}}
.st-key-rl_result .pc-chart-tools .pc-chart-fold {{border:0; padding:4px 0; color:var(--pc-muted);}}
.st-key-rl_result .pc-chart-tools .pc-chart-fold:hover {{color:var(--pc-primary); text-decoration:underline; text-underline-offset:3px;}}
.st-key-rl_result .pc-price-col {{gap:8px;}}
.st-key-rl_result .pc-price-col details {{margin:0;}}
.st-key-rl_result .pc-price-col .pc-basis {{margin:0;}}
.st-key-rl_result .pc-price-col summary {{font-size:13px; font-weight:600; line-height:24px; color:var(--pc-muted);}}
.st-key-rl_result #rl-price > details {{margin-top:16px;}}
.st-key-rl_result .rl-sources {{margin:4px 0 0; padding-top:12px; border-top:1px solid var(--pc-border); font-size:13px;}}
.st-key-rl_result .cm-grid {{gap:0; margin:0;}}
.st-key-rl_result .cm-grid > .pc-card {{border:0; border-radius:0; padding:0; box-shadow:none; background:none;}}
.st-key-rl_result .cm-grid > .pc-card ~ .pc-card {{border-left:1px solid var(--pc-border); padding-left:24px; margin-left:24px;}}
.st-key-rl_result .cm-card-title {{font-size:18px; font-weight:750; line-height:28px; margin:0 0 12px;}}
.st-key-rl_result .cm-card-title span {{font-size:13px; margin-left:8px;}}
.st-key-rl_result .cm-grid .pc-table :is(td,th) {{border-left:0; border-right:0; padding:10px 6px;}}
.st-key-rl_result .cm-grid .pc-table :is(td,th):first-child {{padding-left:0;}}
.st-key-rl_result .cm-grid .pc-table :is(td,th):last-child {{padding-right:0;}}
/* "최저 ~ 최고" 는 좁으면 " ~ " 에서 줄을 바꾸고 금액 하나는 쪼개지 않는다. */
.st-key-rl_result .cm-grid .pc-table td:last-child {{white-space:normal; word-break:keep-all;}}
.st-key-rl_result .cm-recent-row {{font-size:13px;}}
.st-key-rl_result .cm-recent-row .cm-date {{width:auto; white-space:nowrap;}}
.st-key-rl_result :is(.cm-seller,.cm-spec) {{font-size:12px;}}
.st-key-rl_result :is(.cm-excluded,.cm-basis-fold) {{margin:12px 0;}}
.st-key-rl_result :is(.rl-suggest .rl-eyebrow, .cm-top-title) {{font-size:18px; font-weight:750; line-height:28px; letter-spacing:-.4px; color:var(--pc-navy);}}
.st-key-rl_result .rl-suggest .rl-eyebrow::before {{display:none;}}
.st-key-rl_result [role="tabpanel"] .stElementContainer:has([data-testid="stMarkdownContainer"] > style:only-child) {{display:none;}}
/* 위아래로 쌓는 기준은 ui/category_market.py 의 .cm-grid 와 같다. */
@container (max-width:760px) {{
  .st-key-rl_result .cm-grid > .pc-card ~ .pc-card {{border-left:0; border-top:1px solid var(--pc-border); padding:20px 0 0; margin:20px 0 0;}}
}}
@container (max-width:560px) {{
  .st-key-rl_result .cm-grid .pc-table td {{font-size:13px;}}
  .st-key-rl_result .cm-card-title span {{display:inline;}}
}}
/* 구역: 첫 구역이 아니면 위에 띠 */
{_SECTION} {{position:relative; margin-top:33px;}}
{_SECTION}::before {{content:""; position:absolute; top:-32px; left:-24px; right:-24px; height:8px; background:var(--pc-bg); border:solid var(--pc-border); border-width:1px 0; box-sizing:border-box;}}
.st-key-rl_result [role="tabpanel"] :is(.cm-top,.cm-head,.rl-card,.pc-card):not(.cm-grid > *) {{border:0; border-radius:0; box-shadow:none; background:none; padding:0 0 12px !important; margin:0;}}
/* 펼친 채 시작하는 구역(규격 조건·입찰 기록)은 상자 대신 제목. 안쪽에 또 있는 펼침은 그대로 둔다. */
.st-key-rl_sec_spec {{gap:24px;}}
[class*="st-key-rl_sec_"] details:not([data-testid="stExpanderDetails"] details) {{border:0; border-radius:0; background:none;}}
[class*="st-key-rl_sec_"] details:not([data-testid="stExpanderDetails"] details) > summary {{padding:0 !important; min-height:28px; background:none !important;}}
[class*="st-key-rl_sec_"] details:not([data-testid="stExpanderDetails"] details) > summary p {{font-size:18px !important; font-weight:750; letter-spacing:-.4px;}}
[class*="st-key-rl_sec_"] details:not([data-testid="stExpanderDetails"] details) > [data-testid="stExpanderDetails"] {{padding:12px 0 0 !important; border:0;}}
.st-key-rl_result .cm-top-bar span {{background:var(--pc-border-strong);}}
.st-key-rl_result h5 small {{font-size:13px; font-weight:400; color:var(--pc-muted);}}
.st-key-rl_result .cm-top-table :is(th, td):not(:first-child), .st-key-rl_result td.rl-num {{text-align:right; font-weight:600; font-variant-numeric:tabular-nums;}}
[data-testid="stApp"]:has(.st-key-radar_tab, .st-key-rl_result) [data-testid="stHeader"] {{background:var(--pc-bg);}}
@media (max-width:600px) {{.st-key-radar_tab [role="tablist"], .st-key-rl_result [role="tablist"] {{gap:3px !important;}}
  .st-key-radar_tab [role="tab"], .st-key-rl_result [role="tab"] {{flex:1 1 auto !important; min-height:46px !important; padding:10px 0 !important;}}
  .st-key-radar_tab [role="tab"] p, .st-key-rl_result [role="tab"] p {{font-size:13px !important; letter-spacing:-.5px;}}
  .st-key-rl_result [role="tabpanel"] {{padding:20px 14px 20px !important;}}
  .st-key-rl_result .pc-chart-tools {{position:static; margin:10px 0 0;}}
  {_SECTION} {{margin-top:25px;}}
  {_SECTION}::before {{top:-24px; left:-14px; right:-14px;}}}}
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
/* 가격 분포: 거래 한 건이 점 하나, 많으면 막대 */
.pc-bins {{--d:18px; --dot:14px; position:relative; height:calc(var(--rows) * var(--d) + var(--head) + 30px); margin-top:14px;}}
.pc-bins.pc-bins-bar {{height:230px;}}
.pc-bin-base, .pc-bin-grid, .pc-bin-bar, .pc-bin-mid, .pc-bin-count, .pc-bin-tick, .pc-bin-line, .pc-bin-tag {{position:absolute;}}
.pc-bin-grid {{top:var(--head); bottom:28px; border-left:1px solid var(--pc-border); opacity:.7;}}
.pc-bin-base {{bottom:28px; border-top:1px solid var(--pc-border-strong);}}
.pc-bin-tick {{bottom:4px; transform:translateX(-50%); font-size:12px; line-height:16px; color:var(--pc-muted); white-space:nowrap;}}
.pc-tail-tick {{text-align:center; white-space:nowrap;}}
.pc-bins:has(.pc-tail-low) .pc-tick-start, .pc-bins:has(.pc-tail-high) .pc-tick-end {{visibility:hidden;}}
.pc-bin-dot {{position:absolute; width:24px; height:var(--d); margin-left:-12px; display:grid; place-items:center; z-index:3; text-decoration:none;}}
.pc-bin-dot::before {{content:""; width:var(--dot); height:var(--dot); border-radius:50%; background:color-mix(in srgb, var(--pc-primary) 32%, var(--pc-surface)); box-shadow:0 0 0 2px var(--pc-surface);}}
.pc-bin-dot.pc-in::before, .pc-bin-key {{background:var(--pc-primary);}}
.pc-bin-dot:hover, .pc-bin-dot:focus-visible {{z-index:6; outline:none;}}
.pc-bin-dot:hover::before, .pc-bin-dot:focus-visible::before {{box-shadow:0 0 0 2px var(--pc-surface), 0 0 0 4px var(--pc-primary);}}
.pc-bin-end {{position:absolute; z-index:2; transform:translateX(-50%); font-size:12px; line-height:16px; color:var(--pc-text-2); white-space:nowrap; background:var(--pc-surface); padding:0 3px;}}
.pc-bin-bar {{bottom:28px; opacity:1; background:color-mix(in srgb, var(--pc-primary) 45%, var(--pc-surface)); border-radius:4px 4px 0 0;}}
.pc-bin-bar::before {{content:""; position:absolute; inset:-22px 0 0;}}
.pc-bin-bar:hover, .pc-bin-bar:focus-visible {{opacity:1; background:var(--pc-primary); outline:2px solid var(--pc-primary); outline-offset:1px;}}
.pc-bin-mid {{bottom:25px; height:4px; border-radius:2px; background:var(--pc-primary); z-index:2;}}
.pc-bin-key {{display:inline-block; width:10px; height:10px; border-radius:50%; margin-right:6px;}}
.pc-bin-key.pc-bar {{width:16px; height:4px; border-radius:2px;}}
.pc-bin-count {{z-index:3; transform:translateX(-50%); font-size:12px; line-height:16px; font-weight:600; color:var(--pc-text-2); background:var(--pc-surface); padding:0 2px; white-space:nowrap; pointer-events:none;}}
.pc-bin-line {{bottom:28px; margin-left:-1px; border-left:2px solid var(--pc-primary); z-index:1; pointer-events:none;}}
.pc-bins-bar .pc-bin-line {{z-index:2;}}
.pc-bin-line.pc-bin-quote {{border-left:2px dashed var(--pc-warning);}}
.pc-bin-tag {{left:clamp(56px,var(--bin-at),calc(100% - 56px)); transform:translateX(-50%); z-index:4; height:24px; line-height:24px; padding:0 10px; border-radius:12px; background:var(--pc-primary); color:var(--pc-surface); font-size:13px; font-weight:700; white-space:nowrap;}}
.pc-bin-tag.pc-bin-quote {{background:var(--pc-surface); color:var(--pc-warning); box-shadow:inset 0 0 0 1.5px var(--pc-warning);}}
.pc-ans .pc-bin-note {{display:flex; flex-wrap:wrap; align-items:center; gap:2px 16px; margin:12px 0 0; font-size:13px; line-height:1.6; color:var(--pc-text-2);}}
.pc-bin-note span span {{white-space:nowrap;}}
.pc-chart .pc-plot {{height:180px; margin-top:20px;}}
.pc-plot .pc-out {{position:absolute; left:22px; top:2px; font-size:12px; line-height:20px; font-weight:700; color:var(--pc-text); text-decoration:none; white-space:nowrap;}}
.pc-plot .pc-left .pc-out {{left:auto; right:22px;}}
@container (max-width:480px) {{
  .pc-bins {{--d:15px; --dot:12px; margin-left:8px; margin-right:8px;}}
  .pc-bins.pc-has-quote {{--head:76px !important;}}
  .pc-bin-end {{display:none;}}
  .pc-bin-tick.pc-tick-1, .pc-gx-mid u {{visibility:hidden;}}
  .pc-bin-tag.pc-bin-quote {{top:28px !important;}}
  .pc-bin-line.pc-bin-quote {{top:52px !important;}}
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
:is(.pc-plot, .pc-bins) .pc-tip {{display:none; position:absolute; bottom:26px; left:0; z-index:20; width:max-content; max-width:260px; padding:10px 13px; border-radius:8px;
  background:var(--pc-navy); color:#fff; font-size:13px; line-height:1.55; text-align:left; pointer-events:none;}}
:is(.pc-plot, .pc-bins) .pc-tip b {{display:block; font-size:15px; color:#fff;}}
.pc-plot .pc-pt.pc-left .pc-tip, .pc-bins .pc-bin-dot.pc-left .pc-tip {{left:auto; right:0;}} .pc-plot .pc-pt.pc-low .pc-tip {{bottom:auto; top:26px;}}
.pc-plot .pc-pt:hover .pc-tip, .pc-plot .pc-pt:focus-visible .pc-tip,
.pc-bins .pc-bin-dot:hover .pc-tip, .pc-bins .pc-bin-dot:focus-visible .pc-tip {{display:block;}}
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
@media (max-width: 800px) {{.pc-price {{grid-template-columns:1fr;}}}}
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
.pc-judge .pc-judge-line.pc-judge-hint {{font-size:14px; font-weight:400; color:var(--pc-muted); letter-spacing:0;}}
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

    st.markdown(THEME_CSS + LOADING_CSS, unsafe_allow_html=True)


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


THEME_REFERENCE_V1 = True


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

FIVE_SECTIONS_V1 = True
FIVE_TABS_LOOK_V1 = True
SIX_TABS_V1 = True  # 표식: 여섯 탭이 좁은 화면에서 글 길이에 맞춰 나뉜다
RESULT_POLISH_V1 = True
PRICE_COLUMNS_V2 = True  # 표식: 연도별 시세와 최근 구매가 붙지 않고, 쌓이면 밀리지 않는다
