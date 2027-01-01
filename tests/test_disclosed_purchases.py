import sqlite3
from contextlib import closing
from decimal import Decimal
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from purchase_price.services import disclosed_purchases as h
from purchase_price.services import maintenance_cost as m
from purchase_price.services import search_routing as sr
from purchase_price.ui import table_actions

MRI_NAME = "(출연금) (의료기기) 영상의학과 초전도자석식전신용자기공명전산화단층촬영장치 1set 구매"


@pytest.mark.parametrize(("name", "amount", "kinds", "units"), [
    (MRI_NAME, 3_700_000_000, ["MRI"], 1),
    ("EO가스 멸균기 2SET 구입", 100_000_000, ["멸균기"], 2),
    ("방사선종양학과 선형가속기 시스템 2SET 구매(출연금)", 7_300_000_000, ["선형가속기"], 2),
    ("핵의학과 양전자방출전산화단층촬영장치(PET-CT) 1SET", 3_800_000_000, ["감마카메라·PET"], 1),
    ("자동 심장충격기 10대 구입", 20_000_000, ["AED"], 10),
    ("저출력 심장 충격기 구매", 3_000_000, ["AED"], None),
    ("심장충격기 2대 구매", 30_000_000, ["제세동기"], 2),
    ("세극등 현미경 1대 구입", 30_000_000, ["세극등"], 1),
    ("치과용 전산화 단층 촬영 엑스선 장치 구매", 150_000_000, ["치과용 CT"], None),
    ("거치형 디지털식 순환기용 엑스선 투시 진단장치 구매", 1_500_000_000, ["혈관조영장치"], None),
    ("인공호흡기 외 2종 구매", 90_000_000, ["인공호흡기"], None),
    ("환자감시장치 5대 구매", 60_000_000, ["환자감시장치"], 5),
])
def test_equipment_purchases(name, amount, kinds, units):
    found = h.classify(name, amount)
    assert (found["kinds"], found["units"]) == (kinds, units)


@pytest.mark.parametrize("name", [
    "INGENIO MRI & ACCOLADE MRI SR PACEMAKER 구매", "MRI용 귀마개 외 1 건", "의료장비(MRI 1대) 유지보수",
    "전산화단층모의치료기 Tube 교체", "내시경 침대", "내시경세척기 5SET 임대차 계약", "인공신장기 여과기(FX Cordiax 60)",
    "다회용(3일) 심전도검사 판독서비스", "이식형 심장충격기", "복강경용 투관침 구매", "심폐기용 캐뉼러",
    "초음파영상진단장치 프로브 구매", "환자감시장치 외 12종 구매", "진단용 엑스선장치 진료대 구매", "일회용 내시경 올가미",
    "재사용가능 내시경 결석 적출기", "개인용혈액응고시간검사지",
    "TRANSFLUX CT 외 3 건", "전산화단층촬영장치의 X-ray Tube구매",
    "2022년도 지역거점공공병원 기능보강사업 의료장비(C-ARM테이블) 구매 계약",
    "2024년 기능보강사업 국고 의료장비(C Arm테이블) 구매계약",
    "체외막산소공급 시뮬레이터", "3차 의료장비 구매_전동식인공심폐소생기(3)", "다빈치 로봇수술기 소유권 이전 계약",
    "OTSC TWIN GRASPER_전규격(OVESCO ENDOSCOPY AG)", "KLOTPAD(ROBOT/ENDOSCOPIC)",
    "대장내시경 시범사업 참여기관 및 검진기관 인터뷰", "내시경실, 영상의학과 내시경바지 외 2건 구입",
    "ENDOSCOPIC CABINET 외 1 건", "내시경 홀딩시스템 1대 구입", "내시경실 내시경세척기 1set 구입",
    "내시경전달시스템", "재사용가능 내시경 흡인기", "ACTICLOT [복강경]",
    "Vital Sings ECG Paper (MAC2000) 등 3종", "48시간 이상 심전도검사 판독(모비케어 MC200M) 구입",
    "Factor 7(Coagulation Factor 7)", "백혈구여과제거적혈구(F-RBC)(400CC) X2112 외 6종",
    "CAPSULE ENDOSCOPY (의료용캡슐내시경,MC1200,선별급여) 외 1 건", "CCX Blood Gas Control 3/6 #N48903 외 3종",
    "FHD CAMERA SYSTEM FOR SLIT LAMP", "벽체 신설(폐기능검사실, 심전도실)", "심폐기계중환자실 공기조화기 조달 구매",
])
def test_not_an_equipment_purchase(name):
    assert h.classify(name, 500_000_000) is None


REPRESENTATIVE = {
    "MRI": ["초전도 자기공명영상장치", "MAGNETOM Vida 3.0T"],
    "감마카메라·PET": ["감마카메라", "PET-CT"],
    "혈관조영장치": ["혈관조영장치", "Angiography System"],
    "유방촬영장치": ["유방촬영장치", "Mammography"],
    "골밀도측정기": ["골밀도측정기"],
    "치과용 CT": ["치과용 CT", "Cone Beam CT"],
    "CT": ["전산화단층촬영장치", "CT SIMULATOR"],
    "C-arm": ["C-arm 장비", "엑스선 투시촬영장치"],
    "엑스선촬영장치": ["디지털 엑스선촬영장치", "X-ray system"],
    "선형가속기": ["선형가속기", "LINAC"],
    "초음파영상진단장치": ["초음파영상진단장치", "Ultrasound system"],
    "내시경": ["전자내시경 시스템", "video endoscope", "복강경 시스템"],
    "수술로봇": ["다빈치 로봇수술기", "da Vinci Xi system"],
    "AED": ["자동심장충격기", "AED"],
    "제세동기": ["제세동기", "Defibrillator"],
    "인공호흡기": ["인공호흡기", "Ventilator"],
    "마취기": ["마취기", "Anesthesia machine"],
    "환자감시장치": ["환자감시장치", "Patient monitor"],
    "투석기": ["혈액투석기", "CRRT"],
    "체외순환·에크모": ["인공심폐기", "ECMO"],
    "체외충격파": ["체외충격파 쇄석기", "체외충격파치료기(ESWT)"],
    "멸균기": ["고압증기멸균기", "Sterilizer"],
    "의약품주입펌프": ["의약품주입펌프", "시린지 주입펌프", "Syringe pump", "Infusion pump"],
    "의료용침대": ["전동침대", "ICU bed"],
    "수술대": ["수술대", "Operating table"],
    "무영등": ["무영등", "Surgical light"],
    "초음파수술기": ["초음파수술기", "Ultrasonic surgical unit"],
    "전기수술기": ["전기수술기", "Electrosurgical unit"],
    "심전도기": ["심전도기", "ECG", "Holter"],
    "의료용흡인기": ["의료용 흡인기", "Suction unit"],
    "보육기·유아가온기": ["보육기", "Infant warmer"],
    "황달치료기": ["황달치료기", "Phototherapy"],
    "황달측정기": ["황달측정기", "Bilirubin meter"],
    "체온조절장치": ["체온조절장치"],
    "세극등": ["세극등", "Slit lamp"],
    "수술현미경": ["수술현미경", "Operating microscope"],
    "현미경": ["광학현미경", "Microscope"],
    "레이저": ["레이저 수술기", "Laser system"],
    "안저카메라·OCT": ["안저카메라", "광간섭단층촬영기", "6차 의료장비 구매_광간섭단층혈관촬영기(1)"],
    "안압계": ["안압계", "Tonometer"],
    "검안·시야검사기": ["자동 굴절력 검사기", "시야검사계"],
    "백내장·유리체수술기": ["백내장 수술기", "Phaco system"],
    "이비인후·청력": ["청력검사기"],
    "폐기능검사기": ["폐기능검사기"],
    "재활로봇": ["보행훈련 로봇"],
    "물리치료기": ["간섭파 치료기", "CPM"],
    "치과장비": ["치과용 유니트 체어", "Unit chair"],
    "유세포분석기": ["유세포분석기", "Flow cytometer"],
    "염기서열분석기": ["염기서열분석기", "Sequencer"],
    "질량분석기": ["질량분석기", "Mass spectrometer"],
    "혈액가스분석기": ["혈액가스분석기", "Blood gas analyzer"],
    "유전자증폭기": ["유전자증폭기", "Real-time PCR system"],
    "혈구·응고분석기": ["혈구분석기", "Coagulation analyzer"],
    "생화학·면역분석기": ["생화학 자동분석기", "Immunoassay analyzer"],
    "체성분분석기": ["체성분분석기", "Body composition analyzer"],
    "배양기": ["세포배양기", "CO2 incubator"],
    "염색기": ["자동염색기", "Stainer"],
    "원심분리기": ["원심분리기", "Centrifuge"],
    "의료용냉동고": ["혈액 냉동고", "Deep freezer"],
    "의료용냉장고": ["시약 냉장고", "시약냉장고", "혈액 보관 냉장고"],
    "정맥진단기": ["정맥탐지기", "Vein finder"],
    "채혈자동화시스템": ["자동채혈 시스템"],
    "혈소판교반기": ["혈소판교반기"],
    "전혈혼합기": ["전혈혼합기"],
    "튜브봉합기": ["튜브봉합기"],
    "조제기": ["자동 정제 조제기", "ATC 장비"],
    "PACS": ["PACS 구축", "PACS", "의료영상저장전송장치"],
}


def test_no_exclusion_word_hides_a_device_name():
    assert set(REPRESENTATIVE) == set(h._FLOOR)
    wrong = {name: h.item_kind(name) for kind, names in REPRESENTATIVE.items() for name in names
             if h.item_kind(name) != kind}
    assert wrong == {}


@pytest.mark.parametrize("name", [
    "6차 의료장비 구매_광간섭단층혈관촬영기(1)", "Retina Angiography System",
    "DA VINCI XI ENDOSCOPE WITH CAMERA, 8 MM, 0 DEGRE",
])
def test_not_mistaken_for_angiography_or_robot(name):
    assert not {"혈관조영장치", "수술로봇"} & set((h.classify(name, 900_000_000) or {"kinds": []})["kinds"])


@pytest.mark.parametrize(("name", "kind"), [
    ("WARMER CABINET&STERILIZER 외 1 건", "멸균기"), ("고속 냉장 원심분리기, Swing-bucket rotor포함", "원심분리기"),
    ("(1그룹) 의료장비(자동심폐기) 구매", "체외순환·에크모"),
])
def test_real_equipment_names_stay(name, kind):
    assert h.classify(name, 20_000_000)["kinds"] == [kind]


def test_floor_amount_bundle_and_item_kind():
    assert h.classify("MRI 구매", 499_000_000) is None and h.classify("CT 구매", 149_000_000) is None
    assert h.classify("MRI 구매", 500_000_000) and h.classify("CT 구매", 150_000_000)
    assert h.classify("PACS 유지 장비", 100_000_000) is None  # a contract name needs the purchase words
    assert h.classify("환자감시장치 2대 및 제세동기 1대", 50_000_000) == {
        "kinds": ["제세동기", "환자감시장치"], "units": None, "bundle": True}
    assert h.item_kind("이식형 심장충격기") is None and h.item_kind(None) is None
    assert h.item_kind("원심분리방식 자동 혈액성분 분리장치") is None


# 식약처 품목명 (names.json, 글자 그대로), 그 평소 이름, 종류
@pytest.mark.parametrize(("official", "common", "kind"), [
    ("치료용 하전입자 가속장치", ("선형가속기", "리니악", "LINAC"), "선형가속기"),
    ("양전자 방출·전산화 단층 엑스선 조합 촬영장치", ("PET-CT", "PET/CT", "펫시티"), "감마카메라·PET"),
    ("단일광자 방출 전산화 단층 엑스선 조합 촬영장치", ("SPECT", "SPECT-CT"), "감마카메라·PET"),
    ("거치형 디지털식 순환기용 엑스선 투시 진단장치", ("혈관조영장치", "혈관조영기", "앤지오"), "혈관조영장치"),
    ("디지털 유방 촬영용 엑스선 장치", ("유방촬영장치", "유방촬영기", "맘모그래피"), "유방촬영장치"),
    ("고투과성 인공 신장기", ("혈액투석기", "투석기", "CRRT"), "투석기"),
    ("인공 심폐장치", ("에크모", "ECMO"), "체외순환·에크모"),
    ("틈새등 현미경", ("세극등", "세극등현미경"), "세극등"),
    ("심전계", ("심전도기", "심전도계"), "심전도기"),
    ("범용상온 원심분리장치", (), "원심분리기"),
    ("비디오 연성 대장경", (), "내시경"),
    ("치과용 전산화 단층 촬영 엑스선 장치", (), "치과용 CT"),
])
def test_official_and_everyday_names_reach_the_kind(official, common, kind):
    assert h.item_kind(official) == kind
    for name in common:
        assert sr.official_item_name(name) == official


def _purchase(name, amount, units=1, org="가상병원", kinds=("MRI",), signed="2026-01-01"):
    return {"org": org, "name": name, "amount": amount, "units": units, "bundle": False, "signed": signed,
            "vendor": "가상메디칼 주식회사, 홍길동", "kinds": list(kinds)}


def test_snapshot_and_old_snapshot(tmp_path):
    path = tmp_path / "s.sqlite"
    rows = [_purchase("MAGNETOM ABC-100 MRI 1대", 200), _purchase("MRI 구매", 300, signed="2026-02-01")]
    m.build([], path, data_as_of="2027-01-01", purchases=rows)
    found = h.lookup(path, kind="MRI", model="ABC100")
    assert [r["amount"] for r in found["model_rows"]] == [200]
    assert [r["amount"] for r in found["kind_rows"]] == [300, 200]
    assert found["kind_rows"][0]["vendor"] == "가상메디칼 주식회사"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("DROP TABLE purchases; DROP TABLE purchase_kinds")
    assert h.lookup(path, kind="MRI", model="ABC100") == {"model_rows": [], "kind_rows": []}


def _tab(found, item_names, model, trades, broken=False) -> None:  # runs as its own script
    from unittest.mock import patch

    from purchase_price.ui import disclosed_purchases as view

    def load():
        if broken:
            raise OSError("secret detail")
        return "x"

    with patch.object(view.maintenance_ui, "snapshot_path", load), patch.object(
            view.service, "lookup", lambda *a, **k: found):
        view.render(item_names=item_names, model=model, trades=trades, key="t")


def _run(*args, **kwargs):
    app = AppTest.from_function(_tab, args=args, kwargs=kwargs).run(timeout=60)
    assert not app.exception
    return app, " ".join(item.value for item in [*app.markdown, *app.caption])


def test_model_rows_else_same_kind_else_nothing():
    mine = _purchase("ABC100 MRI", 1_000)
    app, text = _run({"model_rows": [mine], "kind_rows": [mine, _purchase("MRI", 2_000)]}, ["CT"], "ABC100", [])
    assert "병원 공시 구매 · ABC100 1건" in text and "같은 종류 장비입니다." not in text
    assert 'data-scope="model" data-rows="1"' in text
    bundle = {**_purchase("MRI 외", 5_000, units=None), "bundle": True}
    app, text = _run({"model_rows": [], "kind_rows": [bundle]}, ["자기공명영상장치"], "X100", [])
    assert "병원 공시 구매 · MRI 1건" in text and "같은 종류 장비입니다." in text and 'data-scope="kind"' in text
    assert app.dataframe[0].value["대수"][0] == "여러 품목" and app.dataframe[0].value["업체"][0] == "가상메디칼, 홍길동"
    for args in (({"model_rows": [], "kind_rows": []}, ["MRI"], None, []), (None, [None], None, [])):
        app, text = _run(*args)
        assert not app.dataframe and not text
    app, text = _run(None, ["MRI"], None, [], broken=True)
    assert not app.dataframe and not text


def test_trade_shown_above_is_left_out():
    trade = SimpleNamespace(institution="재단 가상병원", total_amount=Decimal(1_000), unit_price=Decimal(500),
                            quantity=Decimal(2), transaction_date="2026-02-15")  # 45 days after the contract
    rows = [_purchase("MRI", 1_000), _purchase("MRI", 2_000)]
    app, _ = _run({"model_rows": [], "kind_rows": rows}, ["MRI"], None, [SimpleNamespace(trade=trade)])
    assert list(app.dataframe[0].value["계약금액(원)"]) == [2_000]
    for day in ("2026-02-16", "2023-01-01", ""):
        trade.transaction_date = day
        app, _ = _run({"model_rows": [], "kind_rows": rows}, ["MRI"], None, [SimpleNamespace(trade=trade)])
        assert list(app.dataframe[0].value["계약금액(원)"]) == [1_000, 2_000], day


def test_only_a_contract_name_cell_opens_and_resets_the_table():
    from purchase_price.ui import disclosed_purchases as view

    opened = []
    state = {"b::v0": {"selection": {"rows": [], "cells": [(1, "계약금액(원)")]}}}
    callback = view._name_pick("b", opened.append, state)
    callback()
    assert not opened and "b::version" not in state
    state["b::v0"] = {"selection": {"rows": [], "cells": [(1, "계약명")]}}
    callback()
    assert opened == [1] and state["b::version"] == 1
    state["b::v1"] = {"selection": {"rows": [], "cells": [(0, "모델")]}}
    callback()
    assert opened == [1, 0]


def test_middle_value_only_when_models_are_close():
    from purchase_price.ui import disclosed_purchases as view

    def rows(*prices):
        return [_purchase("MRI", price * 2, units=2) for price in prices]

    assert view.price_line(rows(100, 200)) == ""
    assert "가운데 값 <b>200원</b> · 최저 ~ 최고 100원 ~ 400원 (대수가 적힌 3건)" in view.price_line(rows(100, 200, 400))
    wide = view.price_line(rows(100, 200, 401))
    assert "가운데 값 <b>" not in wide and "기종 차이가 커서" in wide


def test_a_known_model_shows_although_the_trade_above_overlaps():
    trade = SimpleNamespace(institution="가상병원", total_amount=Decimal(1_000), unit_price=Decimal(1_000),
                            quantity=Decimal(1), transaction_date="2026-01-01")
    rows = [_purchase("MRI 도입", 1_000), {**_purchase("MRI 구매", 1_000), "model": "AB-1"}]
    for scope in ("model_rows", "kind_rows"):
        found = {"model_rows": [], "kind_rows": [], scope: rows}
        app, text = _run(found, ["MRI"], "AB-1", [SimpleNamespace(trade=trade)])
        assert list(app.dataframe[0].value["계약명"]) == ["MRI 구매"]
        assert "모델을 아는 계약은 위 거래와 겹쳐도 보입니다." in text


def test_repair_words_are_not_a_purchase():
    assert h.classify("(세종)[장비수선비] ESU battrey pack", 5_000_000) is None


def test_has_rows_matches_what_the_tab_draws(monkeypatch):
    from purchase_price.ui import disclosed_purchases as view

    def has_rows(found):
        monkeypatch.setattr(view.maintenance_ui, "snapshot_path", lambda: "x")
        monkeypatch.setattr(view.service, "lookup", lambda *a, **k: found)
        return view.has_rows(item_names=["MRI"], model=None, trades=[])

    assert has_rows({"model_rows": [], "kind_rows": [_purchase("MRI", 1_000)]})
    assert not has_rows({"model_rows": [], "kind_rows": []})
    assert not has_rows(None)


@pytest.mark.parametrize("content", ["의료소모품", "검사재료", "약국재료", "주사약품", "방사선재료", "검사수수료",
                                     "건물유지보수비", "2024년도 정규 단가계약 의뢰(검사재료)"])
def test_content_of_consumables_is_not_a_purchase(content):
    assert h.classify("WALL SUCTION UNIT 외 3 건", 5_000_000, content) is None


def test_content_picks_the_item_of_a_group_or_names_the_device():
    group = "의료장비 일반엑스선촬영기 등 16종 46점 구매"
    assert h.classify(group, 23_000_000, "소아청소년과 체성분분석기 1점 구매") == {
        "kinds": ["체성분분석기"], "units": 1, "bundle": False}
    assert h.classify(group, 46_000_000, "소화기내시경센터 내시경보관장 2점 구매") is None
    assert h.classify(group, 900_000_000, "외과 내시경스코프(상부11, 대장7) 18점 구매")["units"] is None
    assert h.classify("의료장비 구매", 20_000_000, "환자감시장치 1대") == {
        "kinds": ["환자감시장치"], "units": 1, "bundle": False}
    assert h.classify("의료장비(내시경세척기) 구매", 14_500_000, "내시경scope 세척용") is None
    assert h.classify("약품냉장고 구매", 2_000_000, "약품냉장고 구매_CS-200P")


KNOWN = h.known_models([("BA400", "Biosystems", "생화학분석기"), ("MX 850", "Philips", "환자감시장치"),
                        ("3000", "x", "x"), ("TE-1", "y", None)])


@pytest.mark.parametrize(("name", "kinds", "expected"), [
    ("환자감시장치(PVM-4761) 구매", [], ("PVM-4761", None)),
    ("환자감시장치(CM120) 3SET", [], ("CM120", None)),
    ("홀터심전계(모비케어 MC200M) 1종 4점", [], ("MC200M", None)),
    ("환자감시장치(PHILIPS/MX850)", ["환자감시장치"], ("MX 850", "Philips")),
    ("고주파전기수술기(CELON ELITE ESG-200)", [], ("ESG-200", None)),
    ("전기 수술기 (Valleylab FT10)", [], ("FT10", None)),
    ("체성분 분석기(Inbody 770S) InBody770S", [], ("InBody770S", None)),
    ("형광현미경(BA400) 카메라", ["현미경"], ("BA400", None)),  # the ledger's BA400 is another device
    ("PVM-4761 및 CM120 외 2종", [], None),
])
def test_model_written_in_the_name(name, kinds, expected):
    assert h.model_in_name(name, KNOWN, kinds) == expected


@pytest.mark.parametrize("word", [
    "[CC2025-12]", "[P2025-002]", "[R2021-010]", "[Z2022-001]", "[D2023-05-039]", "R2021-007", "N48903",
    "KNUH2019-05-030", "1set", "3MOTOR", "5Room", "2.7MM", "230V", "670nm", "6000CPM", "10000cell", "4K", "3D",
    "ICG", "CO2", "ETCO2", "SPO2", "8/9.8FR", "3.0T", "128ch", "COVID19", "FA-45-30-11", "X2112", "NPU275",
    "URETEROSCOPE6.7", "U-TBI3-TILTING 추가",
])
def test_not_a_model(word):
    assert h.model_in_name(f"의료장비 {word} 구매", KNOWN) is None


def _bought(**changes):
    return {"org": "강원대학교병원", "name": "약품냉장고 구매", "amount": 8_250_000, "signed": "2026-03-10",
            "kinds": ["의료용냉장고"], "vendor": "가상메디칼(주)", **changes}


def _trade(**changes):
    return {"institution": "강원대학교병원", "date": "2026-03-01", "total_amount": 8_250_000.0, "item": "약품냉장고",
            "title": "약품냉장고 구매", "model": "CS-1", "maker": "가상", "quantity": 3.0, "unit_price": 2_750_000.0,
            **changes}


def test_trade_of_the_same_purchase():
    assert h.match_trades(_bought(), [_trade()]) == ("CS-1", "가상", 3)
    for wrong in (dict(institution="강원대학교", title="69002", item="실험실습기자재"), dict(total_amount=1.0),
                  dict(date="2026-01-01"), dict(item="원심분리기", title="원심분리기"), dict(model="")):
        assert h.match_trades(_bought(), [_trade(**wrong)]) is None, wrong
    assert h.match_trades(_bought(), [_trade(), _trade(model="CS-2")]) is None
    assert h.match_trades({**_bought(), "bundle": True}, [_trade()]) is None
    assert h.same_org("근로복지공단", "근로복지공단 창원병원")
    assert not h.same_org("서울대학교병원", "분당서울대학교병원")
    assert not h.same_org("국민건강보험공단", "국민건강보험공단 일산병원")


def _notice(**changes):
    return {"notice_no": "1", "institution": "강원대학교병원", "posted": "2026-02-20", "title": "약품냉장고 구매",
            "item": "약품냉장고", "award_amount": 8_250_000, "winner": "주식회사 가상메디칼", **changes}


def test_notice_of_the_same_purchase():
    later = _notice(notice_no="2", posted="2026-03-01")
    assert h.match_notice(_bought(), [_notice(), later])["notice_no"] == "2"
    assert h.match_notice(_bought(), [_notice(award_amount=None, winner=None)])
    defibrillator = _bought(name="제세동기 구매", amount=48_900_000, kinds=["제세동기"])
    assert h.match_notice(defibrillator, [_notice(title="내시경스코프(위)", item="내시경", award_amount=48_900_000)]) is None
    ultrasound = _bought(name="초음파진단기 구매", amount=11_500_000, kinds=["초음파영상진단장치"])
    assert h.match_notice(ultrasound, [_notice(title="초음파진단기 구매", item="초음파영상진단장치",
                                               award_amount=232_000_000)]) is None
    generic = _bought(name="의료장비 구매")
    assert h.match_notice(generic, [_notice(title="의료장비 구매", item=None, award_amount=None)]) is None
    assert h.match_notice(_bought(), [_notice(posted="2025-01-01")]) is None


FULL = {**_purchase("<b>MRI</b> [x](y)", 2_000, units=2), "model": "AB-1<i>", "maker": "<m>",
        "model_source": "나라장터", "content": "<script>", "why": "사유", "dept": "영상의학과",
        "period": "2026-01-01 ~ 2026-12-31", "estimate": 3_000, "notice_url": "javascript:alert(1)",
        "org_page": "https://alio.go.kr/x", "specs": [['규격"서', "https://www.g2b.go.kr/a?b=1&c=2"]],
        "bidders": [[1, "<업체>", 1_000], [None, "주식회사 둘", None], [2, "홍길동", 5]]}


def test_detail_fields_are_stored_searched_and_escaped(tmp_path):
    from purchase_price.ui import disclosed_purchases as view

    path = tmp_path / "s.sqlite"
    m.build([], path, data_as_of="2027-01-01", purchases=[{**FULL, "name": "MRI 구매"}])
    row = h.lookup(path, kind="MRI", model="AB1")["model_rows"][0]
    assert "홍길동" not in row["bidders"] and row["content"] == "<script>"
    text = view.detail_html({**row, "name": FULL["name"]})
    assert "<script>" not in text and "<i>" not in text and "<업체>" not in text and "javascript:" not in text
    assert "&lt;업체&gt;" in text and "나라장터 계약에서 확인" in text and ">2대</div>" in text and ">1대 가격</div>" in text and ">1,000원</div>" in text
    assert "예정가격" in text and "규격서에서 모델·사양을 확인할 수 있습니다" in text
    assert 'href="https://www.g2b.go.kr/a?b=1&amp;c=2"' in text and "알리오 병원 공시" in text
    empty = view.detail_html(_purchase("MRI", None, units=None))
    assert ">모델</div><div class=\"dp-value\">공시에 적혀 있지 않습니다<" in empty and "계약금액" not in empty and "파일" not in empty


def test_content_that_repeats_the_name_is_empty():
    for content in ("MRI 구매", "MRI 구매 계약", "건명과 같음", "계약 건명과 동일", "수의시담", "입찰 후 수의시담",
                    "농협 계좌 1"):
        assert m.clean_content(content, "MRI구매") == "", content
    assert m.clean_content("환자감시장치 1대", "의료장비 구매") == "환자감시장치 1대"


def test_clicked_cell_picks_the_row():
    assert table_actions.selected_row({"selection": {"rows": [], "cells": [(3, "계약명")]}}) == 3
    assert table_actions.selected_row({"selection": {"rows": [1]}}) == 1
    assert table_actions.selected_row({"selection": {"rows": [], "cells": []}}) is None


def _picked_tab(rows) -> None:  # runs as its own script
    from unittest.mock import patch

    from purchase_price.ui import disclosed_purchases as view
    from purchase_price.ui import table_actions

    table_actions.queue_dialog("disclosed_purchases::t", rows[0])
    with patch.object(view.maintenance_ui, "snapshot_path", lambda: "x"), patch.object(
            view.service, "lookup", lambda *a, **k: {"model_rows": [], "kind_rows": rows}):
        view.render(item_names=["MRI"], model=None, trades=[], key="t")


def test_picked_contract_opens_once_with_the_model_column():
    app = AppTest.from_function(_picked_tab, args=([{**_purchase("MRI 구매", 2_000), "model": "AB-1"}],)).run(timeout=60)
    assert not app.exception and app.dataframe[0].value["모델"][0] == "AB-1"
    assert "모델" in " ".join(item.value for item in app.markdown)


def test_two_models_or_a_size_give_no_model():
    known = h.known_models([("PVM-4761", "Nihon Kohden", "환자감시장치"), ("128ch", None, "전산화단층촬영장치")])
    assert h.model_in_name("환자감시장치 PVM-4761 및 CM120 등 2종", known) is None
    assert h.model_in_name("CT 128ch 구매", known) is None
    assert h.model_in_name("환자감시장치(PVM-4761) 1set", known, ["환자감시장치"]) == ("PVM-4761", "Nihon Kohden")


def test_known_models_come_first_and_the_picked_row_follows_that_order():
    newer, known = _purchase("MRI 구매", 2_000), {**_purchase("MRI 도입", 3_000, signed="2025-01-01"), "model": "AB-1"}
    app, text = _run({"model_rows": [], "kind_rows": [newer, known]}, ["MRI"], None, [])
    assert list(app.dataframe[0].value["계약금액(원)"]) == [3_000, 2_000]
    assert "모델이 확인된 1건을 먼저 보입니다." in text
    app, text = _run({"model_rows": [newer, known], "kind_rows": []}, ["MRI"], "AB-1", [])
    assert list(app.dataframe[0].value["계약금액(원)"]) == [2_000, 3_000] and "먼저 보입니다" not in text
