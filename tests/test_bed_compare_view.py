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
    assert [(r["dot"], r["bar"], r["over"]) for r in rows] == [
        (None, 200, "▶"), (200, 200, ""), (None, None, "▶"), (0, 0, ""),
    ]
    assert [r["diff_text"] for r in rows] == ["+3.0대", "+2.0대", "+1.0대", "−2.0대"]
    assert view.diff_text(1, 1.04) == "같음" and view.diff_text(1, 1.06) == "−0.1대"
    (none,) = view.ratio_rows([{**base, "devices": 0, "average": 0.0}])  # 우리 0 · 평균 0: 점·막대·화살표 없음
    assert (none["dot"], none["bar"], none["over"], none["diff_text"]) == (None, None, "", "같음")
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


def _app(monkeypatch, rows=None, majors=("MRI", "CT")):
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    st.cache_resource.clear()
    monkeypatch.setattr(bc, "load_index", lambda _path: bc.build_index(rows or _rows()))
    monkeypatch.setattr(view.trends, "meta", lambda _path: {"holdings_year": "2025"})
    monkeypatch.setattr(view.trends, "majors", lambda _path: {code: code for code in majors})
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
    assert not app.exception and [g.key for g in app.segmented_control] == ["cmp_picked_view"]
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
    monkeypatch.setattr(view.trends, "majors", lambda _path: {"MRI": "MRI"})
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


def _field_rows():
    """장비 여러 종: 우리보다 많음·적음·비슷·없음(흔함·드묾)과 분야 둘."""

    peers = [f"비교{n}" for n in range(6)]
    held = {  # 코드: (우리 대수, 비교 병원별 대수)
        "B101": (5, [1] * 6),
        "B301": (1, [4] * 6),
        "D101": (2, [2] * 6),
        "D202": (0, [1] * 6),
        "D203": (0, [1, 0, 0, 0, 0, 0]),
        **{f"A{n}": (9, [1] * 6) for n in range(101, 117)},
    }
    rows = []
    for code, (mine, theirs) in held.items():
        rows += [_row(OURS, 100, mine, major=code)] if mine else []
        rows += [_row(peer, 100, count, major=code) for peer, count in zip(peers, theirs, strict=True) if count]
    return rows


def _listed(app) -> int:
    """화면이 적은 「N종 중 M종」의 N."""

    return int(next(m.value for m in app.markdown if "종 중 " in m.value).split("종")[0].replace(",", ""))


def _counts(app) -> dict[str, int]:
    labels = [option.content for option in app.segmented_control(key="cmp_view").proto.options]
    return {name: int(count) for name, count in (label.rsplit(" ", 1) for label in labels)}


def _open_all_rows(app):
    app.session_state["compare_numbers"] = True
    return app.run()


def test_view_counts_equal_the_listed_rows_for_field_search_and_toggle(monkeypatch) -> None:
    app = _app(monkeypatch, _field_rows())
    assert _counts(app) == {bc.SHOW_ALL: 20, bc.SHOW_LESS: 1, bc.SHOW_NEAR: 1, bc.SHOW_MORE: 17, bc.SHOW_MISSING: 1}
    assert app.selectbox(key="cmp_field").options == [bc.ALL_FIELDS, "검체검사", "영상·핵의학", "수술·처치"]

    for field, text in ((bc.ALL_FIELDS, ""), ("수술·처치", ""), ("영상·핵의학", "b3"), (bc.ALL_FIELDS, "d2")):
        app.selectbox(key="cmp_field").set_value(field)
        app.text_input(key="cmp_find").set_value(text)
        for name in bc.VIEWS:
            app.segmented_control(key="cmp_view").set_value(name)
            _open_all_rows(app)
            assert not app.exception
            expected = _counts(app)[name]
            if expected:
                assert _listed(app) == expected == len(app.dataframe[0].value)
            else:
                assert not app.dataframe and _said(app, "장비가 없습니다")

    app.selectbox(key="cmp_field").set_value(bc.ALL_FIELDS)
    app.text_input(key="cmp_find").set_value("")
    app.segmented_control(key="cmp_view").set_value(bc.SHOW_MISSING)
    app.run()
    assert [t.label for t in app.toggle] == ["절반 미만이 가진 1종도 보기"]
    assert "cmp_order" not in [box.key for box in app.selectbox]
    app.toggle(key="cmp_rare").set_value(True)
    _open_all_rows(app)
    assert _counts(app)[bc.SHOW_MISSING] == 2 == _listed(app) == len(app.dataframe[0].value)


def test_fifteen_rows_or_fewer_hide_the_show_all_toggle(monkeypatch) -> None:
    app = _app(monkeypatch, _field_rows())
    assert _said(app, "20종 중 15종") and [t.label for t in app.toggle] == ["모두 보기"]
    app.toggle(key="cmp_show_all").set_value(True).run()
    assert _said(app, "20종 중 20종")
    app.selectbox(key="cmp_field").set_value("수술·처치").run()
    assert _said(app, "2종 중 2종") and not app.toggle


def test_chosen_view_survives_when_its_count_changes(monkeypatch) -> None:
    app = _app(monkeypatch, _field_rows())
    app.segmented_control(key="cmp_view").set_value(bc.SHOW_MORE).run()
    before = _counts(app)[bc.SHOW_MORE]
    app.selectbox(key="cmp_field").set_value("영상·핵의학").run()
    assert _counts(app)[bc.SHOW_MORE] != before
    assert app.segmented_control(key="cmp_view").value == bc.SHOW_MORE and _said(app, "1종 중 1종")


def test_unknown_beds_say_per_hospital_average_everywhere(monkeypatch) -> None:
    app = _app(monkeypatch)
    app.selectbox(key="cmp_inst").set_value("병상모름").run()
    said = " ".join(m.value for m in [*app.markdown, *app.caption])
    assert "병원당 평균" in said and "환산" not in said.replace("환산하지 못하고", "")


def test_quick_button_puts_the_nearest_four_and_the_picked_views_count_rows(monkeypatch) -> None:
    rows = [_row(OURS, 500, 1, major="B101"), _row(OURS, 500, 1, major="B301")]
    for beds in (100, 490, 530, 700, 900):
        rows.append(_row(f"병원{beds}", beds, 1, major="B101"))
        rows.append(_row(f"병원{beds}", beds, 1, major="D101"))
    alone = [_row(OURS, 500), _row("타시도", 500, sido="부산광역시"), _row("타종별", 500, kind="병원")]
    app = _app(monkeypatch, alone)
    app.selectbox(key="cmp_target").set_value(view.PICKED).run()
    assert not app.exception and "cmp_peers" not in [b.key for b in app.button]

    app = _app(monkeypatch, rows)
    app.selectbox(key="cmp_target").set_value(view.PICKED).run()
    assert app.button(key="cmp_peers").label == "서울 종합병원 넣기"
    app.button(key="cmp_peers").click().run()
    assert app.multiselect(key="cmp_others").value == ["병원490", "병원530", "병원700", "병원100"]
    labels = [option.content for option in app.segmented_control(key="cmp_picked_view").proto.options]
    assert labels == ["전체 3", "우리만 없는 장비 1", "우리만 있는 장비 1"]
    for name, major in ((bc.PICKED_MISSING, "D101"), (bc.PICKED_ONLY, "B301")):
        app.segmented_control(key="cmp_picked_view").set_value(name).run()
        assert list(app.dataframe[0].value["장비"]) == [major]
    app.selectbox(key="cmp_inst").set_value(None).run()
    assert not app.exception and "cmp_peers" not in [b.key for b in app.button]


def test_detail_says_not_owned_instead_of_a_rank_and_trend_button_needs_the_device(monkeypatch) -> None:
    monkeypatch.setattr(view.compare, "selected_value", lambda *_: "D202")
    app = _app(monkeypatch, _field_rows(), majors=("D202",))
    assert not app.exception
    assert _said(app, "없음 · 100병상 · 2025년 신고 · **미보유**") and _said(app, "병원별 100병상당 대수")
    assert app.button(key="cmp_to_trends").label == "이 장비 도입 추세 보기"
    assert "cmp_to_trends" not in [b.key for b in _app(monkeypatch, _field_rows(), majors=()).button]


def test_spread_chart_has_one_dot_per_hospital_and_no_mean_line_without_an_average() -> None:
    index = bc.build_index(_rows())
    ranked = bc.ranked_hospitals(index, "MRI", OURS, ["비교0", "병상모름"])
    spec = view.spread_chart(ranked, 100, None).to_dict()
    assert [layer["mark"]["type"] for layer in spec["layer"]] == ["circle", "circle"]
    assert [len(d) for d in spec["datasets"].values()] == [2]  # 병상 미상 병원은 100병상당 값이 없다
    spec = view.spread_chart(ranked, None, 2.9).to_dict()
    assert [layer["mark"]["type"] for layer in spec["layer"]] == ["circle", "circle", "rule", "text"]  # 선은 점 위
    rule, text = spec["layer"][2:]
    for layer in (rule, text):
        assert layer["encoding"]["x"]["field"] == "value"
        assert spec["datasets"][layer["data"]["name"]] == [{"value": 2.9, "글자": "병원당 평균 2.9"}]
    assert rule["encoding"]["y2"]["value"] > rule["encoding"]["y"]["value"]
    assert "평균 0.25" in str(view.spread_chart(ranked, 100, 0.25).to_dict()["datasets"])


def test_screen_wording_for_nothing_to_show_and_for_an_unchosen_hospital(monkeypatch) -> None:
    app = _app(monkeypatch, [_row(OURS, 100, 0), *(_row(f"비교{n}", 100, 0) for n in range(2))])
    assert _said(app, "해당하는 장비가 없습니다.") and not _said(app, "찾는 장비가 없습니다.")
    app.selectbox(key="cmp_inst").set_value(None).run()
    assert "환산 평균은 여기에" in app.expander[-1].markdown[0].value


def test_going_to_trends_switches_the_tab_and_clears_the_selection(monkeypatch) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(view, "st", SimpleNamespace(session_state={}))
    before = view._key("chart", "우리")
    view._go_trends("B101")
    assert view.st.session_state["radar_tab"] == view.TREND_TAB and view.st.session_state["trends_major"] == "B101"
    assert view._key("chart", "우리") != before


def test_page_trend_button_opens_the_trend_tab_on_that_device(monkeypatch, tmp_path) -> None:
    import sqlite3
    from pathlib import Path

    import streamlit as st
    from streamlit.testing.v1 import AppTest

    from purchase_price.services import track_b_hospital_index

    path = tmp_path / "trends.sqlite"
    db = sqlite3.connect(path)
    db.execute(
        "CREATE TABLE trends (year, kind, major_code, major, minor, model, devices, institutions, cohort_devices, registered_company)"
    )
    db.executemany(
        "INSERT INTO trends VALUES (2025, '종합병원', ?, ?, '', '모델', 1, 1, 1, '')",
        [("B301", "자기공명영상진단기"), ("D202", "인공호흡기")],
    )
    db.execute("CREATE TABLE meta (key, value)")
    db.execute("INSERT INTO meta VALUES ('years', '2025')")
    db.commit()
    db.close()

    def down(*_a, **_k):
        raise OSError("no R2 in tests")

    monkeypatch.setattr(view.trends, "download_current", lambda *_: path)
    monkeypatch.setattr(track_b_hospital_index, "hospital_snapshot", down)
    monkeypatch.setattr(bc, "load_index", lambda _path: bc.build_index(_field_rows()))
    def picked(_event, _param, field):  # 브라우저처럼 누른 줄은 그때의 그림 key 에만 남는다
        return "D202" if field == "major_code" and not st.session_state.get("compare_round") else None

    monkeypatch.setattr(view.compare, "selected_value", picked)
    st.cache_data.clear()
    st.cache_resource.clear()
    page = Path(__file__).resolve().parents[1] / "pages" / "22_주요장비_Radar.py"
    app = AppTest.from_file(str(page), default_timeout=30)
    app.session_state["radar_tab"] = "병원 비교"
    app.run()
    app.button(key="cmp_to_trends").click().run()
    assert not app.exception
    assert app.session_state["radar_tab"] == view.TREND_TAB
    assert app.selectbox(key="trends_major").value == "D202"
    app.session_state["radar_tab"] = "병원 비교"
    app.run()
    assert not app.exception and app.selectbox(key="cmp_inst").value == OURS
    assert "cmp_to_trends" not in [b.key for b in app.button]  # 상세 창이 다시 열리지 않는다
    st.cache_data.clear()
    st.cache_resource.clear()
