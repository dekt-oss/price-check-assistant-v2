"""maintenance_conditions.py (PC tool), unchanged: contract conditions read from notice file text."""

import re

CHECK = "원문 확인"
ITEMS = ("uptime", "response_hours", "visits", "tube", "detector", "magnet", "helium")

UPTIME = [re.compile(p) for p in (
    # "가동률을 95% 이상", "가동률 90%(일반 산정 기준)를 유지"
    r"가\s?동\s?[률율](?:(?!\.\s)[^?▶]){0,90}?(?<![\d.,])(?P<v>\d\d)(?:\.\d)?\s*%\)?\s*(?:이상|(?:\([^)]{0,20}\))?\s*를?\s*유지)",
    # "(95-실가동율)", "[(95% 실가동률)/100]"
    r"(?<![\d.,])(?P<v>\d\d)\s*%?\s*[-–]?\s*실\s?(?:제\s?)?가\s?동",
    # "연가동률 90%", "보증 가동률(97%)"
    r"가\s?동\s?[률율]\s*\(?\s*(?P<v>\d\d)\s*%(?!\s*(?:미만|이하|일))",
)]
_H = r"(?<!\d)(?P<v>\d{1,2})\s*시간"
RESPONSE = [re.compile(p) for p in (
    _H + r"\s*(?:\([^)]{0,15}\)\s*)?(?:이\s?내|내)(?!\s*(?:에\s*)?원격(?!\S{0,12}\s?(?:지원)?(?:이나|\s?또는)))(?:(?!\.\s)[^?▶]){0,40}?"
         r"(?:착수|도착|임하|임한|임해|파견|시작|현장\s*대응|방문)",
    r"(?:응답\s*시간|수시\s*점검)\s*\(?\s*" + _H,
    r"착수\s*시간이?\s*" + _H,
)]
_OFF_HOURS = re.compile(r"(?:근무\s*시간\s*외|휴일)[^.]{0,30}$")
_CHILLER = re.compile(r"(?:[Cc]hiller|칠러)\s*업체(?:(?!\.\s).){0,80}$")

YEARLY = re.compile(r"(?:연|년)\s*(?:간)?\s*(?:총)?\s*\(?\s*(?P<v>\d{1,2})\s*\)?\s*회")
PERIODS = [(re.compile(p), n) for p, n in (
    (r"분기\s*(?:별|당)?\s*(?:마다\s*)?1\s*회", 4), (r"(?<!\d)3\s*개월\s*(?:에|마다)?\s*1\s*회", 4),
    (r"격월\s*(?:별|마다)?(?:\s*1\s*회)?", 6), (r"(?<!\d)2\s*개월\s*(?:에|마다)?\s*1\s*회", 6),
    (r"(?:매월|(?<![격개\d])월)\s*1\s*회", 12), (r"(?<!\d)1\s*개월\s*(?:마다(?:\s*1\s*회)?|에?\s*1\s*회)", 12),
    (r"반기\s*(?:별|당)?\s*1\s*회", 2),
)]
_INSPECT = re.compile(r"정기|예방|(?<![A-Za-z])PM(?![A-Za-z])")
_OTHER_BEFORE = re.compile(r"(?:정도\s*관리|품질|검사\s*지원|헬륨\s*레벨|Refill|리필|교육|임상|Application)(?:(?!정기|예방|[,)며]).){0,20}$")
_OTHER_AFTER = re.compile(r"^\s*(?:이상)?(?:의)?\s*(?:특수\s*의료\s*장비\s*)?(?:정도|액체|헬륨|임상|Application|교육|품질|서류\s*검사|정밀\s*검사)")
# 부대장비만의 점검 주기: "워터칠러 3개월 1회", "인젝터는 6개월 1회"
_ACCESSORY = re.compile(r"(?:칠러|인젝터|테라리콘|항습기|C-?[Aa]rm[^.]{0,25})\s*(?:은|는)?\s*:?\s*$")

PARTS = {
    "tube": re.compile(r"tube|튜브", re.I),
    "detector": re.compile(r"detector|디텍터|FPD", re.I),
    "magnet": re.compile(r"magnet(?!om)|마그[네넷](?:트)?", re.I),
    "helium": re.compile(r"헬륨"),
}
# 나열이 끝나는 곳
_STOP = re.compile(r"\.\s|[?▶․①②③④⑤⑥⑦⑧《※*\[]| - |\s\d{1,2}\)|하며|하여|교체\s*시")
_VERB = re.compile(r"제외|(?:미|불)\s?포함|포함")
# 장비 여러 대의 표처럼 잇달아 적힌 말 ("포함 포함 미포함"). 뒤의 "제외 대상/부품" 은 새 목록의 제목이다.
_VERB_RUN = re.compile(rf"(?:\s*(?:{_VERB.pattern})(?!\s*(?:대상|부품)))*")
# 부품 항목을 읽는 장비 종류
PART_KINDS = (({"CT", "엑스선촬영장치", "유방촬영장치", "혈관조영장치", "감마카메라·PET"}, ("tube", "detector")),
              ({"MRI"}, ("magnet", "helium")))
_EXCLUDED_LIST = re.compile(r"제외\s*(?:대상|부품)(?:(?!(?<!\d)\.\s)[^①②③④⑤]){0,80}$")


def sentence(text, start, end):
    """일치한 곳 앞뒤의 원문 (200자 이내)."""
    left = max(0, start - 70)
    return text[left:min(end + 60, left + 200)].strip()


def uptime(text):
    for pattern in UPTIME:
        for m in pattern.finditer(text):
            yield int(m["v"]), sentence(text, m.start(), m.end())


def response(text):
    for pattern in RESPONSE:
        for m in pattern.finditer(text):
            before = text[max(0, m.start() - 120):m.start()]
            if not (_OFF_HOURS.search(before) or _CHILLER.search(before)):
                yield int(m["v"]), sentence(text, m.start(), m.end())


def visits(text):
    found = [(m, int(m["v"])) for m in YEARLY.finditer(text)]
    found += [(m, n) for pattern, n in PERIODS for m in pattern.finditer(text)]
    for m, value in found:
        before, after = text[max(0, m.start() - 150):m.start()], text[m.end():m.end() + 40]
        # "연 12회 중앙보훈병원": 장비별 표의 정기점검 칸
        if not (_INSPECT.search(before) or _INSPECT.search(after) or re.match(r"\s*[가-힣]{0,6}병원", after)):
            continue
        if _OTHER_BEFORE.search(before) or _OTHER_AFTER.search(after) or _ACCESSORY.search(before):
            continue
        yield value, sentence(text, m.start(), m.end())


def part(text, name):
    for m in PARTS[name].finditer(text):
        rest = text[m.end():m.end() + 100]
        verb = _VERB.search(rest)
        between = rest[:verb.start()] if verb else ""
        # 키워드 뒤에 새로 연 괄호 안의 "제외"는 그 괄호의 말이다.
        listed = verb and not _STOP.search(between) and between.count("(") <= between.count(")")
        # CT 부품의 나열이 MRI 항목의 "포함"으로 끝나면 그것은 MRI 의 말이다.
        if name in ("tube", "detector") and re.search(r"MRI|자기\s*공명", between):
            continue
        value, others = None, []
        if name != "helium" and _EXCLUDED_LIST.search(text[max(0, m.start() - 100):m.start()]):
            value = "제외"
        elif listed:
            run = _VERB.findall(_VERB_RUN.match(rest, verb.end())[0])
            value, *others = ["포함" if word == "포함" else "제외" for word in (verb[0], *run)]
        elif name == "helium" and (re.search(r"액체\s*$", text[:m.start()][-6:])
                                   or re.match(r"\s*(?:가스)?\s*(?:충전|[Rr]efill|리필)", rest)):
            value = "포함"  # 정비 대상 목록·충전 의무
        if value:
            end = m.end() + (verb.end() if listed else 0)
            for found in (value, *others):
                yield found, sentence(text, m.start(), end)


def pick(found):
    """(값, 근거). 서로 다른 값이 둘 이상이면 원문 확인."""
    values = {}
    for value, quote in found:
        values.setdefault(value, quote)
    if not values:
        return None, None
    if len(values) == 1:
        return next(iter(values.items()))
    return CHECK, " / ".join(quote[:95] for quote in list(values.values())[:2])


def extract(text, kinds) -> dict:
    """{항목: 값, ..., "evidence": {항목: 원문 문장}}; 못 찾으면 None."""
    text = re.sub(r"\s+", " ", text or "")
    readers = {"uptime": uptime(text), "response_hours": response(text), "visits": visits(text)}
    for part_kinds, names in PART_KINDS:
        if part_kinds & set(kinds):
            readers.update({name: part(text, name) for name in names})
    out, evidence = dict.fromkeys(ITEMS), {}
    for name, found in readers.items():
        out[name], quote = pick(found)
        if quote:
            evidence[name] = quote
    return {**out, "evidence": evidence}


def key(posted, org, name):
    return f"{posted}|{org}|{name}"


