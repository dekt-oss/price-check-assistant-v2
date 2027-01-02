from __future__ import annotations

import csv
import re
import sqlite3
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from purchase_price.services import purchase_deliveries as pd_svc
from purchase_price.services import purchase_notices
from purchase_price.services.track_b_model_stats import ModelStat

_SCHEMA = """
CREATE TABLE track_b_delivery_lines (
    transaction_date TEXT,
    demand_institution TEXT,
    product_class TEXT,
    manufacturer TEXT,
    model_name TEXT,
    unit_price REAL,
    quantity REAL,
    unit TEXT,
    supplier TEXT,
    business_name TEXT,
    delivery_request_number TEXT,
    product_sequence TEXT,
    change_order_number INTEGER,
    detail_code TEXT,
    identity_conflict INTEGER
)
"""

_COLS = (
    "transaction_date",
    "demand_institution",
    "product_class",
    "manufacturer",
    "model_name",
    "unit_price",
    "quantity",
    "unit",
    "supplier",
    "business_name",
    "delivery_request_number",
    "product_sequence",
    "change_order_number",
    "detail_code",
    "identity_conflict",
)


def _row(**overrides):
    base = {
        "transaction_date": "2026-05-10",
        "demand_institution": "서울대학교병원",
        "product_class": "초음파영상진단장치",
        "manufacturer": "GE Healthcare",
        "model_name": "Voluson E10",
        "unit_price": 80_000_000,
        "quantity": 1,
        "unit": "대",
        "supplier": "메디컬상사",
        "business_name": "산부인과 초음파영상진단장치 구매",
        "delivery_request_number": "D-1",
        "product_sequence": "1",
        "change_order_number": 0,
        "detail_code": "4220170101",
        "identity_conflict": 0,
    }
    return {**base, **overrides}


def _make_db(path: Path, rows: list[dict]) -> Path:
    conn = sqlite3.connect(path)
    try:
        conn.execute(_SCHEMA)
        placeholders = ",".join("?" for _ in _COLS)
        conn.executemany(
            f"INSERT INTO track_b_delivery_lines ({','.join(_COLS)}) VALUES ({placeholders})",
            [[r[col] for col in _COLS] for r in rows],
        )
        conn.commit()
    finally:
        conn.close()
    return path


def test_read_deliveries_applies_all_scope_and_safety_filters(tmp_path: Path) -> None:
    db_path = _make_db(
        tmp_path / "index.sqlite",
        [
            _row(delivery_request_number="OK-NEW", transaction_date="2026-06-01"),
            _row(
                delivery_request_number="OK-FLOOR",
                transaction_date="2025-01-01",
                unit_price=1_000_000,
                quantity=1,
            ),
            # 2024년(재작년) 제외
            _row(delivery_request_number="OLD-2024", transaction_date="2024-12-31"),
            # detail_code 42 범위 밖 제외
            _row(delivery_request_number="CODE-41", detail_code="4111540101"),
            _row(delivery_request_number="CODE-43", detail_code="4321150101"),
            # identity_conflict=1 제외
            _row(delivery_request_number="CONFLICT", identity_conflict=1),
            # 비병원 제외
            _row(delivery_request_number="NON-HOSP-1", demand_institution="경상남도"),
            _row(delivery_request_number="NON-HOSP-2", demand_institution="전남대학교 동물병원"),
            # 비모델 문구 제외
            _row(delivery_request_number="NO-MODEL-1", model_name="수요기관규격"),
            _row(delivery_request_number="NO-MODEL-2", model_name="수요기관 규격"),
            _row(delivery_request_number="NO-MODEL-3", model_name="기타물품포함"),
            _row(delivery_request_number="NO-MODEL-4", model_name="해당없음"),
            _row(delivery_request_number="NO-MODEL-5", model_name="없음"),
            _row(delivery_request_number="NO-MODEL-6", model_name=""),
            _row(delivery_request_number="NO-MODEL-7", model_name=None),
            # 비장비(소모품/단가) 제외
            _row(
                delivery_request_number="SUPPLY",
                business_name="일회용 소모품 연간 단가계약",
                product_class="주사기",
            ),
            # 빌리는 값은 1대 가격이 아니다. 「내자리스」는 사는 계약이라 남는다
            _row(delivery_request_number="LEASE-1", business_name="펄스장 장비1set 전용소모품 사용조건부 임대계약"),
            _row(delivery_request_number="LEASE-2", business_name="초음파진단장치 임차 계약"),
            _row(delivery_request_number="OK-BUY", transaction_date="2026-05-01", business_name="내자리스 2차 의료기기 구입"),
            # 단위 '식' 제외
            _row(delivery_request_number="UNIT-SIK", unit="식"),
            # 수량 < 1 제외
            _row(delivery_request_number="QTY-0", quantity=0),
            _row(delivery_request_number="QTY-HALF", quantity=0.5),
            # 단가 100만원 미만 제외
            _row(delivery_request_number="CHEAP", unit_price=999_999),
        ],
    )

    rows = pd_svc.read_deliveries(db_path, today=date(2026, 12, 26))
    assert [r["delivery_request_number"] for r in rows] == ["OK-NEW", "OK-BUY", "OK-FLOOR"]
    assert rows[0]["unit_price"] == 80_000_000 and rows[0]["quantity"] == 1
    assert rows[2]["unit_price"] == 1_000_000


def test_repairs_and_part_replacements_are_not_unit_prices(tmp_path: Path) -> None:
    names = {
        "복강경 수리": False,
        "복강경 시스템 주요부품(HD Camera Head) 교체 구입": False,
        "초음파 유지 보수": False,
        "의료기기(전동식의료용핸드피스) 구입": True,
        "노후 인공호흡기 교체 구입": True,
    }
    rows = [_row(delivery_request_number=name, business_name=name) for name in names]
    kept = pd_svc.read_deliveries(_make_db(tmp_path / "repairs.sqlite", rows), today=date(2026, 12, 26))
    assert {r["business_name"] for r in kept} == {name for name, keep in names.items() if keep}


def test_only_countable_units_give_a_unit_price(tmp_path: Path) -> None:
    """월 사용료·계약 총액은 1대 가격이 아니다(AVIEW 「월」, INFINITT PACS 「식(set)」, AccuRay D6 「일식」)."""

    dropped = {"월", "12개월", "년", "식", "일식", "1식", "식(set)"}
    priced = {"대", "SET", "ea", "점", "1대", "대(첨부규격서 참조)", "", "181"}
    unknown = {"군", "2대", "물품내역서 참조", "PRO7200B"}
    rows = [_row(delivery_request_number=unit, unit=unit) for unit in dropped | priced | unknown]
    # 숫자 단위인데 사업명 대수가 수량과 다르면 계약 총액이다
    rows.append(_row(delivery_request_number="총액", unit="182", business_name="내시경 6세트 구매 계약"))
    kept = pd_svc.read_deliveries(_make_db(tmp_path / "units.sqlite", rows), today=date(2026, 12, 26))
    assert {r["unit"] for r in kept if r["unit_price"]} == priced
    assert {r["unit"] for r in kept if r["unit_price"] is None} == unknown | {"182"}


def test_syringes_are_supplies(tmp_path: Path) -> None:
    rows = [
        _row(delivery_request_number="SYRINGE", product_class="주사기", business_name="주사기 구매"),
        _row(delivery_request_number="PUMP", product_class="정맥용주사기주입펌프", business_name="주입펌프 구매"),
    ]
    kept = pd_svc.read_deliveries(_make_db(tmp_path / "syringe.sqlite", rows), today=date(2026, 12, 26))
    assert [r["delivery_request_number"] for r in kept] == ["PUMP"]


def test_uses_and_specs_in_the_model_box_are_not_models() -> None:
    for text in ("병원용", "병원 수술용", "섬유광학식", "치과용", "외과용", "세극용", "이동용", "피스톤식"):
        assert not pd_svc.has_model(text), text
    for text in ("주변시야계", "길이접힘알루미늄", "1000병상"):
        assert not pd_svc.has_model(text), text
    for text in ("토닥이", "코끼리(고급형)", "TEST 1", "TEST 1000", "FT-1000"):
        assert pd_svc.has_model(text), text


def test_one_price_on_three_models_of_a_contract_is_blanked_but_the_purchase_stays(tmp_path: Path) -> None:
    def lines(contract, price, *models):
        return [
            _row(delivery_request_number=contract, product_sequence=str(n), model_name=model, unit_price=price)
            for n, model in enumerate(models)
        ]

    rows = pd_svc.read_deliveries(
        _make_db(
            tmp_path / "split.sqlite",
            [
                *lines("SPLIT", 13_000_000, "A1", "B2", "C3", "C3"),
                *lines("TWO", 20_000_000, "A1", "D4", "D4"),  # 모델 둘
                *lines("OTHER", 13_000_000, "A1"),  # 다른 계약의 같은 단가
            ],
        ),
        today=date(2026, 12, 26),
    )
    assert len(rows) == 8
    assert {r["delivery_request_number"] for r in rows if r["unit_price"] is None} == {"SPLIT"}
    assert sum(r["unit_price"] is None for r in rows) == 4
    models = {m["model_name"]: m for m in pd_svc.by_model(rows)}
    assert (models["A1"]["count"], models["A1"]["low"], models["A1"]["high"]) == (2, 13_000_000, 20_000_000)
    assert models["B2"]["count"] == 0 and models["B2"]["median"] is None and not models["B2"]["mixed"]


def test_change_order_keeps_highest_order_and_drops_cancelled_lines(tmp_path: Path) -> None:
    db_path = _make_db(
        tmp_path / "changes.sqlite",
        [
            # 같은 납품요구·순번: 숫자 변경차수 10이 2보다 크다
            _row(delivery_request_number="D1", product_sequence="1", change_order_number=0, unit_price=40_000_000),
            _row(delivery_request_number="D1", product_sequence="1", change_order_number=2, unit_price=45_000_000),
            _row(delivery_request_number="D1", product_sequence="1", change_order_number=10, unit_price=50_000_000),
            # 변경차수 1에서 수량이 0이 되어 취소된 경우 이전 차수도 남지 않아야 한다
            _row(delivery_request_number="D2", product_sequence="1", change_order_number=0, quantity=2, unit_price=60_000_000),
            _row(delivery_request_number="D2", product_sequence="1", change_order_number=1, quantity=0, unit_price=60_000_000),
            # 음수 수량 취소도 동일
            _row(delivery_request_number="D3", product_sequence="1", change_order_number=0, quantity=1, unit_price=70_000_000),
            _row(delivery_request_number="D3", product_sequence="1", change_order_number=1, quantity=-1, unit_price=70_000_000),
        ],
    )

    rows = pd_svc.read_deliveries(db_path, today=date(2026, 12, 26))
    assert [(r["delivery_request_number"], r["change_order_number"], r["unit_price"]) for r in rows] == [
        ("D1", 10, 50_000_000)
    ]


def test_load_deliveries_fails_when_r2_is_not_configured_or_has_no_snapshot() -> None:
    def _boom():
        raise AssertionError("R2 미설정일 때 스냅샷을 열면 안 된다")

    with pytest.raises(RuntimeError):  # 빈 목록이면 화면이 「납품 기록이 없습니다」라고 말한다
        pd_svc.load_deliveries(SimpleNamespace(r2_configured=False), snapshot=_boom)
    with pytest.raises(RuntimeError):
        pd_svc.load_deliveries(SimpleNamespace(r2_configured=True), snapshot=lambda: (None, None))


def test_load_deliveries_reads_snapshot_and_pointer_as_of(tmp_path: Path) -> None:
    db_path = _make_db(tmp_path / "ok.sqlite", [_row()])
    rows, as_of = pd_svc.load_deliveries(
        SimpleNamespace(r2_configured=True),
        snapshot=lambda: (db_path, {"data_as_of": "2026-12-25"}),
        today=date(2026, 12, 26),
    )
    assert len(rows) == 1 and rows[0]["model_name"] == "Voluson E10" and as_of == "2026-12-25"


def test_load_deliveries_lets_storage_errors_through_instead_of_reporting_no_deliveries() -> None:
    def _down():
        raise OSError("r2 down")

    with pytest.raises(OSError):
        pd_svc.load_deliveries(SimpleNamespace(r2_configured=True), snapshot=_down)


def test_for_item_and_by_model_compute_median_range_and_latest() -> None:
    deliveries = [
        {
            "date": "2026-06-10",
            "product_class": "인공호흡기",
            "manufacturer": "Drager",
            "model_name": "EVITA V800",
            "unit_price": 60_000_000,
        },
        {
            "date": "2026-05-01",
            "product_class": "인공호흡기",
            "manufacturer": "Drager",
            "model_name": "EVITA V800",
            "unit_price": 40_000_000,
        },
        {
            "date": "2026-04-01",
            "product_class": "인공호흡기",
            "manufacturer": "Hamilton",
            "model_name": "HAMILTON-C6",
            "unit_price": 55_000_000,
        },
        {
            "date": "2026-07-01",
            "product_class": "초음파영상진단장치",
            "manufacturer": "GE",
            "model_name": "Voluson E10",
            "unit_price": 90_000_000,
        },
    ]

    item_rows = pd_svc.for_item(deliveries, "인공호흡기")
    assert len(item_rows) == 3

    models = pd_svc.by_model(item_rows)
    assert models == [
        {
            "model_name": "EVITA V800",
            "manufacturer": "Drager",
            "count": 2,
            "median": 50_000_000,
            "low": 40_000_000,
            "high": 60_000_000,
            "mixed": False,
            "latest": "2026-06-10",
        },
        {
            "model_name": "HAMILTON-C6",
            "manufacturer": "Hamilton",
            "count": 1,
            "median": 55_000_000,
            "low": 55_000_000,
            "high": 55_000_000,
            "mixed": False,
            "latest": "2026-04-01",
        },
    ]


def test_by_model_marks_prices_five_times_apart_as_possibly_bundled() -> None:
    def mixed(*prices):
        (entry,) = pd_svc.by_model([{"model_name": "M50", "unit_price": price} for price in prices])
        assert entry["count"] == len(prices)
        return entry["mixed"]

    assert mixed(5_600_000, 7_750_000, 123_500_000) and mixed(1_000_000, 5_000_000)
    assert not mixed(1_000_000, 4_999_999) and not mixed(5_600_000)


def test_unnamed_deliveries_keep_only_equipment_without_a_model(tmp_path: Path) -> None:
    mri = {
        "detail_code": "4220160101",
        "product_class": "자기공명전산화단층촬영장치(MRI)",
        "business_name": "자기공명영상촬영장치 구매",
        "model_name": "수요기관규격",
        "unit_price": 2_000_000_000,
        "unit": "식",
    }
    db_path = _make_db(
        tmp_path / "unnamed.sqlite",
        [
            _row(**mri, delivery_request_number="OTHER-NEW", transaction_date="2026-09-01", supplier="지이헬스케어코리아 주식회사"),
            _row(**mri, delivery_request_number="SAME-OLD", transaction_date="2021-06-21", supplier="지멘스헬시니어스주식회사"),
            _row(**mri, delivery_request_number="SAME-NEW", transaction_date="2026-01-15", supplier="지멘스헬시니어스주식회사"),
            _row(**{**mri, "model_name": None}, delivery_request_number="CHANGED", change_order_number=2, transaction_date="2022-01-01"),
            _row(**{**mri, "unit_price": 1}, delivery_request_number="CHANGED", change_order_number=10, transaction_date="2022-02-01"),
            # 나중 차수에 모델명이 적히면 모델 있는 거래다
            _row(**mri, delivery_request_number="NAMED-LATER"),
            _row(**{**mri, "model_name": "SIGNA Hero"}, delivery_request_number="NAMED-LATER", change_order_number=1),
            _row(**{**mri, "model_name": "MAGNETOM Vida"}, delivery_request_number="NAMED"),
            _row(**{**mri, "business_name": "MRI 교체수리"}, delivery_request_number="REPAIR"),
            _row(**{**mri, "business_name": "의료장비 MRI 임대 계약"}, delivery_request_number="LEASE"),
            _row(**{**mri, "unit": "월"}, delivery_request_number="MONTHLY"),
            _row(**{**mri, "unit_price": 38_000_000}, delivery_request_number="CHEAP"),
            _row(**mri, delivery_request_number="NOT-HOSPITAL", demand_institution="해군군수사령부"),
            _row(**{**mri, "detail_code": "4220150101"}, delivery_request_number="OTHER-CODE"),
        ],
    )

    rows = pd_svc.unnamed_deliveries(db_path, "4220160101", "지멘스헬시니어스(주)")

    assert [(r["delivery_request_number"], r["same_company"]) for r in rows] == [
        ("SAME-NEW", True),
        ("SAME-OLD", True),
        ("OTHER-NEW", False),
    ]
    assert not any(r["same_company"] for r in pd_svc.unnamed_deliveries(db_path, "4220160101"))
    assert pd_svc.unnamed_deliveries(db_path, "4299999999") == []


def _stats(code: str, name: str, *models: str) -> list[ModelStat]:
    return [ModelStat(m, m, 1, "", 1, code, name, 1.0) for m in models]


def test_equipment_codes_need_enough_agreeing_models(tmp_path: Path) -> None:
    path = tmp_path / "trends.sqlite"
    models = {
        "인공호흡기": ["vent1", "vent2", "vent3", "vent4"],
        "양압흡입기": ["cpap1", "cpap2", "cpap3"],  # 전부 인공호흡기 코드: 코드가 더 넓다
        "주입기": ["inj1", "inj2", "inj3"],  # 그 코드에서 거래된 모델 23개 중 3개
        "갈림": ["mix1", "mix2", "mix3", "mix4"],
        "근거부족": ["few1", "few2"],
        "의료기기아님": ["non1", "non2", "non3"],
    }
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE trends (major, model)")
    db.executemany("INSERT INTO trends VALUES (?, ?)", [(major, m) for major, ms in models.items() for m in ms])
    db.commit()
    db.close()
    stats = [
        *_stats("4227220901", "인공호흡기", *models["인공호흡기"], *models["양압흡입기"]),
        *_stats("4222200101", "의약품주입펌프", *models["주입기"], *(f"pump{i}" for i in range(20))),
        *_stats("4200000001", "가", "mix1", "mix2"),
        *_stats("4200000002", "나", "mix3", "mix4"),
        *_stats("4200000003", "다", *models["근거부족"]),
        *_stats("4110000001", "라", *models["의료기기아님"]),
    ]

    assert pd_svc.equipment_codes(path, stats) == {
        "인공호흡기": {"detail_code": "4227220901", "product_class": "인공호흡기", "models": 4, "share": 1.0}
    }
    assert pd_svc.equipment_codes(path, None) == {}


def test_equipment_codes_prefers_curated_links_over_votes(tmp_path: Path) -> None:
    path = tmp_path / "trends.sqlite"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE trends (major, model)")
    db.executemany(
        "INSERT INTO trends VALUES (?, ?)",
        [("혈관조영촬영장치", f"angio{i}") for i in range(4)],
    )
    db.commit()
    db.close()

    expected = {
        "혈관조영촬영장치": {
            "detail_code": "4220349801",
            "product_class": "거치형디지털식순환기용엑스선투시진단장치",
        }
    }
    # 투표 없이도 표에 있는 장비가 이어지고, 추세 자료에 없는 표의 장비(예: 안압계)는 결과에 없다.
    assert pd_svc.equipment_codes(path, None) == expected
    # 자동 투표가 다른 번호로 통과해도 표가 이긴다.
    wrong_votes = _stats("4299999999", "다른품목", "angio0", "angio1", "angio2", "angio3")
    assert pd_svc.equipment_codes(path, wrong_votes) == expected


def test_equipment_links_csv_is_valid() -> None:
    csv_path = Path(__file__).resolve().parents[1] / "data" / "equipment_links.csv"
    with csv_path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == ["major_code", "major", "detail_code", "product_class"]
        rows = list(reader)
    assert rows
    major_codes, majors, detail_codes = set(), set(), set()
    for row in rows:
        assert all((row[col] or "").strip() for col in reader.fieldnames), row
        assert re.fullmatch(r"42\d{8}", row["detail_code"]), row
        assert row["major_code"] not in major_codes, row
        assert row["major"] not in majors, row
        assert row["detail_code"] not in detail_codes, row
        major_codes.add(row["major_code"])
        majors.add(row["major"])
        detail_codes.add(row["detail_code"])


def test_notices_for_detail_code_keep_equipment_only() -> None:
    def notice(no: str, posted: str, **extra):
        base = {"kind": "bid", "notice_no": no, "posted": posted, "institution": "서울대학교병원", "title": f"MRI {no}"}
        return {**base, "detail_name": "MRI", "detail_code": "4220160101", "category": "equipment", **extra}

    rows = purchase_notices.purchases(
        [
            notice("A", "2025-01-01"),
            notice("B", "2026-01-01"),
            notice("C", "2026-02-01", category="supply"),
            notice("D", "2026-03-01", detail_code="4220150101"),
            notice("E", "2026-04-01", detail_code=None),
            notice("F", "2026-05-01", title="3D Deep Learning Upgrade 구매"),
            notice("G", "2026-06-01", title="MRI 부품 교체 및 수리"),
            notice("H", "2026-07-01", title="의료장비 MRI 임대 입찰 공고"),
            notice("I", "2026-08-01", title="[금융리스] MRI 구매 설치"),
        ],
        [],
    )

    assert len(rows) == 9  # 전체 구매 목록에서는 빼지 않는다
    assert [r["notice_no"] for r in purchase_notices.for_detail_code(rows, "4220160101")] == ["I", "B", "A"]
    assert purchase_notices.for_detail_code(rows, "") == []
