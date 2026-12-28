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

SPEC_CONDITIONS_V3 = True  # 표식: pages/1_대시보드.py 가 새 모듈을 읽었는지 본다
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
body{margin:0;padding:2px;color:#1b1f1c;font:14px/1.5 "SUIT Variable","Malgun Gothic",sans-serif;word-break:keep-all;overflow-wrap:anywhere}
button{font:inherit;color:inherit;cursor:pointer}:focus-visible{outline:2px solid #0b6b55;outline-offset:2px}
.sub{color:#4a524c;font-size:12px;margin:0 0 6px}
.c{display:grid;grid-template-columns:130px 1fr;gap:4px 12px;align-items:center;padding:5px 0;border-top:1px solid #e3e3dd}
.vals{display:flex;flex-wrap:wrap;gap:6px}
.vals button{border:1px solid #cfcfc7;background:#fff;border-radius:8px;padding:2px 10px}
.vals button:hover{border-color:#0b6b55}
.vals button[aria-expanded=true]{border-color:#0b6b55;background:#0b6b55;color:#fff}
.vals span{margin-left:5px;font-size:13px;opacity:.8}
.open{grid-column:1/-1;background:#f7f7f4;border-radius:8px;padding:2px 14px;margin:2px 0}
.q{display:grid;grid-template-columns:1fr auto;gap:0 14px;padding:8px 0;align-items:center}
.q+.q{border-top:1px solid #e3e3dd}
small{color:#4a524c;font-size:13px}a{color:#0b6b55}
.open p{margin:6px 0;font-size:13px;color:#9a5b00}
.act{border:1px solid #0b6b55;background:#fff;color:#0b6b55;border-radius:8px;padding:3px 12px;white-space:nowrap}
.act:disabled{border-color:#cfcfc7;color:#4a524c;cursor:default}
.more{border:0;background:none;color:#0b6b55;text-decoration:underline;padding:0 0 8px}
.draft{border-top:1px solid #e3e3dd;padding-top:10px;margin-top:2px}
.dh{display:flex;justify-content:space-between;align-items:center;gap:12px}
textarea{display:block;width:100%;margin-top:8px;border:1px solid #e3e3dd;border-radius:6px;padding:6px 10px;font:inherit;color:inherit;resize:vertical}
@media(max-width:620px){.c,.q{grid-template-columns:1fr}.q .act{justify-self:end}}
</style></head><body>
<p class="sub" id="sub"></p><div id="rows"></div>
<div class="draft" id="draft" hidden><div class="dh"><b id="dt">담은 문장</b><button class="act" id="copy">전체 복사</button></div>
<textarea id="ta" rows="2" aria-labelledby="dt"></textarea></div>
<script>
const D=__DATA__,ko=q=>/[가-힣]/.test(q.text)?0:1,SHOWN=1,$=id=>document.getElementById(id);let open='',all=false;
const el=(tag,text,props)=>Object.assign(document.createElement(tag),{textContent:text||''},props||{});
D.conditions.forEach(c=>c.values.forEach(v=>v.quotes.sort((a,b)=>ko(a)-ko(b))));
$('sub').textContent='값을 누르면 원문이 나옵니다. 기관마다 최근 규격서 1건에서 자동으로 찾아 빠진 곳이 있을 수 있습니다.';
function quote(q){
  const row=el('div','',{className:'q'}),has=$('ta').value.includes(q.text),left=el('div',q.text),src=el('small',`${q.institution} · ${q.posted.slice(0,7)} · `);
  const add=el('button',has?'담음':'담기',{className:'act',disabled:has,onclick:()=>{const t=$('ta');
    t.value+=(t.value&&!t.value.endsWith('\\n')?'\\n':'')+'- '+q.text;t.rows=Math.min(6,t.value.split('\\n').length+1);
    $('draft').hidden=false;add.textContent='담음';add.disabled=true}});
  if(q.url.startsWith('https://www.g2b.go.kr/'))src.append(el('a','규격서 열기',{href:q.url,target:'_blank',rel:'noopener'}));
  left.append(el('br'),src);row.append(left,add);return row}
function draw(focus){
  $('rows').replaceChildren(...D.conditions.map((c,i)=>{
    const row=el('div','',{className:'c'}),vals=el('div','',{className:'vals',role:'group',ariaLabel:c.name});row.append(el('b',c.name),vals);
    c.values.forEach((v,k)=>{const id=i+'-'+k,b=el('button',v.label,{id:'v'+id,onclick:()=>{open=open===id?'':id;all=false;draw('v'+id)}});
      b.setAttribute('aria-expanded',open===id);b.append(el('span',v.count+'곳'));vals.append(b);
      if(open!==id)return;
      const box=el('div','',{className:'open'});if(c.note)box.append(el('p',c.note));
      box.append(...(all?v.quotes:v.quotes.slice(0,SHOWN)).map(quote));
      if(!all&&v.quotes.length>SHOWN)box.append(el('button',`다른 문장 ${v.quotes.length-SHOWN}개 더 보기`,{className:'more',onclick:()=>{all=true;draw('v'+id);document.querySelectorAll('.q a')[SHOWN].focus()}}));
      row.append(box)});
    return row}));
  if(focus)$(focus).focus();
}
// Streamlit grows the frame with its page but never shrinks it: set the height ourselves.
new ResizeObserver(()=>{const f=window.frameElement,h=Math.ceil(document.body.getBoundingClientRect().height);
  if(f&&h>20)f.style.height=h+'px'}).observe(document.body);  // 0 while the box is folded
$('ta').oninput=()=>draw();  // a sentence deleted by hand can be picked again
$('copy').onclick=async()=>{const t=$('ta'),b=$('copy');if(!t.value)return;let ok=true;
  try{await navigator.clipboard.writeText(t.value)}catch(_){t.select();ok=document.execCommand('copy')}
  b.textContent=ok?'복사됨':'직접 복사해 주세요';setTimeout(()=>b.textContent='전체 복사',1800)};
draw();
</script></body></html>"""
