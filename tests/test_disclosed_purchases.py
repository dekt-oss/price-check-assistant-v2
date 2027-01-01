import sqlite3
from contextlib import closing
from decimal import Decimal
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from purchase_price.services import disclosed_purchases as h
from purchase_price.services import maintenance_cost as m
from purchase_price.services import search_routing as sr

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
    trade = SimpleNamespace(trade=SimpleNamespace(institution="재단 가상병원", total_amount=Decimal(1_000),
                                                  unit_price=Decimal(500), quantity=Decimal(2)))
    rows = [_purchase("MRI", 1_000), _purchase("MRI", 2_000)]
    app, _ = _run({"model_rows": [], "kind_rows": rows}, ["MRI"], None, [trade])
    assert list(app.dataframe[0].value["계약금액(원)"]) == [2_000]


def test_middle_value_only_when_models_are_close():
    from purchase_price.ui import disclosed_purchases as view

    def rows(*prices):
        return [_purchase("MRI", price * 2, units=2) for price in prices]

    assert view.price_line(rows(100, 200)) == ""
    assert "가운데 값 <b>200원</b> · 최저 ~ 최고 100원 ~ 400원 (대수가 적힌 3건)" in view.price_line(rows(100, 200, 400))
    wide = view.price_line(rows(100, 200, 401))
    assert "가운데 값 <b>" not in wide and "기종 차이가 커서" in wide


def test_has_rows_matches_what_the_tab_draws(monkeypatch):
    from purchase_price.ui import disclosed_purchases as view

    def has_rows(found):
        monkeypatch.setattr(view.maintenance_ui, "snapshot_path", lambda: "x")
        monkeypatch.setattr(view.service, "lookup", lambda *a, **k: found)
        return view.has_rows(item_names=["MRI"], model=None, trades=[])

    assert has_rows({"model_rows": [], "kind_rows": [_purchase("MRI", 1_000)]})
    assert not has_rows({"model_rows": [], "kind_rows": []})
    assert not has_rows(None)
