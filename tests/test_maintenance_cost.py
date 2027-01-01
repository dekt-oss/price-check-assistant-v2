import sqlite3
from contextlib import closing

import pytest

from purchase_price.services import maintenance_cost as m


@pytest.mark.parametrize(("name", "kind"), [
    ("전산화단층엑스선촬영장치", "CT"), ("자기공명전산화단층촬영장치", "MRI"), ("유방촬영용엑스선장치", "유방촬영장치"),
    ("의료영상저장전송장치", "PACS"), ("범용초음파영상진단장치", "초음파영상진단장치"), ("심장충격기", None),
    ("내시경세척기", None), ("초음파 젤", None), (None, None),
])
def test_item_kind(name, kind):
    assert m.item_kind(name) == kind


def test_clean_vendor_drops_possible_person_names():
    assert m.clean_vendor("홍길동/가상테크놀로지") == "가상테크놀로지"
    assert m.clean_vendor("홍길동,가상메디칼 주식회사") == "가상메디칼 주식회사"
    assert m.clean_vendor("이**") == m.clean_vendor("김\n○○") == m.clean_vendor("JOHN SMITH(가상)") == ""
    assert m.clean_vendor("(주)가상,GE HEALTHCARE") == "(주)가상, GE HEALTHCARE"


def _row(name, *, yearly=None, kinds=("초음파영상진단장치",), org="가상병원", signed="2026-01-01", vendor="가상메디칼 주식회사"):
    return {"source": "나라장터", "org": org, "name": name, "kinds": list(kinds), "sort": "유지보수",
            "amount": yearly or 1_000_000, "units": None, "days": None, "yearly": yearly, "signed": signed,
            "vendor": vendor, "url": None}


@pytest.mark.parametrize(("name", "matches"), [
    ("진단기(EPIQ7) 유지보수", True), ("EPIQ 7G 유지보수", True), ("진단기EPIQ-7 유지보수", True),
    ("EPIQ 70 유지보수", False), ("EPIQ 7-0 유지보수", False), ("EPIQ7 7점 유지보수", True), ("XEPIQ7 유지보수", False),
])
def test_model_match(tmp_path, name, matches):
    m.build([_row(name)], tmp_path / "a.sqlite", data_as_of="2027-01-01")
    assert bool(m.lookup(tmp_path / "a.sqlite", kind=None, model="EPIQ 7")["model_rows"]) is matches


def test_build_lookup_summary(tmp_path):
    path = tmp_path / "a.sqlite"
    rows = [_row("ABC100 유지보수", yearly=100, signed="2025-01-01", vendor="홍길동/가상메디칼 주식회사"),
            _row("ABC100 유지보수", yearly=300, org="가상의료원"), _row("기타 유지보수", yearly=200),
            _row("ABC100 장비", yearly=900, kinds=("MRI",)), _row("abcde (.*) 유지보수", kinds=())]
    assert m.build(rows, path, data_as_of="2027-01-01")["contracts"] == 5
    found = m.lookup(path, kind="초음파영상진단장치", model="ABC100")
    assert [r["yearly"] for r in found["model_rows"]] == [300, 100]
    assert found["model_rows"][1]["vendor"] == "가상메디칼 주식회사"
    assert len(found["kind_rows"]) == 3
    assert m.summary(found["kind_rows"]) == {"count": 3, "hospitals": 2, "median": 200, "low": 100, "high": 300,
                                             "q1": 100, "q3": 300}
    assert m.summary([])["median"] is None
    for vague in (None, "", "A1", "abcd", "초음파", "(.*)"):
        assert m.lookup(path, kind=None, model=vague)["model_rows"] == []
    assert len(m.lookup(path, kind=None, model="ABCDE")["model_rows"]) == 1


def test_wrong_schema_is_refused(tmp_path):
    path = tmp_path / "bad.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE meta(key TEXT, value TEXT)")
        db.commit()
    with pytest.raises(ValueError, match="schema"):
        m.lookup(path, kind=None, model=None)


def test_clean_vendor_keeps_latin_makers():
    assert m.clean_vendor("SIEMENS HEALTHINEERS") == "SIEMENS HEALTHINEERS"
    assert m.clean_vendor("SIEMENS AG") == "SIEMENS AG"


@pytest.mark.parametrize(("name", "kind"), [
    ("초음파내시경", "내시경"), ("초음파위내시경 수리", "내시경"), ("초음파 기관지내시경", "내시경"),
    ("초음파, 내시경 유지보수", "초음파영상진단장치"), ("초음파 및 내시경", "초음파영상진단장치"),
])
def test_ultrasound_endoscope_is_an_endoscope(name, kind):
    assert m.item_kind(name) == kind
    both = ["초음파영상진단장치", "내시경"]
    assert m.without_scope_ultrasound(name, both) == (["내시경"] if kind == "내시경" else both)


def test_vendors_ignore_legal_form_and_spaces():
    assert m.company_names("주식회사 가상코리아, (주)가상메디칼") == ["가상코리아", "가상메디칼"]
    rows = [{"vendor": v} for v in ("주식회사 가상코리아", "(주)가상코리아", "가상 코리아㈜, 유한책임회사 가상", "")]
    assert m.top_vendors(rows) == [("가상코리아", 3), ("가상", 1)]
