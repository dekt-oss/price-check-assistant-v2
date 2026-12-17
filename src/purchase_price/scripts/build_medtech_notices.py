"""고시 PDF 를 읽어 ``data/medtech/notices.json`` 을 만든다 (매달 한 번, 사람이 실행).

    python -m purchase_price.scripts.build_medtech_notices \\
        --data-as-of 2026-12-17 \\
        --track innovative_tech --pdf a.pdf --notice-no 제2026-256호 \\
        --effective-date 2026-12-14 --source-url https://... \\
        --track deferred --pdf b.pdf --notice-no 제2026-257호 \\
        --effective-date 2026-12-14 --source-url https://...

``--track --pdf --notice-no --effective-date --source-url`` 는 고시마다 한 벌씩 같은 순서로 되풀이한다.
혁신의료기술 별표에는 고시번호가 없으므로 번호와 시행일은 사람이 넣는다. 파서가 정확히 읽지
못하면 ``NoticeParseError`` 로 멈추고 기존 파일은 그대로 둔다. 네트워크는 쓰지 않는다.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from purchase_price.services.medtech import (
    DEFAULT_DATA_DIR,
    TRACK_LABELS,
    NoticeItem,
    NoticeParseError,
    NoticeProduct,
    Track,
    item_from_json,
    item_to_json,
)

_PAGE_MARK = re.compile(r"^\s*-\s*\d+\s*-\s*$")
_ITEM_START = re.compile(r"^(\d{1,3})\.\s+(\S.*)$")
_DELETED = re.compile(r"^(\d{1,3})\.\s*삭제\s*<")
_LABEL = re.compile(r"^\s*([가-하])\.\s*(\S.*)?$")
_BULLET = re.compile(r"^\s*(○|※|\*|-\s)")
_DATE = re.compile(r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일")
_PERMIT = re.compile(r"\(\s*((?:체외\s*)?)((?:D\s*)?)([가-힣]{2})\s*(\d{2})\s*-\s*(\d+)\s*호")
_PERMIT_ANY = re.compile(r"[가-힣]{2}\s*(\d{2})\s*-\s*(\d+)\s*호")  # 괄호 밖·뒤의 번호까지 센다
_MORE_THAN_ONE = re.compile(r"외\s*\d+\s*건")
_HEADER_NOTICE = re.compile(r"개정[^\n]*고시\s*제\s*(\d{4})\s*-\s*(\d+)\s*호")
_ASCII_WORD = re.compile(r"[0-9A-Za-z™®]")
_HANGUL = re.compile(r"[가-힣]")

# 칸 이름(가, 나, ... 순서). 「라.」 는 사용방법·검사방법·시술방법이 모두 있다
_COMMON = (r"기술명", r"사용목적", r"사용대상", r"(?:사용|검사|시술)\s*방법")
_LABELS: dict[str, tuple[str, ...]] = {
    "innovative_tech": (*_COMMON, r"사용기간", r"실시기관", r"실시의사", r"참고사항"),
    "deferred": (
        *_COMMON,
        r"평가\s*유예\s*대상\s*의료기기\s*목록",
        r"평가\s*유예\s*기간",
        r"실시기관",
        r"참고사항",
    ),
}
_FIELDS = {  # 칸 번호(위 순서의 0부터) → 내용
    "innovative_tech": {"purpose": 1, "target": 2, "method": 3, "period": 4, "institution": 5,
                        "remarks": 7},
    "deferred": {"purpose": 1, "target": 2, "method": 3, "period": 5, "institution": 6,
                 "remarks": 7, "products": 4},
}
_ID_PREFIX = {"innovative_tech": "inno", "deferred": "defer"}


def extract_pdf_text(path: Path) -> str:
    """pypdfium2 로 쪽마다 get_text_bounded() 를 읽어 잇고 \\r 을 지운다.

    pdftotext 는 시제품에서 3건의 기간을 놓쳤다(계획서 5장).
    """
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(path))
    try:
        pages = []
        for page in pdf:
            textpage = page.get_textpage()
            pages.append(textpage.get_text_bounded())
            textpage.close()
            page.close()
    finally:
        pdf.close()
    return "\n".join(pages).replace("\r", "")


# ---------------------------------------------------------------- 글자 잇기


def _join(prev: str, nxt: str) -> str:
    """줄바꿈을 정리한다. 줄 끝 공백은 낱말 경계, 없으면 낱말 한가운데로 본다.

    예외: 쉼표·마침표 뒤, 영문 낱말 사이는 공백이 사라진 낱말 경계다.
    """
    left, right = prev.rstrip(), nxt.lstrip()
    if not left or not right:
        return left + right
    spaced = prev != left or nxt != right
    ascii_gap = bool(_ASCII_WORD.match(left[-1]) and _ASCII_WORD.match(right[0]))
    return left + (" " if spaced or left[-1] in ",.;:" or ascii_gap else "") + right


def _paragraphs(lines: Sequence[str]) -> list[str]:
    out: list[str] = []
    for line in lines:
        if not line.strip():
            continue
        if not out or _BULLET.match(line):
            out.append(line)  # 줄 끝 공백이 낱말 경계의 단서라 잇기 전에는 자르지 않는다
        else:
            out[-1] = _join(out[-1], line)
    return [p.strip() for p in out]


def _text(lines: Sequence[str]) -> str:
    return "\n".join(re.sub(r"^○\s*", "", p) for p in _paragraphs(lines))


def _gaps(lines: Sequence[str]) -> tuple[str, list[str | None]]:
    """공백을 뺀 글자와, 글자마다 뒤의 틈(' ' 공백, '' 붙음, None 줄바꿈이라 모름)."""
    chars: list[str] = []
    gaps: list[str | None] = []
    for number, line in enumerate(lines):
        for ch in line:
            if ch.isspace():
                if gaps:
                    gaps[-1] = " "
            else:
                chars.append(ch)
                gaps.append("")
        if number < len(lines) - 1 and gaps and gaps[-1] == "":
            gaps[-1] = None
    return "".join(chars), gaps


def _merge_title(
    primary: Sequence[str], other: Sequence[str]
) -> tuple[str, list[str], str]:
    """한글명(primary)을 줄바꿈 위치가 다른 제목 줄(other)로 보강해 기술명을 정한다.

    돌려주는 값: (기술명, 확신하지 못한 줄바꿈 자리들, 제목 줄과 다른 경우의 메모).
    """
    chars, gaps = _gaps(primary)
    o_chars, o_gaps = _gaps(other)
    note = ""
    if o_chars != chars:
        note = f"제목 줄과 「○ 한글명」이 다름: 제목 줄={''.join(map(str.strip, other))!r}"
        o_gaps = [None] * len(gaps)
    unsure: list[str] = []
    out = []
    for i, ch in enumerate(chars):
        out.append(ch)
        if i == len(chars) - 1:
            break
        pair = (gaps[i], o_gaps[i])  # 두 줄바꿈이 다르므로 한쪽에서 안 보이는 틈이 다른 쪽에 보인다
        gap = " " if " " in pair else ("" if "" in pair else None)
        if gap is None:
            nxt = chars[i + 1]
            gap = " " if ch in ",.;:" or (_ASCII_WORD.match(ch) and _ASCII_WORD.match(nxt)) else ""
            unsure.append(f"{''.join(chars[max(0, i - 4):i + 1])}|{''.join(chars[i + 1:i + 5])}")
        out.append(gap)
    return "".join(out), unsure, note


# ---------------------------------------------------------------- 제품 줄


def _closing_index(text: str, open_index: int) -> int:
    depth = 0
    for i in range(open_index, len(text)):
        depth += (text[i] == "(") - (text[i] == ")")
        if depth == 0:
            return i
    return -1


def _split_top_level(text: str) -> list[str] | None:
    """괄호 밖의 쉼표로 나눈다. 괄호가 안 맞으면 None."""
    parts, depth, current = [], 0, []
    for ch in text:
        depth += (ch == "(") - (ch == ")")
        if depth < 0:
            return None
        if ch == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
    parts.append("".join(current).strip())
    return parts if depth == 0 else None


def _model_name(head: str) -> str:
    """제품 줄에서 번호 괄호 앞부분(head)을 보고 모델명 하나가 확실할 때만 돌려준다. 아니면 "".

    줄은 `업체, 제품명, 품목명, 모델명` 꼴이다. 한글 품목명 칸 바로 뒤의 칸이 정확히 하나이고
    쉼표·괄호·`외 N건`·`/` 가 없을 때만 모델명으로 본다. `품목명(모델명)` 꼴은 괄호 안을 쓴다.
    """
    if _MORE_THAN_ONE.search(head):
        return ""
    parts = _split_top_level(head)
    if not parts:
        return ""
    last = parts[-1]
    wrapped = re.fullmatch(r"[^A-Za-z()]*[가-힣][^A-Za-z()]*\(([^()]+)\)", last)
    if wrapped:
        model = wrapped.group(1).strip()
        if not re.search(r"[A-Za-z]", model):
            return ""
    else:
        # 영문자가 없는 칸 = 품목명(또는 업체) 칸. 그 바로 뒤 칸이 마지막이고 업체·품목명이 따로 있을 때만
        names = [i for i, p in enumerate(parts) if not re.search(r"[A-Za-z]", p) and _HANGUL.search(p)]
        if len(parts) < 3 or not names or len(parts) - names[-1] != 2:
            return ""
        model = last
    if not re.search(r"[A-Za-z0-9]", model) or re.search(r"[()/,]", model):
        return ""
    return model


def _product(paragraph: str) -> NoticeProduct:
    text = re.sub(r"^○\s*", "", paragraph)
    m = _PERMIT.search(text)
    # 줄 전체에서 센다: 첫 괄호 뒤에 덧붙은 번호나 `○` 이 빠져 이어진 다음 제품도 놓치지 않는다
    found = [f"{a}-{b}" for a, b in _PERMIT_ANY.findall(text)]
    if not m or found != [f"{m.group(4)}-{m.group(5)}"]:
        raise NoticeParseError(f"제품 줄에서 허가번호를 {len(found)}개 읽음: {text[:60]!r}")
    end = _closing_index(text, m.start())
    if end >= 0:
        text = text[: end + 1]  # 제품 줄 뒤에 붙은 「* 동 제품은…」 설명은 뺀다
    prefix = (["체외"] if m.group(1) else []) + (["D"] if m.group(2) else [])
    permit = f"{' '.join([*prefix, m.group(3)])} {m.group(4)}-{m.group(5)}호"
    return NoticeProduct(text, _model_name(text[: m.start()]), permit)


# ---------------------------------------------------------------- 항목 나누기


def _find_starts(lines: Sequence[str]) -> list[tuple[int, int]]:
    """(줄 위치, 항목 번호). 「가. 기술명」이 따라오거나 「삭제」인 번호 줄만 항목의 시작이다."""
    starts = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        start = _ITEM_START.match(stripped)
        if not start:
            continue
        if _DELETED.match(stripped):
            starts.append((i, int(start.group(1))))
            continue
        for follow in lines[i + 1 : i + 7]:
            if re.match(r"^\s*가\.\s*기술명", follow):
                starts.append((i, int(start.group(1))))
                break
            if _ITEM_START.match(follow.strip()) or _LABEL.match(follow):
                break
    return starts


def _locate_labels(block: Sequence[str], track: Track, tech_id: str) -> list[int]:
    found, pos = [], 0
    for pattern in _LABELS[track]:
        for index in range(pos, len(block)):
            label = _LABEL.match(block[index])
            if label and re.match(pattern, label.group(2) or ""):
                found.append(index)
                pos = index + 1
                break
        else:
            raise NoticeParseError(f"{tech_id}: 칸을 찾지 못함 ({pattern})")
        # 같은 칸 이름이 또 나오면 번호가 빠져 다음 항목의 본문이 이어진 것이다
        again = sum(1 for ln in block if (lb := _LABEL.match(ln)) and re.match(pattern, lb.group(2) or ""))
        if again != 1:
            raise NoticeParseError(f"{tech_id}: 칸 이름이 {again}번 나옴 ({pattern}): 다음 항목의 번호가 빠졌을 수 있음")
    return found


def _section(block: Sequence[str], found: Sequence[int], number: int) -> list[str]:
    """칸 하나의 줄들. 「바. 평가 유예 기간: 2025년…」 처럼 이름 줄에 붙은 글도 넣는다."""
    end = found[number + 1] if number + 1 < len(found) else len(block)
    head = _LABEL.match(block[found[number]])
    inline = (head.group(2) or "") if head else ""
    inline = re.sub(r"^[^:：○]*[:：]?\s*", "", inline) if ":" in inline or "：" in inline else ""
    return ([inline] if inline.strip() else []) + list(block[found[number] + 1 : end])


def _korean_title(section: Sequence[str]) -> list[str]:
    lines: list[str] = []
    for line in section:
        if re.search(r"영문명", line):
            break
        if lines or "한글명" in line:
            lines.append(re.sub(r"^\s*○?\s*한글명\s*[:：]?", "", line) if not lines else line)
    return lines


def _period(section: Sequence[str], tech_id: str) -> tuple[date, date]:
    found = _DATE.findall(" ".join(section))
    if len(found) != 2:
        raise NoticeParseError(f"{tech_id}: 시작일과 종료일을 읽지 못함 (날짜 {len(found)}개)")
    try:
        start, end = (date(int(y), int(m), int(d)) for y, m, d in found)
    except ValueError as exc:
        raise NoticeParseError(f"{tech_id}: 날짜가 잘못됨: {exc}") from exc
    if end < start:
        raise NoticeParseError(f"{tech_id}: 종료일이 시작일보다 빠름 ({start} ~ {end})")
    return start, end


def parse_notice_with_notes(text: str, *, track: Track) -> tuple[tuple[NoticeItem, ...], list[str]]:
    """parse_notice 와 같고, 사람이 눈으로 확인해야 할 메모(기술명)도 돌려준다."""
    if track not in _LABELS:
        raise NoticeParseError(f"알 수 없는 제도: {track!r}")
    lines = [ln for ln in text.replace("\r", "").split("\n") if not _PAGE_MARK.match(ln)]
    first = next((i for i, ln in enumerate(lines) if ln.strip().startswith("[별표")), 0)
    lines = lines[first:]  # 앞부분의 개정 이력은 항목이 아니다
    starts = _find_starts(lines)
    if not starts:
        raise NoticeParseError("항목을 하나도 찾지 못함")
    numbers = [n for _, n in starts]
    if numbers != list(range(1, len(numbers) + 1)):
        raise NoticeParseError(f"항목 번호가 빠지거나 순서가 바뀜: {numbers}")

    items: list[NoticeItem] = []
    notes: list[str] = []
    for k, (index, number) in enumerate(starts):
        stop = starts[k + 1][0] if k + 1 < len(starts) else len(lines)
        if _DELETED.match(lines[index].strip()):
            # 실제 고시의 삭제 항목은 한 줄뿐이다. 칸 이름이나 날짜 문구가 붙어 있으면 바로 뒤 항목의 번호가 빠져 흡수된 것이다
            if any(_LABEL.match(ln) or _DATE.search(ln) for ln in lines[index + 1 : stop]):
                raise NoticeParseError(f"{_ID_PREFIX[track]}-{number}: 삭제 항목 뒤에 본문이 이어짐: 다음 항목의 번호가 빠졌을 수 있음")
            continue
        tech_id = f"{_ID_PREFIX[track]}-{number}"
        block = lines[index:stop]
        found = _locate_labels(block, track, tech_id)
        heading = [re.sub(r"^\s*\d{1,3}\.\s+", "", block[0]), *block[1 : found[0]]]
        names = _korean_title(_section(block, found, 0))
        title, unsure, note = _merge_title(names or heading, heading)
        if note:
            notes.append(f"{tech_id}: {note} / 쓴 값={title!r}")
        if unsure:
            notes.append(f"{tech_id}: 줄바꿈 자리를 확신하지 못함 {unsure} → {title!r}")
        fields = {name: _section(block, found, n) for name, n in _FIELDS[track].items()}
        start, end = _period(fields["period"], tech_id)
        text_of = {name: _text(fields[name]) for name in ("purpose", "target", "method",
                                                            "institution", "remarks")}
        for name in ("purpose", "target", "institution"):
            if not text_of[name]:
                raise NoticeParseError(f"{tech_id}: 비어 있음 ({name})")
        if not title:
            raise NoticeParseError(f"{tech_id}: 기술명이 비어 있음")
        products: list[NoticeProduct] = []
        if track == "deferred":
            paragraphs = _paragraphs(fields["products"])
            products = [_product(p) for p in paragraphs if p.startswith("○")]
            if not products:
                raise NoticeParseError(f"{tech_id}: 제품 줄이 없음")
            in_section = len(_PERMIT_ANY.findall(" ".join(paragraphs)))
            if in_section != len(products):
                raise NoticeParseError(
                    f"{tech_id}: 제품 칸의 허가번호 {in_section}개와 제품 줄 {len(products)}개가 다름"
                )
        items.append(
            NoticeItem(
                tech_id=tech_id, track=track, number=number, title=title,
                purpose=text_of["purpose"], target=text_of["target"], method=text_of["method"],
                start=start, end=end, institution=text_of["institution"],
                remarks=text_of["remarks"], products=tuple(products),
            )
        )
    if not items:
        raise NoticeParseError("삭제되지 않은 항목이 하나도 없음")
    return tuple(items), notes


def parse_notice(text: str, *, track: Track) -> tuple[NoticeItem, ...]:
    return parse_notice_with_notes(text, track=track)[0]


def header_notice_no(text: str) -> str:
    """평가유예 고시 머리말의 가장 마지막 개정 고시번호(예: `제2026-210호`). 없으면 ""."""
    found = _HEADER_NOTICE.findall(text.split("[별표", 1)[0])
    return f"제{found[-1][0]}-{found[-1][1]}호" if found else ""


# ---------------------------------------------------------------- 명령줄


def _norm_notice_no(value: str) -> str:
    return re.sub(r"[\s제호]", "", value)


def _diff_report(old_items: dict[str, NoticeItem], new_items: dict[str, NoticeItem]) -> list[str]:
    out = [f"새 항목 {len(set(new_items) - set(old_items))}건"]
    out += [f"  + {i} {new_items[i].title}" for i in new_items if i not in old_items]
    out.append(f"삭제된 항목 {len(set(old_items) - set(new_items))}건")
    out += [f"  - {i} {old_items[i].title}" for i in old_items if i not in new_items]
    changed = [
        i for i in new_items
        if i in old_items and (old_items[i].start, old_items[i].end)
        != (new_items[i].start, new_items[i].end)
    ]
    out.append(f"기간이 바뀐 항목 {len(changed)}건")
    out += [
        f"  ~ {i} {old_items[i].start}~{old_items[i].end} → {new_items[i].start}~{new_items[i].end}"
        for i in changed
    ]
    return out


def _curation_report(data_dir: Path, tech_ids: set[str]) -> list[str]:
    path = data_dir / "curation.csv"
    if not path.is_file():
        return ["curation.csv 가 없음 — 새로 만들어야 함"]
    with path.open(encoding="utf-8-sig", newline="") as handle:
        listed = {(row.get("tech_id") or "").strip() for row in csv.DictReader(handle)}
    only_curation, only_notice = sorted(listed - tech_ids), sorted(tech_ids - listed)
    return [
        f"curation 에만 있는 tech_id {len(only_curation)}건 (지워야 시험이 통과함): {only_curation}",
        f"curation 에 없는 새 tech_id {len(only_notice)}건 (줄을 더해야 「분류 전」에서 벗어남): "
        f"{only_notice}",
    ]


def _existing_items(path: Path) -> dict[str, NoticeItem]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {r["tech_id"]: item_from_json(r) for n in raw["notices"] for r in n["items"]}
    except (KeyError, ValueError, TypeError):
        return {}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data-as-of", required=True, help="담당자가 고시를 확인한 날 (YYYY-MM-DD)")
    parser.add_argument("--track", action="append", required=True, choices=sorted(TRACK_LABELS))
    parser.add_argument("--pdf", action="append", required=True, type=Path)
    parser.add_argument("--notice-no", action="append", required=True)
    parser.add_argument("--effective-date", action="append", required=True)
    parser.add_argument("--source-url", action="append", required=True)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    count = len(args.pdf)
    if not (len(args.track) == len(args.notice_no) == len(args.effective_date)
            == len(args.source_url) == count):
        print("오류: --track --pdf --notice-no --effective-date --source-url 의 개수가 다릅니다.")
        return 2
    notices, all_notes = [], []
    try:
        as_of = date.fromisoformat(args.data_as_of)
        for track, pdf, notice_no, effective, url in zip(
            args.track, args.pdf, args.notice_no, args.effective_date, args.source_url,
            strict=True,
        ):
            text = extract_pdf_text(pdf)
            items, notes = parse_notice_with_notes(text, track=track)
            all_notes += notes
            header = header_notice_no(text) if track == "deferred" else ""
            if header and _norm_notice_no(header) != _norm_notice_no(notice_no):
                print(f"경고: 머리말의 최신 고시번호 {header} 와 --notice-no {notice_no} 가 다름")
            elif track == "deferred" and not header:
                print("참고: 이 PDF 에는 머리말이 없어 고시번호를 대조하지 못함")
            notices.append({
                "track": track, "notice_no": notice_no,
                "effective_date": date.fromisoformat(effective).isoformat(),
                "source_url": url, "source_sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
                "data_as_of": as_of.isoformat(),
                "items": [item_to_json(i) for i in items],
            })
    except NoticeParseError as exc:
        print(f"멈춤: {exc}\n기존 notices.json 은 그대로 둡니다.")
        return 1
    except (OSError, ValueError) as exc:
        print(f"멈춤: {exc}\n기존 notices.json 은 그대로 둡니다.")
        return 1

    path = args.data_dir / "notices.json"
    old = _existing_items(path)
    new = {r["tech_id"]: item_from_json(r) for n in notices for r in n["items"]}
    args.data_dir.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"notices": notices}, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8", newline="\n")
    tmp.replace(path)
    print(f"{path} 을 썼습니다: 항목 {len(new)}건")
    print("\n".join(_diff_report(old, new)) if old else "(이전 notices.json 이 없어 비교하지 않음)")
    print("\n".join(_curation_report(args.data_dir, set(new))))
    if all_notes:
        print("눈으로 확인할 기술명:\n" + "\n".join(f"  {n}" for n in all_notes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
