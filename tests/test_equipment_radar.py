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
    assert radar.normalize("bid", _bid(budget="19999999"), ROSTER) is None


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
    rows = [radar.normalize("bid", _bid(), ROSTER)]
    assert radar.write_sqlite(rows, tmp_path / "r.sqlite", as_of=date(2026, 12, 3)) == 1
    back, meta = radar.read_sqlite(tmp_path / "r.sqlite")
    assert back == rows and meta["data_as_of"] == "2026-12-03" and meta["schema"] == radar.RADAR_SCHEMA


def test_roster_file_loads_with_tier_one_hospitals() -> None:
    roster = radar.load_roster(Path(__file__).parents[1] / "data" / "radar_institutions.csv")
    assert roster[radar.normalize_supplier_name("서울대학교병원")].tier == 1
    assert len({inst.name for inst in roster.values()}) == 26
