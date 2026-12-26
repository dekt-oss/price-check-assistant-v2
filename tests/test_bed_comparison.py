from __future__ import annotations

import sqlite3

import pytest

from purchase_price.services import bed_comparison as bc


def _row(inst, beds, devices=1, major="MRI", kind="종합병원", sido="서울특별시", inst_id=None):
    return {
        "inst_id": inst_id or inst, "inst": inst, "kind": kind, "sido": sido, "sigungu": "",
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


def test_average_counts_beds_of_hospitals_without_the_device_and_skips_unknown_beds() -> None:
    groups = _by_group(bc.equipment_comparison(_index(), "MRI", "우리"))

    # 병상 100+130+131+70+100+100 = 631, MRI 4대. 병상모름의 50대는 빠진다.
    assert groups["전국"] == {
        "group": "전국", "average": pytest.approx(400 / 631), "hospitals": 6, "holders": 3, "devices": 4,
    }
    # ±30%: 70 과 130 은 들어가고 131 은 빠진다. 우리도 들어간다.
    assert groups["동종 규모"]["hospitals"] == 5
    assert groups["동종 규모"]["average"] == pytest.approx(300 / 500)


def test_fewer_than_five_hospitals_give_no_average_but_keep_the_count() -> None:
    groups = _by_group(bc.equipment_comparison(_index(), "MRI"))

    assert "동종 규모" not in groups
    assert groups["부산광역시"] == {"group": "부산광역시", "average": None, "hospitals": 2, "holders": 0, "devices": 0}
    assert groups["상급종합병원"]["average"] is None and groups["상급종합병원"]["hospitals"] == 1


def test_hospital_comparison_includes_devices_we_do_not_have() -> None:
    result = bc.hospital_comparison(_index(), "우리")

    assert result["beds"] == 100
    assert result["group_hospitals"] == {"전국": 6, "상급종합병원": 1, "동종 규모": 5, "서울특별시": 4}
    items = {item["major"]: item for item in result["items"]}
    assert [item["major"] for item in result["items"]] == ["CT", "MRI", "PET"]
    assert items["MRI"]["per_100_beds"] == 2
    assert items["PET"]["devices"] == 0 and items["PET"]["per_100_beds"] == 0
    assert items["PET"]["groups"]["전국"]["devices_at_average"] == pytest.approx(100 / 631)
    assert items["PET"]["groups"]["상급종합병원"]["devices_at_average"] is None
    assert bc.hospital_comparison(_index(), "모르는 병원") is None


def test_hospital_without_beds_still_gets_group_averages() -> None:
    result = bc.hospital_comparison(_index(), "병상모름")

    mri = next(item for item in result["items"] if item["major"] == "MRI")
    assert mri["devices"] == 50 and mri["per_100_beds"] is None
    assert mri["groups"]["전국"]["average"] == pytest.approx(400 / 631)
    assert mri["groups"]["전국"]["devices_at_average"] is None
    assert result["group_hospitals"]["동종 규모"] == 0


def test_group_hospitals_are_sorted_and_mark_ours() -> None:
    rows = bc.group_hospitals(_index(), "MRI", "전국", "우리")

    assert [r["inst"] for r in rows] == ["우리", "경계", "밖", "없음1", "없음2", "없음3"]
    assert [r["is_me"] for r in rows] == [True, False, False, False, False, False]
    assert bc.group_hospitals(_index(), "PET", "전국", "우리")[1]["is_me"]  # 0대끼리는 우리 먼저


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
