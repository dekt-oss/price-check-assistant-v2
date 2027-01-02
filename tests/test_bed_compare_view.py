from __future__ import annotations

from purchase_price.services import bed_comparison as bc
from purchase_price.ui import bed_compare_view as view

OURS = view.DEFAULT_HOSPITAL


def _row(inst, beds, devices=1, major="MRI", kind="종합병원", sido="서울특별시"):
    return {
        "inst_id": inst, "inst": inst, "kind": kind, "sido": sido, "sigungu": "",
        "major_code": major, "major": major, "devices": devices, "beds": beds,
    }


def _rows():
    return [
        _row(OURS, 100, 5),
        *(_row(f"비교{n}", 100, 1) for n in range(5)),
        *(_row(f"비교{n}", 100, 2, major="CT") for n in range(5)),
        _row("병상모름", None, 3),
        _row("홀로", 3000, 9, kind="병원", sido="제주특별자치도"),
    ]


def test_average_text_marks_tiny_and_zero_values() -> None:
    assert [view.count_text(v) for v in (None, 0, 0.049, 0.05, 1234.5)] == ["—", "0대", "0.1대 미만", "0.1대", "1,234.5대"]
    assert view.mine_text(0) == "없음" and view.mine_text(3) == "3대"


def test_dot_is_hidden_for_a_zero_average_and_past_twice_the_average_it_is_an_arrow() -> None:
    base = {"major_code": "M", "major": "MRI", "holders": 1, "hospitals": 5}
    rows = view.ratio_rows([
        {**base, "devices": 5, "average": 2.0},  # 2.5배
        {**base, "devices": 4, "average": 2.0},  # 딱 2배
        {**base, "devices": 1, "average": 0.0},
        {**base, "devices": 0, "average": 2.0},
    ])
    assert [(r["dot"], r["over"]) for r in rows] == [(None, "▶"), (200, ""), (None, ""), (0, "")]
    assert rows[3]["mine_text"] == "없음" and rows[0]["holders_text"] == "1/5곳"
    spec = str(view.ratio_chart(rows, 775).to_dict())
    assert "775병상 환산 평균" in spec and "환산 평균" in spec
    assert "병원당 평균" in str(view.ratio_chart(rows, None).to_dict())


def test_defaults_and_targets_follow_the_hospital() -> None:
    index = bc.build_index(_rows())
    assert view.default_hospital(index) == OURS
    assert view.default_hospital(bc.build_index([_row("가", 100)])) is None
    assert "비슷한 규모" in view.targets(index.hospitals[OURS])
    assert "비슷한 규모" not in view.targets(index.hospitals["병상모름"])


def test_our_row_leads_the_table_and_rank_column_disappears_without_beds() -> None:
    index = bc.build_index(_rows())
    table = view.hospital_table(bc.ranked_hospitals(index, "MRI", OURS, ["비교0"]))
    assert table[0]["병원"] == f"● {OURS} (우리)" and table[0]["순위"] == 1
    assert "순위" not in view.hospital_table(bc.ranked_hospitals(index, "MRI", "병상모름", ["비교0"]))[0]


def _app(monkeypatch, rows=None):
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    st.cache_resource.clear()
    monkeypatch.setattr(bc, "load_index", lambda _path: bc.build_index(rows or _rows()))
    monkeypatch.setattr(view.trends, "meta", lambda _path: {"holdings_year": "2025"})
    return AppTest.from_string(
        "from pathlib import Path\nfrom purchase_price.ui import bed_compare_view as v\nv.render(Path('x'))", default_timeout=30
    ).run()


def _said(app, text: str) -> bool:
    return any(text in m.value for m in app.markdown)


def test_screen_starts_with_the_default_hospital_and_covers_known_few_and_unknown_beds(monkeypatch) -> None:
    app = _app(monkeypatch)
    assert not app.exception
    assert app.selectbox(key="cmp_inst").value == OURS and app.selectbox(key="cmp_target").value == "같은 종별"
    assert _said(app, "비교 병원 5곳 · 평균은 100병상 크기로 바꾼 대수이고, 적정 대수가 아닙니다")
    assert len(app.segmented_control) == 1 and not app.dataframe  # 접힌 수치 표는 만들지 않는다

    app.session_state["compare_numbers"] = True
    app.run()
    assert list(app.dataframe[0].value.columns) == ["장비", "우리", "환산 평균", "차이", "100병상당(우리)", "100병상당(비교)", "보유 병원"]
    assert list(app.dataframe[0].value["보유 병원"]) == ["5/5곳", "5/5곳"]

    app.selectbox(key="cmp_inst").set_value("홀로").run()  # 종별 「병원」 비교 병원이 없다
    assert not app.exception and _said(app, "비교 병원 5곳 미만(0곳)")
    app.text_input(key="cmp_find").set_value("mri").run()
    assert list(app.dataframe[0].value.columns) == ["장비", "우리", "보유 병원"]
    assert not app.segmented_control

    app.text_input(key="cmp_find").set_value("")
    app.session_state["compare_numbers"] = True  # AppTest 는 위젯을 누르면 접힘 상태를 처음 값으로 되돌린다
    app.selectbox(key="cmp_inst").set_value("병상모름").run()
    assert not app.exception and _said(app, "병상 수를 몰라")
    assert "병원당 평균" in app.dataframe[0].value.columns
    # 약칭으로도 찾는다(자료의 장비 이름에는 약칭이 없다).
    monkeypatch.setattr(view.compare, "searchable_name", lambda name: f"{name} (약칭)" if name == "MRI" else name)
    app.text_input(key="cmp_find").set_value("약칭").run()
    assert list(app.dataframe[0].value["장비"]) == ["MRI"]
    # 병상 미확인 병원 수는 「집계 기준」에만 적는다.
    assert [m.value for m in app.markdown if "확인하지 못한 1곳" in m.value] == [app.expander[-1].markdown[0].value]

    app.selectbox(key="cmp_inst").set_value(None).run()
    assert not app.exception and app.selectbox(key="cmp_inst").value is None


def test_picking_hospitals_shows_one_table_of_real_counts(monkeypatch) -> None:
    app = _app(monkeypatch)
    app.selectbox(key="cmp_target").set_value(view.PICKED).run()
    assert not app.exception and any("비교할 병원을 고르세요" in m.value for m in app.markdown)
    assert app.multiselect(key="cmp_others").max_selections == 4
    app.multiselect(key="cmp_others").set_value(["비교0", "병상모름"]).run()
    assert not app.exception and not app.segmented_control
    table = app.dataframe[0].value
    assert list(table.columns) == ["장비", "우리 (100병상)", "비교0 (100병상)", "병상모름 (병상 수 미확인)"]
    assert list(table["장비"]) == ["MRI", "CT"]


def test_detail_dialog_lists_our_hospital_first_and_builds_sido_only_when_open(monkeypatch) -> None:
    monkeypatch.setattr(view.compare, "selected_value", lambda *_: "MRI")
    app = _app(monkeypatch)
    assert not app.exception
    assert _said(app, "5대 · 100병상 · 2025년 신고 · 비교 병원과 우리 6곳 중 **1위**")
    assert app.dataframe[0].value.iloc[0]["병원"] == f"● {OURS} (우리)"
    assert "시도별 평균" in [e.label for e in app.expander]


def test_show_purchases_runs_once_with_major_code_only_when_detail_dialog_opens(monkeypatch) -> None:
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    calls: list[str] = []
    st.cache_resource.clear()
    monkeypatch.setattr(bc, "load_index", lambda _path: bc.build_index(_rows()))
    monkeypatch.setattr(view.trends, "meta", lambda _path: {"holdings_year": "2025"})
    monkeypatch.setattr(view, "_test_calls", calls, raising=False)
    script = (
        "from pathlib import Path\n"
        "from purchase_price.ui import bed_compare_view as v\n"
        "v.render(Path('x'), show_purchases=v._test_calls.append)"
    )
    app = AppTest.from_string(script, default_timeout=30).run()
    assert not app.exception and calls == []

    monkeypatch.setattr(view.compare, "selected_value", lambda *_: "MRI")
    app = AppTest.from_string(script, default_timeout=30).run()
    assert not app.exception and calls == ["MRI"]


def test_the_compare_tab_never_reads_trade_data(monkeypatch) -> None:
    from purchase_price.services import (
        purchase_deliveries,
        track_b_hospital_index,
        track_b_model_stats,
    )

    def fail(*_a, **_k):
        raise AssertionError("trade data was read")

    for module, name in (
        (track_b_hospital_index, "hospital_snapshot"),
        (track_b_model_stats, "read_model_stats"),
        (purchase_deliveries, "load_deliveries"),
    ):
        monkeypatch.setattr(module, name, fail)
    app = _app(monkeypatch)
    app.selectbox(key="cmp_target").set_value(view.PICKED).run()
    assert not app.exception


def test_closing_the_detail_changes_the_selection_keys_so_it_does_not_reopen(monkeypatch) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(view, "st", SimpleNamespace(session_state={}))
    before = view._key("chart", "우리")
    view._next_round()  # st.dialog 의 on_dismiss
    assert view._key("chart", "우리") != before
