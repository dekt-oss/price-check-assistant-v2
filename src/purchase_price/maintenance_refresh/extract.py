"""Text of one untrusted attachment (extract2.py) or rows of one ALIO sheet file (read_alio_contracts.py).

Runs as its own process per file: `python -I extract.py text|alio <file> <name> <output>`.
Parses only, never executes. Standalone on purpose (no package import under -I).
"""

import io
import json
import os
import re
import struct
import sys
import warnings
import zipfile
import zlib
from datetime import datetime
from pathlib import Path

MEMORY = 1536 << 20


def hwp5(data):
    import olefile
    ole = olefile.OleFileIO(io.BytesIO(data))
    hdr = ole.openstream("FileHeader").read()
    comp = hdr[36] & 1
    if hdr[36] & 4:
        return "[HWP distribution doc - encrypted body]"
    out = []
    secs = sorted([s for s in ole.listdir() if s[0] == "BodyText"],
                  key=lambda s: int(re.sub(r"\D", "", s[1]) or 0))
    for s in secs:
        raw = ole.openstream(s).read()
        if comp:
            raw = zlib.decompress(raw, -15)
        i = 0
        while i + 4 <= len(raw):
            h = struct.unpack_from("<I", raw, i)[0]
            tag = h & 0x3FF
            size = h >> 20
            i += 4
            if size == 0xFFF:
                size = struct.unpack_from("<I", raw, i)[0]
                i += 4
            if tag == 67:
                rec = raw[i:i + size]
                j = 0
                buf = []
                while j + 2 <= len(rec):
                    ch = struct.unpack_from("<H", rec, j)[0]
                    # 8-wchar controls
                    if ch in (1, 2, 3, 11, 12, 14, 15, 16, 17, 18, 21, 22, 23) or 4 <= ch <= 8:
                        j += 16
                        continue
                    if ch == 9:
                        buf.append("\t")
                        j += 16
                        continue
                    if ch in (10, 13):
                        buf.append("\n")
                    elif ch >= 32:
                        buf.append(chr(ch))
                    j += 2
                out.append("".join(buf))
            i += size
    return "\n".join(out)


def hwpx(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    out = []
    for n in sorted(x for x in z.namelist() if re.match(r"Contents/section\d+\.xml", x)):
        x = z.read(n).decode("utf-8", "ignore")
        x = re.sub(r"</hp:p>", "\n", x)
        x = re.sub(r"</hp:tc>", "\t", x)
        out.append(re.sub(r"<[^>]+>", "", x))
    return "\n".join(out)


def pdf(data):
    import pdfplumber
    with pdfplumber.open(io.BytesIO(data)) as p:
        out = []
        for pg in p.pages:
            out.append(pg.extract_text() or "")
            pg.close()  # drop the page cache
        return "\n".join(out)


def xlsx(data):
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    out = []
    for ws in wb:
        out.append(f"## sheet {ws.title}")
        rows = {}  # only cells that exist: some sheets claim a million empty rows
        for (r, _), cell in sorted(getattr(ws, "_cells", {}).items()):
            if cell.value is not None:
                rows.setdefault(r, []).append(str(cell.value))
        out += [" | ".join(v) for v in rows.values()]
    return "\n".join(out)


def xls(data):
    import xlrd
    wb = xlrd.open_workbook(file_contents=data, logfile=io.StringIO())
    out = []
    for ws in wb.sheets():
        out.append(f"## sheet {ws.name}")
        for i in range(ws.nrows):
            v = [str(int(c)) if isinstance(c, float) and c.is_integer() else str(c)
                 for c in ws.row_values(i) if c != ""]
            if v:
                out.append(" | ".join(v))
    return "\n".join(out)


def pptx(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    out = []
    names = [x for x in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", x)]
    for n in sorted(names, key=lambda x: int(re.sub(r"\D", "", x))):
        x = z.read(n).decode("utf-8", "ignore")
        out.append(re.sub(r"<[^>]+>", "", re.sub(r"</a:p>", "\n", x)))
    return "\n".join(out)


def docx(data):
    x = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode("utf-8", "ignore")
    return re.sub(r"<[^>]+>", "", re.sub(r"</w:p>", "\n", x))


def doc(data):  # shortcut: crude UTF-16 run scan of WordDocument, upgrade if a .doc is ever the spec
    import olefile
    raw = olefile.OleFileIO(io.BytesIO(data)).openstream("WordDocument").read()
    s = raw.decode("utf-16le", "ignore")
    return "\n".join(r for r in re.findall(r"[가-힣A-Za-z0-9 ,.()<>\[\]~%:/\-\r\t·]{6,}", s)
                     if re.search(r"[가-힣]", r))


def any_(name, data, depth=0):
    ext = os.path.splitext(name)[1].lower()
    res = []
    try:
        if ext == ".zip" and depth < 2:
            z = zipfile.ZipFile(io.BytesIO(data))
            for zi in z.infolist():
                if zi.is_dir() or zi.file_size > 50_000_000:
                    continue
                try:
                    nm = zi.filename.encode("cp437").decode("cp949")
                except Exception:
                    nm = zi.filename
                res += any_(name + "::" + nm, z.read(zi), depth + 1)
            return res
        f = {".hwp": hwp5, ".hwpx": hwpx, ".pdf": pdf, ".xlsx": xlsx, ".xls": xls, ".pptx": pptx,
             ".docx": docx, ".doc": doc}.get(ext)
        if not f:
            return [(name, ext, len(data), None, "unsupported")]
        t = f(data)
        return [(name, ext, len(data), t, "ok" if len(t.strip()) > 100 else "empty")]
    except MemoryError:
        raise
    except Exception as e:
        return [(name, ext, len(data), None, "err " + repr(e)[:120])]


def text_of(name, data) -> str:
    text = "\n".join(f"[{n}]\n{x or s}" for n, _, _, x, s in any_(name, data))
    return text.encode("utf-8", "ignore").decode("utf-8")


# ── ALIO 수의계약 sheets ──
HEAD = dict(name=("계약명", "계약건명", "계약품명", "건명", "사업명"), date=("계약일자", "계약일", "계약체결일"),
            amt=("계약금액", "금액"),
            sup=("거래처명", "상호명", "상호", "업체명", "거래처", "계약상대자", "계약상대방", "업체"), why=("근거", "사유"),
            content=("계약내용",), estimate=("예정가격", "예가"), dept=("수요부서", "사업담당부서"))
# 대표자·담당자·사업자등록번호 칸은 읽지 않는다.


def sheets(path):
    if path.suffix == ".xls":
        import xlrd
        book = xlrd.open_workbook(path, logfile=io.StringIO())
        for s in book.sheets():
            yield s.name, ([xlrd.xldate_as_datetime(c.value, book.datemode) if c.ctype == 3
                            else c.value for c in s.row(i)] for i in range(s.nrows))
    else:
        import openpyxl
        for s in openpyxl.load_workbook(path, data_only=True):
            yield s.title, s.iter_rows(values_only=True)


def day(v):
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, float) and 40000 < v < 50000:  # 엑셀 날짜 번호
        return datetime.fromordinal(datetime(1899, 12, 30).toordinal() + int(v)).date().isoformat()
    return re.sub(r"\.0$", "", str(v or ""))[:10]


def period_cols(c):
    """{start, end, whole} 계약기간 칸 번호. 두 줄 머리글이면 둘째 줄에서 start·end 가 온다."""
    def find(p, skip=None):
        return next((i for i, x in enumerate(c)
                     if re.search(p, x) and not (skip and re.search(skip, x))), None)

    return dict(start=find(r"^(계약)?(기간\()?(시작|개시|초일)(일)?\)?$"),
                end=find(r"^(계약)?(기간\()?(종료|만료)(일)?\)?$"),
                whole=find("계약기간", "초일|시작|종료일"))


def moment(v):
    return day(v) if isinstance(v, (datetime, float)) else str(v or "").strip()[:40]


def price(v):
    """예정가격: 숫자이고 10만 이상일 때만."""
    text = re.sub(r"[\s,₩￦원]", "", str(v if v is not None else ""))
    n = int(float(text)) if re.fullmatch(r"\d+(\.\d+)?", text) else 0
    return n if n >= 100_000 else None


def alio_rows(path, org, file):
    warnings.filterwarnings("ignore")
    out = []
    for title, rows in sheets(path):
        found = None
        for r in rows:
            c = [re.sub(r"\s+", "", str(x)) if x not in (None, "") else "" for x in r]
            if found:  # 두 줄 머리글의 둘째 줄: 시작·종료, 예정가격
                sub = period_cols(c)
                if sub["start"] is not None and sub["end"] is not None:
                    found.update(start=sub["start"], end=sub["end"])
                if found["estimate"] is None and "예정가격" in c:
                    found["estimate"] = c.index("예정가격")
            if (any(x in ("계약종료", "거래처", "업체명", "상호명", "상호") for x in c) and found
                    and not any("계약금액" in x for x in c)):
                # 두 줄 머리글의 둘째 줄: 업체 칸만 고친다
                found["sup"] = next((i for h in ("거래처", "업체명", "상호명", "상호")
                                     for i, x in enumerate(c) if x == h), found["sup"])
                continue
            if found is None or sum(any(h in x for x in c)
                                    for h in ("계약명", "계약금액", "계약일", "근거")) >= 3:
                t = {k: next((i for h in hs for i, x in enumerate(c)
                              if h in x and not (k == "amt" and "예정" in x)), None)
                     for k, hs in HEAD.items()}
                if t["amt"] is not None and t["date"] is not None:
                    if t["name"] is None:
                        t["name"] = 0  # 국립암센터 2024: 첫 칸 머리글이 비어 있다
                    found = {**t, **period_cols(c)}
                continue

            def g(k, row=r, cols=found):
                return row[cols[k]] if cols[k] is not None and cols[k] < len(row) else None

            a = re.sub(r"[^0-9]", "", str(g("amt") or "").split(".")[0])
            if not g("name") or not a or "사택" in title:
                continue
            period = (" ~ ".join(filter(None, (moment(g("start")), moment(g("end")))))
                      if found["start"] is not None and found["end"] is not None
                      else moment(g("whole")))
            out.append(dict(
                org=org, file=file, name=str(g("name")).strip(), date=day(g("date")), amt=int(a),
                sup=str(g("sup") or "").strip(), why=str(g("why") or "").strip()[:200],
                content=str(g("content") or "").strip()[:200], period=period,
                estimate=price(g("estimate")), dept=str(g("dept") or "").strip()[:40]))
    return out


def main(mode, source, name, output):
    if sys.platform.startswith("linux"):
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    if mode == "text":
        result = text_of(name, Path(source).read_bytes())
    else:  # name is the organisation, the file key is the file's own name
        result = alio_rows(Path(source), name, Path(source).name)
    Path(output).write_text(json.dumps(result, ensure_ascii=False), "utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
