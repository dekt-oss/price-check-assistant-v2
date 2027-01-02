"""폐업·휴업 딱지: 수집(가짜 응답) -> 연락처 자료 -> 화면. 업체명·번호는 모두 가짜다."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from purchase_price.scripts import collect_supplier_status as collector
from purchase_price.services import supplier_contact as svc
from purchase_price.ui import category_market as cm_ui
from purchase_price.ui import result_board as rb
from purchase_price.ui import supplier_contact as ui
from purchase_price.ui import trade_ledger as ledger

KEY = "fake/key+value=="
NAMES = {"가업체": "0000000001", "나업체": "0000000002", "다업체": "0000000003", "라업체": "0000000004"}


def _targets(tmp_path: Path, mapping: dict[str, str]) -> Path:
    path = tmp_path / "targets.json"
    path.write_text(json.dumps({"unique_norm_to_bizno": mapping, "ambiguous_norm_names": ["마업체"]}), encoding="utf-8")
    return path


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _ok(request: httpx.Request) -> httpx.Response:
    numbers = json.loads(request.content)["b_no"]
    data = [{"b_no": n, "b_stt_cd": "03", "end_dt": "20260102"} for n in numbers]
    return httpx.Response(200, json={"status_code": "OK", "data": data})


@pytest.mark.parametrize("key", [KEY, "fake%2Fkey%2Bvalue%3D%3D"])
def test_collect_splits_by_100_and_accepts_both_key_forms(tmp_path, monkeypatch, key) -> None:
    monkeypatch.setattr(collector, "PAUSE_SECONDS", 0)
    sizes = []

    def handler(request):
        assert request.url.params["serviceKey"] == KEY
        sizes.append(len(json.loads(request.content)["b_no"]))
        return _ok(request)

    out = tmp_path / "status.jsonl"
    counts = collector.collect(_targets(tmp_path, {str(i): f"{i:010d}" for i in range(201)}), out, key, _client(handler))
    assert sizes == [100, 100, 1] and counts["폐업"] == 201
    first = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
    assert first == {"bizno": "0000000000", "status_code": "03", "closed_on": "2026-01-02",
                     "fetched_at": first["fetched_at"]}


@pytest.mark.parametrize("failure", ["http401", "timeout", "not_ok"])
def test_collect_failure_keeps_old_file_and_hides_key(tmp_path, monkeypatch, capsys, failure) -> None:
    monkeypatch.setattr(collector, "PAUSE_SECONDS", 0)
    monkeypatch.setenv("G2B_RESEARCH_SERVICE_KEY", KEY)
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            return _ok(request)
        if failure == "timeout":
            raise httpx.ReadTimeout(f"timed out {request.url}", request=request)
        if failure == "not_ok":
            return httpx.Response(200, json={"status_code": "ERROR"})
        return httpx.Response(401, json={"code": -4})

    real_client = httpx.Client
    monkeypatch.setattr(collector.httpx, "Client",
                        lambda **_: real_client(transport=httpx.MockTransport(handler)))
    out = tmp_path / "status.jsonl"
    out.write_text("old\n", encoding="utf-8")
    targets = _targets(tmp_path, {str(i): f"{i:010d}" for i in range(101)})
    assert collector.main(["--targets", str(targets), "--out", str(out)]) == 1
    assert out.read_text(encoding="utf-8") == "old\n" and not list(tmp_path.glob("*.tmp"))
    printed = "".join(capsys.readouterr())
    assert "fake" not in printed and "http" not in printed.replace("HTTP 401", "") and "0000000" not in printed


def _build(tmp_path: Path, *, status: bool) -> Path:
    usr = tmp_path / "usr.jsonl"
    # 라업체는 연락처 자료가 없다
    usr.write_text("".join(json.dumps({"bizno": NAMES[n], "status": "ok", "fetched_at": "2026-01-01",
                                       "data": {"telNo": "02-000-0000"}}) + "\n" for n in list(NAMES)[:3]),
                   encoding="utf-8")
    status_path = tmp_path / f"status-{status}.jsonl"
    if status:
        status_path.write_text("".join(
            json.dumps({"bizno": NAMES[n], "status_code": code, "closed_on": closed, "fetched_at": "2026-02-01"}) + "\n"
            for n, code, closed in (("가업체", "03", "2026-01-02"), ("나업체", "02", ""),
                                    ("다업체", "01", ""), ("라업체", "03", ""))), encoding="utf-8")
    out = tmp_path / f"contact-{status}.sqlite"
    meta = svc.build(_targets(tmp_path, NAMES), usr, out, status_jsonl=status_path)
    assert (meta["suppliers_closed"], meta["suppliers_suspended"]) == ((2, 1) if status else (0, 0))
    return out


def test_build_and_lookup_status(tmp_path) -> None:
    found = svc.lookup(_build(tmp_path, status=True), [*NAMES, "마업체"])
    assert [found[n].biz_status for n in [*NAMES, "마업체"]] == ["폐업", "휴업", "", "폐업", ""]
    assert (found["가업체"].biz_closed_on, found["가업체"].biz_checked_at) == ("2026-01-02", "2026-02-01")
    without = svc.lookup(_build(tmp_path, status=False), NAMES)
    assert "라업체" not in without and all(c.biz_status == "" for c in without.values())


def test_lookup_reads_old_snapshot_without_status_columns(tmp_path) -> None:
    path = _build(tmp_path, status=True)
    with sqlite3.connect(path) as db:
        for column in ("biz_status", "biz_closed_on", "biz_checked_at"):
            db.execute(f"ALTER TABLE contacts DROP COLUMN {column}")
    db.close()
    found = svc.lookup(path, ["가업체"])["가업체"]
    assert found.tel == "02-000-0000" and found.biz_status == ""


def _contact(**extra) -> svc.SupplierContact:
    return svc.SupplierContact(**{"norm_name": "가업체", "status": "ok", **extra})


CLOSED = _contact(biz_status="폐업", biz_closed_on="2026-01-02", biz_checked_at="2026-02-01")


def _screens(contacts) -> list[str]:
    row = {"원천기록": "delivery:R1|change:00|line:1", "가격": 100, "거래일": "2026-01-01", "판매처": "가 업체"}
    return [
        ledger.ledger_html([row], priced_ids=set(), key="x", contacts=contacts),
        rb.suppliers_section_html([{"공급업체": "가 업체", "직접거래건수": 1, "최근거래일": "2026-01-01"}],
                                  priced_trades=[], url=lambda name: "", contacts=contacts),
        ui.recent_seller_html("가 업체", ui.get_contact(contacts, "가 업체")),
        ui.contact_card_html("가 업체", ui.get_contact(contacts, "가 업체")),
    ]


def test_badge_only_for_verified_closed_or_suspended() -> None:
    assert 'title="국세청 기준 · 폐업일 2026-01-02 · 2026-02-01 확인">폐업</span>' in ui.closed_badge_html(CLOSED)
    assert "pc-warn" in ui.closed_badge_html(_contact(biz_status="휴업"))
    assert ui.closed_badge_html(_contact(biz_status="폐업", status="ambiguous")) == ""
    assert "<b>" not in ui.closed_badge_html(_contact(biz_status="폐업", biz_checked_at='"><b>'))
    old = SimpleNamespace(status="ok")  # 배포 전 캐시 객체
    assert ui.closed_badge_html(old) == "" and ui.closed_badge_html(None) == ""

    closed = _screens({"가업체": CLOSED})
    assert [html.count(">폐업</span>") for html in closed] == [2, 1, 1, 1]
    badge = ui.closed_badge_html(CLOSED)
    plain = _screens({"가업체": _contact()})
    assert [h.replace(f" {badge}", "") for h in closed] == plain
    assert ledger.ledger_html(
        [{"가격": 1, "판매처": "가 업체"}], priced_ids=set(), key="x", contacts=None
    ) == ledger.ledger_html([{"가격": 1, "판매처": "가 업체"}], priced_ids=set(), key="x", contacts={})


def test_badged_names_are_escaped() -> None:
    contacts = {ui.normalize_supplier_name("<i>업체"): CLOSED}
    html = ui.contact_card_html("<i>업체", ui.get_contact(contacts, "<i>업체"))
    assert "<i>" not in html and "&lt;i&gt;업체" in html and ">폐업</span>" in html


def test_category_market_labels_name_but_picks_original(monkeypatch) -> None:
    item = SimpleNamespace(name="가 업체", count=1, latest="2026-01-01", institutions=1, models=())
    market = SimpleNamespace(suppliers=(item,), companies=())
    assert cm_ui.supplier_rows(market, contacts={"가업체": CLOSED})[0]["납품업체"] == "가 업체 (폐업)"
    assert cm_ui.supplier_rows(market, contacts={"가업체": _contact()})[0]["납품업체"] == "가 업체"

    picked, callbacks = [], []
    monkeypatch.setattr(cm_ui.contact_ui, "lookup_contacts_if_available", lambda names: {"가업체": CLOSED})
    monkeypatch.setattr(cm_ui.table_actions, "pick_callback", lambda base, fn: callbacks.append(fn) or "rerun")
    monkeypatch.setattr(cm_ui.table_actions, "set_filter", lambda key, **kw: picked.append(kw["supplier"]))
    monkeypatch.setattr(cm_ui.table_actions, "show_trade_tab", lambda key: None)
    monkeypatch.setattr(cm_ui.table_actions, "get_filter", lambda key: SimpleNamespace(supplier=""))
    cm_ui._render_suppliers(market, key="k", render_company_lookup=None)
    callbacks[0](0)
    assert picked == ["가 업체"]


def test_unregistered_number_has_no_badge_from_collection_to_screen(tmp_path) -> None:
    def handler(request):
        numbers = json.loads(request.content)["b_no"]
        data = [{"b_no": n, "b_stt": "", "b_stt_cd": "", "end_dt": ""} for n in numbers]
        return httpx.Response(200, json={"status_code": "OK", "data": data})

    targets, status = _targets(tmp_path, {"가업체": NAMES["가업체"]}), tmp_path / "status.jsonl"
    assert collector.collect(targets, status, KEY, _client(handler)) == {"영업": 0, "휴업": 0, "폐업": 0, "미등록": 1}
    usr = tmp_path / "usr.jsonl"
    usr.write_text(json.dumps({"bizno": NAMES["가업체"], "status": "ok", "data": {"telNo": "02-000-0000"}}), encoding="utf-8")
    svc.build(targets, usr, tmp_path / "c.sqlite", status_jsonl=status)
    found = svc.lookup(tmp_path / "c.sqlite", ["가업체"])["가업체"]
    assert found.tel and ui.closed_badge_html(found) == ""


def _dump(path: Path) -> tuple[list[tuple], dict[str, str]]:
    db = sqlite3.connect(path)
    try:
        return db.execute("SELECT * FROM contacts ORDER BY norm_name").fetchall(), dict(db.execute("SELECT * FROM meta"))
    finally:
        db.close()


def _answer(codes: dict[str, str]):
    def handler(request):
        numbers = json.loads(request.content)["b_no"]
        data = [{"b_no": n, "b_stt_cd": codes.get(n, "01"), "end_dt": "20260301" if codes.get(n) == "03" else ""}
                for n in numbers]
        return httpx.Response(200, json={"status_code": "OK", "data": data})

    return handler


def test_refresh_changes_only_status(tmp_path) -> None:
    source, out = _build(tmp_path, status=True), tmp_path / "out.sqlite"
    original = source.read_bytes()
    # 가업체 폐업 -> 영업, 나업체 휴업 -> 폐업, 다업체 영업 -> 휴업, 라업체(연락처 없음) 폐업 그대로
    codes = {NAMES["나업체"]: "03", NAMES["다업체"]: "02", NAMES["라업체"]: "03"}
    collector.refresh(source, out, KEY, _client(_answer(codes)))
    (old_rows, old_meta), (rows, meta) = _dump(source), _dump(out)
    assert source.read_bytes() == original
    assert [r[:-3] for r in rows] == [r[:-3] for r in old_rows]
    assert [r for r in rows if r[1] == "ambiguous"] == [r for r in old_rows if r[1] == "ambiguous"]
    assert meta == {**old_meta, "suppliers_closed": "2", "suppliers_suspended": "1"}
    found = svc.lookup(out, NAMES)
    assert [found[n].biz_status for n in NAMES] == ["", "폐업", "휴업", "폐업"]
    assert (found["가업체"].biz_closed_on, found["가업체"].biz_checked_at) == ("", "")
    assert found["나업체"].biz_closed_on == "2026-03-01" and found["나업체"].biz_checked_at


@pytest.mark.parametrize("closed", [1, 4])  # 이전 2건의 0.8배 미만, 1.5배 초과
def test_refresh_stops_on_odd_closed_count(tmp_path, closed) -> None:
    codes = {n: "03" for n in list(NAMES.values())[:closed]}
    with pytest.raises(collector.CollectError):
        collector.refresh(_build(tmp_path, status=True), tmp_path / "out.sqlite", KEY, _client(_answer(codes)))


@pytest.mark.parametrize("fail", [True, False])
def test_refresh_r2_publishes_only_on_success(tmp_path, monkeypatch, capsys, fail) -> None:
    source = _build(tmp_path, status=True)
    monkeypatch.setenv("G2B_RESEARCH_SERVICE_KEY", KEY)
    monkeypatch.setattr(collector, "get_settings", lambda: None)
    monkeypatch.setattr(collector.supplier_contact, "download_current", lambda *_: (source, {}))
    published = []
    monkeypatch.setattr(collector, "publish_file", lambda path, **kw: published.append(kw))
    good = _answer({NAMES["가업체"]: "03", NAMES["라업체"]: "03"})
    handler = (lambda request: httpx.Response(401)) if fail else good
    real_client = httpx.Client
    monkeypatch.setattr(collector.httpx, "Client", lambda **_: real_client(transport=httpx.MockTransport(handler)))
    assert collector.main(["--refresh-r2"]) == int(fail)
    assert published == [] if fail else [(p["rows"], p["state_name"]) for p in published] == [(4, svc.STATE_NAME)]
    printed = "".join(capsys.readouterr())
    assert "fake" not in printed and "000000000" not in printed and "업체" not in printed
