from __future__ import annotations

import sqlite3

import pytest

from purchase_price.services import bed_comparison as bc


def _row(inst, beds, devices=1, major="MRI", kind="종합병원", sido="서울특별시"):
    return {
        "inst_id": inst, "inst": inst, "kind": kind, "sido": sido, "sigungu": "",
        "major_code": major, "major": major, "devices": devices, "beds": beds,
    }


def _index():
    return bc.build_index([
        _row("우리", 100, 2),
        _row("우리", 100, 3, major="CT"),  # 같은 병원이 두 줄이어도 병상은 한 번
        _row("경계", 130, 1),
        _row("밖", 131, 1, kind="상급종합병원"),
        _row("없음1", 70, 1, major="CT"),
        _row("없음2", 100, 1, major="CT", sido="부산광역시"),
        _row("없음3", 100, 1, major="PET", sido="부산광역시"),
        _row("병상모름", None, 50),
    ])


def _by_group(rows):
    return {row["group"]: row for row in rows}


def _items(inst, group=bc.ALL):
    return {i["major"]: i for i in bc.hospital_comparison(_index(), inst, group)["items"]}


def test_average_leaves_out_ourselves_and_unknown_beds_but_counts_beds_without_the_device() -> None:
    groups = _by_group(bc.equipment_comparison(_index(), "MRI", "우리"))

    # 우리를 뺀 병상 130+131+70+100+100 = 531, MRI 2대. 병상모름의 50대는 빠진다. 환산은 우리 100병상.
    assert groups["전국"] == {
        "group": "전국", "average": pytest.approx(200 / 531), "per_100_average": pytest.approx(200 / 531),
        "hospitals": 5, "holders": 2,
    }
    # ±30%: 70 과 130 은 들어가고 131 은 빠진다. 그 4곳은 같은 종별과 똑같아 한 줄이고, 4곳이라 평균이 없다.
    assert set(bc.groups(_index(), "우리")["비슷한 규모"]) == {"경계", "없음1", "없음2", "없음3"}
    assert groups["같은 종별"]["hospitals"] == 4 and groups["같은 종별"]["average"] is None
    assert groups["같은 시도"]["hospitals"] == 3
    assert "종합병원" not in groups and list(groups) == ["같은 종별", "같은 시도", "전국", "상급종합병원", "병원"]
    assert "비슷한 규모" not in _by_group(bc.equipment_comparison(_index(), "MRI", "병상모름"))


def test_average_is_converted_to_our_beds_or_per_hospital_when_beds_are_unknown() -> None:
    assert _items("경계")["MRI"]["average"] == pytest.approx(3 / 501 * 130)
    unknown = _items("병상모름")["MRI"]
    assert unknown["average"] == pytest.approx(4 / 6) and unknown["per_100_beds"] is None


def test_zero_owned_needs_half_of_the_hospitals_unless_searched() -> None:
    items = _items("우리").values()
    assert [i["major"] for i in bc.arrange(items)] == ["CT", "MRI"]  # PET 은 5곳 중 1곳
    assert {i["major"] for i in bc.arrange(items, searched=True)} == {"CT", "MRI", "PET"}
    half = [{"major": "반", "devices": 0, "holders": 3, "hospitals": 6, "average": 1.0}]
    assert bc.arrange(half) == half and bc.arrange([{**half[0], "holders": 2}]) == []
    assert bc.arrange([{**half[0], "holders": 0, "hospitals": 0, "average": None}]) == []


def test_three_views_order_the_rows() -> None:
    def item(major, devices, average, holders):
        return {"major": major, "devices": devices, "average": average, "holders": holders, "hospitals": 10}

    items = [item("가", 9, 8.0, 5), item("나", 1, 6.0, 9), item("다", 0, 2.0, 6), item("라", 0, 1.0, 8)]
    names = lambda view: [i["major"] for i in bc.arrange(items, view)]  # noqa: E731
    assert names(bc.BY_GAP) == ["나", "다", "가", "라"]
    assert names(bc.BY_MISSING) == ["라", "다"]
    assert names(bc.BY_OWNED) == ["가", "나", "라", "다"]


def test_picked_hospitals_show_real_counts_without_all_zero_devices() -> None:
    rows = bc.picked_comparison(_index(), "우리", ["밖", "병상모름"])
    assert [(r["major"], r["counts"]) for r in rows] == [("MRI", [2, 1, 50]), ("CT", [3, 0, 0])]  # PET 은 모두 0대


def test_ranking_shares_ties_and_puts_ours_first() -> None:
    index = bc.build_index([_row("가", 100, 3), _row("나", 200, 4), _row("우리", 100, 2), _row("다", 50, 1)])
    rows = bc.ranked_hospitals(index, "MRI", "우리", ["가", "나", "다"])
    assert [(r["inst"], r["rank"], r["is_me"]) for r in rows] == [
        ("우리", 2, True), ("가", 1, False), ("나", 2, False), ("다", 2, False),
    ]
    unknown = bc.ranked_hospitals(_index(), "MRI", "병상모름", ["우리", "밖"])
    assert [(r["inst"], r["rank"]) for r in unknown] == [("병상모름", None), ("우리", None), ("밖", None)]


def test_sido_comparison_puts_missing_averages_last() -> None:
    rows = bc.sido_comparison(_index(), "MRI", "우리")
    assert [(r["group"], r["average"]) for r in rows] == [("부산광역시", None), ("서울특별시", None)]


def test_load_index_reads_holdings_and_handles_an_old_snapshot(tmp_path) -> None:
    path = tmp_path / "trends.sqlite"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE trends (year)")
    db.commit()
    assert bc.load_index(path) is None
    row = _row("우리", 100, 2)
    db.execute(f"CREATE TABLE holdings ({', '.join(row)})")
    db.execute(f"INSERT INTO holdings VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
    db.commit()
    db.close()
    assert bc.load_index(path).devices == {"MRI": {"우리": 2}}


def test_groups_with_the_same_hospitals_appear_once_in_the_detail() -> None:
    rows = [
        {"inst_id": str(n), "inst": f"병원{n}", "kind": "상급종합병원", "sido": "부산", "sigungu": "가", "beds": 500,
         "major_code": "B1", "major": "장비", "devices": n}
        for n in range(6)
    ]
    found = bc.equipment_comparison(bc.build_index(rows), "B1", "0")
    assert [s["group"] for s in found if s["hospitals"]] == [bc.SAME_KIND]
