"""통합 장부(하나의 SQLite, schema unified-ledger-sqlite-v1)를 만들고, 앱 자료(model-trace-sqlite-v1)는 거기서만 뽑는다.

    python -m purchase_price.scripts.build_unified_ledger --specs-dir <규격서 폴더> --work-dir <거래 작업 폴더> \\
        --award-history <award-history.sqlite> --output ledger.sqlite --app-output trace.sqlite [--publish-ledger] [--publish-app]

기본은 로컬 파일만 만들고 네트워크를 쓰지 않는다. 결과는 임시 이름으로 만들어 점검을 통과한 뒤에만 바꿔치기한다(깨지면 종료 코드 1,
기존 결과 파일은 그대로). 표 구조·한계는 docs/plans/2026-12-27-unified-ledger.md.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import zlib
from collections import Counter
from collections.abc import Iterator
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Any

from purchase_price.services import model_trace as trace

SCHEMA = "unified-ledger-sqlite-v1"
LEDGER_PREFIX = "derived/v1/unified-ledger"
LEDGER_STATE = "unified-ledger-current"
APP_TEXT_LIMIT = 200_000
TRUNCATED = "\n…(글이 길어 여기까지만 담았습니다. 나머지는 규격서 링크에서 확인하세요)"
MASK = "[가림]"
KINDS = {"E": "의료장비", "F": "의료비품", "S": "소모품"}
SHOW = {
    "여러 대·묶음 총액": "여러 대 총액",
    "다른 물건과 묶임": "다른 물건과 묶인 금액",
    "판단 보류": "1대 가격인지 확인 안 됨",
    "총액을 똑같이 나눈 값": "총액을 나눠 적은 값",
    "임대": "임대",
}
TRADE_COLUMNS = (
    "basis,model,model_key,maker,item,item_code,kind,date,institution,contract_no,notice_no,title,quantity,"
    "unit,unit_price,price_note,total_amount,supplier,contract_type,key_specs"
)

# ---------------------------------------------------------------- 개인정보 가림
# 앞뒤가 영숫자·붙임표로 이어지면 부품번호이므로 건드리지 않는다. 다만 전화 표시(TEL·FAX·T·F)에 바로 붙은 번호는 가린다.
# 정규식은 모두 길이 제한이 있어 되돌아보기가 폭발하지 않는다.
_HYPHENS = "-\u2010\u2011\u2012\u2013\u2014\u2015\u2212\uff0d"
_BEFORE = (r"(?=[0(])(?:(?<![0-9A-Za-z\-])|(?<=(?<![0-9A-Za-z])[TFtf])|(?<=(?<![0-9A-Za-z])(?i:tel|fax)))"
           r"(?<!\d[.,])")
_AFTER = r"(?![0-9A-Za-z\-])"
# 구분자 S 는 여기 한 곳에서만 정한다: 빈칸·탭·붙임표류·점·가운뎃점·물결·빗금·`)` 가 1~3개 이어진 것.
_SEP = rf"[{_HYPHENS} \t.\u00b7\u318d\u2219~\uff5e\u301c/\uff0f)]{{1,3}}"
_AREA = r"(?:02|03[1-3]|04[1-4]|05[1-5]|06[1-4]|070|050\d|01[016789])"
_PHONE = re.compile(  # 유효 국번 + S + 3~4자리 + S + 4자리. 붙여 쓴 번호는 S 가 둘 다 없다
    rf"{_BEFORE}(?P<open>\()?(?P<area>{_AREA})(?P<s1>{_SEP})?\d{{3,4}}(?P<s2>{_SEP})?\d{{4}}{_AFTER}"
)
_MARK = re.compile(r"전화|연락처|문의|팩스|[☎☏℡✆]|(?<![A-Za-z])(?:[Tt][Ee][Ll]|[Ff][Aa][Xx]|[TtFf]\.)")
_BIRTH = r"\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])"
_RRN = re.compile(  # 붙여 쓴 13자리는 바코드(880…)와 겹쳐 880 으로 시작하면 여기서는 가리지 않는다
    rf"(?=\d)(?<![0-9A-Za-z])(?:{_BIRTH}[ \t]?[{_HYPHENS}][ \t]?|(?!880){_BIRTH})[1-8]\d{{6}}(?!\d)"
)
_RRN880 = re.compile(rf"(?=880)(?<![0-9A-Za-z]){_BIRTH}[1-8]\d{{6}}(?!\d)")  # 앞 20자 안에 주민·생년·등록번호가 있을 때만
_RRN_LABEL = re.compile(r"주민|생년|등록번호")
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9\-]{1,63}(?:\.[A-Za-z0-9\-]{1,63}){1,5}")
_TITLES = "과장|팀장|부장|차장|대리|주임|사원|주무관|계장|실장|처장|선생님|사무관|서기관|연구원|교수|박사|간사|님"
_NAME = re.compile(
    rf"((?:담당자|담당관|담당|책임자|문의자|문의처|문의|성명|작성자)[ \t]*[:：][ \t]*(?:(?:{_TITLES})[ \t]+)?)"
    r"([가-힣](?: [가-힣]){1,3}|[가-힣]{2,4})(?![가-힣])"
)
# 가린 전화 앞의 이름: 한글 3글자, 사이에는 직함·빈칸·여는 괄호·쉼표·줄바꿈(최대 4개)·표 칸 `|`·탭·전화 표시만.
_GAP = (rf"(?:[ \t]*(?:{_TITLES}))?"
        r"(?:[ \t\r\n|,(:：☎☏℡✆]|전화|연락처|문의|(?i:tel|fax)|[TFtf]\.){0,40}")
_NAME_BEFORE_MASK = re.compile(
    rf"(?<![가-힣])([가-힣]{{3}}|[가-힣] [가-힣] [가-힣])(?![가-힣])(?=({_GAP})\[가림\])"
)
# 가린 전화 바로 뒤에 쉼표로 이어지고 직함이 붙은 이름: `(☎ [가림], 홍길동 차장)`
_NAME_AFTER_MASK = re.compile(rf"(\[가림\][ \t]*,[ \t]*)([가-힣]{{3}})(?=[ \t]*(?:{_TITLES})(?![가-힣]))")
_NOT_NAMES = {"미정", "없음", "해당없음", "추후", "별도", "상동", "참조", "협의", "본인", "직원", "담당", "과장", "팀장",
              "부장", "차장", "대리", "주임", "사원", "주무관", "계장", "실장", "처장", "가능", "불가", "필요",
              "연락처", "문의처", "담당자", "담당관", "책임자", "문의자", "선생님", "사무관", "서기관", "연구원"}
_ORG_ENDS = ("팀", "과", "부", "실", "처", "국", "센터", "병원", "본부", "재단", "공단", "회사", "업체", "협회")
_SURNAMES = frozenset(
    "김이박최정강조윤장임한오서신권황안송류전홍고문양손배백허유남심노하곽성차주우구나민진지엄채원천방공현함변염여추도소석"
    "선설마길연위표명기반왕금옥육인맹제모탁국어은편용예봉가감갈계곡당독동라목범부사삼상수순양영온태판호화")


def _name(match: re.Match[str]) -> str:
    compact = match.group(2).replace(" ", "")
    if compact in _NOT_NAMES or compact.endswith(_ORG_ENDS):
        return match.group(0)
    return match.group(1) + MASK


_CELL_ENDS = ("소", "원", "자", "호", "화")  # 줄바꿈·표 칸으로 이어진 낱말은 `담당자`·`연락처` 같은 이름표를 더 걸러 낸다


def _person(match: re.Match[str]) -> str:
    compact, gap = match.group(1).replace(" ", ""), match.group(2)
    ends = _ORG_ENDS + _CELL_ENDS if re.search(r"[\n|\t]", gap) else _ORG_ENDS
    if gap.count("\n") > 4 or compact[0] not in _SURNAMES or compact in _NOT_NAMES or compact.endswith(ends):
        return match.group(0)
    return MASK


def _after(match: re.Match[str]) -> str:
    name = match.group(2)
    if name[0] not in _SURNAMES or name in _NOT_NAMES or name.endswith(_ORG_ENDS):
        return match.group(0)
    return match.group(1) + MASK


def _names(region: str) -> str:
    return _NAME_AFTER_MASK.sub(_after, _NAME_BEFORE_MASK.sub(_person, region))


def _strong(sep: str) -> bool:
    return any(c in _HYPHENS or c == ")" for c in sep)


def _phone(match: re.Match[str]) -> str:
    """판정 규칙: 휴대전화는 늘 가린다. 붙임표류·`)` 가 낀 번호도 늘 가린다(부품번호는 앞뒤 검사에서 이미 빠졌다).
    점으로 나뉜 번호는 예전처럼 가린다. 나머지(빈칸·빗금·가운뎃점·물결만, 붙여 쓴 번호)는 앞 20자 안에 전화 표시가 있을 때만 가린다."""
    s1, s2 = match["s1"] or "", match["s2"] or ""
    if match["area"].startswith("01"):
        masked = True
    elif bool(s1) != bool(s2) and ")" not in s1:  # 구분자가 한쪽만 있으면 닫는 괄호일 때만 전화
        return match.group(0)
    else:
        masked = _strong(s1) or _strong(s2) or ("." in s2 and not s1.strip(" \t.")) or _near(_MARK, match)
    if not masked:
        return match.group(0)
    return MASK if not match["open"] or ")" in s1 else "(" + MASK  # 닫히지 않은 여는 괄호는 번호가 아니다


_MONTH_DAYS = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def _rrn(match: re.Match[str]) -> str:
    digits = re.sub(r"\D", "", match.group(0))
    return match.group(0) if int(digits[4:6]) > _MONTH_DAYS[int(digits[2:4]) - 1] else MASK  # 2월 31일 같은 날짜는 아니다


def _near(label: re.Pattern[str], match: re.Match[str]) -> bool:
    """같은 줄의 바로 앞 20자 안에 label 이 있는가."""
    start = match.start()
    return label.search(match.string, max(match.string.rfind("\n", 0, start) + 1, start - 20), start) is not None


def _by_line(text: str, hit: re.Pattern[str] | str, change: Any, back: int = 0) -> str:
    """hit(정규식 또는 글자)가 있는 줄(과 그 위 back 줄)만 change 를 적용한다(없는 줄은 훑지 않는다). 겹치는 구간은 합친다."""
    spans: list[list[int]] = []
    if isinstance(hit, str):
        starts = (m.start() for m in re.finditer(re.escape(hit), text))
    else:
        starts = (m.start() for m in hit.finditer(text))
    for start in starts:
        if spans and start < spans[-1][1]:
            continue  # 이미 잡힌 구간 안의 또 다른 표시
        begin = text.rfind("\n", 0, start) + 1
        for _ in range(back):
            if begin == 0:
                break
            begin = text.rfind("\n", 0, begin - 1) + 1
        end = text.find("\n", start)
        end = len(text) if end < 0 else end
        if spans and begin <= spans[-1][1]:
            spans[-1][1] = end
        else:
            spans.append([begin, end])
    if not spans:
        return text
    out: list[str] = []
    pos = 0
    for begin, end in spans:
        out += (text[pos:begin], change(text[begin:end]))
        pos = end
    out.append(text[pos:])
    return "".join(out)


def _rrn880(line: str) -> str:
    return _RRN880.sub(lambda m: _rrn(m) if _near(_RRN_LABEL, m) else m.group(0), line)


def _once(text: str) -> str:
    text = _RRN.sub(_rrn, text)
    text = _by_line(text, _RRN_LABEL, _rrn880)
    text = _PHONE.sub(_phone, text)
    text = _by_line(text, "@", lambda ln: _EMAIL.sub(MASK, ln))  # 긴 영숫자 줄에서 헛돌지 않게 @ 가 있는 줄만 훑는다
    text = _NAME.sub(_name, text)
    return _by_line(text, MASK, _names, back=4)  # 이름은 가린 전화 위 4줄까지(줄바꿈을 사이에 둔 이름)


def redact(text: str) -> str:
    """휴대전화·지역번호 전화·이메일·주민등록번호·이름(`담당자: 이름`, 가린 전화 앞뒤 이름)을 `[가림]` 으로 바꾼다.

    첫 번호를 가린 뒤에야 둘째 번호가 드러나는 `055-000-0000,054-000-0000` 때문에 더 바뀌지 않을 때까지 되풀이한다.
    한계: 쌍점 없는 표 칸의 이름, 전화 표시 없이 빈칸으로만 나뉜 지역번호는 못 가린다.
    """
    if not text or (new := _once(text)) == text:
        return text
    # 규칙은 한 줄(이름은 위 4줄까지) 안에서만 작용하므로, 바뀐 줄과 그 위 4줄만 더 바뀔 때까지 다시 훑는다
    lines = new.split("\n")
    todo = {i for i, (a, b) in enumerate(zip(text.split("\n"), lines, strict=True)) if a != b}
    for _ in range(50):
        blocks: list[list[int]] = []
        for i in sorted(todo):
            begin = max(0, i - 4)
            if blocks and begin <= blocks[-1][1]:
                blocks[-1][1] = i + 1
            else:
                blocks.append([begin, i + 1])
        todo = set()
        for begin, end in blocks:
            part = lines[begin:end]
            again = _once("\n".join(part)).split("\n")
            for i, a, b in zip(range(begin, end), part, again, strict=True):
                if a != b:
                    lines[i] = b
                    todo.add(i)
        if not todo:
            break
    return "\n".join(lines)


# 점검용: 가림 규칙과 따로 쓰는 느슨한 모양(규칙을 재사용하면 점검이 아니다). 표의 숫자·빈 양식도 걸리므로 실패가 아니라 숫자만 남긴다.
_LOOSE_AREA = r"(?:02|03[1-3]|04[1-4]|050\d|05[1-5]|06[1-4]|070|01[016789])"
_SUSPECT_PHONE = re.compile(rf"(?<![0-9A-Za-z\-])\(?{_LOOSE_AREA}[^\w\n]{{0,3}}\d{{3,4}}[^\w\n]{{0,3}}\d{{4}}(?![0-9A-Za-z\-])")
_SUSPECT_ID = re.compile(r"(?<!\d)\d{6}[ \t\-]?\d{7}(?!\d)")
_SUSPECT_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")


def suspects(text: str) -> tuple[int, int, int]:
    """(유효 국번 전화 모양, 이메일 모양, 13자리 숫자) 의 남은 수."""
    emails = len(_SUSPECT_EMAIL.findall(text)) if "@" in text else 0
    return len(_SUSPECT_PHONE.findall(text)), emails, len(_SUSPECT_ID.findall(text))


# ---------------------------------------------------------------- 읽기
def _json(path: Path) -> Any:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def _num(value: Any) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def read_kinds(specs: Path) -> dict[str, str]:
    path = specs / "kinds" / "final.txt"
    if not path.is_file():
        raise SystemExit(f"품목 종류 파일이 없습니다: {path}")
    kinds = {}
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            parts = line.split()
            if len(parts) >= 2 and parts[1] in KINDS:
                kinds[parts[0]] = KINDS[parts[1]]
    return kinds


def read_trades(work: Path, kinds: dict[str, str]) -> tuple[list[tuple], Counter]:
    """build5.py 와 같은 거르기·같은 열·같은 순서(모델이 계약서에 적힌 named 거래만)."""
    link: dict[str, str] = {}
    for item in _json(work / "freelink.json"):
        if item.get("contract_no"):
            link.setdefault(item["contract_no"], item["notice_no"])
    rows: list[tuple] = []
    count: Counter = Counter()
    data = _json(work / "final_lines.json")
    count["trades_in"] = len(data)
    for r in data:
        try:
            grade = r["grade"]
            use = grade in ("가", "나")
            if r["model"] == "Jet-AT" and (r["p"] or 0) < 100000:  # 4만 원짜리 소모품 줄
                count["trades_skipped_jet"] += 1
                continue
            if not use and grade != "다" and r["cat"] not in SHOW:
                count["trades_skipped_excluded"] += 1
                continue
            rows.append((
                "named", r["model"], r["model_key"], r["maker"], r["cls"], r["code"], kinds.get(r["code"]),
                r["dt"][:10], r["inst"], r["d"], link.get(r["d"]), r["biz"], r["q"], r["u"],
                r["one"] if use else None,
                None if use else ("근거가 약해 가격에서 뺌" if grade == "다" else SHOW[r["cat"]]),
                float(r["t"] or 0), r["supplier"], r["ct"], None,
            ))
        except (KeyError, TypeError, ValueError):
            count["trades_skipped_bad"] += 1
    return rows, count


def read_notices(path: Path) -> tuple[list[tuple], str]:
    """award-history 의 공고 전부. 공고번호로 bid·award 를 합치고 build5.py 와 같이 bid 를 먼저 쓴다."""
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        bid = {r["notice_no"]: dict(r) for r in db.execute("SELECT * FROM notices WHERE kind = 'bid'")}
        award = {r["notice_no"]: dict(r) for r in db.execute("SELECT * FROM notices WHERE kind = 'award'")}
        as_of = dict(db.execute("SELECT key, value FROM meta").fetchall()).get("data_as_of")
    if not as_of:
        raise SystemExit("award-history 에 data_as_of 가 없습니다.")
    try:
        date.fromisoformat(str(as_of)[:10])
    except ValueError:
        raise SystemExit(f"data_as_of 가 날짜가 아닙니다: {as_of}") from None
    rows = []
    for n in sorted(set(bid) | set(award)):
        b, a = bid.get(n, {}), award.get(n, {})
        rows.append((
            n, b.get("title") or a.get("title"), b.get("institution") or a.get("institution"),
            b.get("detail_name") or a.get("detail_name"), b.get("detail_code") or a.get("detail_code"),
            b.get("posted"), b.get("url"), b.get("spec_urls"), b.get("budget"), a.get("award_amount"),
            a.get("winner"), a.get("participants"), a.get("posted"),
        ))
    return rows, str(as_of)


def bidder_rows(notice_no: str, bids: list) -> list[tuple]:
    """마지막 재입찰 회차만(build5.py 와 같다). 사업자번호는 넣지 않는다."""
    bids = [i for i in bids if isinstance(i, dict)]
    last = max((_int(i.get("rbidNo")) for i in bids), default=0)
    return [(
        notice_no, int(str(i.get("opengRank") or "").strip()) if str(i.get("opengRank") or "").strip().isdigit() else None,
        i.get("prcbdrNm"), int(_num(i.get("bidprcAmt")) or 0) or None, _num(i.get("bidprcrt")), i.get("rmrk"),
        i.get("bidClsfcNo"),
    ) for i in bids if _int(i.get("rbidNo")) == last]


def iter_jsonl(path: Path, problems: list[str], tail_bad: Counter, key: str) -> Iterator[Any]:
    """줄마다 JSON 을 읽는다. 마지막 줄만 JSON 이 깨져 있으면(덜 쓰인 줄) 건너뛰고 key 로 센다. 중간 줄이 깨지면 점검 실패."""
    pending: int | None = None
    with path.open(encoding="utf-8", errors="replace") as fh:
        for number, line in enumerate(fh, 1):
            if not line.strip():
                continue
            if pending is not None:
                problems.append(f"{path.name} {pending}번째 줄이 깨졌습니다(마지막 줄이 아님)")
                pending = None
            try:
                yield json.loads(line)
            except ValueError:
                pending = number
    if pending is not None:
        tail_bad[key] += 1


def read_logs(specs: Path, problems: list[str], count: Counter) -> dict[str, list]:
    """추출 기록: 같은 공고는 수정시각이 늦은 파일, 같은 파일이면 뒤 줄이 이긴다."""
    latest: dict[str, list] = {}
    for path in sorted(specs.glob("extract_log*.jsonl"), key=lambda p: (p.stat().st_mtime, p.name)):
        for item in iter_jsonl(path, problems, count, "log_lines_bad"):
            try:
                notice_no, files = item["notice_no"], item["files"]
                if not isinstance(notice_no, str) or not isinstance(files, list):
                    raise TypeError
            except (KeyError, TypeError):
                problems.append(f"{path.name} 에 공고번호나 files 가 없는 줄이 있습니다")
                continue
            latest[notice_no] = files
    return latest


def safe_name(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", name)[:150] + ".txt"


def role_of(name: str) -> str:
    """규격서가 먼저. zip 안 파일은 `::` 뒤 이름을 먼저 보고, 없으면 바깥 이름으로 판단한다."""
    outer, _, inner = name.partition("::")
    for text in ((inner, outer) if inner else (outer,)):
        if re.search("규격|사양|시방|내역|제원", text):
            return "규격서"
        if re.search("공고|계약|입찰|청렴|서약|유의", text):
            return "공고·계약서류"
    return "기타"


def _status(value: Any) -> str:
    value = str(value or "")
    return value if value in ("ok", "empty", "unsupported") else "error"


def _long(path: str) -> str:
    if os.name != "nt" or path.startswith(("\\\\?\\", "//?/")):  # 이미 확장 접두사가 있으면 그대로(두 번 붙이면 깨진다)
        return path
    return "\\\\?\\" + os.path.abspath(path)  # Windows 긴 경로


def read_text(specs: Path, notice_no: str, name: str) -> str | None:
    if not re.fullmatch(r"[0-9A-Za-z_\-]+", notice_no):
        return None  # 공고번호로 폴더 밖을 가리키지 못하게 한다
    path = _long(str(specs / "text" / notice_no / safe_name(name)))
    try:
        with open(path, "rb") as fh:
            return fh.read().decode("utf-8", errors="replace")
    except OSError:
        return None


def spec_doc_rows(specs: Path, notice_no: str, files: list, spec_urls: str | None, count: Counter,
                  problems: list[str]) -> list[tuple]:
    entries = []
    for f in files:
        if isinstance(f, dict) and isinstance(f.get("name"), str):
            entries.append((f, f["name"], _status(f.get("status"))))
        else:
            count["files_bad"] += 1
            problems.append(f"공고 {notice_no} 에 이름 없는 첨부가 있습니다")
    # 글을 가질 수 있는 기록은 chars>0 인 ok 뿐이다(글자가 0 이면 남아 있는 옛 글 파일을 붙이지 않는다).
    # 안전한 이름이 겹치면(Windows 는 대소문자도 같다) 글 파일은 마지막으로 쓴 하나만 남는다: 그 파일만 글을 갖고 앞 파일은 missing
    keys = [safe_name(name).casefold() for _, name, _ in entries]
    owner: dict[str, int] = {}
    for i, ((f, _, status), key) in enumerate(zip(entries, keys, strict=True)):
        if status == "ok" and _int(f.get("chars")) > 0:
            owner[key] = i
    try:
        urls = json.loads(spec_urls or "[]")
    except (TypeError, ValueError):
        urls = []
    urls = urls if isinstance(urls, list) else []
    out = []
    for i, ((f, name, status), key) in enumerate(zip(entries, keys, strict=True)):
        text = None
        if status == "ok" and _int(f.get("chars")) <= 0:
            status = "empty"  # 글자 수 0 — 글 파일을 찾지 않는다
        elif owner.get(key) == i:
            text = read_text(specs, notice_no, name)
            if text is not None and not text.strip():
                text, status = None, "empty"
            elif text is None:
                status = "missing"
        elif status == "ok":
            status = "missing"
            count["name_collisions"] += 1
        seq_match = re.match(r"(\d+)_", name)
        seq = int(seq_match.group(1)) if seq_match else None
        url = urls[seq] if seq is not None and seq < len(urls) and isinstance(urls[seq], str) else None
        outer = name.partition("::")[0]
        ext = f.get("ext") if isinstance(f.get("ext"), str) else os.path.splitext(name)[1].lower()
        if text is not None:
            raw, text = text, redact(text)
            count["redacted_docs"] += text != raw
        chars = len(text) if text is not None else _int(f.get("chars"))
        out.append((notice_no, seq, name, ext, role_of(name), status, chars, url, f"{notice_no}/{outer}",
                    zlib.compress(text.encode("utf-8")) if text is not None else None))
    return out


# ---------------------------------------------------------------- 쓰기
_LEDGER_DDL = """
create table meta(key text primary key, value text);
create table trades(id integer primary key,basis text,model text,model_key text,maker text,item text,item_code text,kind text,date text,institution text,contract_no text,notice_no text,title text,quantity real,unit text,unit_price real,price_note text,total_amount real,supplier text,contract_type text,key_specs text);
create table notices(notice_no text primary key,title text,institution text,item text,item_code text,posted text,url text,spec_urls text,budget integer,award_amount integer,winner text,participants integer,award_date text);
create table bidders(notice_no text,rank integer,company text,amount integer,rate real,remark text,lot text);
create table spec_docs(id integer primary key,notice_no text,seq integer,name text,ext text,role text,status text,chars integer,url text,local_path text,text blob);
create table spec_readings(notice_no text,contract_no text,item text,maker text,series text,key_specs text,evidence text);
"""
_LEDGER_INDEXES = """
create index trades_model_key on trades(model_key);
create index trades_notice_no on trades(notice_no);
create index bidders_notice_no on bidders(notice_no);
create index spec_docs_notice_no on spec_docs(notice_no);
"""
_APP_DDL = """
create table meta(key text primary key,value text);
create table trades(id integer primary key,basis text,model text,model_key text,maker text,item text,item_code text,kind text,date text,institution text,contract_no text,notice_no text,title text,quantity real,unit text,unit_price real,price_note text,total_amount real,supplier text,contract_type text,key_specs text);
create table notices(notice_no text primary key,title text,posted text,url text,spec_urls text,budget integer,award_amount integer,winner text,participants integer,award_date text);
create table bidders(notice_no text,rank integer,company text,amount integer,rate real,remark text,lot text);
create table spec_docs(notice_no text,seq integer,name text,status text,chars integer,url text,text blob);
"""
_LINKED = "SELECT DISTINCT notice_no FROM trades WHERE notice_no IS NOT NULL"


def _one(db: sqlite3.Connection, sql: str) -> int:
    return db.execute(sql).fetchone()[0]


def _fast(db: sqlite3.Connection) -> None:  # 임시 파일이라 깨지면 버린다
    db.execute("PRAGMA journal_mode = OFF")
    db.execute("PRAGMA synchronous = OFF")


def read_readings(work: Path) -> list[tuple]:
    """fam_in.json 에서 key_specs 가 있는 줄(AI 가 전에 읽은 추정 자료). 규격서에서 따온 글이라 같이 가린다."""
    dump = lambda v: redact(json.dumps(v, ensure_ascii=False))  # noqa: E731
    return [(
        r.get("notice"), r.get("contract_no"), r.get("item"), r.get("maker"), r.get("series"),
        dump(r["key_specs"]), dump(r.get("evidence")) if r.get("evidence") else None,
    ) for r in _json(work / "fam_in.json") if r.get("key_specs")]


def write_ledger(path: Path, specs: Path, work: Path, award_history: Path) -> dict[str, Any]:
    with closing(sqlite3.connect(path)) as db:  # 중간에 죽어도 파일을 놓아 임시 파일을 지울 수 있게
        return _fill_ledger(db, specs, work, award_history)


def _fill_ledger(db: sqlite3.Connection, specs: Path, work: Path, award_history: Path) -> dict[str, Any]:
    """통합 DB 를 쓴다. 입력은 하나씩 읽고 놓아 준다: 거래·공고·참여업체는 줄 단위, 글은 공고 단위."""
    problems: list[str] = []
    kinds = read_kinds(specs)
    trades, count = read_trades(work, kinds)
    notices, as_of = read_notices(award_history)
    readings = read_readings(work)
    spec_urls = {row[0]: row[7] for row in notices}
    expected = {"trades": len(trades), "notices": len(notices), "spec_readings": len(readings)}
    _fast(db)
    db.executescript(_LEDGER_DDL)
    db.executemany(f"insert into trades({TRADE_COLUMNS}) values({','.join('?' * 20)})", trades)
    db.executemany(f"insert into notices values({','.join('?' * 13)})", notices)
    db.executemany("insert into spec_readings values(?,?,?,?,?,?,?)", readings)
    del trades, notices, readings

    seen: dict[str, int] = {}  # 공고번호 -> 저장한 줄 수 (같은 공고가 또 나오면 뒤 줄이 이긴다)
    for item in iter_jsonl(specs / "bidders.jsonl", problems, count, "bidder_lines_bad"):
        try:
            notice_no, bids = item["n"], item["b"]
            if not isinstance(notice_no, str) or not isinstance(bids, list):
                raise TypeError
            rows = bidder_rows(notice_no, bids)
        except (KeyError, TypeError):
            problems.append("bidders.jsonl 에 공고번호(n)나 목록(b)이 없는 줄이 있습니다")
            continue
        if notice_no in seen:
            db.execute("delete from bidders where notice_no = ?", (notice_no,))
            count["bidder_lines_duplicate"] += 1
        seen[notice_no] = len(rows)
        db.executemany("insert into bidders values(?,?,?,?,?,?,?)", rows)
    expected["bidders"] = sum(seen.values())
    count["bidder_notices_in"] = len(seen)
    # 앱 자료의 bidder_notices: 거래와 이어진 공고 중 bidders.jsonl 에 줄이 있던 공고 수(빈 목록 줄도 센다. 옛 build5.py 와 같다)
    linked_with_line = sum(1 for (n,) in db.execute(_LINKED) if n in seen)
    del seen
    db.commit()

    logs = read_logs(specs, problems, count)
    expected["spec_docs"] = 0
    for i, notice_no in enumerate(sorted(logs)):
        rows = spec_doc_rows(specs, notice_no, logs[notice_no], spec_urls.get(notice_no), count, problems)
        expected["spec_docs"] += len(rows)
        db.executemany(
            "insert into spec_docs(notice_no,seq,name,ext,role,status,chars,url,local_path,text) values(?,?,?,?,?,?,?,?,?,?)", rows)
        logs[notice_no] = None  # 쓴 공고는 놓아 준다
        if i % 500 == 499:
            db.commit()
    db.commit()
    db.executescript(_LEDGER_INDEXES)  # 색인은 다 넣은 뒤에 만든다

    if (check := db.execute("PRAGMA integrity_check").fetchone()[0]) != "ok":
        problems.append(f"integrity_check: {check}")
    for table, want in expected.items():
        got = _one(db, f"select count(*) from {table}")
        if got != want:
            problems.append(f"{table}: 입력에서 기대한 {want}줄과 저장한 {got}줄이 다릅니다")
    remaining, loose = pii_scan(db)
    if remaining:
        problems.append(f"규격서 글에 가리지 못한 개인정보 {remaining}건")
    orphans = {
        "orphan_trade_notices": "select count(distinct notice_no) from trades where notice_no is not null and notice_no not in (select notice_no from notices)",
        "orphan_bidder_notices": "select count(distinct notice_no) from bidders where notice_no not in (select notice_no from notices)",
        "orphan_spec_doc_notices": "select count(distinct notice_no) from spec_docs where notice_no not in (select notice_no from notices)",
        "orphan_spec_reading_notices": "select count(distinct notice_no) from spec_readings where notice_no is not null and notice_no not in (select notice_no from notices)",
        "trades_without_notice": "select count(*) from trades where notice_no is null",
        "spec_docs_missing": "select count(*) from spec_docs where status = 'missing'",
        "app_trades": "select count(*) from trades",
        "app_notices": f"select count(*) from notices where notice_no in ({_LINKED})",
        "app_bidders": f"select count(*) from bidders where notice_no in ({_LINKED})",
        "app_spec_docs": f"select count(*) from spec_docs where role = '규격서' and notice_no in ({_LINKED})",
    }
    checks = {key: _one(db, sql) for key, sql in orphans.items()}
    checks["app_bidder_notices"] = linked_with_line
    meta = {
        "schema": SCHEMA, "data_as_of": as_of, "spec_readings_note": "AI 추정", "integrity_check": check,
        **{table: _one(db, f"select count(*) from {table}") for table in expected},
        **dict(sorted(count.items())), "pii_remaining": remaining,
        "pii_suspect_phones": loose[0], "pii_suspect_emails": loose[1], "pii_suspect_ids": loose[2], **checks,
    }
    db.executemany("insert into meta values(?,?)", [(k, str(v)) for k, v in meta.items()])
    db.commit()
    if len(problems) > 10:  # 같은 종류가 수만 줄일 수 있어 앞 10개만 보여 준다
        problems[10:] = [f"…외 {len(problems) - 10}건"]
    return {"meta": meta, "problems": problems}


def pii_scan(db: sqlite3.Connection) -> tuple[int, tuple[int, int, int]]:
    """같은 가림 함수로 다시 훑어 한 번 더 가릴 것이 남은 글의 수(실패 사유), 느슨한 모양으로 의심되는 (전화, 이메일, 13자리) 수(실패 아님)."""
    left = 0
    loose = [0, 0, 0]
    for (blob,) in db.execute("select text from spec_docs where text is not null"):
        text = zlib.decompress(blob).decode("utf-8")
        left += redact(text) != text
        loose = [a + b for a, b in zip(loose, suspects(text), strict=True)]
    for row in db.execute("select key_specs, evidence from spec_readings"):
        for value in row:
            if value:
                left += redact(value) != value
                loose = [a + b for a, b in zip(loose, suspects(value), strict=True)]
    return left, (loose[0], loose[1], loose[2])


def write_app(path: Path, ledger: Path) -> dict[str, Any]:
    with closing(sqlite3.connect(path.resolve().as_uri(), uri=True)) as db:
        return _fill_app(db, ledger)


def _fill_app(db: sqlite3.Connection, ledger: Path) -> dict[str, Any]:
    """앱 자료(model-trace-sqlite-v1): 통합 DB 에서만 뽑는다. 거래와 이어진 공고만, 규격서 글은 한 파일 20만 자까지."""
    _fast(db)
    db.executescript(_APP_DDL)
    db.execute("attach database ? as led", (ledger.resolve().as_uri() + "?mode=ro",))
    db.execute(f"insert into trades select id,{TRADE_COLUMNS} from led.trades order by id")
    db.execute(
        "insert into notices select notice_no,title,posted,url,spec_urls,budget,award_amount,winner,participants,award_date "
        "from led.notices where notice_no in (select notice_no from led.trades where notice_no is not null) order by notice_no")
    db.execute(
        "insert into bidders select notice_no,rank,company,amount,rate,remark,lot from led.bidders "
        "where notice_no in (select notice_no from led.trades where notice_no is not null) order by rowid")
    cursor = db.execute(
        "select notice_no,seq,name,status,chars,url,text from led.spec_docs where role = '규격서' "
        "and notice_no in (select notice_no from led.trades where notice_no is not null) order by id")
    batch = []
    for notice_no, seq, name, status, chars, url, blob in cursor:
        if blob is not None and (chars or 0) > APP_TEXT_LIMIT:
            text = zlib.decompress(blob).decode("utf-8")
            if len(text) > APP_TEXT_LIMIT:
                blob = zlib.compress((text[:APP_TEXT_LIMIT] + TRUNCATED).encode("utf-8"))
        batch.append((notice_no, seq, name, status, chars, url, blob))
        if len(batch) >= 500:
            db.executemany("insert into spec_docs values(?,?,?,?,?,?,?)", batch)
            batch.clear()
    db.executemany("insert into spec_docs values(?,?,?,?,?,?,?)", batch)
    db.execute("create index trades_model_key on trades(model_key)")
    db.execute("create index bidders_notice_no on bidders(notice_no)")
    db.execute("create index spec_docs_notice_no on spec_docs(notice_no)")
    counts = {t: _one(db, f"select count(*) from {t}") for t in ("trades", "notices", "bidders", "spec_docs")}
    bidder_notices = int(db.execute("select value from led.meta where key='app_bidder_notices'").fetchone()[0])
    db.executemany("insert into meta values(?,?)", [
        ("schema", trace.SCHEMA), ("data_as_of", db.execute("select value from led.meta where key='data_as_of'").fetchone()[0]),
        ("rows", str(counts["trades"])), ("bidder_notices", str(bidder_notices))])
    db.commit()
    check = db.execute("PRAGMA integrity_check").fetchone()[0]
    return {**counts, "bidder_notices": bidder_notices, "integrity_check": check}


# ---------------------------------------------------------------- 점검·올리기·명령
def verify_app(app: dict[str, Any], meta: dict[str, Any]) -> list[str]:
    problems = [] if app["integrity_check"] == "ok" else [f"앱 자료 integrity_check: {app['integrity_check']}"]
    for key, table in (("app_trades", "trades"), ("app_notices", "notices"), ("app_bidders", "bidders"),
                       ("app_spec_docs", "spec_docs")):
        if app[table] != meta[key]:
            problems.append(f"앱 자료 {table} {app[table]}줄이 통합 DB 에서 뽑아야 할 {meta[key]}줄과 다릅니다")
    if app["bidder_notices"] != meta["app_bidder_notices"]:
        problems.append("앱 자료 bidder_notices 가 통합 DB 와 다릅니다")
    return problems


def _open_stores(prefix: str, schema: str):
    from purchase_price.config import get_settings
    from purchase_price.storage.r2_serving_index import R2ServingIndexStore
    from purchase_price.storage.r2_state import R2OperationalStateStore

    settings = get_settings()
    return R2ServingIndexStore.from_settings(settings, prefix=prefix, schema=schema), R2OperationalStateStore.from_settings(settings)


def publish_file(path: Path, *, prefix: str, schema: str, state_name: str, rows: int, as_of: str) -> str:
    """기존 올리기 코드(내용이 같으면 그대로, 다르면 새 키로 올린 뒤 포인터만 바꾼다). 지우지 않는다."""
    from purchase_price.scripts.collect_equipment_radar import publish

    store, state = _open_stores(prefix, schema)
    return publish(store, state, path, rows=rows, end=date.fromisoformat(as_of[:10]),
                   current=state.read_json(state_name), state_name=state_name)


def _same(a: Path, b: Path) -> bool:
    if os.path.normcase(a.resolve()) == os.path.normcase(b.resolve()):
        return True
    return a.exists() and b.exists() and os.path.samefile(a, b)


def _inputs(args: argparse.Namespace) -> list[Path]:
    specs, work = args.specs_dir, args.work_dir
    return [args.award_history, specs / "bidders.jsonl", specs / "kinds" / "final.txt", *specs.glob("extract_log*.jsonl"),
            *(work / n for n in ("final_lines.json", "freelink.json", "fam_in.json"))]


def _swap(pairs: list[tuple[Path, Path]]) -> None:
    """tmp -> 결과 파일로 바꾼다. 하나라도 실패하면 이미 바꾼 것을 되돌려 두 결과 파일이 늘 짝이 맞게 한다."""
    done: list[tuple[Path, Path | None]] = []
    try:
        for tmp, final in pairs:
            old = final.with_name(final.name + ".previous") if final.exists() else None
            if old:
                old.unlink(missing_ok=True)
                os.replace(final, old)
            done.append((final, old))
            os.replace(tmp, final)
    except OSError:
        for final, old in reversed(done):
            if old:
                os.replace(old, final)
            else:
                final.unlink(missing_ok=True)
        raise
    for _, old in done:
        if old:
            old.unlink(missing_ok=True)


def run(args: argparse.Namespace) -> int:
    output, app_output = args.output.resolve(), args.app_output.resolve()
    tmp = {path: path.with_name(path.name + ".building") for path in (output, app_output)}
    prev = {path: path.with_name(path.name + ".previous") for path in (output, app_output)}
    # 결과 두 파일과 각자의 임시·되돌림 경로 여섯 개가 하나라도 같으면(대소문자 무시) 서로 덮어쓰므로 아무것도 바꾸기 전에 거절한다
    six = [output, app_output, *tmp.values(), *prev.values()]
    if len({str(path).casefold() for path in six}) < len(six):
        raise SystemExit("--output·--app-output 과 각자의 .building·.previous 경로(여섯 개)가 서로 겹칩니다. 다른 이름을 쓰세요.")
    for flag, path in (("--specs-dir", args.specs_dir), ("--work-dir", args.work_dir)):
        if not path.is_dir():
            raise SystemExit(f"{flag} 폴더가 없습니다: {path}")
    if not args.award_history.is_file():
        raise SystemExit(f"--award-history 파일이 없습니다: {args.award_history}")
    # 결과·임시·되돌림 파일이 입력 파일(또는 규격서 글 폴더 안)과 겹치면 입력을 덮어쓰거나 지우게 되므로 시작 전에 거절한다
    text_dir = (args.specs_dir / "text").resolve()
    for path in (output, app_output):
        for target in (path, tmp[path], prev[path]):
            if any(_same(target, src) for src in _inputs(args)) or text_dir in target.parents:
                raise SystemExit(f"출력 경로가 입력 파일과 겹칩니다: {target}")
    for path in (output, app_output):
        path.parent.mkdir(parents=True, exist_ok=True)
    for path in tmp.values():
        path.unlink(missing_ok=True)
    try:
        built = write_ledger(tmp[output], args.specs_dir, args.work_dir, args.award_history)
        meta, problems = built["meta"], built["problems"]
        if not problems:
            problems += verify_app(write_app(tmp[app_output], tmp[output]), meta)
        print(json.dumps({"meta": meta, "problems": problems}, ensure_ascii=False, indent=2))
        if problems:
            print("점검에 실패해 결과 파일을 바꾸지 않았습니다.", file=sys.stderr)
            return 1
        try:
            _swap([(tmp[output], output), (tmp[app_output], app_output)])
        except OSError as exc:
            print(f"결과 파일을 바꾸지 못해 이전 결과로 되돌렸습니다: {exc}", file=sys.stderr)
            return 1
    finally:
        for path in tmp.values():
            path.unlink(missing_ok=True)
    if args.publish_ledger:
        print("통합 DB 올림:", publish_file(output, prefix=LEDGER_PREFIX, schema=SCHEMA, state_name=LEDGER_STATE,
                                         rows=int(meta["trades"]), as_of=meta["data_as_of"]))
    if args.publish_app:
        print("앱 자료 올림:", publish_file(app_output, prefix=trace.PREFIX, schema=trace.SCHEMA, state_name=trace.STATE_NAME,
                                         rows=int(meta["trades"]), as_of=meta["data_as_of"]))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for flag, help_ in (("--specs-dir", "bidders.jsonl, extract_log*.jsonl, text/, kinds/final.txt 가 있는 폴더"),
                        ("--work-dir", "final_lines.json, freelink.json, fam_in.json 이 있는 폴더"),
                        ("--award-history", "award-history SQLite 파일"),
                        ("--output", "만들 통합 DB"), ("--app-output", "만들 앱 자료")):
        parser.add_argument(flag, type=Path, required=True, help=help_)
    parser.add_argument("--publish-ledger", action="store_true", help="통합 DB 를 R2 에 올린다(기본은 올리지 않음)")
    parser.add_argument("--publish-app", action="store_true", help="앱 자료를 R2 에 올린다(기본은 올리지 않음)")
    return run(parser.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
