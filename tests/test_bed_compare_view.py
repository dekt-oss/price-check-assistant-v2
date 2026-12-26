from __future__ import annotations

import pytest

from purchase_price.services import bed_comparison as bc
from purchase_price.ui import bed_compare_view as view


def _row(inst, beds, devices=1, major="MRI", kind="종합병원", sido="서울특별시"):
    return {
        "inst_id": inst, "inst": inst, "kind": kind, "sido": sido, "sigungu": "",
        "major_code": major, "major": major, "devices": devices, "beds": beds,
    }


def _rows():
    return [
        _row("우리", 100, 5),
        *(_row(f"비교{n}", 100, 1) for n in range(5)),
        *(_row(f"비교{n}", 100, 2, major="CT") for n in range(5)),
        *(_row(f"상급{n}", 1000, 10, major="CT", kind="상급종합병원", sido="부산광역시") for n in range(5)),
        _row("병상모름", None, 3),
        _row("홀로", 3000, 9, sido="제주특별자치도"),
    ]


def _hospital(inst):
    return bc.hospital_comparison(bc.build_index(_rows()), inst)


def test_default_group_and_buttons_follow_the_hospital() -> None:
    assert view.default_group(_hospital("상급0")) == "상급종합"
    assert view.default_group(_hospital("우리")) == "동종 규모"
    unknown = _hospital("병상모름")
    assert view.default_group(unknown) == "전국" and "동종 규모" not in view.group_names(unknown)


def test_index_rows_show_the_real_number_past_200_and_no_index_for_a_zero_average() -> None:
    items = _hospital("우리")["items"]
    rows = {r["major"]: r for r in view.index_rows(items, bc.SIMILAR)}
    # MRI: 우리 5.00, 동종 규모 평균 10대 ÷ 600병상 = 1.67 → 300
    assert rows["MRI"]["dot"] is None and rows["MRI"]["over"] == "300 ▶"
    assert rows["CT"]["dot"] == 0 and not rows["CT"]["over"]
    top = {r["major"]: r for r in view.index_rows(items, bc.TOP_KIND)}
    assert top["MRI"]["note"] == "평균 0 · 지수 없음" and top["MRI"]["dot"] is None
    assert view.index_chart(list(rows.values()), "동종 규모").to_dict()


def test_fewer_than_five_hospitals_show_text_and_no_converted_count() -> None:
    item = next(i for i in _hospital("홀로")["items"] if i["major"] == "MRI")
    rows = view.average_rows([{"group": bc.SIMILAR, **item["groups"][bc.SIMILAR]}])
    assert rows[0]["note"] == "비교 병원 5곳 미만" and rows[0]["value"] is None
    assert view.average_chart(rows).to_dict()
    assert view.converted_text("동종 규모", item["groups"][bc.SIMILAR], 9) is None


@pytest.mark.parametrize(
    ("at_average", "devices", "expected"),
    [
        (100.098, 79, ("약 100대", "환산값과 −21대")),
        (0.33, 1, ("약 0.3대", "환산값과 +0.7대")),
        (12.2, 12, ("약 12대", "환산값과 0대")),
    ],
)
def test_converted_count_and_gap_use_the_shown_number(at_average, devices, expected) -> None:
    first, second = view.converted_text("상급종합", {"devices_at_average": at_average}, devices)
    assert first.endswith(expected[0]) and second.endswith(expected[1])


def test_our_hospital_is_first_with_its_own_rank_and_ties_share_a_rank() -> None:
    index = bc.build_index([_row("가", 100, 3), _row("나", 100, 2), _row("우리", 100, 1), _row("다", 100, 1)])
    table = view.hospital_table(bc.group_hospitals(index, "MRI", bc.ALL, "우리"))
    assert [(r["순위"], r["병원"]) for r in table] == [(3, "● 우리 (우리)"), (1, "가"), (2, "나"), (3, "다")]


def _app(monkeypatch):
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    st.cache_resource.clear()
    monkeypatch.setattr(bc, "load_index", lambda _path: bc.build_index(_rows()))
    monkeypatch.setattr(view.trends, "meta", lambda _path: {"holdings_year": "2025"})
    return AppTest.from_string(
        "from pathlib import Path\nfrom purchase_price.ui import bed_compare_view as v\nv.render(Path('x'))", default_timeout=30
    ).run()


def test_screen_starts_by_equipment_and_covers_known_few_and_unknown_beds(monkeypatch) -> None:
    app = _app(monkeypatch)
    assert not app.exception and app.selectbox[0].label == "장비 선택"

    app.session_state["bed_mode"] = view.BY_HOSPITAL
    app.run()
    assert app.selectbox[0].label == "병원" and app.selectbox[0].value is None

    expected = {"우리": "100 = 동종 규모 평균", "홀로": "동종 규모: 비교 병원 5곳 미만(1곳)", "병상모름": "병상 수를 몰라"}
    for inst, text in expected.items():
        app.selectbox(key="bed_inst").set_value(inst).run()
        assert not app.exception
        assert any(text in m.value for m in app.markdown), inst
    # 병상을 모르면 우리 100병상당·지수 칸이 없다.
    assert list(app.dataframe[0].value.columns) == ["장비", "보유(대)", "전국 평균"]
    # 약칭으로도 찾는다(자료의 장비 이름에는 약칭이 없다).
    monkeypatch.setattr(view.compare, "searchable_name", lambda name: f"{name} (약칭)" if name == "MRI" else name)
    app.text_input(key="bed_find").set_value("약칭").run()
    assert list(app.dataframe[0].value["장비"]) == ["MRI"]
    # 병상 미확인 병원 수는 「집계 기준」에만 적는다.
    assert [m.value for m in app.markdown if "확인하지 못한 1곳" in m.value] == [app.expander[-1].markdown[0].value]
