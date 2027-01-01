import sqlite3
from contextlib import closing
from decimal import Decimal
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from purchase_price.services import hospital_purchases as h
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
])
def test_not_an_equipment_purchase(name):
    assert h.classify(name, 500_000_000) is None


def test_floor_amount_bundle_and_item_kind():
    assert h.classify("MRI 구매", 99_000_000) is None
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

    from purchase_price.ui import hospital_purchases as view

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
    from purchase_price.ui import hospital_purchases as view

    def rows(*prices):
        return [_purchase("MRI", price * 2, units=2) for price in prices]

    assert view.price_line(rows(100, 200)) == ""
    assert "가운데 값 <b>200원</b> · 최저 ~ 최고 100원 ~ 400원 (대수가 적힌 3건)" in view.price_line(rows(100, 200, 400))
    wide = view.price_line(rows(100, 200, 401))
    assert "가운데 값 <b>" not in wide and "기종 차이가 커서" in wide
