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


@pytest.mark.parametrize(("name", "key"), [
    ("R26BK01887514-00_1_과업지시서(공고용).hwp", "work"), ("용역내역서, 과업지시서 및 계약조건.hwp", "work"),
    ("2. 수의시담 유의사항 및 계약조건 등.hwp", "terms"), ("유지보수 계약특수조건.hwp", "terms"),
    ("의료장비 유지보수 용역계약 특수(일반)조건.hwp", "terms"), ("산출내역서(수의시담 공고용).xlsx", "detail"),
    ("용역계약 일반조건.hwp", None), ("물품구매계약 일반계약조건.hwp", None), ("계약예규 특수조건.hwp", None),
    ("입찰공고문.hwp", None), ("청렴계약 특수조건.hwp", None), ("산출내역서 양식.xlsx", None),
    ("시장조사 과업지시서.hwp", None), ("입찰유의서.hwp", None),
])
def test_condition_files(name, key):
    url = "https://www.g2b.go.kr/a"
    assert m.condition_files([[name, url]]) == ({key: url} if key else {})


def test_condition_files_keeps_the_first_g2b_file():
    files = [["과업지시서", "https://evil.example/x"], ["과업지시서", "https://www.g2b.go.kr/1"],
             ["시방서", "https://www.g2b.go.kr/2"]]
    assert m.condition_files(files) == {"work": "https://www.g2b.go.kr/1"}


def test_notices_and_old_snapshot(tmp_path):
    path = tmp_path / "a.sqlite"
    notice = {"posted": "2025-01-01", "org": "가상병원", "name": "ABC100 유지보수", "kinds": ["CT"],
              "work_url": "https://www.g2b.go.kr/1", "url": "https://www.g2b.go.kr/n"}
    m.build([_row("ABC100", kinds=("CT",))], path, data_as_of="2027-01-01", notices=[
        notice, {**notice, "posted": "2026-01-01", "name": "다른"}, {**notice, "work_url": None}])
    found = m.lookup(path, kind="CT", model="ABC100")
    assert [n["posted"] for n in found["kind_notices"]] == ["2026-01-01", "2025-01-01"]
    assert [n["name"] for n in found["model_notices"]] == ["ABC100 유지보수"]
    assert found["kind_rows"][0]["doc_url"] is None
    with closing(sqlite3.connect(path)) as db:
        db.executescript("DROP TABLE notices; DROP TABLE notice_kinds; ALTER TABLE contracts DROP COLUMN doc_url")
    old = m.lookup(path, kind="CT", model="ABC100")
    assert old["model_notices"] == old["kind_notices"] == [] and old["kind_rows"][0]["doc_url"] is None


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


def test_notice_conditions_and_old_notice_table(tmp_path):
    path = tmp_path / "a.sqlite"
    notice = {"posted": "2026-01-01", "org": "가상병원", "name": "CT 유지보수", "kinds": ["CT"],
              "work_url": "https://www.g2b.go.kr/1", "conditions": {"uptime": 95, "tube": "제외"}, "yearly": 100,
              "repeat": 1}
    m.build([_row("A", kinds=("CT",))], path, data_as_of="2027-01-01", notices=[notice])
    found = m.lookup(path, kind="CT", model=None)["kind_notices"][0]
    assert (found["conditions"], found["yearly"], found["repeat"]) == ({"uptime": 95, "tube": "제외"}, 100, 1)
    with closing(sqlite3.connect(path)) as db:
        db.executescript("ALTER TABLE notices DROP COLUMN conditions; ALTER TABLE notices DROP COLUMN yearly;"
                         "ALTER TABLE notices DROP COLUMN repeat")
    old = m.lookup(path, kind="CT", model=None)["kind_notices"][0]
    assert (old["conditions"], old["yearly"], old["repeat"]) == ({}, None, 0)


def test_notice_in_both_lists_keeps_its_conditions(tmp_path):
    path = tmp_path / "a.sqlite"
    notice = {"posted": "2026-01-01", "org": "가상병원", "name": "ABC100 유지보수", "kinds": ["CT"],
              "work_url": "https://www.g2b.go.kr/1", "conditions": {"uptime": 95}}
    m.build([], path, data_as_of="2027-01-01", notices=[notice])
    found = m.lookup(path, kind="CT", model="ABC100")
    assert found["model_notices"][0]["conditions"] == found["kind_notices"][0]["conditions"] == {"uptime": 95}
