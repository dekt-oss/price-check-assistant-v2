import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from purchase_price.services import award_history as history
from purchase_price.services import equipment_radar as radar


def _page(items, total=None):
    return SimpleNamespace(items=list(items), total_count=len(items) if total is None else total)


def _bid(no="R1", code="4220171201", **extra):
    return {"bidNtceNo": no, "bidNtceOrd": "000", "dminsttNm": "강릉시보건소", "dminsttCd": "4200000",
            "bidNtceNm": "초음파영상진단장치 구매", "dtilPrdctClsfcNo": code, "dtilPrdctClsfcNoNm": "초음파영상진단장치",
            "asignBdgtAmt": "15000000", "presmptPrce": "0", "bidNtceDt": "2024-06-03 10:00:00", "prdctQty": "2",
            "prdctUnit": "대", "bidNtceDtlUrl": "https://www.g2b.go.kr/x", "ntceKindNm": "등록공고", **extra}


def _award(no="R1", lot="1", amount="14000000", winner="가상메디칼", order="000", rebid="000"):
    return {"bidNtceNo": no, "bidNtceOrd": order, "bidClsfcNo": lot, "rbidNo": rebid, "dminsttNm": "강릉시보건소",
            "bidNtceNm": "초음파영상진단장치 구매", "sucsfbidAmt": amount, "bidwinnrNm": winner,
            "sucsfbidRate": "93.3", "prtcptCnum": "4", "fnlSucsfDate": "2024-06-20"}


def test_collect_asks_whole_weeks_without_an_institution_filter() -> None:
    calls = []

    def fetch(kind, params):
        calls.append((kind, params["inqryBgnDt"], params["numOfRows"], "dminsttNm" in params))
        return _page([])

    assert history.collect(fetch, date(2024, 6, 1), date(2024, 6, 8)) == {"bid": [], "award": []}
    mixed = {"bid": [_bid(), _bid(no="R2", code="3911160101")], "award": [_award(no="R2")]}
    kept = history.collect(lambda kind, params: _page(mixed[kind]), date(2024, 6, 1), date(2024, 6, 7))
    assert [b["bidNtceNo"] for b in kept["bid"]] == ["R1"] and len(kept["award"]) == 1  # bids are filtered at once
    assert calls == [("bid", "202406010000", 999, False), ("award", "202406010000", 999, False),
                     ("bid", "202406080000", 999, False), ("award", "202406080000", 999, False)]


def test_short_window_raises_instead_of_publishing_partial_data() -> None:
    def fetch(kind, params):
        return _page([_bid()] if params["pageNo"] == 1 else [], total=5)

    with pytest.raises(radar.IncompleteCollection):
        history.collect(fetch, date(2024, 6, 1), date(2024, 6, 7))


def test_keeps_medical_notices_of_any_institution_and_any_amount() -> None:
    raw = {"bid": [_bid(), _bid(no="R2", code="3911160101")], "award": [_award(), _award(no="R2"), _award(no="R9")]}
    bid, award = history.rows(raw)
    assert (bid["kind"], bid["notice_no"], bid["institution"], bid["budget"]) == ("bid", "R1", "강릉시보건소", 15_000_000)
    assert (bid["quantity"], bid["unit"], bid["url"], bid["notice_kind"]) == ("2", "대", "https://www.g2b.go.kr/x", "등록공고")
    assert (award["kind"], award["notice_no"], award["award_amount"], award["award_lots"]) == ("award", "R1", 14_000_000, 1)
    assert [r["notice_no"] for r in radar.merge([], [bid, award])] == ["R1", "R1"]  # under 2천만 원 is not dropped


def test_award_of_a_notice_already_in_the_snapshot_is_kept() -> None:
    assert history.rows({"bid": [], "award": [_award(no="R7")]}) == []
    assert [r["notice_no"] for r in history.rows({"bid": [], "award": [_award(no="R7")]}, {"R7"})] == ["R7"]


def test_lots_of_one_notice_are_summed_once_each() -> None:
    awards = [
        _award(lot="1", amount="10000000", winner="가상메디칼"),
        _award(lot="2", amount="99000000", winner="옛낙찰", rebid="000"),
        _award(lot="2", amount="20000000", winner="가상의료기", rebid="001"),  # the lot's last 재입찰 counts
        _award(lot="3", amount="30000000", winner="가상메디칼"),
    ]
    (row,) = [r for r in history.rows({"bid": [_bid()], "award": awards}) if r["kind"] == "award"]
    assert (row["award_amount"], row["award_lots"], row["winner"]) == (60_000_000, 3, "가상메디칼, 가상의료기")
    assert row["award_rate"] is None and row["participants"] is None and row["award_raw"] == "60000000"


def test_award_under_ten_thousand_won_keeps_its_raw_amount() -> None:
    (row,) = [r for r in history.rows({"bid": [_bid()], "award": [_award(amount="8500")]}) if r["kind"] == "award"]
    assert (row["award_amount"], row["award_raw"], row["amount_missing"]) == (None, "8500", 1)


def test_awards_of_an_older_notice_version_are_left_out() -> None:
    awards = [_award(order="000", amount="50000000", winner="옛낙찰"), _award(order="001", amount="40000000", lot="2")]
    (row,) = [r for r in history.rows({"bid": [_bid()], "award": awards}) if r["kind"] == "award"]
    assert (row["award_amount"], row["award_lots"], row["notice_order"]) == (40_000_000, 1, 1)


def test_snapshot_has_its_own_schema(tmp_path: Path) -> None:
    rows = radar.merge([], history.rows({"bid": [_bid()], "award": [_award()]}))
    path = tmp_path / "h.sqlite"
    radar.write_sqlite(rows, path, as_of=date(2024, 6, 30), schema=history.SCHEMA, columns=history.COLUMNS)
    back, meta = radar.read_sqlite(path, schema=history.SCHEMA)
    assert back == rows and meta["schema"] == history.SCHEMA
    with pytest.raises(ValueError):
        radar.read_sqlite(path)  # the radar page must not load it


def test_script_target_collects_into_the_history_snapshot(monkeypatch, tmp_path: Path) -> None:
    from purchase_price.scripts import collect_equipment_radar as script

    def fetch(kind, params):
        return _page([_bid()] if kind == "bid" else [_award()])

    monkeypatch.setattr(script, "get_settings", lambda: SimpleNamespace(resolved_g2b_research_service_key="k"))
    monkeypatch.setattr(script, "page_fetcher", lambda key, **kwargs: fetch)
    out = tmp_path / "h.sqlite"
    summary = script.run(7, end=date(2024, 6, 7), dry_run=True, output=out, target="award-history")
    assert summary["raw"] == {"bid": 1, "award": 1} and summary["rows"] == 2
    assert radar.read_sqlite(out, schema=history.SCHEMA)[1]["data_as_of"] == "2024-06-07"


def test_publish_writes_the_history_pointer(tmp_path: Path) -> None:
    from purchase_price.scripts.collect_equipment_radar import publish

    writes = []
    store = SimpleNamespace(put_sqlite=lambda path: SimpleNamespace(key="K", sha256="s"))
    state = SimpleNamespace(write_json=lambda name, payload: writes.append((name, payload["previous"])))
    publish(store, state, tmp_path / "x", rows=2, end=date(2024, 6, 7), current=None, state_name=history.STATE_NAME)
    assert writes == [("award-history-current", None)]


class _FakeR2:
    """Stands in for both the snapshot store and the pointer store; records the prefix it was opened with."""

    def __init__(self):
        self.files, self.pointers, self.prefixes, self.schemas = {}, {}, [], []

    def store(self, settings, *, prefix, schema):
        self.prefixes.append(prefix)
        self.schemas.append(schema)
        return self

    def put_sqlite(self, path):
        key = f"snap-{len(self.files)}"
        self.files[key] = Path(path).read_bytes()
        return SimpleNamespace(key=key, sha256="s-" + key)

    def download_sqlite(self, ref, destination):
        Path(destination).write_bytes(self.files[ref.key])
        return Path(destination)

    def read_json(self, name):
        return self.pointers.get(name)

    def write_json(self, name, payload):
        self.pointers[name] = payload


def _fake_r2(monkeypatch, fetch) -> _FakeR2:
    from purchase_price.scripts import collect_equipment_radar as script
    from purchase_price.storage import r2_serving_index, r2_state

    r2 = _FakeR2()
    monkeypatch.setattr(script, "get_settings", lambda: SimpleNamespace(resolved_g2b_research_service_key="k"))
    monkeypatch.setattr(script, "page_fetcher", lambda key, **kwargs: fetch)
    monkeypatch.setattr(r2_serving_index.R2ServingIndexStore, "from_settings", r2.store)
    monkeypatch.setattr(r2_state.R2OperationalStateStore, "from_settings", lambda settings: r2)
    return r2


def test_pieces_accumulate_and_an_older_piece_keeps_the_newest_date(monkeypatch) -> None:
    from purchase_price.scripts import collect_equipment_radar as script

    pages = {"bid": [_bid(no="OLD")], "award": []}
    r2 = _fake_r2(monkeypatch, lambda kind, params: _page(pages[kind]))
    script.run(7, end=date(2024, 6, 7), dry_run=False, output=None, target="award-history")
    pages.update(bid=[_bid(no="NEW")], award=[_award(no="OLD"), _award(no="NEW")])  # OLD's award arrives later
    script.run(7, end=date(2024, 6, 14), dry_run=False, output=None, target="award-history")
    pages.update(bid=[_bid(no="OLDEST")], award=[])
    summary = script.run(7, end=date(2024, 5, 31), dry_run=False, output=None, target="award-history")

    pointer = r2.pointers[history.STATE_NAME]
    assert set(r2.pointers) == {history.STATE_NAME} and set(r2.prefixes) == {history.PREFIX}
    assert summary["rows"] == pointer["rows"] == 5 and pointer["data_as_of"] == "2024-06-14"
    assert pointer["previous"]["key"] == "snap-1"


def test_default_target_still_writes_the_radar_snapshot(monkeypatch) -> None:
    from purchase_price.scripts import collect_equipment_radar as script

    r2 = _fake_r2(monkeypatch, lambda kind, params: _page([]))
    script.run(7, end=date(2024, 6, 7), dry_run=False, output=None)
    assert set(r2.pointers) == {radar.RADAR_STATE_NAME} and set(r2.prefixes) == {radar.RADAR_PREFIX}


def test_the_search_box_downloads_what_the_collector_published(monkeypatch, tmp_path: Path) -> None:
    from purchase_price.scripts import collect_equipment_radar as script

    r2 = _fake_r2(monkeypatch, lambda kind, params: _page([_bid()] if kind == "bid" else [_award()]))
    script.run(7, end=date(2024, 6, 7), dry_run=False, output=None, target="award-history")
    path, pointer = history.download_current(SimpleNamespace(), tmp_path)

    assert path.name == f"award-history-{pointer['sha256']}.sqlite"
    assert set(r2.prefixes) == {history.PREFIX} and set(r2.schemas) == {history.SCHEMA}
    assert history.lookup(path, ["4220171201"])[0][0]["winner"] == "가상메디칼"


def _snapshot(tmp_path: Path, raw, as_of=date(2026, 12, 23)) -> Path:
    path = tmp_path / "h.sqlite"
    rows = radar.merge([], history.rows(raw))
    radar.write_sqlite(rows, path, as_of=as_of, schema=history.SCHEMA, columns=history.COLUMNS)
    return path


def test_lookup_joins_the_award_and_keeps_only_the_asked_medical_codes(tmp_path: Path) -> None:
    raw = {
        "bid": [
            _bid(no="NEW", bidNtceDt="2026-06-03 10:00:00"),
            _bid(no="NOAWARD", bidNtceDt="2026-05-03 10:00:00"),
            _bid(no="CANCEL", bidNtceDt="2026-07-03 10:00:00", ntceKindNm="취소공고"),
            _bid(no="OTHER", code="4229000001", bidNtceDt="2026-06-03 10:00:00"),
            _bid(no="OLD", bidNtceDt="2022-06-03 10:00:00"),
        ],
        "award": [_award(no="NEW"), _award(no="OTHER"), _award(no="OLD")],
    }
    found, since, as_of = history.lookup(_snapshot(tmp_path, raw), ["4220171201", "3911160101"])
    assert [(r["notice_no"], r["awarded"], r["award_amount"], r["winner"]) for r in found] == [
        ("NEW", 1, 14_000_000, "가상메디칼"),
        ("NOAWARD", 0, None, None),
    ]
    assert (since, as_of) == ("2023-12-24", "2026-12-23")
    assert found[0]["quantity"] == "2" and found[0]["award_date"] == "2024-06-20"
    assert found[0]['notice_order'] == 0 and found[0]['participants'] == '4'


def test_lookup_puts_awarded_notices_before_newer_ones_without_an_award(tmp_path: Path) -> None:
    raw = {"bid": [_bid(no="NEWER", bidNtceDt="2026-09-03 10:00:00"), _bid(no="AWARDED", bidNtceDt="2026-06-03 10:00:00")],
           "award": [_award(no="AWARDED")]}
    assert [r["notice_no"] for r in history.lookup(_snapshot(tmp_path, raw), ["4220171201"])[0]] == ["AWARDED", "NEWER"]


def test_lookup_widens_to_every_year_when_the_last_three_have_none(tmp_path: Path) -> None:
    path = _snapshot(tmp_path, {"bid": [_bid(no="OLD", bidNtceDt="2022-06-03 10:00:00")], "award": []})
    found, since, _ = history.lookup(path, ["4220171201"])
    assert [r["notice_no"] for r in found] == ["OLD"] and since == ""
    assert history.lookup(path, ["4229999999"]) == ([], "", "2026-12-23")
    assert history.lookup(path, ["3911160101"]) == ([], "", "")  # not a medical code: the file is not read


def test_lookup_refuses_a_radar_snapshot(tmp_path: Path) -> None:
    path = tmp_path / "r.sqlite"
    radar.write_sqlite([], path, as_of=date(2026, 12, 23))
    with pytest.raises(ValueError):
        history.lookup(path, ["4220171201"])


@pytest.mark.parametrize(("names", "picked"), [
    (["00_입찰공고문.hwp", "01_2. 규격서.pdf"], 1),
    (["00_공고문(규격가격동시입찰).hwpx", "01_청렴서약서.hwp"], None),  # 규격 is the bidding method here
    (["공고문.hwp", "규격서(규격·가격 동시).hwp"], 1),
    (["공고문.hwp", "구매계약 일반조건 및 규격서.hwp"], 1),
    (["공고문.hwp", "규격서.hwp", "규격확인서.hwp"], 1),
    (["공고문.hwp", "규격서-A.hwp", "규격서-B.hwp"], None),  # one per item: which one is unknown
    (["공고문.hwp", "규격서 작성요령.hwp", "규격서.hwp"], 2),
    (["공고문.hwp", "물품내역서.xlsx", None], None),
])
def test_spec_link_is_chosen_by_file_name(names, picked) -> None:
    assert history.spec_link((n, f"u{i}") for i, n in enumerate(names)) == (None if picked is None else f"u{picked}")


def test_spec_link_reaches_the_search_box_and_older_snapshots_still_open(monkeypatch, tmp_path: Path) -> None:
    from purchase_price.scripts import collect_equipment_radar as script

    named = {"ntceSpecFileNm1": "공고문.hwp", "ntceSpecDocUrl1": "u1", "ntceSpecFileNm2": "규격서.hwp", "ntceSpecDocUrl2": "u2"}
    path = _snapshot(tmp_path, {"bid": [_bid(bidNtceDt="2026-06-03 10:00:00", **named)], "award": []})
    assert history.lookup(path, ["4220171201"])[0][0]["spec_url"] == "u2"

    monkeypatch.setattr(history, "COLUMNS", history.COLUMNS[:-1])  # as written before the column existed
    r2 = _fake_r2(monkeypatch, lambda kind, params: _page([_bid()] if kind == "bid" else []))
    script.run(7, end=date(2024, 6, 7), dry_run=False, output=None, target="award-history")
    old, _ = history.download_current(SimpleNamespace(), tmp_path)
    assert history.lookup(old, ["4220171201"])[0][0]["spec_url"] is None
    monkeypatch.undo()
    r2_again = _fake_r2(monkeypatch, lambda kind, params: _page([_bid(no="R2", **named)] if kind == "bid" else []))
    r2_again.__dict__.update(r2.__dict__)
    script.run(7, end=date(2024, 6, 14), dry_run=False, output=None, target="award-history")
    new, _ = history.download_current(SimpleNamespace(), tmp_path)
    assert {r["notice_no"]: r["spec_url"] for r in history.lookup(new, ["4220171201"])[0]} == {"R1": None, "R2": "u2"}


def test_lookup_returns_deadline_and_award_rate_and_blanks_without_the_columns(tmp_path: Path) -> None:
    raw = {"bid": [_bid(bidNtceDt="2026-06-03 10:00:00", bidClseDt="2026-06-10 11:00:00")], "award": [_award()]}
    path = _snapshot(tmp_path, raw)
    row = history.lookup(path, ["4220171201"])[0][0]
    assert (row["deadline"], row["award_rate"]) == ("2026-06-10", "93.3")

    with closing(sqlite3.connect(path)) as db:
        db.execute("ALTER TABLE notices DROP COLUMN deadline")
        db.execute("ALTER TABLE notices DROP COLUMN award_rate")
        db.commit()
    row = history.lookup(path, ["4220171201"])[0][0]
    assert (row["deadline"], row["award_rate"]) == (None, None)
