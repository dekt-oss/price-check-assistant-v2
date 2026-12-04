"""Equipment / supply / other for 나라장터 물품 bid notices (plan 2026-12-03 R0-4, radar default view = equipment).

Title first, 세부품명 second. When nothing decides, the notice counts as equipment: the radar should
rather show a stray notice than miss an equipment purchase (plan: 장비 재현율 우선).
Policy fixed with the owner's review (2026-12-04): 교육용 시뮬레이터·마네킹 = other, 공조 필터 = supply,
장례식장 물품은 산 물건으로 판단, 의료용 소프트웨어(디지털 치료기기 포함) = equipment.
"""

from __future__ import annotations

import re

EQUIPMENT = "equipment"
SUPPLY = "supply"
OTHER = "other"

# Leasing equipment with tied consumables is an equipment decision even when the title says 단가계약.
_RENTAL = re.compile(r"임대|임차|리스")
# Hospitals tag device purchases "[의료기기]" / "(의료기기)".
_DEVICE_TAG = re.compile(r"[\[(]\s*의료(?:기기|비품)\s*[\])]")
# Device nouns that other words would swallow: 환자 모니터 (not an IT monitor), 의약품 주입펌프 (not a drug),
# 클램프 (contains 램프), 약품분배기, 의료용 소프트웨어 (a device, not office software).
_DEVICE_TITLE = re.compile(
    r"펌프|감시|환자\S{0,4}\s*모니터|다기능\s*모니터|분배기|포장기|클램프|디지털\s*치료기기|케이지\s*시스템",
    re.IGNORECASE,
)
_DEVICE_DETAIL = re.compile(r"의료용소프트웨어|감시|심박출량계|주입펌프|클램프|분배기")
# Bought items that win over where they are used (공조 필터, 장례식장 상례복, 근무복).
_SUPPLY_STRONG = re.compile(r"필터|식재료|급식|상례복|근무복|피복|샴푸|shampoo|세정제|시약|의약품")
_OTHER_TITLE = re.compile(
    r"서버|스토리지|컴퓨터|모니터|워크스테이션|소프트웨어|라이선스|보안솔루션|네트워크|배선|UPS|공조|냉난방|"
    r"배전반|충전|자동제어|관급자재|공사|가구|탁자|의자|너스콜|전화기|사육장|케이지|마네킹|모형|장례|선물|일반소모품|"
    r"보험|차량|전산장비|인프라|시뮬레이션|시뮬레이터|simulator|simman|의학교육|교육훈련",
    re.IGNORECASE,
)
_SUPPLY_TITLE = re.compile(
    r"단가|연간|재료|소모품|약품|백신|김치|축산|농산|수산|육류|의료용\s*가스|"
    r"동위원소|방사성|린넨|화장지|사료|실험동물|(?<!클)램프|봉투|위생|용품|needle|grasper|holder|lens|iol",
    re.IGNORECASE,
)
# 세부품명 words that mean supply or non-medical goods when the title is silent.
_SUPPLY_DETAIL = re.compile(r"의약품|시약|식품|식육|채소|곡류|생선|사료|봉투|장갑|붕대|드레싱|피복재|카테터|천자침|관절|재료|산소|혼합가스")
_OTHER_DETAIL = re.compile(r"컴퓨터|서버|사무용|탁자|의자|배전|냉난방|전화|(?<!클)램프|장례|사육장|의학교육")


def classify_notice(title: str | None, detail_name: str | None = None) -> str:
    text = str(title or "")
    detail = str(detail_name or "")
    if _RENTAL.search(text):
        return EQUIPMENT
    if _DEVICE_TAG.search(text) or _DEVICE_TITLE.search(text) or _DEVICE_DETAIL.search(detail):
        return EQUIPMENT
    if _SUPPLY_STRONG.search(text):
        return SUPPLY
    if _OTHER_TITLE.search(text):
        return OTHER
    if _SUPPLY_TITLE.search(text):
        return SUPPLY
    if _SUPPLY_DETAIL.search(detail):
        return SUPPLY
    if _OTHER_DETAIL.search(detail):
        return OTHER
    return EQUIPMENT
