"""Rules of build_maintenance.py and publish_maintenance.py (PC tools), unchanged."""

from __future__ import annotations

import collections
import json
import re
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from purchase_price.maintenance_refresh import conditions
from purchase_price.services import disclosed_purchases as h
from purchase_price.services import maintenance_cost as m

# ── 나라장터 contracts (build_maintenance.py) ──
HOSP = re.compile('병원|의료원|보건소|보건지소|보건진료소|암센터|의료재단|요양원|건강증진|적십자|의학원|보건의료|근로복지공단|건강보험공단|보훈복지')
MEDICAL = re.compile('의료\\s*(장비|기기)', re.I)
CARE = re.compile('유지\\s*보수|유지\\s*관리')
FIX = re.compile('수리|교체|부품')
NUM = re.compile(r'(\d+)\s*(대|점|SET|식|EA|세트)(?![가-힣A-Za-z])', re.I)
MANY = re.compile(r'외\s*\d*\s*(종|건|대|식)?|\d+\s*종|등\b|등\s|\b및\b|,|[가-힣] 및 ')
PART = re.compile(r'work\s?station|방화벽|모니터|보안|암호화|백신|terarecon|서버|스토리지|튜브|tube|코일|프로브|스코프|소독|세척|냉각|항온|차폐', re.I)
STEP = re.compile(r'\(?\d\s?-\s?\d\)?|\d\s*차\s*(년도|분|연도)?|장기\s*계속')


def _days(r):
    try:
        return (date.fromisoformat(r['ttalScmpltDate'])
                - date.fromisoformat(r['wbgnDate'])).days + 1
    except (KeyError, ValueError):
        return None


def _name(r):
    return re.sub(r'\s+', ' ', r.get('cntrctNm', ''))


def wanted(r) -> bool:
    """A hospital's contract about a device kind or 의료장비/의료기기."""
    name = _name(r)
    if not HOSP.search(r.get('cntrctInsttNm', '') + str(r.get('dminsttList'))):
        return False
    return bool(m.kinds_of(name) or MEDICAL.search(name))


def contracts(raw) -> list[dict]:
    """maintenance.json: the first row of a contract number wins, whether it is wanted or not."""
    rows, seen = {}, set()
    for r in raw:
        no = r.get('untyCntrctNo')
        if no in seen:
            continue
        seen.add(no)
        if not wanted(r):
            continue
        name, org = _name(r), r.get('cntrctInsttNm', '')
        ks = m.kinds_of(name)
        amt = int(r.get('totCntrctAmt') or 0) or int(r.get('thtmCntrctAmt') or 0)
        d = _days(r)
        part = re.search(r'금차\s*(\d+)\s*일', r.get('cntrctPrd') or '')
        pay, span = amt, d
        if STEP.search(name):  # 여러 해 계약의 총액은 지난 해 몫이 섞인다: 올해 몫만 쓰고 모르면 뺀다
            pay, span = ((int(r.get('thtmCntrctAmt') or 0), int(part[1]))
                         if part and part[1] != str(d) else (0, None))
        kind = ks[0] if len(ks) == 1 else None
        sort = '유지보수' if CARE.search(name) else '수리·부품' if FIX.search(name) else '기타'
        ns = NUM.findall(name)
        n = (int(ns[0][0]) if len(ns) == 1 and not MANY.search(name)
             else 1 if not ns and not MANY.search(name) else None)
        y = (round(pay / span * 365 / n)
             if sort == '유지보수' and kind and not PART.search(name) and n and 1 <= n <= 30
             and span and 300 <= span <= 2200 and pay >= 100000 else None)
        # 변경계약·중복 등록은 한 건
        k = (org, re.sub(r'\W|20\d\d년도?|계약|용역', '', name), amt, r.get('wbgnDate'),
             r.get('ttalScmpltDate'))
        o = dict(org=org, name=name, kinds=ks, sort=sort, amount=amt, days=d, units=n, yearly=y,
                 start=r.get('wbgnDate'), end=r.get('ttalScmpltDate'),
                 signed=r.get('cntrctCnclsDate'), vendor=(r.get('corpList') or [['']])[0][0],
                 url=r.get('cntrctDtlInfoUrl'))
        if k not in rows or (o['signed'] or '') > (rows[k]['signed'] or ''):
            rows[k] = o
    return sorted(rows.values(), key=lambda o: o['signed'] or '', reverse=True)


# ── snapshot (publish_maintenance.py) ──
# 장비가 아닌 시설 공사. "의료영상정보처리…"는 PACS/DR 이라 남긴다.
FACILITY = re.compile("냉난방|에어컨|공조|배관|출입문|도어|전기공사|개보수공사|정수기|CCTV|무인경비|(?<!의료)영상정보처리기기", re.I)
HOSPITAL = re.compile("병원|의료원|보건소|보건지소|보건진료소|암센터|의료재단|요양원|건강증진|적십자|의학원|보건의료|근로복지공단|건강보험공단|보훈")
CARE_ONLY = re.compile(r"유지\s*(보수|관리)")
LEGAL = re.compile(r"\((주|재|의|학|사)\)|㈜|주식회사|재단법인|사단법인|의료법인|학교법인|사회복지법인|특수법인|\s")


def iso(text):
    t = str(text or "").strip().lstrip("'").strip()
    found = (re.fullmatch(r"(\d{4})(\d{2})(\d{2})", t)
             or re.fullmatch(r"(\d{4}|\d{2})\s*[.\-]\s*(\d{1,2})\s*[.\-]\s*(\d{1,2})\s*\.?", t))
    if not found:
        return ""
    y, mo, d = (int(x) for x in found.groups())
    try:
        return date(y + 2000 if y < 100 else y, mo, d).isoformat()
    except ValueError:
        return ""


def same(a, b):
    """같은 계약인가 (금액은 이미 같다)."""
    if not (a["signed"] and b["signed"]) or abs(
            (date.fromisoformat(a["signed"]) - date.fromisoformat(b["signed"])).days) > 45:
        return False
    x, y = LEGAL.sub("", a["org"]), LEGAL.sub("", b["org"])
    return bool(x and y and (x in y or y in x) and set(a["kinds"]) & set(b["kinds"]))


def norm(s):
    return re.sub(r"\W|20\d\d|\d+년도?|계약|용역|재공고|공고|입찰|수의시담|전자|안내|긴급", "", s or "")


def so(s):
    return re.sub(r"\W|주식회사|학교법인|재단법인|특수법인", "", s or "")


def notice_files(item) -> list:
    return [[item.get(f"ntceSpecFileNm{n}"), item.get(f"ntceSpecDocUrl{n}")]
            for n in range(1, 11) if item.get(f"ntceSpecDocUrl{n}")]


def read_notices(records, probe, facility):
    """{공고번호: 병원 의료장비 공고}. 가장 큰 차수, 파일은 파일이 있는 가장 최근 차수의 것."""
    records = list(records)
    known = {r["bidNtceNo"] for r in records}
    for number, _, (items, *_) in probe:
        if number in known or isinstance(items, str):
            continue
        records += [{**i, "files": notice_files(i)} for i in items]
    revisions = collections.defaultdict(list)
    for r in records:
        revisions[r["bidNtceNo"]].append(r)
    found = {}
    for number, group in revisions.items():
        group.sort(key=lambda r: r["bidNtceOrd"], reverse=True)
        last = group[0]
        name = last.get("bidNtceNm") or ""
        org = last.get("dminsttNm") or last.get("ntceInsttNm") or ""
        kinds = m.without_scope_ultrasound(name, m.kinds_of(name))
        if ("취소" in (last.get("ntceKindNm") or "")
                or not HOSPITAL.search(org + (last.get("ntceInsttNm") or ""))
                or not (kinds or re.search(r"의료\s*(장비|기기)", name))):
            continue
        if FACILITY.search(name):
            facility["공고"] += 1
            continue
        docs = m.condition_files(next((r["files"] for r in group if r.get("files")), ()))
        found[number] = dict(posted=(last.get("bidNtceDt") or "")[:10], org=org, name=name,
                             kinds=kinds, url=last.get("bidNtceDtlUrl"),
                             **{f"{k}_url": v for k, v in docs.items()})
    return found


def filed(notices: dict) -> list[dict]:
    return [n for n in notices.values() if any(n.get(f"{d}_url") for d in ("work", "terms", "detail"))]


def link(rows, notices, raw):
    """나라장터 계약에 doc_url, 공고에 yearly 를 붙인다."""
    numbers = {}
    for r in raw:
        if n := r.get("ntceNo"):
            numbers[r.get("cntrctDtlInfoUrl")] = n[:11] if n.startswith("20") else n[:13]
    with_files = {k: n for k, n in notices.items()
                  if any(n.get(f"{d}_url") for d in ("work", "terms", "detail"))}
    by_org = collections.defaultdict(list)
    for n in with_files.values():
        by_org[so(n["org"])].append(n)
    for r in rows:
        if r["source"] != "나라장터":
            continue
        number = numbers.get(r.get("url"))
        if number:
            notice = with_files.get(number)
        else:
            near = [n for n in by_org.get(so(r.get("org")), ())
                    if r["signed"] and n["posted"] and norm(r.get("name"))
                    and norm(n["name"]) == norm(r.get("name"))
                    and -3 <= (date.fromisoformat(r["signed"])
                               - date.fromisoformat(n["posted"])).days <= 150]
            notice = max(near, key=lambda n: n["posted"], default=None)
        if notice:
            r["doc_url"] = (notice.get("work_url") or notice.get("terms_url")
                            or notice.get("detail_url"))
            if r["sort"] == "유지보수" and r.get("yearly") and r["signed"] >= notice.get("signed", ""):
                notice["yearly"], notice["signed"] = r["yearly"], r["signed"]


def add_conditions(notices, docs):
    """공고에 조건 값(근거 문장 제외)을 붙이고, 같은 조건으로 다시 올라온 옛 공고에 repeat 를 표시한다."""
    found = {}
    # maintenance_conditions.py: newest first, a later notice with the same key wins.
    for n in sorted(notices, key=lambda n: n["posted"], reverse=True):
        if not n["kinds"]:
            continue
        text = "\n".join(docs[u]["text"] for u in (n.get("work_url"), n.get("terms_url"),
                                                   n.get("detail_url")) if u in docs)
        found[conditions.key(n["posted"], n["org"], n["name"])] = conditions.extract(text, n["kinds"])
    for n in notices:
        values = found.get(conditions.key(n["posted"], n["org"], n["name"]), {})
        n["conditions"] = {k: v for k, v in values.items() if k != "evidence" and v is not None}
    newer = {}
    for n in sorted(notices, key=lambda n: n["posted"], reverse=True):
        if not n["posted"]:
            continue
        same_notice = (n["org"], norm(n["name"]), json.dumps(n["conditions"], sort_keys=True))
        posted = date.fromisoformat(n["posted"])
        n["repeat"] = int(same_notice in newer and (newer[same_notice] - posted).days <= 180)
        newer[same_notice] = posted


def maintenance_rows(g2b, alio, facility) -> list[dict]:
    rows = []
    for r in g2b:
        if FACILITY.search(r.get("name") or ""):
            facility["나라장터"] += 1
            continue
        rows.append({**r, "source": "나라장터", "signed": iso(r.get("signed")),
                     "kinds": m.without_scope_ultrasound(r.get("name"), r.get("kinds") or [])})
    by_amount = collections.defaultdict(list)
    for r in rows:
        by_amount[r["amount"]].append(r)
    seen = set()
    for r in alio:
        name = re.sub(r"\s+", " ", r.get("name") or "").strip()
        care, kinds, amount = CARE_ONLY.search(name), m.kinds_of(name), r.get("amt") or 0
        if not ((care or "수리" in name) and kinds and amount > 0):
            continue
        if FACILITY.search(name):
            facility["병원 공시"] += 1
            continue
        kinds = m.without_scope_ultrasound(name, kinds)
        o = dict(source="병원 공시", org=re.sub(r"\s+", " ", r.get("org") or "").strip(), name=name,
                 kinds=kinds, sort="유지보수" if care else "수리·부품", amount=amount, units=None,
                 days=None, yearly=None, signed=iso(r.get("date")), vendor=r.get("sup"), url=None)
        key = (o["org"], name, amount, o["signed"])
        if key in seen:
            continue
        seen.add(key)
        if any(same(o, g) for g in by_amount.get(amount, ())):
            continue
        rows.append(o)
    return rows


def read_purchases(alio, index):
    """병원 공시에서 장비 구매. 같은 (기관, 이름, 금액, 날짜) 는 한 번만."""
    orgs = {i["file"]: i["org"] for i in index}
    found = {}
    for r in alio:
        name = re.sub(r"\s+", " ", r.get("name") or "").strip()
        amount = r.get("amt") or 0
        got = h.classify(name, amount, r.get("content"))
        if not got:
            continue
        org, signed = re.sub(r"\s+", " ", r.get("org") or "").strip(), iso(r.get("date"))
        found[(org, name, amount, signed)] = dict(
            org=org, name=name, amount=amount, signed=signed, vendor=r.get("sup"),
            **{k: r.get(k) for k in ("content", "period", "dept", "why")},
            # 천원 단위로 적힌 것처럼 금액과 안 맞는 예정가격은 비운다
            estimate=r.get("estimate")
            if 0.9 * amount <= (r.get("estimate") or 0) <= 3 * amount else None,
            org_page="https://alio.go.kr/item/itemReportTerm.do?"
                     f"apbaId={orgs[r['file']]}&reportFormRootNo=7030",
            **got)
    return list(found.values())


def add_records(purchases, trade_db: Path, bids_db: Path, notice_rows):
    """모델(계약명, 없으면 나라장터 거래)과 같은 구매의 공고·규격서·참여업체를 붙인다.

    trade_db: the model-trace snapshot, bids_db: the bid-detail snapshot,
    notice_rows: build_unified_ledger.read_notices of the award history.
    """
    def ro(path):
        return closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True))

    notices = collections.defaultdict(list)
    for n in notice_rows:
        o = dict(notice_no=n[0], title=n[1], institution=n[2], item=n[3], posted=n[5], url=n[6],
                 award_amount=n[9], winner=n[10])
        notices[h.org_key(o["institution"])].append(o)
    with ro(trade_db) as db, ro(bids_db) as bids:
        db.row_factory = sqlite3.Row
        known = h.known_models(db.execute(
            "SELECT model, maker, item FROM trades WHERE model IS NOT NULL ORDER BY id"))
        trades = collections.defaultdict(list)
        for t in db.execute("SELECT date, institution, title, item, model, maker, quantity, "
                            "unit_price, total_amount FROM trades ORDER BY id"):
            trades[t["total_amount"]].append(dict(t))
        theirs = {}
        for p in purchases:
            found = h.model_in_name(p["name"], known, p["kinds"])
            if found:
                p.update(model=found[0], maker=found[1], model_source="계약명")
            if match := h.match_trades(p, trades.get(p["amount"], ())):
                model, maker, units = match
                if not found:
                    p.update(model=model, maker=maker, model_source="나라장터")
                if p["units"] is None and not p["bundle"]:
                    p["units"] = units
            if p["org"] not in theirs:
                theirs[p["org"]] = [n for key, group in notices.items()
                                    if h.same_org(p["org"], key) for n in group]
            if notice := h.match_notice(p, theirs[p["org"]]):
                number = notice["notice_no"]
                p.update(
                    notice_no=number, notice_url=notice["url"],
                    specs=[[name or f"규격서 {i}", url] for i, (name, url) in enumerate(bids.execute(
                        "SELECT name, url FROM specs WHERE notice_no = ? ORDER BY seq, url",
                        (number,)), 1)],
                    bidders=bids.execute(
                        "SELECT rank, company, amount FROM bidders WHERE notice_no = ? ORDER BY "
                        "rank IS NULL, rank, amount IS NULL, amount, company LIMIT 10",
                        (number,)).fetchall())
