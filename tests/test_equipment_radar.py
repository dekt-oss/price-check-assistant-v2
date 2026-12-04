from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from purchase_price.services import equipment_radar as radar

ROSTER = {
    radar.normalize_supplier_name(name): radar.Institution(name, code, 1)
    for name, code in (("서울대학교병원", "B550297"), ("전남대학교병원", "B550528"))
}


def _page(items, total=None):
    return SimpleNamespace(items=list(items), total_count=len(items) if total is None else total)


def test_windows_cover_every_day_in_7_day_pieces() -> None:
    w = radar.windows(date(2026, 11, 1), date(2026, 11, 16))
    assert w == [
        (date(2026, 11, 1), date(2026, 11, 7)),
        (date(2026, 11, 8), date(2026, 11, 14)),
        (date(2026, 11, 15), date(2026, 11, 16)),
    ]


def test_short_window_raises_instead_of_publishing_partial_data() -> None:
    def fetch(kind, params):
        return _page([{"bidNtceNo": "1"}], total=5) if params["pageNo"] == 1 else _page([], total=5)

    with pytest.raises(radar.IncompleteCollection):
        radar.collect(fetch, date(2026, 11, 1), date(2026, 11, 7))


def test_failed_page_raises() -> None:
    def fetch(kind, params):
        raise OSError("timeout")

    with pytest.raises(radar.IncompleteCollection):
        radar.collect(fetch, date(2026, 11, 1), date(2026, 11, 7))


def test_zero_rows_is_a_complete_window() -> None:
    raw = radar.collect(lambda kind, params: _page([]), date(2026, 11, 1), date(2026, 11, 7))
    assert raw == {"prespec": [], "bid": [], "award": []}


def test_collect_pages_until_total_and_asks_bids_by_institution() -> None:
    calls = []

    def fetch(kind, params):
        calls.append((kind, params.get("dminsttNm"), params["pageNo"]))
        if kind == "prespec":
            return _page([{"n": params["pageNo"]}] * (100 if params["pageNo"] == 1 else 1), total=101)
        return _page([])

    raw = radar.collect(fetch, date(2026, 11, 1), date(2026, 11, 7))
    assert len(raw["prespec"]) == 101
    assert ("bid", "대학교병원", 1) in calls and ("award", "치과병원", 1) in calls


def _bid(no="R1", order="000", inst="서울대학교병원", budget="0", estimate="0", title="[의료기기] VENTILATOR 1SET"):
    return {"bidNtceNo": no, "bidNtceOrd": order, "dminsttNm": inst, "bidNtceNm": title, "asignBdgtAmt": budget,
            "presmptPrce": estimate, "bidNtceDt": "2026-11-30 10:00:00", "dtilPrdctClsfcNoNm": "인공호흡기",
            "ntceSpecDocUrl1": "https://www.g2b.go.kr/x", "bfSpecRgstNo": "P1"}


def test_amount_rule_keeps_missing_and_big_drops_middle() -> None:
    assert radar.normalize("bid", _bid(budget="1"), ROSTER)["amount_missing"] == 1
    assert radar.normalize("bid", _bid(budget="20000000"), ROSTER)["budget"] == 20_000_000
    assert radar.merge([], [radar.normalize("bid", _bid(budget="19999999"), ROSTER)]) == []


def test_institutions_outside_the_roster_are_dropped_and_names_are_normalised() -> None:
    assert radar.normalize("bid", _bid(inst="강릉시청"), ROSTER) is None
    row = radar.normalize("bid", _bid(inst="전남대학교 병원"), ROSTER)
    assert row["institution"] == "전남대학교병원" and row["tier"] == 1
    assert row["category"] == "equipment" and row["prespec_no"] == "P1"


def test_prespec_row_uses_change_time_as_version() -> None:
    item = {"bfSpecRgstNo": "S1", "rlDminsttNm": "서울대학교병원", "prdctClsfcNoNm": "초음파영상진단장치 구매",
            "asignBdgtAmt": "0", "rgstDt": "2026-12-01", "chgDt": "2026-12-02 09:00:00", "specDocFileUrl1": "u"}
    row = radar.normalize("prespec", item, ROSTER)
    assert row["notice_order"] == 20261202090000 and row["spec_urls"] == '["u"]'


def test_merge_keeps_newest_order_and_never_drops_old_notices() -> None:
    old = [radar.normalize("bid", _bid(no="R1", order="000"), ROSTER), radar.normalize("bid", _bid(no="R0"), ROSTER)]
    newer = radar.normalize("bid", _bid(no="R1", order="001", title="[의료기기] VENTILATOR 2SET"), ROSTER)
    stale = radar.normalize("bid", _bid(no="R1", order="000", title="stale"), ROSTER)
    rows = {r["notice_no"]: r for r in radar.merge(old, [newer, stale])}
    assert rows["R1"]["title"] == "[의료기기] VENTILATOR 2SET" and "R0" in rows


def test_sqlite_round_trip(tmp_path: Path) -> None:
    rows = radar.merge([], [radar.normalize("bid", _bid(), ROSTER)])
    assert radar.write_sqlite(rows, tmp_path / "r.sqlite", as_of=date(2026, 12, 3)) == 1
    back, meta = radar.read_sqlite(tmp_path / "r.sqlite")
    assert back == rows and meta["data_as_of"] == "2026-12-03" and meta["schema"] == radar.RADAR_SCHEMA


def test_roster_file_loads_with_tier_one_hospitals() -> None:
    roster = radar.load_roster(Path(__file__).parents[1] / "data" / "radar_institutions.csv")
    assert roster[radar.normalize_supplier_name("서울대학교병원")].tier == 1
    assert len({inst.name for inst in roster.values()}) == 26


def test_total_count_that_changes_between_pages_aborts() -> None:
    def fetch(kind, params):
        if kind != "prespec":
            return _page([])
        return _page([{"n": 1}] * 100, total=200) if params["pageNo"] == 1 else _page([{"n": 2}], total=101)

    with pytest.raises(radar.IncompleteCollection):
        radar.collect(fetch, date(2026, 11, 1), date(2026, 11, 7))


def test_missing_total_count_aborts() -> None:
    with pytest.raises(radar.IncompleteCollection):
        radar.collect(lambda kind, params: SimpleNamespace(items=[], total_count=None), date(2026, 11, 1), date(2026, 11, 1))


def test_newer_smaller_version_removes_the_older_bigger_one() -> None:
    old = radar.merge([], [radar.normalize("bid", _bid(no="R1", order="000", budget="30000000"), ROSTER)])
    assert len(old) == 1
    newer = radar.normalize("bid", _bid(no="R1", order="001", budget="15000000"), ROSTER)
    assert radar.merge(old, [newer]) == []


class _Store:
    def __init__(self, key):
        self.key = key

    def put_sqlite(self, path):
        return SimpleNamespace(key=self.key, sha256="s-" + self.key)


class _State:
    def __init__(self):
        self.writes = []

    def write_json(self, name, payload):
        self.writes.append((name, payload))


def test_publish_switches_pointer_and_keeps_previous(tmp_path: Path) -> None:
    from purchase_price.scripts.collect_equipment_radar import publish

    state = _State()
    current = {"key": "A", "sha256": "s-A"}
    assert publish(_Store("B"), state, tmp_path / "x", rows=3, end=date(2026, 12, 3), current=current) == "B"
    name, payload = state.writes[0]
    assert name == radar.RADAR_STATE_NAME and payload["key"] == "B" and payload["previous"] == current


def test_publishing_the_same_content_keeps_the_rollback_target(tmp_path: Path) -> None:
    from purchase_price.scripts.collect_equipment_radar import publish

    state = _State()
    current = {"key": "B", "sha256": "s-B", "previous": {"key": "A", "sha256": "s-A"}}
    publish(_Store("B"), state, tmp_path / "x", rows=3, end=date(2026, 12, 3), current=current)
    assert state.writes == []


def test_incomplete_collection_publishes_nothing(monkeypatch, tmp_path: Path) -> None:
    from purchase_price.scripts import collect_equipment_radar as script

    calls = []
    monkeypatch.setattr(script, "get_settings", lambda: SimpleNamespace(resolved_g2b_research_service_key="k"))
    monkeypatch.setattr(script.radar, "collect", lambda *a, **k: (_ for _ in ()).throw(radar.IncompleteCollection("gap")))
    monkeypatch.setattr(script, "publish", lambda *a, **k: calls.append(a))
    with pytest.raises(radar.IncompleteCollection):
        script.run(7, end=date(2026, 12, 3), dry_run=True, output=tmp_path / "r.sqlite")
    assert calls == [] and not (tmp_path / "r.sqlite").exists()


def test_prespec_detail_list_is_parsed_into_names_and_code() -> None:
    item = {"bfSpecRgstNo": "S2", "rlDminsttNm": "서울대학교병원", "prdctClsfcNoNm": "초음파영상진단장치 구매",
            "prdctDtlList": "[1^4220171201^초음파영상진단장치], [2^4220171201^초음파영상진단장치]", "asignBdgtAmt": "0"}
    row = radar.normalize("prespec", item, ROSTER)
    assert row["detail_name"] == "초음파영상진단장치" and row["detail_code"] == "4220171201"
    assert row["category"] == "equipment"


def test_prespec_without_detail_list_falls_back_to_product_name() -> None:
    item = {"bfSpecRgstNo": "S3", "rlDminsttNm": "서울대학교병원", "prdctClsfcNoNm": "환자감시장치", "asignBdgtAmt": "0"}
    assert radar.normalize("prespec", item, ROSTER)["detail_name"] == "환자감시장치"
