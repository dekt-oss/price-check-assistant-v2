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

SPEC_CONDITIONS_V1 = True  # 표식: pages/1_대시보드.py 가 새 모듈을 읽었는지 본다
SCHEMA = "spec-conditions-v1"
STATE_NAME = "spec-conditions-current"


@st.cache_data(ttl=3600, show_spinner=False)
def load() -> dict[str, Any]:
    """품목 코드 → 조건. The object is re-read hourly; a failure raises and is not cached."""

    payload = R2OperationalStateStore.from_settings(get_settings()).read_json(STATE_NAME) or {}
    return dict(payload["items"]) if payload.get("schema") == SCHEMA else {}


def matching(items: Mapping[str, Any], codes: Iterable[str], name: str = "") -> list[dict[str, Any]]:
    """The 품목 of these 세부품명 codes, or whose name holds the searched word ("환자감시")."""

    wanted, word = set(codes), "".join(name.split())
    return [item for code, item in sorted(items.items()) if code in wanted or (len(word) >= 3 and word in item["name"])]


def page_html(item: Mapping[str, Any]) -> str:
    # "<" is escaped so that no sentence from a tender file can close the script tag.
    return _PAGE.replace("__DATA__", json.dumps(item, ensure_ascii=False).replace("<", "\\u003c"))


def render(codes: Iterable[str] = (), *, name: str = "") -> None:
    """One box per 품목 that has conditions; draws nothing when there is none or the file cannot be read."""

    if os.environ.get("PRICE_CHECK_SPEC_CONDITIONS", "1").strip() == "0":
        return
    try:
        for item in matching(load(), codes, name):
            page = page_html(item)
            with st.expander(f"다른 병원 규격 조건 — {item['name']} · 의료기관 {item['institutions']:,}곳의 규격서"):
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
.main{display:grid;grid-template-columns:240px 1fr}
.list{border-right:1px solid #e3e3dd;padding:8px}
.grp{font-size:13px;color:#4a524c;padding:8px 10px 4px}
.list button{display:block;width:100%;text-align:left;border:0;background:none;border-radius:6px;padding:8px 10px}
.list button:hover{background:#f7f7f4}.list button[aria-pressed=true]{background:#e7f2ee}
.list b{display:block}.list span{font-size:13px;color:#4a524c}
.det{padding:16px 18px;min-width:0}h2{font-size:16px;margin:0}
.det p{margin:2px 0 12px;color:#4a524c;font-size:13px}
.det .warn{background:#fff6dd;border-radius:6px;padding:8px 12px;color:#9a5b00}
.vals{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:6px}
.vals button{border:1px solid #cfcfc7;background:#fff;border-radius:8px;padding:5px 12px}
.vals button[aria-pressed=true]{border-color:#0b6b55;background:#0b6b55;color:#fff}
.q{display:grid;grid-template-columns:1fr auto;gap:4px 14px;padding:12px 0;border-top:1px solid #e3e3dd;align-items:start}
.vals+.q{border-top:0}.q small{grid-column:1;color:#4a524c;font-size:13px}a{color:#0b6b55}
.q button,#copy{border:1px solid #0b6b55;background:#fff;color:#0b6b55;border-radius:8px;padding:4px 12px;white-space:nowrap}
.q button:disabled{border-color:#cfcfc7;color:#4a524c;cursor:default}
.draft{margin-top:12px;padding:14px 18px}.dh{display:flex;justify-content:space-between;align-items:center;gap:12px}
textarea{width:100%;margin-top:10px;border:1px solid #e3e3dd;border-radius:6px;padding:10px;font:inherit;color:inherit;resize:vertical}
@media(max-width:620px){.main{grid-template-columns:1fr}.list{border-right:0;border-bottom:1px solid #e3e3dd}.q{grid-template-columns:1fr}.q button{justify-self:start}}
</style></head><body>
<p class="sub" id="sub"></p>
<div class="panel main"><nav class="list" id="list" aria-label="조건"></nav><section class="det" id="det"></section></div>
<div class="panel draft"><div class="dh"><h2 id="dt">담은 문구</h2><button id="copy">전체 복사</button></div>
<textarea id="ta" rows="4" aria-labelledby="dt" placeholder="위에서 ‘담기’를 누르면 여기에 모입니다. 고친 뒤 복사해 규격서에 붙여 넣으세요."></textarea></div>
<script>
const D=__DATA__,C=D.conditions,$=id=>document.getElementById(id),picked=new Set();let ci=0,vi=0;
const el=(tag,text,props)=>Object.assign(document.createElement(tag),{textContent:text||''},props||{});
const press=(b,on)=>(b.setAttribute('aria-pressed',on),b);
$('sub').textContent=`기관마다 가장 최근 규격서 한 건만 셌습니다 (${D.since} ~ ${D.until}). 자동으로 찾은 문장이라 빠진 곳이 있을 수 있습니다.`;
function draw(focus){
  const list=$('list'),det=$('det'),c=C[ci],v=c.values[vi];let group='';list.replaceChildren();det.replaceChildren();
  C.forEach((x,i)=>{if(x.group!==group)list.append(el('div',group=x.group,{className:'grp'}));
    const b=press(el('button','',{onclick:()=>{ci=i;vi=0;draw('list')}}),i===ci);b.append(el('b',x.name),el('span',`${x.values[0].label} · ${x.values[0].count}곳`));list.append(b)});
  det.append(el('h2',c.name),el('p',`${D.institutions}곳 중 ${c.found}곳의 규격서에서 찾음`));
  if(c.note)det.append(el('p',c.note,{className:'warn'}));
  const vals=el('div','',{className:'vals'});c.values.forEach((x,i)=>vals.append(press(el('button',`${x.label} · ${x.count}곳`,{onclick:()=>{vi=i;draw('vals')}}),i===vi)));det.append(vals);
  v.quotes.forEach(q=>{const row=el('div','',{className:'q'}),has=picked.has(q.text);
    const add=el('button',has?'담음':'담기',{disabled:has,onclick:()=>{picked.add(q.text);const t=$('ta');t.value+=(t.value&&!t.value.endsWith('\\n')?'\\n':'')+'- '+q.text;add.textContent='담음';add.disabled=true}});
    const src=el('small',`${q.institution} · ${q.posted} · `);
    if(q.url.startsWith('https://www.g2b.go.kr/'))src.append(el('a','규격서 열기',{href:q.url,target:'_blank',rel:'noopener'}));
    row.append(el('div',q.text),add,src);det.append(row)});
  if(v.count>v.quotes.length)det.append(el('p',`같은 문장은 한 번만, 최근 것부터 ${v.quotes.length}개를 보여 줍니다.`));
  if(focus)document.querySelector('.'+focus+' [aria-pressed=true]').focus();
}
$('copy').onclick=async()=>{const t=$('ta'),b=$('copy');if(!t.value)return;let ok=true;
  try{await navigator.clipboard.writeText(t.value)}catch(_){t.select();ok=document.execCommand('copy')}
  b.textContent=ok?'복사됨':'직접 복사해 주세요';setTimeout(()=>b.textContent='전체 복사',1800)};
draw();
</script></body></html>"""
