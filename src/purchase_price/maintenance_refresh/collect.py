"""Collection: 나라장터 weeks, notice condition files, ALIO disclosures."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from email.message import Message
from email.utils import collapse_rfc2231_value
from pathlib import Path

import httpx

from purchase_price.maintenance_refresh import rules
from purchase_price.maintenance_refresh.state import State

EXTRACT = Path(__file__).with_name("extract.py")
REREAD_WEEKS = 8  # contracts and notices are registered late
MAX_CALLS = 600  # per operation per run
ROWS = 500
WALL = 180
MAX_FILE = 60 << 20
BASE = "https://apis.data.go.kr/1230000/"
CONTRACT = BASE + "ao/CntrctInfoService/getCntrctInfoList%sPPSSrch"
NOTICE = BASE + "ad/BidPublicInfoService/getBidPblancListInfoServcPPSSrch"
JOBS = {  # state file stem: (label of q, operation, contract name words)
    "servc": ("용역", "Servc", ("유지보수", "유지관리", "수리", "점검")),
    "thng": ("물품", "Thng", ("수리", "유지보수", "부품")),
}
DROP = re.compile("Ofcl|crdtr|Email|TelNo|FaxNo|ceoNm|Ceo|Adrs", re.I)
KEEP = ("bidNtceNo", "bidNtceOrd", "ntceKindNm", "bidNtceNm", "bidNtceDt", "ntceInsttNm",
        "dminsttNm", "cntrctCnclsMthdNm", "asignBdgtAmt", "presmptPrce", "bidNtceDtlUrl")


# ── 나라장터 ──

class Api:
    """One data.go.kr operation: two retries, a call cap, and no more calls after a failure."""

    def __init__(self, client, url: str, key: str):
        self.client, self.url, self.key = client, url, key
        self.calls, self.stopped, self.lock = 0, None, threading.Lock()

    def _page(self, query):
        error = None
        for _ in range(3):
            with self.lock:
                if not self.stopped and self.calls >= MAX_CALLS:
                    self.stopped = "호출 상한"
                if self.stopped:
                    return None
                self.calls += 1
            try:
                response = self.client.get(self.url, params={"serviceKey": self.key, **query})
                if response.status_code == 429 or "LIMITED_NUMBER" in response.text:
                    error = "하루 한도"
                    break
                reply = response.json()["response"]
                if response.status_code != 200 or reply["header"]["resultCode"] != "00":
                    error = "오류 응답"
                    time.sleep(3)
                    continue
                int(reply["body"]["totalCount"])  # a reply without it is not "0 rows"
                return reply["body"]
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
                error = type(e).__name__  # the type only: messages can carry the URL with the key
                time.sleep(3)
        self.stopped = error
        return None

    def rows(self, query) -> list | None:
        """Every row of one query; None when it could not be read whole."""
        rows, page = [], 1
        while True:
            body = self._page({**query, "type": "json", "numOfRows": ROWS, "pageNo": page})
            if body is None:
                return None
            items = body.get("items") or []
            items = items if isinstance(items, list) else [items]
            rows += items
            total = int(body["totalCount"])
            if len(rows) >= total:
                return rows
            if not items:
                self.stopped = "줄이 모자람"
                return None
            page += 1


def full_weeks(first: date, today: date) -> list[date]:
    return [first + timedelta(7 * n) for n in range((today - first).days // 7)]


def _corp(text):
    found = (x.strip("[] ").split("^") for x in re.findall(r"\[[^\]]*\]", text or ""))
    return [[p[3], p[-1]] for p in found if len(p) > 4]


def _clean(row, label):
    out = {k: v for k, v in row.items() if v not in ("", None) and not DROP.search(k)}
    if "corpList" in out:
        out["corpList"] = _corp(out["corpList"])
    return {"q": label, **out}


def _same_row(row) -> str:
    return json.dumps({k: v for k, v in row.items() if k != "q"}, ensure_ascii=False,
                      sort_keys=True)


def contracts(state: State, api_client, key: str, today: date, report: dict) -> bool:
    """Append the missing and the last 8 weeks of hospital contracts; True when all were read."""
    weeks = full_weeks(date(2022, 1, 1), today)
    complete = True
    for stem, (kind, operation, words) in JOBS.items():
        api = Api(api_client, CONTRACT % operation, key)
        done = state.done(f"{stem}.done")
        todo = [(f"{kind}:{word}", word, w) for word in words for w in reversed(weeks)
                if f"{kind}:{word}|{w}" not in done or w in weeks[-REREAD_WEEKS:]]

        def one(job, api=api):
            label, word, week = job
            return job, api.rows({
                "inqryDiv": "1", "inqryBgnDate": f"{week:%Y%m%d}",
                "inqryEndDate": f"{week + timedelta(6):%Y%m%d}", "cntrctNm": word})

        have = {_same_row(r) for r in state.lines(f"{stem}.jsonl")}
        new, marks = [], []
        with ThreadPoolExecutor(2) as pool:
            for (label, _, week), rows in pool.map(one, todo):
                if rows is None:
                    continue
                for row in rows:
                    o = _clean(row, label)
                    if rules.wanted(o) and (line := _same_row(o)) not in have:
                        have.add(line)
                        new.append(o)
                marks.append(f"{label}|{week}")
        state.add_lines(f"{stem}.jsonl", new)
        state.mark(f"{stem}.done", marks)
        report[stem] = dict(weeks=len(todo), read=len(marks), new_rows=len(new), calls=api.calls,
                            stopped=api.stopped)
        complete &= len(marks) == len(todo)
    return complete


def notices(state: State, api_client, key: str, today: date, report: dict) -> bool:
    """The same for 용역 bid notices with 유지보수; the running week is read but never marked."""
    first = date(2022, 1, 3)
    weeks = [first + timedelta(7 * n) for n in range((today - first).days // 7 + 1)]
    closed = [w for w in weeks if w + timedelta(6) < today]
    done = state.done("notices.done")
    todo = [w for w in reversed(weeks)
            if w.isoformat() not in done or w in closed[-REREAD_WEEKS:]]
    api = Api(api_client, NOTICE, key)

    def one(week):
        return week, api.rows({
            "inqryDiv": 1, "inqryBgnDt": f"{week:%Y%m%d}0000",
            "inqryEndDt": f"{week + timedelta(6):%Y%m%d}2359", "bidNtceNm": "유지보수"})

    def line(row):
        return json.dumps(row, ensure_ascii=False, sort_keys=True)

    have = {line(r) for r in state.lines("notices.jsonl")}
    new, marks, read = [], [], 0
    with ThreadPoolExecutor(2) as pool:
        for week, rows in pool.map(one, todo):
            if rows is None:
                continue
            read += 1
            for item in rows:
                o = {k: item.get(k) for k in KEEP}
                o["files"] = [[item.get(f"ntceSpecFileNm{k}"), item[f"ntceSpecDocUrl{k}"]]
                              for k in range(1, 11) if item.get(f"ntceSpecDocUrl{k}")]
                if (text := line(o)) not in have:
                    have.add(text)
                    new.append(o)
            if week + timedelta(6) < today:
                marks.append(week.isoformat())
    state.add_lines("notices.jsonl", new)
    state.mark("notices.done", marks)
    report["notices"] = dict(weeks=len(todo), read=read, new_rows=len(new), calls=api.calls,
                             stopped=api.stopped)
    return read == len(todo)


# ── condition files (untrusted) ──

def allowed_url(url: str) -> bool:
    parts = urllib.parse.urlsplit(url or "")
    host = parts.hostname or ""
    return parts.scheme in ("http", "https") and (host == "g2b.go.kr" or host.endswith(".g2b.go.kr"))


class _G2bOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed_url(newurl):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def disposition_name(value: str) -> str:
    """File name of a Content-Disposition header; the plain form stays percent-decoded."""
    header = Message()
    header["Content-Disposition"] = value
    found = header.get_param("filename", header="content-disposition")
    if isinstance(found, tuple):  # filename*=UTF-8''...
        return collapse_rfc2231_value(found)
    return urllib.parse.unquote(found or "")


def fetch_file(url: str) -> tuple[str, bytes]:
    if not allowed_url(url):
        raise ValueError("host not allowed")
    with urllib.request.build_opener(_G2bOnly).open(url, timeout=45) as h:
        name = disposition_name(h.headers.get("Content-Disposition", ""))
        body = h.read(MAX_FILE + 1)
    if len(body) > MAX_FILE:
        raise ValueError("file too large")
    return name, body


def parse_file(mode: str, source: Path, name: str):
    """extract.py in a child process with a wall timeout."""
    output = source.with_name(source.name + ".out")
    output.unlink(missing_ok=True)
    subprocess.run([sys.executable, "-I", str(EXTRACT), mode, str(source), name, str(output)],
                   check=True, timeout=WALL, capture_output=True)
    return json.loads(output.read_text("utf-8"))


def documents(state: State, urls, work: Path, report: dict) -> None:
    """Text of the condition files not read yet; a failed one is counted and tried again next run."""
    docs = state.json("doc-text.json", {})
    new = sorted(set(urls) - set(docs))
    failed: dict[str, int] = {}
    source = work / "attachment"
    try:
        for url in new:
            try:
                name, body = fetch_file(url)
                source.write_bytes(body)
                docs[url] = dict(name=name, text=parse_file("text", source, name))
            except Exception as e:  # noqa: BLE001
                failed[type(e).__name__] = failed.get(type(e).__name__, 0) + 1
    finally:
        state.set_json("doc-text.json", docs)  # what was read survives an interruption
    report["files"] = dict(new=len(new), failed=failed)


# ── ALIO ──
ORGS = re.compile("병원|의료원|암센터|의학원|보훈복지|적십자|근로복지공단|건강보험공단|의료복지|재활원")
OPTION = re.compile(r'<option value="(\d+)">\s*([^<]+?\.(?:xlsx|xls|hwp|hwpx|pdf|csv|zip))', re.I)
PAUSE = 20  # seconds between ALIO requests


def title_year(title: str) -> str | None:
    if found := re.search(r"20\d\d", title):
        return found[0]
    found = re.search(r"(\d\d)년", title)  # 「수의계약-21년」
    return "20" + found[1] if found else None


def _excel(title: str) -> bool:
    return Path(title).suffix.lower() in (".xls", ".xlsx")


def replace_years(state: State, org: str, files: list[tuple[dict, list]], current: str) -> dict:
    """files: [(index entry, its rows)] of one new disclosure. Replace the years it holds.

    A year that has an Excel file is judged on its Excel files only.

    A year keeps its old rows when a file gives 0 rows or it loses more than 10%; a quarterly
    file of the current year may only grow.
    """
    index, rows = state.json("index.json", []), state.json("contracts.json", [])
    years: dict = {}
    for entry, found in files:
        years.setdefault(title_year(entry["title"]), []).append((entry, found))
    result = dict(replaced=0, kept=0)
    for year, group in years.items():
        group = [f for f in group if _excel(f[0]["title"])] or group
        old_files = {i["file"] for i in index if i["org"] == org and title_year(i["title"]) == year}
        old = sum(r["file"] in old_files for r in rows)
        new = [r for _, found in group for r in found]
        quarterly = year == current and any("분기" in entry["title"] for entry, _ in group)
        if (year is None or not all(found for _, found in group)
                or len(new) < (old if quarterly else 0.9 * old)):
            result["kept"] += 1
            continue
        index = [i for i in index if i["file"] not in old_files] + [entry for entry, _ in group]
        rows = [r for r in rows if r["file"] not in old_files] + new
        result["replaced"] += 1
    state.set_json("index.json", index)
    # file order as read_alio_contracts.py writes it (stable: rows of one file keep their order)
    state.set_json("contracts.json", sorted(rows, key=lambda r: r["file"]))
    return result


def alio(state: State, client, work: Path, today: date, report: dict) -> bool:
    """Read new disclosures; False when stopped by the first HTTP or transport error."""
    counts = dict(orgs=0, checked=0, new=0, replaced_years=0, kept_years=0, not_excel=0)
    report["alio"] = counts
    quarter = f"{today.year}-Q{(today.month - 1) // 3 + 1}"

    def get(path, **params):
        time.sleep(PAUSE)
        response = client.get("https://alio.go.kr" + path, params=params)
        response.raise_for_status()
        return response

    def download(**params) -> bytes | None:
        """None when over the size limit."""
        time.sleep(PAUSE)
        body = bytearray()
        with client.stream("GET", "https://alio.go.kr/download/file.json",
                           params=params) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > MAX_FILE:
                    return None
        return bytes(body)

    try:
        listing = get("/organ/findApbaList.json").json()["data"]
        orgs = {o["apbaId"]: o["apbaNa"] for o in listing
                if o.get("useYn") == "Y" and ORGS.search(o["apbaNa"])}
        counts["orgs"] = len(orgs)
        if not orgs:
            raise ValueError("empty organisation list")
        for org, name in orgs.items():
            page = get("/item/itemReportTerm.do", apbaId=org, reportFormRootNo="7030").text
            options = OPTION.findall(page)
            if options:
                disclosure = re.search(r"disclosureNo[^0-9]{0,12}(\d{10,20})", page)[1]
                if not any(i["org"] == org and i["disclosure"] == disclosure
                           for i in state.json("index.json", [])):
                    files = []
                    for file_id, title in options:
                        suffix = Path(title).suffix.lower()
                        if not _excel(title):
                            counts["not_excel"] += 1
                            found, path = [], None
                        else:
                            body = download(f=file_id, d=disclosure)
                            # File ids are reused by every disclosure.
                            path = work / f"{org}_{disclosure}_{file_id}{suffix}"
                            # too large, or under 500 bytes (an error page): no rows
                            found = []
                            if body is not None and len(body) >= 500:
                                path.write_bytes(body)
                                found = parse_file("alio", path, name)
                        entry = dict(org=org, name=name, disclosure=disclosure,
                                     file=path.name if path else f"{org}_{disclosure}_{file_id}",
                                     title=title)
                        files.append((entry, found))
                    got = replace_years(state, org, files, str(today.year))
                    counts["new"] += 1
                    counts["replaced_years"] += got["replaced"]
                    counts["kept_years"] += got["kept"]
                    if got["replaced"]:
                        state.meta["alio_new"] = quarter
            counts["checked"] += 1
    except httpx.HTTPError as e:
        counts["stopped"] = type(e).__name__
        return False
    return True
