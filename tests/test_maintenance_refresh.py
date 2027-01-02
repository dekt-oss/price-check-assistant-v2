import io
import json
from datetime import date
from pathlib import Path

import httpx
import openpyxl
import pytest

from purchase_price.maintenance_refresh import collect, conditions, rules
from purchase_price.maintenance_refresh import state as source
from purchase_price.scripts import refresh_maintenance as refresh
from purchase_price.services import maintenance_cost as m

KEY = "SECRET-KEY-123"
TODAY = date(2022, 1, 18)  # two full contract weeks
WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/maintenance-refresh.yml"


def _row(number, name="CT 유지보수", org="가나병원", **extra):
    return {"untyCntrctNo": number, "cntrctNm": name, "cntrctInsttNm": org,
            "totCntrctAmt": "12000000", "wbgnDate": "2025-01-01",
            "ttalScmpltDate": "2025-12-31", "cntrctCnclsDate": "2025-01-02",
            "cntrctDtlInfoUrl": f"https://www.g2b.go.kr/{number}", **extra}


def _jsonl(path, rows):
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")


def test_reduced_seed_builds_the_same_contracts_and_the_first_row_wins(tmp_path):
    folder = tmp_path / "maintenance"
    (tmp_path / "alio").mkdir()
    folder.mkdir()
    servc = [_row("1"), _row("2", name="청소 용역"), _row("3", org="가나시청"), _row("1", name="MRI 수리")]
    thng = [_row("2"), _row("4", name="MRI 부품 수리")]  # "2" was first seen as an unwanted row
    _jsonl(folder / "servc.jsonl", servc)
    _jsonl(folder / "thng.jsonl", thng)
    for name in ("servc.done", "thng.done", "notices.done", "notices.jsonl"):
        (folder / name).write_text("", "utf-8")
    for path in (folder / "probe-notices.json", folder / "doc-text.json",
                 folder / "maintenance.json", tmp_path / "alio/contracts.json",
                 tmp_path / "alio/index.json"):
        path.write_text("[]", "utf-8")

    state = refresh.seed(tmp_path)
    loaded = source.State.load(state.save(tmp_path / "state.sqlite"))
    reduced = [*loaded.lines("servc.jsonl"), *loaded.lines("thng.jsonl")]

    assert [r["untyCntrctNo"] for r in reduced] == ["1", "1", "4"]
    assert rules.contracts(reduced) == rules.contracts(servc + thng)
    assert [r["name"] for r in rules.contracts(reduced)] == ["CT 유지보수", "MRI 부품 수리"]
    first = (tmp_path / "state.sqlite").read_bytes()
    assert loaded.save(tmp_path / "again.sqlite").read_bytes() == first  # no needless re-upload


class Client:
    """A data.go.kr client: every call answers with `body`, or fails like a connect timeout."""

    def __init__(self, body=None):
        self.body, self.calls = body, []

    def __call__(self, *args, **kwargs):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get(self, url, params=None):
        self.calls.append((url, params))
        if self.body is None:
            raise httpx.ConnectTimeout(f"{url}?serviceKey={params['serviceKey']}")
        return httpx.Response(200, json={"response": {"header": {"resultCode": "00"},
                                                     "body": self.body}})


class Settings:
    resolved_g2b_research_service_key = KEY  # 4: the resolved key, not the field


@pytest.fixture
def offline(monkeypatch, tmp_path):
    saved = []
    monkeypatch.setattr(collect.time, "sleep", lambda _: None)
    monkeypatch.setattr(refresh, "get_settings", lambda: Settings())
    monkeypatch.setattr(source, "download", lambda *a: source.State(meta={"as_of": "2022-01-01"}))
    monkeypatch.setattr(source, "publish", lambda state, work, as_of: saved.append(dict(state.meta)))
    monkeypatch.setattr(refresh, "kst_today", lambda: TODAY)
    monkeypatch.setattr(refresh, "build_screen", lambda *a: pytest.fail("must not build"))
    return saved


@pytest.mark.parametrize(("flags", "code"), [([], 0), (["--final-attempt"], 1)])
def test_unreachable_server_saves_and_never_publishes(offline, monkeypatch, capsys, flags, code):
    client = Client()
    monkeypatch.setattr(refresh.httpx, "Client", client)

    assert refresh.main(["--target", "maintenance", *flags]) == code

    output = capsys.readouterr()
    assert "내일 이어받기" in output.out and "ConnectTimeout" in output.out
    assert KEY not in output.out + output.err
    assert len(offline) == 1 and "maintenance_done" not in offline[0]
    assert len(client.calls) <= 3 * 4  # three operations, one failed week each per worker


def test_a_finished_month_calls_nothing(offline, monkeypatch, capsys):
    monkeypatch.setattr(source, "download",
                        lambda *a: source.State(meta={"maintenance_done": "2022-01"}))
    monkeypatch.setattr(refresh.httpx, "Client", lambda *a, **k: pytest.fail("no client"))

    assert refresh.main(["--target", "maintenance"]) == 0
    assert offline == []


def test_errors_print_the_type_only(offline, monkeypatch, capsys):
    def broken(*a):
        raise RuntimeError(f"url?serviceKey={KEY}")

    monkeypatch.setattr(collect, "contracts", broken)
    assert refresh.main(["--target", "maintenance"]) == 1
    output = capsys.readouterr()
    assert "RuntimeError" in output.out and KEY not in output.out + output.err


def test_collection_keeps_wanted_rows_once_and_rereads_the_last_weeks():
    item = _row("1", corpList="[1^^^업체^x^y^100]", cntrctInsttOfclNm="홍길동")
    client = Client({"items": [item, _row("2", name="청소")], "totalCount": 2})
    state, report = source.State(), {}

    assert collect.contracts(state, client, KEY, TODAY, report)
    first = len(client.calls)
    assert collect.contracts(state, client, KEY, TODAY, report)

    assert len(client.calls) == 2 * first  # both weeks are within the last 8
    assert [r["untyCntrctNo"] for r in state.lines("servc.jsonl")] == ["1"]
    assert "홍길동" not in state.files["servc.jsonl"]
    assert client.calls[0][1]["numOfRows"] == 500


def _snapshot(path, count):
    rows = [dict(org="가", name=str(i), amount=1, kinds=[]) for i in range(count)]
    m.build(rows, path, data_as_of="2026-01-01")
    return path


@pytest.mark.parametrize(("new", "published"), [(98, True), (97, False)])
def test_publish_guard(tmp_path, monkeypatch, new, published):
    old, output = _snapshot(tmp_path / "old.sqlite", 100), _snapshot(tmp_path / "new.sqlite", new)
    sent = []
    monkeypatch.setattr(refresh, "get_settings", lambda: None)
    monkeypatch.setattr(refresh.ledger, "publish_file", lambda path, **k: sent.append(path))
    monkeypatch.setattr(m, "download_current",
                        lambda settings, cache: ((output if sent else old), {}))

    assert refresh.check_and_publish(output, tmp_path, dry_run=False, report={}) is published
    assert bool(sent) is published
    sent.clear()
    assert refresh.check_and_publish(output, tmp_path, dry_run=True, report={}) is published
    assert sent == []


def _entry(disclosure, fid, year, org="C1"):
    return dict(org=org, name="가나병원", disclosure=disclosure,
                file=f"{org}_{disclosure}_{fid}.xlsx", title=f"수의계약({year}).xlsx")


def _rows(entry, count):
    return [dict(file=entry["file"], name=f"{entry['title']} {i}") for i in range(count)]


def _alio_state(*years):
    entries = [_entry("1", 101 + n, year) for n, (year, _) in enumerate(years)]
    state = source.State()
    state.set_json("index.json", entries)
    state.set_json("contracts.json",
                   [row for e, (_, count) in zip(entries, years) for row in _rows(e, count)])
    return state


def _count(state, disclosure, fid):
    name = _entry(disclosure, fid, "x")["file"]
    return sum(r["file"] == name for r in state.json("contracts.json", []))


def test_new_disclosure_replaces_by_year_although_file_ids_are_reused():
    state = _alio_state(("2021년도", 10), ("2022년도", 10), ("2023년도", 10), ("2026년 3분기", 10))
    # the page dropped 2021: file id 101 now holds 2022
    new = [(e, _rows(e, n)) for e, n in (
        (_entry("2", 101, "2022년도"), 9), (_entry("2", 102, "2023년도"), 8),
        (_entry("2", 103, "2026년 4분기"), 9))]

    assert collect.replace_years(state, "C1", new, "2026") == dict(replaced=1, kept=2)
    assert _count(state, "1", 101) == 10  # 2021 stays
    assert _count(state, "2", 101) == 9 and _count(state, "1", 102) == 0  # -10% is accepted
    assert _count(state, "1", 103) == 10 and _count(state, "2", 102) == 0  # -20% is not
    assert _count(state, "1", 104) == 10  # the current year's quarterly file only grows


def test_zero_rows_keep_the_old_year_and_short_years_are_read():
    state = _alio_state(("수의계약-21년", 10))
    entry = _entry("2", 101, "2021년도")
    assert collect.replace_years(state, "C1", [(entry, [])], "2026") == dict(replaced=0, kept=1)
    assert collect.replace_years(state, "C1", [(entry, _rows(entry, 10))], "2026")["replaced"] == 1
    assert _count(state, "1", 101) == 0


def _sheet() -> bytes:
    book, out = openpyxl.Workbook(), io.BytesIO()
    book.active.append(["계약명", "계약일자", "계약금액", "거래처명", "대표자"])
    for i in range(20):
        book.active.append([f"CT 구매 {i}", "2026-01-02", 1000000, "업체", "홍길동"])
    book.save(out)
    return out.getvalue()


def test_alio_reads_new_disclosures_once_and_stops_at_the_first_error(tmp_path, monkeypatch):
    monkeypatch.setattr(collect.time, "sleep", lambda _: None)
    orgs = [{"apbaId": a, "apbaNa": f"{a}병원", "useYn": "Y"} for a in ("C1", "C2", "C3")]
    page = ('disclosureNo=2026101400000000 '
            '<option value="101">수의계약(2026년 3분기).xlsx</option>')
    seen = []

    def handler(request):
        seen.append(request.url.path)
        if request.url.path.endswith("findApbaList.json"):
            return httpx.Response(200, json={"data": orgs})
        if request.url.path.endswith("file.json"):
            return httpx.Response(200, content=_sheet())
        return httpx.Response(500) if request.url.params["apbaId"] == "C2" else httpx.Response(
            200, text=page)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    state, report = source.State(), {}

    assert not collect.alio(state, client, tmp_path, date(2026, 10, 20), report)
    assert len(state.json("contracts.json", [])) == 20 and len(seen) == 4
    assert "홍길동" not in state.files["contracts.json"]
    assert state.meta["alio_new"] == "2026-Q4" and report["alio"]["checked"] == 1
    seen.clear()
    assert not collect.alio(state, client, tmp_path, date(2026, 10, 21), report)
    assert not any(path.endswith("file.json") for path in seen)  # C1 is already in the state


def test_condition_files_only_from_g2b():
    assert collect.allowed_url("https://www.g2b.go.kr/a")
    assert not collect.allowed_url("https://g2b.go.kr.example.com/a")
    assert not collect.allowed_url("file://www.g2b.go.kr/etc/passwd")


def test_condition_rules_match_the_pc_tool():
    def got(text, kinds=("CT", "MRI")):
        found = conditions.extract(text, kinds)
        return {k: v for k, v in found.items() if k != "evidence" and v is not None}

    assert got("장비 가동률을 90% 이상으로\n유지 [(90%-실가동율)/100] 가동률이 85%일 경우") == {"uptime": 90}
    assert got("접수 후 24시간 이내에 수리에 착수, 근무시간 외 요청 시는 48시간 이내에 착수.") == {"response_hours": 24}
    assert got("정기점검은 격월 1회(1년 6회). 정도관리 검사지원 연 2회. 워터칠러 3개월 1회") == {"visits": 6}
    assert got("정기점검: 연 8회(월 1회)") == {"visits": conditions.CHECK}
    assert got("마그넷, 소모품 제외) 액체 헬륨, 워터칠러 포함") == {"magnet": "제외", "helium": "포함"}
    assert got("Tube 포함 제외 대상 : 소모품") == {"tube": "포함"}
    assert got("Tube 제외, 마그넷 포함", ("초음파영상진단장치",)) == {}


def test_workflow_contract():
    text = WORKFLOW.read_text("utf-8")
    assert '"40 18 2-6 * *"' in text and '"40 18 19-23 1,4,7,10 *"' in text
    assert "--final-attempt" in text and "last_day=06" in text and "last_day=23" in text
    assert "contents: read" in text and "cancel-in-progress: false" in text
    assert '-ge "$last_day"' in text  # 6: crons start hours late
    assert "set -o pipefail" in text and "olefile==0.47" in text
    for name in ("G2B_RESEARCH_SERVICE_KEY", "R2_ACCOUNT_ID", "R2_BUCKET", "R2_ACCESS_KEY_ID",
                 "R2_SECRET_ACCESS_KEY"):
        assert f"secrets.{name} }}}}" in text
    script = text.split("        run: |\n          set -o")[1]
    assert "${{" not in script  # inputs reach the script through env only
    assert "olefile" not in (WORKFLOW.parents[2] / "requirements.txt").read_text("utf-8")


@pytest.mark.parametrize(("status", "code", "body"), [
    (500, "00", {"totalCount": 0}), (200, "99", {"totalCount": 0}), (200, "00", {"items": []})])
def test_a_bad_reply_is_not_an_empty_week(monkeypatch, status, code, body):
    monkeypatch.setattr(collect.time, "sleep", lambda _: None)
    reply = {"response": {"header": {"resultCode": code}, "body": body}}
    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(status, json=reply)))
    state = source.State()

    assert not collect.contracts(state, client, KEY, TODAY, {})
    assert state.done("servc.done") == set()


def test_too_large_files_are_rejected_and_names_are_parsed(monkeypatch):
    plain = 'attachment; filename="%EA%B3%BC%EC%97%85.hwp"'
    assert collect.disposition_name(plain) == "과업.hwp"
    assert collect.disposition_name('attachment; filename="a.hwp"; size=1') == "a.hwp"
    assert collect.disposition_name("attachment; filename*=UTF-8''%EA%B3%BC.hwp") == "과.hwp"

    class Reply(io.BytesIO):
        headers = {"Content-Disposition": plain}

    class Opener:
        def open(self, url, timeout):
            return Reply(b"12345")

    monkeypatch.setattr(collect.urllib.request, "build_opener", lambda *a: Opener())
    monkeypatch.setattr(collect, "MAX_FILE", 5)
    assert collect.fetch_file("https://www.g2b.go.kr/a")[1] == b"12345"
    monkeypatch.setattr(collect, "MAX_FILE", 4)
    with pytest.raises(ValueError):
        collect.fetch_file("https://www.g2b.go.kr/a")


def test_a_pdf_copy_does_not_block_the_excel_year():
    state = _alio_state(("2021년도", 10))
    sheet = _entry("2", 101, "2021년도")
    copy = {**_entry("2", 102, "2021년도"), "title": "수의계약(2021년도).pdf"}
    files = [(sheet, _rows(sheet, 10)), (copy, [])]
    assert collect.replace_years(state, "C1", files, "2026") == dict(replaced=1, kept=0)


def test_documents_keeps_what_was_read_before_an_interruption(tmp_path, monkeypatch):
    def fetch(url):
        if url == "b":
            raise KeyboardInterrupt
        return "a.hwp", b"x"

    monkeypatch.setattr(collect, "fetch_file", fetch)
    monkeypatch.setattr(collect, "parse_file", lambda *a: "text")
    state = source.State()
    with pytest.raises(KeyboardInterrupt):
        collect.documents(state, ["a", "b"], tmp_path, {})
    assert list(state.json("doc-text.json", {})) == ["a"]


def test_a_failing_save_does_not_hide_the_first_error(offline, monkeypatch, capsys):
    def broken(*a):
        raise RuntimeError

    def broken_save(*a, **k):
        raise OSError

    monkeypatch.setattr(collect, "contracts", broken)
    monkeypatch.setattr(source, "publish", broken_save)
    assert refresh.main(["--target", "maintenance"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["error"] == "RuntimeError" and report["save_error"] == "OSError"


@pytest.mark.parametrize(("kept", "flags", "code"), [
    (0, [], 0), (0, ["--final-attempt"], 1), (2, [], 1)])
def test_alio_outcomes_reach_the_owner(offline, monkeypatch, tmp_path, capsys, kept, flags, code):
    def read(state, client, work, today, report):
        report["alio"] = dict(kept_years=kept)
        return True

    monkeypatch.setattr(collect, "alio", read)
    monkeypatch.setattr(refresh, "build_screen", lambda *a: tmp_path)
    monkeypatch.setattr(refresh, "check_and_publish", lambda *a, **k: True)

    assert refresh.main(["--target", "alio", *flags]) == code
    assert ("옛 자료 유지 2개 연도" in capsys.readouterr().out) is bool(kept)
    assert any("alio_done" in meta for meta in offline) is bool(kept)
