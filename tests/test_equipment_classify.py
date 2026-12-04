import csv
from pathlib import Path

import pytest

from purchase_price.services.equipment_classify import EQUIPMENT, OTHER, SUPPLY, classify_notice

FIXTURE = Path(__file__).parent / "fixtures" / "equipment_classify_dev.tsv"


@pytest.mark.parametrize(
    ("title", "detail", "expected"),
    [
        # Codex review 2026-12-04: words inside device names must not exclude them.
        ("범용수동식 의료용 클램프(재공고)", "범용수동식의료용클램프", EQUIPMENT),
        ("(세종)산부인과 전동식 의약품 주입펌프 1SET구매", "의약품주입펌프", EQUIPMENT),
        ("환자용 다기능 모니터 2SET 구입(설치)", "심박출량계", EQUIPMENT),
        ("혈역학감시모니터 2대 구입", "혈압감시기", EQUIPMENT),
        ("시야장애 치료를 위한 디지털 치료기기 소프트웨어", "의료용소프트웨어", EQUIPMENT),
        ("[의료비품] RADIATION SIMULATOR", "기능검사용방사선측정장치", EQUIPMENT),
        ("자동면역염색장비 2대 소모품사용 조건부 임대(소모품 단가계약)", "조직검사용자동염색장치", EQUIPMENT),
        ("공조 필터류 단가계약(재공고)", "공기여과기", SUPPLY),
        ("부산대학교병원 장례식장 운영물품(상례복) 단가계약", "상복", SUPPLY),
        ("2026년 의약품 3종 추가단가계약", "기타의개개의기관용의약품", SUPPLY),
        ("[재공고]2026년 컴퓨터 및 모니터 연간단가계약", "데스크톱컴퓨터", OTHER),
        ("서울대학교병원 [의학교육훈련비]SimMan ALS simpad 외 1건", "의학교육용마네킹", OTHER),
        ("2026년 건물화재보험 및 주차장 배상책임보험 가입", "", OTHER),
    ],
)
def test_review_cases(title: str, detail: str, expected: str) -> None:
    assert classify_notice(title, detail) == expected


def test_development_sample_keeps_equipment_recall() -> None:
    rows = list(csv.DictReader(FIXTURE.open(encoding="utf-8"), delimiter="\t"))
    equipment = [r for r in rows if r["label"] == EQUIPMENT]
    found = sum(classify_notice(r["title"], r["detail"]) == EQUIPMENT for r in equipment)
    correct = sum(classify_notice(r["title"], r["detail"]) == r["label"] for r in rows)
    assert len(rows) == 400
    assert found / len(equipment) >= 0.99
    assert correct / len(rows) >= 0.98


def test_device_purchase_with_quantity_is_equipment() -> None:
    assert classify_notice("고압산소치료기 1SET 구입(설치)", "고압산소챔버") == EQUIPMENT
    assert classify_notice("방사성의약품 자동합성장비 1대 구입", "방사성의약품") == EQUIPMENT
