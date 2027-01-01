"""Equipment purchases among the 수의계약 that public hospitals disclose on 알리오.

Rules: docs/metrics/price.md (병원 공시 구매). The rows live in the maintenance cost snapshot.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from functools import cache

from purchase_price.services import maintenance_cost as snapshot

DISCLOSED_PURCHASES_V1 = True
PURCHASE_DETAIL_V1 = True
PURCHASE_DETAIL_V2 = True  # 수선 is not a purchase

# (kind, words in the contract name, lowest contract amount in 만원); an earlier kind wins on screen.
_RULES = [(kind, re.compile(pattern, re.I), floor * 10_000) for kind, pattern, floor in [
    ('MRI',r'(?<![A-Z])MRI(?![A-Z]|-?\s?(comp|conditional|용))|자기\s*공명|MAGNETOM',50000),
    ('감마카메라·PET',r'감마\s*카메라|(?<![A-Z])PET(?![A-Z])|(?<![A-Z])SPECT(?![A-Z])|단일\s*광자|양전자',10000),
    ('혈관조영장치',r'(?<!단층)(?<!단층 )(?<!안저)(?<!안저 )혈관\s*(조영|촬영)|심혈관\s*촬영|(?<!retina )(?<!retinal )angio(graphy)?\s*(system|장치|장비)|순환기용\s*엑스선',20000),
    ('유방촬영장치',r'유방\s*(용|암)?\s*(엑스선|X-?ray|촬영)|맘모|mammo',2000),
    ('골밀도측정기',r'골밀도',1000),
    ('치과용 CT',r'치과.{0,6}(전산화|CT|cone)|CBCT|cone\s*beam',2000),
    ('CT',r'(?<![A-Z])(MD|CB)?CT(?![A-Z])|전산화\s*단층|컴퓨터\s*단층|SOMATOM',15000),
    ('C-arm',r'C-?\s?arm|엑스선\s*투시|X-?ray\s*투시|투시\s*(촬영|조영)',2000),
    ('엑스선촬영장치',r'(?<!무)엑스선(?!.{0,4}(단층|골밀도))|X-?\s?RAY|방사선\s*촬영|디지털\s*방사선',1500),
    ('선형가속기',r'선형\s*가속|LINAC|사이버\s*나이프|cyberknife|토모테라피|하전\s*입자\s*가속',50000),
    ('초음파영상진단장치',r'초음파\s*(영상|진단|검사기|기(?![가-힣])|장비|기기|장치|촬영|스캐너)|ultrasound\s*(system|scanner|imaging)',1000),
    ('내시경',r'대장경|내시경(?!\s*(용|실|전달|홀딩|바지|자동\s*세척|세척|소독|침대|흡인|누출|건조))|endoscop(?!e?\s*(reproc|wash|plus))|(복강경|관절경|흉강경)(?!\s*용)|(colono|gastro|broncho|duodeno|naso|cysto|uretero)\s*(video)?\s*(fiber)?\s*scope',500),
    ('수술로봇',r'(다빈치|da\s?vinci).{0,12}(system|시스템|수술\s*기|로봇)|로봇\s*수술\s*(기|시스템|장비)|수술\s*(용\s*)?로봇',30000),
    ('AED',r'자동\s*(심장\s*)?(제세동기|충격기)|저출력\s*심장\s*충격기|(?<![A-Z])AED(?![A-Z])',100),
    ('제세동기',r'제세동기|심장\s*충격기|defibrillator|(?<![A-Z])AED(?![A-Z])',100),
    ('인공호흡기',r'인공\s*호흡기|ventilator|벤틸레이터',500),
    ('마취기',r'마취기|anesthesia\s*(machine|system)',500),
    ('환자감시장치',r'환자\s*(중앙\s*)?감시|patient\s*monitor|중앙\s*감시\s*장치|환자\s*모니터',200),
    ('투석기',r'투석(여과)?\s*기|투석\s*(장비|장치)|인공\s*신장기|CRRT',500),
    ('체외순환·에크모',r'ECMO|에크모|체외\s*막|인공\s*심폐(?!\s*소생)|심폐기',1000),
    ('체외충격파',r'충격파|쇄석기',1000),
    ('멸균기',r'멸균\s*(기|장치|시스템)(?![가-힣])|sterilizer|autoclave',500),
    ('의약품주입펌프',r'(수액|의약품|약물|정밀|자동)\s*(자동\s*)?(정밀\s*)?주입\s*(기|펌프)|(infusion|syringe)\s*pump|인퓨[전젼]\s*펌프|시린지\s*펌프|주입\s*펌프',100),
    ('의료용침대',r'(전동|환자|의료|병원|병실|중환자|분만|채혈|수동|진료|검진)\s*(식|용)?\s*(의료용\s*|환자용?\s*)?(침대|베드)|(electric|hospital|ICU)\s*bed',100),
    ('수술대',r'수술대(?![가-힣])|operating\s*table|수술\s*테이블',500),
    ('무영등',r'무영등(?!\s*카메라)|surgical\s*light',300),
    ('초음파수술기',r'초음파\s*(수술기|절삭기)|ultrasonic\s*(surgical|aspirat)',500),
    ('전기수술기',r'전기\s*(수술기|소작기)|electrosurgical|ESU\b|혈관\s*봉합기',300),
    ('심전도기',r'심전도|심전계|(?<![A-Z])ECG|EKG|홀터|holter',200),
    ('의료용흡인기',r'흡인기|suction\s*(unit|pump)',100),
    ('보육기·유아가온기',r'보육기|(?<!incubator, )인큐베이터(?!\s*\))|(유아|신생아)\s*(용\s*)?가온|infant\s*(warmer|incubator)',300),
    ('황달치료기',r'황달\s*(치료|광선)|phototherapy',100),
    ('황달측정기',r'황달\s*측정|bilirubin',100),
    ('체온조절장치',r'체온\s*(조절|유지|가온)|저체온\s*치료|환자\s*가온',200),
    ('세극등',r'세극등|slit\s*lamp|틈새등',200),
    ('수술현미경',r'수술\s*(용)?\s*현미경|(operating|surgical)\s*microscope',1000),
    ('현미경',r'(?<!수술)(?<!수술용)(?<!수술 )(?<!수술용 )(?<!세극등)현미경|(?<!operating )(?<!surgical )microscope',200),
    ('레이저',r'레이저\s*(치료|수술|조사|시스템|장비|기)|laser\s*(system|therapy)|(엔디|앤디|탄산가스|CO2|색소|Nd:?\s*YAG|홀뮴|툴륨)\s*레이저',500),
    ('안저카메라·OCT',r'안저\s*(카메라|촬영)|안구\s*(광학|단층)|(안과|망막).{0,12}(OCT|단층)|광\s*간섭\s*단층',500),
    ('안압계',r'안압|tonometer',100),
    ('검안·시야검사기',r'검안|굴절력|시야\s*(검사|계)',200),
    ('백내장·유리체수술기',r'백내장|유리체|phaco',1000),
    ('이비인후·청력',r'청력|이비인후과\s*(유니트|진료)|청각',200),
    ('폐기능검사기',r'폐기능|폐활량|호흡\s*기능',200),
    ('재활로봇',r'(보행|재활|상지|하지|의료)\s*(훈련|재활)?\s*로봇',2000),
    ('물리치료기',r'(간섭파|극초단파|저주파|고주파|견인|전기|전자기장|자기장|자기)\s*(치료기|자극기)|운동\s*치료기|CPM\b',200),
    ('치과장비',r'유니트\s*체어|치과용?\s*(유니트|진료대|진료\s*장치|체어|진료\s*및\s*유니트)|unit\s*chair|구강\s*스캐너|파노라마',300),
    ('유세포분석기',r'유세포|flow\s*cytomet',500),
    ('염기서열분석기',r'염기\s*서열|sequencer|sequencing\s*system',1000),
    ('질량분석기',r'질량\s*분석|mass\s*spectro|크로마토그래',1000),
    ('혈액가스분석기',r'혈액?\s*(중)?\s*가스|blood\s*gas',300),
    ('유전자증폭기',r'(유전자|핵산)\s*(증폭|추출)|real.?time\s*PCR\s*(system|장비|기)|PCR\s*(system|장비|기(?![가-힣]))',300),
    ('혈구·응고분석기',r'혈구|혈액\s*응고|coagulation|hematology|혈액\s*분석\s*(기|장치|장비)',300),
    ('생화학·면역분석기',r'화학\s*(자동)?\s*(분석|면역)|면역\s*(분석|발광|측정)|analyzer\s*(chemistry|immuno)|immunoassay',300),
    ('체성분분석기',r'체성분|body\s*composition',200),
    ('배양기',r'배양기|CO2\s*incubator',300),
    ('염색기',r'염색기|stainer',300),
    ('원심분리기',r'원심\s*분리\s*(기|장치)|centrifuge',100),
    ('의료용냉동고',r'(약품|의약품|혈액|혈장|검체|초저온|의료용|저온)\s*(보관\s*)?(냉장\s*)?냉동고|deep\s*freezer',100),
    ('의료용냉장고',r'(약품|의약품|혈액|백신|시약|검체|의료용|저온)\s*(보관\s*)?(용\s*)?냉장\s*(냉동)?고',100),
    ('정맥진단기',r'혈관\s*(탐지|찾)|정맥\s*(진단|투시|탐)|vein\s*(finder|viewer)',100),
    ('채혈자동화시스템',r'채혈\s*(대\s*자동|관\s*준비|자동|실\s*자동)|자동\s*채혈',1000),
    ('혈소판교반기',r'혈소판\s*교반',100),
    ('전혈혼합기',r'전혈\s*혼합|채혈\s*혼합',100),
    ('튜브봉합기',r'튜브\s*봉합',100),
    ('조제기',r'(자동|정제|약|산제)\s*(약)?\s*(조제|분포|포장)\s*(기|시스템|장치)|분포기|ATC\s*(장비|기)|약포장기',500),
    ('PACS',r'PACS(?!\s*용).{0,8}(구축|고도화|증설|도입|구매|구입|시스템)|영상\s*저장\s*전송\s*시스템',3000),
]]
_FLOOR = {kind: floor for kind, _, floor in _RULES}
# Not a purchase of the device itself: service, rent, part, consumable, software, construction ...
_NOT_DEVICE = re.compile(r'''유지\s*(보수|관리)|수리|수선|보수|정비|점검|(?<!검)교정(?!과)|용역|공사|임대|임차|렌탈|렌트|대여|리스\b|이전\s*(설치|작업)|이설|철거|(?<!심)폐기(?!능)|반납
|교체|교환|소유권\s*이전|시뮬레이터|인터뷰|내시경\s*흡인|C-?\s?arm\s*(용\s*)?(테이블|table)|TRANSFLUX|KLOTPAD|ACTICLOT|grasper|endoscopic\s*cabinet|camera\s*system\s*for|벽체|공기\s*조화|부품|소모|시약|재료|소재|단가|라이[선센]스|licen[sc]e|(?<![A-Z])S/?W(?![A-Z])|소프트웨어|software|program|프로그램|업그레이드|upgrade|연동|인터페이스|interface|연결|구독
|필름|film|젤\b|겔\b|커버|cover|드레이프|drape|파우치|포장지|카트리지|cartridge|카세트|cassette|라벨|용지|테이프|튜브(?!\s*(봉합|봉착))|(?<![A-Z])tubes?(?![A-Z])|카테터|catheter|프로브|probe|트랜스듀서|transducer|탐촉자|코일|coil|전극|electrode|패드|\bpads?\b|케이블|cable|배터리|밧데리|battery|필터|filter|센서|sensor|램프|lamp|보드|board|PCB|모듈(?!식)|module|밸브|valve|라인|\bline|\bkit\b|키트|syringe(?!\s*pump)|시린지(?!\s*(주입\s*)?펌프)|bulb|핸드피스|hand\s*piece|어플리케이터|applicator|어댑터|adapt[eo]r|악세사리|액세서리|accessor|부속|옵션|option|렌즈|lens|호스|마스크|mask|매트리스|시트|트레이|tray|드럼|토너|기구|instrument|겸자|forceps|가위|scissor|stent|스텐트|balloon|스코프\s*수|needle|니들|바늘|clip|클립|blade|drill\s*bit|saw
|pacemaker|심박|제세동\s*전극|implant|임플란트|이식(?!\s*혈관|외과)|AZURE|COBALT|ACCOLADE|INGENIO|VALITUDE|ICD\b|CRT\b|LEAD\b|리드
|여과기|보호구|시청각|외주|전수\s*조사|slide|슬라이드|digital\s*camera|시공|mirror|\bpak\b|CPM,|K\s*CPM|CPM\s*(?:systems|\()|circuit|flat\s*panel|솔루션|고시가|공동\s*운영|animal|micro-?CT|영상분석|워킹\s*테이블|벨트|belt|필터|서비스|service|repair|A/S|\bSN\b|손상|수관\s*소독|유산지|리본|(?:(?<!순환)기|장치|펌프|체어)\s*용(?!량|\s*\()|(?:기|장치|펌프|체어)\s*용\)|heater|oxygenator|membrane|detector|디텍터|\brod\b|resin|panel\s*set|계측기|부스|시제품|injector|인젝터|LCD|\bbra\b|specimen|분전함|미러링|(?:SR|DR|VR|XT|QUAD|HF)\s*-?\s*(?:T\s*)?MRI|MRI\s*(?:SR|DR|VR|XT|QUAD|SURESCAN)|ACCENT|ENDURITY|ASSURITY|EDORA|ENITICRA|EVIA|ELUNA|ENITRA|AMVIA|ATTAIN|ECMO\s*(?:set|circuit|cannula)|캐뉼라|cannula|귀마개|가운|사료|책상|의자|데스크탑|컴퓨터\s*(구|등|외)|PC\b|모니터(?!링|\s*시스템|\s*\d)(?=.{0,4}(암|거치))|서버|server|스토리지|storage|백업|워크스테이션|workstation|네트워크|전산(?!화)|인테리어|도면|출입|차폐|도어|냉난방|에어컨|공조|배관|정수|전기\s*공급|UPS|무정전|감시\s*카메라|CCTV|무인|가구|인쇄|책자|홍보|교육(?!인재|시뮬|연구)|연수|행사|심포지엄|학회|보험|위탁|검사\s*의뢰|분석\s*의뢰|시험\s*분석|시험분석|컨설팅|감리|평가|인증|설계|시설|개선|환경|세척제|소독제|세정제|소독액|세척액|시험지|배지|가스(?!\s*(멸균|마취|분석|\s*[\(]?EO))|조영제|주사(?!기용?\s*(수주|펌프))|정\s*\d+\s*mg|mg\b|ml\b|광고|방역|공동\s*연구|연구\s*용|실험|동물|축산|수의사|마우스|쥐
|거치대|선반|보관함|보관장|카트(?!리)|\bcart\b|스탠드|stand\b|테이블\s*(커|보)|이동\s*설치|재배치|설치비|운반|운송|해체
|투관침|캐뉼러|트로카|이식형
|일회용|올가미|브러[쉬시]|검사지|프리즘|적출기|박리자|내시경\s*(기자|칼|확장기)|적정성
|\bpaper\b|판독|\bfactor\b|혈구\s*여과|농축액|의료용\s*캡슐|capsule\s*endoscope\b|\bcontrol\b|validation(?!\s*포함)|single[\s-]?use|library|설문|팬텀''', re.I | re.X)
# Device names that contain a word of _NOT_DEVICE (시약, lamp).
_DEVICE_WORDS = re.compile(r'slit\s*lamp|시약\s*(보관\s*)?(용\s*)?(냉장|냉동)', re.I)
# A 품목 name may be PACS alone; a contract name needs the purchase words of _RULES.
_PACS_ITEM = re.compile(r'(?<![A-Z])PACS(?![A-Z])|영상\s*저장\s*(및\s*)?전송\s*(장치|시스템)', re.I)
_BUNDLE = re.compile(r'외\s*\d*\s*[종건식점개대]|외\s*\d+|등\s*\d+\s*[종건식점]|\d+\s*종|등\s*(구매|구입|의료)|및|,(?!\d)|·|\+|/(?=\s*[가-힣]{3})', re.I)
_QUANTITY = re.compile(r'(?<![\d.,A-Z-])(\d{1,3})\s*(?:대(?![가-힣]*학)|set|sets|셋트|세트|ea|식|조|점|unit|개|sys(?:tem)?)(?![a-z가-힣])', re.I)
_MANY_OTHERS = re.compile(r'외\s*(\d+)\s*[종건식점개]')
# (when this kind is named, these are the same words read twice)
_COVERS = (
    ('C-arm', ('엑스선촬영장치',)),
    ('CT', ('엑스선촬영장치',)),
    ('치과용 CT', ('CT', '엑스선촬영장치')),
    ('선형가속기', ('치과용 CT',)),  # cone beam of a linac
    ('혈관조영장치', ('C-arm', '엑스선촬영장치')),
    ('유방촬영장치', ('엑스선촬영장치',)),
    ('골밀도측정기', ('엑스선촬영장치',)),
    ('감마카메라·PET', ('CT', '엑스선촬영장치')),
    ('AED', ('제세동기',)),
    ('세극등', ('현미경',)),
)
_MRI_WORDS = re.compile(r'자기\s*공명\s*전산화\s*단층')
_XRAY_TABLE = re.compile(r'(엑스선|X-?ray).{0,10}진료대', re.I)
_ULTRASOUND_SCOPE = re.compile(r'초음파.{0,12}내시경|내시경.{0,12}초음파')


def _kinds(name: str) -> list[str]:
    found = [kind for kind, pattern, _ in _RULES if pattern.search(name)]
    # "자기공명 전산화 단층" is an MRI, not also a CT.
    if 'MRI' in found and 'CT' in found:
        rest = _MRI_WORDS.sub('', name)
        if not next(pattern for kind, pattern, _ in _RULES if kind == 'CT').search(rest):
            found.remove('CT')
    covered = {other for kind, others in _COVERS if kind in found for other in others}
    if _XRAY_TABLE.search(name):
        covered.add('엑스선촬영장치')
    if '내시경' in found and _ULTRASOUND_SCOPE.search(name):
        covered.add('초음파영상진단장치')
    return [kind for kind in found if kind not in covered]


def _not_device(text: str) -> bool:
    return bool(_NOT_DEVICE.search(_DEVICE_WORDS.sub(' ', text)))


def item_kind(text) -> str | None:
    """One kind for a 품목 name; None for anything that is not the device itself."""
    text = re.sub(r'\s+', ' ', text or '')
    if _not_device(text):
        return None
    return next(iter(_kinds(text)), 'PACS' if _PACS_ITEM.search(text) else None)


# 계약내용 that is an account of consumables or fees, not a device.
_NOT_BOUGHT = re.compile(r'소모품|재료|주사\s*약품|^\W*(의)?약품비?\W*$|수수료|유지\s*(보수|관리)|단가\s*계약')
_GROUP_NAME = re.compile(r'\d+\s*종\D{0,6}\d+\s*점')  # "… 등 16종 46점": 계약내용 says which item this line is
_CLEANING = re.compile(r'(세척|소독|보관)\s*(용|기|장)')
_BREAKDOWN = re.compile(r'\([^)]*[가-힣A-Za-z]\d+\s*[,)]')  # "(상부11, 대장7)": mixed items, no 1대 가격


def _counts(text: str) -> list[int]:
    return [int(value[0] if isinstance(value, tuple) else value) for value in _QUANTITY.findall(text)]


def _classify(name: str, amount, bundle_text: str) -> dict | None:
    if _not_device(name):
        return None
    others = _MANY_OTHERS.search(name)
    if others and int(others[1]) >= 10:
        return None
    kinds = [kind for kind in _kinds(name) if (amount or 0) >= _FLOOR[kind]]
    if not kinds:
        return None
    bundle = bool(_BUNDLE.search(bundle_text))
    counts = _counts(name)
    units = counts[0] if not bundle and len(counts) == 1 and 0 < counts[0] <= 200 else None
    return {'kinds': kinds, 'units': units, 'bundle': bundle}


def classify(name, amount, content=None) -> dict | None:
    """{kinds, units, bundle} of a contract that bought equipment; None otherwise.

    units only when the text states one count (1~200) and is not a bundle.
    content (계약내용) can rule a contract out, say which item of a group it is, or name the device.
    """
    name = re.sub(r'\s+', ' ', name or '')
    content = re.sub(r'\s+', ' ', content or '').strip()
    if _NOT_BOUGHT.search(content):
        return None
    if content and content != name:
        if _GROUP_NAME.search(name) and _counts(content):
            found = _classify(content, amount, content)
            if found and _BREAKDOWN.search(content):
                found['units'] = None
            return found
        # Nothing in the name says what it is and nothing rules it out.
        if not _kinds(name) and not _not_device(name) and not _CLEANING.search(f'{name} {content}'):
            return _classify(content, amount, f'{name} {content}')
    return _classify(name, amount, name)


# ── Model of a purchase ──

_SEPARATORS = re.compile(r'[\s\-_./]')
_MANAGEMENT = re.compile(r'\[[^\]]*\d{4}\s*-[^\]]*\]|(?<![A-Za-z0-9])[A-Z]{0,6}\d{4}(-\d+)+(?![A-Za-z0-9])')
# Words with letters and digits that are not a model: reagent, rotor, blood product and tubing numbers,
# gases, programmes, versions.
_NOT_MODEL = re.compile(r'N\d{4,}|(ET)?CO2|SPO2|FIO2|PO2|N2O|H2O2|HBA1C|COVID-?19|(VER|NO|REV|TYPE|CLASS|LEVEL|PHASE|STEP|LOT)-?\d+'
                        r'|FA-?\d.*|MSMLS.*|.*-\d+EA|X\d{4}|NPU\d+', re.I)


def model_key(text) -> str:
    return _SEPARATORS.sub('', text or '').upper()


def _model_shaped(key: str) -> bool:
    """Letters and digits, 4 or more, not starting with a number (1set, 3MOTOR, 6000CPM, 128ch)."""
    return bool(len(key) >= 4 and re.match(r'[A-Z]', key) and re.search(r'\d', key)) and not _NOT_MODEL.fullmatch(key)


def known_models(rows: Iterable[tuple]) -> dict[str, tuple[str, str | None, set[str]]]:
    """{key: (spelling seen most, its maker, device kinds)} of the ledger's (model, maker, item) rows."""
    spellings: dict[str, dict] = {}
    kinds: dict[str, set[str]] = {}
    for model, maker, item in rows:
        key = model_key(model)
        if len(key) >= 4 and re.search(r'\d', key) and re.search(r'[A-Z]', key) and not (
                _NOT_MODEL.fullmatch(key) or re.fullmatch(r'\d+[A-Z]{1,7}', key)):  # 128CH is a size
            seen = spellings.setdefault(key, {})
            pair = (model.strip(), (maker or '').strip() or None)
            seen[pair] = seen.get(pair, 0) + 1
            kinds.setdefault(key, set()).update(_record_kinds(item))
    return {key: (*max(seen, key=seen.get), kinds[key]) for key, seen in spellings.items()}


def model_in_name(name, known: Mapping[str, tuple], kinds: Sequence[str] = ()) -> tuple[str, str | None] | None:
    """(model, maker) written in the contract name; None when there is none or more than one.

    First a ledger model equal to 1~3 neighbouring words, else one word of letters and digits.
    The ledger's maker is used only when the ledger knows that model as the same kind of device.
    """
    text = _MANAGEMENT.sub(' | ', name or '')
    found: list[tuple[int, int, str]] = []
    for run in re.finditer(r'[A-Za-z0-9]+(?:[\s\-_./]+[A-Za-z0-9]+)*', text):
        words = list(re.finditer(r'[A-Za-z0-9]+', run[0]))
        for first in range(len(words)):
            for last in range(first, min(first + 3, len(words))):
                start, end = run.start() + words[first].start(), run.start() + words[last].end()
                if model_key(text[start:end]) in known:
                    found.append((start, end, model_key(text[start:end])))
    # A match inside a longer one is the same model written in part.
    keys = {key for start, end, key in found
            if not any(s <= start and end <= e and e - s > end - start for s, e, _ in found)}
    # "6.7/8.4 FR" cut short and "... TILTING 추가" (an add-on) are not models.
    words = {model_key(m[0]): m[0]
             for m in re.finditer(r'[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*(?![A-Za-z0-9-]|\.\d|\s*추가)', text)
             if _model_shaped(model_key(m[0])) and not any(s < m.end() and m.start() < e for s, e, _ in found)}
    if keys:
        if len(keys) != 1 or words:
            return None
        model, maker, theirs = known[keys.pop()]
        return model, maker if theirs & set(kinds) else None
    return (next(iter(words.values())), None) if len(words) == 1 else None


# ── 나라장터 records of the same purchase ──

_LEGAL = re.compile(r'\((주|재|의|학|사|유)\)|㈜|㈔|주식회사|유한책임회사|유한회사|재단법인|사단법인|의료법인|학교법인|사회복지법인|특수법인|\s')
_BRANCHED = ('근로복지공단', '한국보훈복지의료공단', '대한적십자사')
_TITLE_NOISE = re.compile(r'\W|20\d\d년?도?|계약|재공고|공고|입찰|수의시담|전자|안내|긴급|체결|완료')
_GENERIC_TITLE = re.compile(r'의료|장비|기기|장치|물품|구매|구입|제조|설치|[0-9]+차?|년도?|건|외|등|종|점|대|식')


def org_key(org) -> str:
    return _LEGAL.sub('', org or '')


def same_org(ours, theirs) -> bool:
    ours, theirs = org_key(ours), org_key(theirs)
    return bool(ours and theirs) and (ours == theirs or (ours in _BRANCHED and theirs.startswith(ours)))


def _same_title(ours, theirs) -> bool:
    left, right = _TITLE_NOISE.sub('', ours or ''), _TITLE_NOISE.sub('', theirs or '')
    return len(left) >= 4 and left == right and bool(_GENERIC_TITLE.sub('', left))


def _company(text) -> str:
    return _LEGAL.sub('', re.sub(r'\([^)]{2,}\)', '', text or '')).upper()


def _days(later, earlier) -> int | None:
    try:
        return (date.fromisoformat((later or '')[:10]) - date.fromisoformat((earlier or '')[:10])).days
    except ValueError:
        return None


@cache
def _record_kinds(*texts) -> frozenset[str]:
    return frozenset(kind for text in texts if (kind := item_kind(text)))


def match_trades(purchase: Mapping, trades: Sequence[Mapping]) -> tuple[str, str | None, int | None] | None:
    """(model, maker, units) when the 나라장터 trades of this purchase name exactly one model."""
    if purchase.get('bundle'):  # the record names one item of several
        return None
    models: dict[str, Mapping] = {}
    for trade in trades:
        gap = _days(purchase['signed'], trade['date'])
        if (trade['total_amount'] != purchase['amount'] or gap is None or abs(gap) > 45
                or not same_org(purchase['org'], trade['institution']) or not re.search(r'[A-Z0-9]', model_key(trade['model']))):
            continue
        kinds = _record_kinds(trade['item'], trade['title'])
        if kinds and not kinds & set(purchase['kinds']):
            continue
        if not (kinds or _same_title(purchase['name'], trade['title'])):
            continue
        models.setdefault(model_key(trade['model']), trade)
    if len(models) != 1:
        return None
    trade = next(iter(models.values()))
    quantity, price = trade['quantity'] or 0, trade['unit_price'] or 0
    whole = quantity == int(quantity) and 0 < quantity <= 200 and price * quantity == purchase['amount']
    return trade['model'].strip(), (trade['maker'] or '').strip() or None, int(quantity) if whole else None


def match_notice(purchase: Mapping, notices: Sequence[Mapping]) -> Mapping | None:
    """The latest notice before the contract that is this purchase; None when none surely is."""
    vendor, kinds = _company(purchase['vendor']), set(purchase['kinds'])
    found = []
    for notice in notices:
        gap = _days(purchase['signed'], notice['posted'])
        if gap is None or not -3 <= gap <= 150 or not same_org(purchase['org'], notice['institution']):
            continue
        theirs = _record_kinds(notice['item'], notice['title'])
        if theirs and not theirs & kinds:
            continue
        award, winner = notice['award_amount'], _company(notice['winner'])
        by_award = award == purchase['amount'] and (bool(winner and winner == vendor) or bool(theirs & kinds))
        by_title = (_same_title(purchase['name'], notice['title']) and (not award or award == purchase['amount'])
                    and (not (winner and vendor) or winner == vendor))
        if by_award or by_title:
            found.append(notice)
    return max(found, key=lambda n: ((_days(purchase['signed'], n['posted']) or 0) >= 0, n['posted']), default=None)


def lookup(path, *, kind: str | None, model: str | None) -> dict[str, list[dict]]:
    """Purchases naming the model and those of the kind, newest first; an older snapshot has none."""
    with snapshot._database(path) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'purchases'").fetchone():
            return {'model_rows': [], 'kind_rows': []}
        model_rows, kind_rows = snapshot._matches(db, 'purchase', 'purchase_id', 'signed', kind,
                                                  snapshot._model_pattern(model))
    return {'model_rows': model_rows, 'kind_rows': kind_rows}
