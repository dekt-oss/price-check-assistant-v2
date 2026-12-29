"""「다른 병원 규격 조건」 상자 (가격 조사 결과). 규격서를 쓸 때 참고할 조건과 실제 문장을 보여 준다.

자료는 R2 의 작은 JSON 하나다(품목마다 기관별 최근 규격서 한 건에서 뽑은 문장). 가격 계산·견적 판정과 무관하다.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterable, Mapping
from typing import Any

import streamlit as st

from purchase_price.config import get_settings
from purchase_price.storage.r2_state import R2OperationalStateStore

FIVE_SECTIONS_V1 = True
SPEC_CONDITIONS_V4 = True  # 표식: pages/1_대시보드.py 가 새 모듈을 읽었는지 본다
SCHEMA = "spec-conditions-v1"
MAX_BOXES = 3  # a long list of items must not stack boxes down the page
STATE_NAME = "spec-conditions-v2"  # the old screen in production keeps reading spec-conditions-current


@st.cache_data(ttl=3600, show_spinner=False)
def load() -> dict[str, Any]:
    """품목 코드 → 조건. The object is re-read hourly; a failure raises and is not cached."""

    payload = R2OperationalStateStore.from_settings(get_settings()).read_json(STATE_NAME) or {}
    return dict(payload["items"]) if payload.get("schema") == SCHEMA else {}


def matching(items: Mapping[str, Any], codes: Iterable[str], name: str = "") -> list[dict[str, Any]]:
    """The 품목 of these 세부품명 codes, or whose name holds the searched word ("환자감시")."""

    wanted, word = set(codes), "".join(name.split())
    squash = lambda text: "".join(text.split())  # noqa: E731 - names such as "(C arm)" hold spaces
    found = [item for code, item in sorted(items.items()) if code in wanted or (len(word) >= 3 and word in squash(item["name"]))]
    found.sort(key=lambda item: (squash(item["name"]) != word, -item["institutions"]))  # exact name first, then the widest data
    return found[:MAX_BOXES]


def page_html(item: Mapping[str, Any]) -> str:
    # "<" is escaped so that no sentence from a tender file can close the script tag.
    return _PAGE.replace("__DATA__", json.dumps(item, ensure_ascii=False).replace("<", "\\u003c"))


def render(codes: Iterable[str] = (), *, name: str = "", expanded: bool = False) -> None:
    """One box per 품목 that has conditions; draws nothing when there is none or the file cannot be read."""

    if os.environ.get("PRICE_CHECK_SPEC_CONDITIONS", "1").strip() == "0":
        return
    try:
        for item in matching(load(), codes, name):
            page = page_html(item)
            with st.expander(f"다른 병원 규격 조건 — {item['name']} · 의료기관 {item['institutions']:,}곳의 규격서", expanded=expanded):
                st.iframe(page)
    except Exception as exc:  # noqa: BLE001 - never breaks the result
        logging.getLogger(__name__).warning("spec conditions box skipped: %s", type(exc).__name__)


_PAGE = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>다른 병원 규격 조건</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/sun-typeface/SUIT@2.0.5/fonts/variable/woff2/SUIT-Variable.css">
<style>
*{box-sizing:border-box}
body{margin:0;padding:2px;color:#1b1f1c;font:15px/1.55 "SUIT Variable","Malgun Gothic",sans-serif;word-break:keep-all;overflow-wrap:anywhere}
button{font:inherit;color:inherit;cursor:pointer}:focus-visible{outline:2px solid #0b6b55;outline-offset:2px}
.sub{color:#4a524c;font-size:13px;margin:0 0 10px}
.panel{background:#fff;border:1px solid #e3e3dd;border-radius:8px}
.main{display:grid;grid-template-columns:280px 1fr}
.list{border-right:1px solid #e3e3dd;padding:8px}
.grp{font-size:13px;color:#4a524c;padding:8px 10px 4px}
.list button{display:block;width:100%;text-align:left;border:0;background:none;border-radius:6px;padding:6px 10px}
.list button:hover{background:#f7f7f4}.list button[aria-pressed=true]{background:#e7f2ee}
.row{display:flex;justify-content:space-between;align-items:baseline;gap:8px}.row>span:first-child{min-width:0}
.list .row span{font-size:13px;color:#4a524c}.list .row .tag{color:#0b6b55}.list b{font-size:16px}.list .row>span:last-child{white-space:nowrap}
.bar{display:block;height:6px;border-radius:3px;background:#e3e3dd;overflow:hidden;margin:3px 0}
.bar i{display:block;height:100%;background:#0b6b55}
.det{padding:16px 18px;min-width:0}h2{font-size:16px;margin:0}
.det p{margin:2px 0 12px;color:#4a524c;font-size:13px}
.det .warn{background:#fff6dd;border-radius:6px;padding:8px 12px;color:#9a5b00}
.vals button{display:grid;grid-template-columns:minmax(0,1fr) 120px auto;gap:4px 12px;align-items:center;width:100%;text-align:left;border:1px solid #e3e3dd;background:#fff;border-radius:8px;padding:6px 12px;margin-bottom:6px}
.vals button[aria-pressed=true]{border-color:#0b6b55;background:#e7f2ee}
.list span.tag,.tag{display:inline;font-size:12px;border:1px solid #0b6b55;color:#0b6b55;border-radius:10px;padding:0 6px;margin-left:6px;white-space:nowrap}
.qs{margin-top:8px;max-height:480px;overflow-y:auto}
.q{padding:10px 0;border-top:1px solid #e3e3dd}.q small{display:block;color:#4a524c;font-size:13px}a{color:#0b6b55}
.more{border:1px solid #0b6b55;background:#fff;color:#0b6b55;border-radius:8px;padding:4px 12px;margin-top:8px}
@media(max-width:620px){.main{grid-template-columns:1fr}.list{border-right:0;border-bottom:1px solid #e3e3dd}.list .bar{display:none}.vals button{grid-template-columns:1fr auto}.vals .bar{grid-column:1/-1;order:3}}
</style></head><body>
<p class="sub" id="sub"></p>
<div class="panel main"><nav class="list" id="list" aria-label="조건"></nav><section class="det" id="det"></section></div>
<script>
const D=__DATA__,$=id=>document.getElementById(id),ko=q=>/[가-힣]/.test(q.text)?0:1,SHOWN=3;let ci=0,vi=0,all=false;
const el=(tag,text,props)=>Object.assign(document.createElement(tag),{textContent:text||''},props||{});
const press=(b,on)=>(b.setAttribute('aria-pressed',on),b);
const pct=(n,f)=>Math.round(100*n/f);
const bar=(n,f)=>{const b=el('span','',{className:'bar'}),i=el('i');i.style.width=pct(n,f)+'%';b.append(i);return b};
// groups keep their first-seen order; inside one, the condition more hospitals wrote comes first
const groups=[...new Set(D.conditions.map(c=>c.group))],C=groups.flatMap(g=>D.conditions.filter(c=>c.group===g).sort((a,b)=>b.found-a.found));
C.forEach(c=>c.values.forEach(v=>v.quotes.sort((a,b)=>ko(a)-ko(b))));
// a mark only for a clear first place backed by at least 5 hospitals
const mark=c=>{const t=c.values[0];return c.found<5||!t||(c.values[1]&&c.values[1].count===t.count)?'':2*t.count>c.found?'대다수':'가장 많음'};
$('sub').textContent=`기관마다 가장 최근 규격서 한 건만 셌습니다 (${D.since} ~ ${D.until}). 자동으로 찾은 문장이라 빠진 곳이 있을 수 있습니다.`;
function quotes(v){
  const box=el('div'),n=v.quotes.length,shown=all?v.quotes:v.quotes.slice(0,SHOWN),wrap=el('div','',{className:'qs'});
  shown.forEach(q=>{const row=el('div','',{className:'q'}),src=el('small',`${q.institution} · ${q.posted} · `);
    if(q.url.startsWith('https://www.g2b.go.kr/'))src.append(el('a','규격서 열기',{href:q.url,target:'_blank',rel:'noopener'}));
    row.append(el('div',q.text),src);wrap.append(row)});
  box.append(wrap);
  if(n>SHOWN){const m=el('button',all?'닫기':`나머지 ${n-SHOWN}곳 더 보기`,{className:'more',id:'more',onclick:()=>{all=!all;draw('more')}});m.setAttribute('aria-expanded',all);box.append(m)}
  if(n<v.count)box.append(el('p',`원문은 ${n}곳만 실려 있습니다.`));
  return box}
function reach(){  // focusable only while it really scrolls; also runs when the folded box opens or resizes
  const w=document.querySelector('.qs');if(!w)return;
  const on=w.scrollHeight>w.clientHeight;if(on===w.hasAttribute('tabindex'))return;
  if(on)Object.assign(w,{tabIndex:0,role:'region'}),w.setAttribute('aria-label','규격서 원문 목록');
  else['tabindex','role','aria-label'].forEach(a=>w.removeAttribute(a))}
function draw(focus){
  const list=$('list'),det=$('det'),c=C[ci],v=c.values[vi];let group='';list.replaceChildren();det.replaceChildren();
  C.forEach((x,i)=>{if(x.group!==group)list.append(el('div',group=x.group,{className:'grp'}));
    const t=x.values[0],m=mark(x),b=press(el('button','',{id:'c'+i,onclick:()=>{ci=i;vi=0;all=false;draw('c'+i)}}),i===ci);
    const top=el('span','',{className:'top'});top.append(el('b',t.label));if(m)top.append(el('span',m,{className:'tag'}));
    const r1=el('div','',{className:'row'}),r2=el('div','',{className:'row'});
    r1.append(el('span',x.name),el('span',`${D.institutions}곳 중 ${x.found}곳이 적음`));
    r2.append(top,el('span',`${t.count}곳 · ${pct(t.count,x.found)}%`));
    b.append(r1,r2,bar(t.count,x.found));list.append(b)});
  det.append(el('h2',c.name),el('p',`의료기관 ${D.institutions}곳 중 ${c.found}곳의 규격서에 적혀 있음`));
  if(c.note)det.append(el('p',c.note,{className:'warn'}));
  const vals=el('div','',{className:'vals',role:'group'});vals.setAttribute('aria-label',c.name+' 값');
  c.values.forEach((x,i)=>{const b=press(el('button','',{id:'v'+i,onclick:()=>{vi=i;all=false;draw('v'+i)}}),i===vi),name=el('span',x.label);
    if(i===0&&mark(c))name.append(el('span',mark(c),{className:'tag'}));
    b.append(name,bar(x.count,c.found),el('span',`${x.count}곳 · ${pct(x.count,c.found)}%`));vals.append(b)});
  det.append(vals,quotes(v));
  reach();
  if(focus)$(focus).focus();
}
// Streamlit grows the frame with its page but never shrinks it: set the height ourselves.
new ResizeObserver(()=>{reach();const f=window.frameElement,h=Math.ceil(document.body.getBoundingClientRect().height);
  if(f&&h>20)f.style.height=h+'px'}).observe(document.body);  // 0 while the box is folded
draw();
</script></body></html>"""
