from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from purchase_price.services import equipment_trends as trends
from purchase_price.ui import equipment_compare as compare


def _walk_font_sizes(spec: object) -> list[int | float]:
    sizes: list[int | float] = []
    if isinstance(spec, dict):
        for key, value in spec.items():
            if key in {"fontSize", "labelFontSize", "titleFontSize"} and isinstance(value, int | float):
                sizes.append(value)
            else:
                sizes.extend(_walk_font_sizes(value))
    elif isinstance(spec, list):
        for item in spec:
            sizes.extend(_walk_font_sizes(item))
    return sizes


def test_selection_parsing_and_dialog_opens_only_when_value_changes() -> None:
    assert compare.selected_value({"selection": {"pick": [{"model": "Vida"}]}}, "pick", "model") == "Vida"
    assert compare.selected_value({"selection": {"pick": {"model": ["Vida"]}}}, "pick", "model") == "Vida"
    assert compare.selected_value(SimpleNamespace(selection={"pick": []}), "pick", "model") is None
    assert compare.selected_row_index({"selection": {"rows": [2]}}) == 2
    assert compare.selected_row_index({"selection": {"rows": []}}) is None

    state: dict[str, object] = {}
    assert compare.next_dialog_target(state, "slot", None) is None
    assert compare.next_dialog_target(state, "slot", "Vida") == "Vida"
    # 대화창을 닫아도 선택값이 남아 있으므로 같은 값이면 다시 열리지 않는다
    assert compare.next_dialog_target(state, "slot", "Vida") is None
    assert compare.next_dialog_target(state, "slot", "Premier") == "Premier"
    assert compare.next_dialog_target(state, "slot", None) is None
    assert compare.next_dialog_target(state, "slot", "Premier") == "Premier"


def test_trend_table_with_trades_hides_zero_trade_links_and_marks_unavailable(monkeypatch) -> None:
    monkeypatch.setenv("PUBLIC_APP_URL", "https://example.test/")
    table = [
        {"모델": "MAGNETOM Vida", "2025년": 128},
        {"모델": "SIGNA Premier", "2025년": 50},
        {"모델": "모델명 미기재", "2025년": 10},
    ]
    counts = {"signapremier": 12}

    with_stats = compare.trend_table_with_trades(table, counts)
    assert with_stats[0]["모델명 일치 거래"] == 0 and with_stats[0]["가격 조사"] is None
    assert with_stats[1]["모델명 일치 거래"] == 12 and "SIGNA%20Premier" in str(with_stats[1]["가격 조사"])
    assert with_stats[2]["모델명 일치 거래"] is None and with_stats[2]["가격 조사"] is None

    # 통계를 못 읽었을 때는 0건과 구별하고 가격 조사 링크는 유지한다
    unavailable = compare.trend_table_with_trades(table, None)
    assert unavailable[0]["모델명 일치 거래"] == compare.TRADE_UNAVAILABLE_CELL
    assert unavailable[0]["가격 조사"] is not None
    assert unavailable[2]["가격 조사"] is None


def test_traded_major_table_and_holdings_formatting(monkeypatch) -> None:
    monkeypatch.setenv("PUBLIC_APP_URL", "https://example.test/")
    peers = compare.traded_major_table([
        {"model": "SIGNA Premier", "registered_company": "GE", "trades": 9, "latest_devices": 30}
    ])
    assert peers[0]["모델명 일치 거래"] == 9 and str(peers[0]["가격 조사"]).startswith("https://example.test/?q=")

    item = trends.HoldingItem(
        major_code="B301",
        major="자기공명영상진단기",
        my_devices=4,
        my_value=0.8,
        peer_median=0.4,
        holder_count=10,
        all_holder_count=10,
        peer_count=12,
        holder_pct=83,
        percentile=75.0,
        position="비교 병원 가운데 구간",
        count_recommended=True,
        peer_values=(),
    )
    assert compare.holding_display_name(item, unit="per_100_beds") == "자기공명영상진단기 · 대수로 보세요"
    assert compare.holding_display_name(item, unit="count") == "자기공명영상진단기"
    assert compare.holding_value_label(item, unit="per_100_beds") == "우리 0.8 · 가운데 0.4"
    assert compare.format_holding_value(4.0, "count") == "4대"
    assert compare.format_holding_value(1.5, "count") == "1.5대"
    assert compare.format_holding_value(0.04, "per_100_beds") == "0.04"
    assert compare.holdings_popover_text("출처: 심평원").startswith(compare.HOLDINGS_BED_NOTE)


def test_few_peers_and_missing_tables() -> None:
    item = trends.HoldingItem(
        major_code="A206",
        major="심전도감시기",
        my_devices=20,
        my_value=4.0,
        peer_median=3.0,
        holder_count=2,
        all_holder_count=2,
        peer_count=3,
        holder_pct=67,
        percentile=None,
        position="",
        count_recommended=False,
        peer_values=(("병원B", 5.0), ("병원A", 1.0)),
    )
    wide = compare.few_peers_table([item], my_inst="우리병원", peer_names=["병원A", "병원B", "병원C"], unit="per_100_beds")
    assert wide == [{"장비": "심전도감시기", "우리병원 (우리)": "4.0", "병원A": "1.0", "병원B": "5.0", "병원C": "—"}]

    summary = compare.few_peers_summary_table([item], unit="per_100_beds")
    assert summary[0]["비교 병원별 값"] == "병원B 5.0, 병원A 1.0"

    missing = trends.HoldingItem(
        major_code="D202",
        major="인공호흡기",
        my_devices=0,
        my_value=0.0,
        peer_median=12.0,
        holder_count=8,
        all_holder_count=8,
        peer_count=10,
        holder_pct=80,
        percentile=None,
        position="",
        count_recommended=False,
        peer_values=(),
    )
    miss_table = compare.missing_holdings_table([missing], unit="count")
    assert miss_table == [{"장비": "인공호흡기", "상태": "없음 · 비교 병원의 80%가 보유", "보유 병원 가운데 값": "12대"}]


def _param_names(spec: dict) -> set[str]:
    names = {p.get("name") for p in spec.get("params", []) if isinstance(p, dict)}
    for layer in spec.get("layer", []):
        if isinstance(layer, dict):
            names.update(p.get("name") for p in layer.get("params", []) if isinstance(p, dict))
    return {str(n) for n in names if n}


def _assert_rows_line_up_and_whole_row_clicks(spec: dict) -> None:
    ys = [layer["encoding"]["y"] for layer in spec["layer"] if "y" in layer["encoding"]]
    assert all(y == ys[0] for y in ys) and ys[0]["scale"]["type"] == "band" and ys[0]["axis"] is None
    hit = spec["layer"][-1]["encoding"]
    assert hit["x"] == {"value": 0} and hit["x2"] == {"value": "width"}


def test_unnamed_and_notice_tables_keep_the_source_text() -> None:
    delivery = {
        "date": "2026-10-15", "institution": "국군수도병원", "unit_price": 3_172_000_000, "quantity": 1, "unit": "대",
        "model_name": "수요기관규격", "business_name": "MRI 구매",
    }
    rows = compare.unnamed_delivery_table([delivery, {**delivery, "model_name": ""}])
    assert [r["모델란"] for r in rows] == ["수요기관규격", "(빈칸)"]
    assert rows[0]["기록 금액(원)"] == 3_172_000_000 and "1대 가격" not in str(rows)

    notice = {"posted": "2026-10-19", "institution": "전북대학교병원", "title": "MRI", "award_amount": None, "winner": None,
              "awarded": False, "url": "javascript:x"}
    assert compare.purchase_notice_table([notice])[0]["낙찰업체"] == "낙찰 기록 없음"
    assert compare.purchase_notice_table([notice])[0]["원문"] is None


def test_charts_build_valid_specs_with_minimum_font_size_and_selections() -> None:
    dumbbell = compare.trend_dumbbell_chart(
        [
            {"model": "Vida", "registered_company": "지멘스", "start": 100, "end": 128, "delta": 28, "label": "128대 (+28)"},
            {"model": "Premier", "registered_company": "GE", "start": 40, "end": 55, "delta": 15, "label": "55대 (+15)"},
        ],
        first_year=2023,
        last_year=2025,
    ).to_dict()
    assert len(dumbbell["layer"]) == 6
    assert all(size >= 13 for size in _walk_font_sizes(dumbbell))
    assert "pick" in _param_names(dumbbell)

    _assert_rows_line_up_and_whole_row_clicks(dumbbell)

    single_year = compare.trend_dumbbell_chart(
        [{"model": "Vida", "registered_company": "", "start": 10, "end": 10, "delta": 0, "label": "10대"}],
        first_year=2025,
        last_year=2025,
    ).to_dict()
    assert len(single_year["layer"]) == 4

    yearly = compare.model_yearly_chart([{"year": 2023, "devices": 10}, {"year": 2025, "devices": 20}]).to_dict()
    assert all(size >= 13 for size in _walk_font_sizes(yearly))

    item = trends.HoldingItem(
        major_code="A206",
        major="심전도감시기",
        my_devices=40,
        my_value=7.5,
        peer_median=7.8,
        holder_count=10,
        all_holder_count=10,
        peer_count=12,
        holder_pct=83,
        percentile=45.0,
        position="비교 병원 가운데 구간",
        count_recommended=False,
        peer_values=(),
    )
    pos = compare.holdings_position_chart([item], unit="per_100_beds").to_dict()
    assert all(size >= 13 for size in _walk_font_sizes(pos))
    assert "pick" in _param_names(pos)
    _assert_rows_line_up_and_whole_row_clicks(pos)
    assert "적은 쪽" in str(pos) and "많은 쪽" in str(pos)

    detail = compare.holding_detail_bar_chart(
        [
            {"inst": "병원A", "devices": 20, "beds": 500, "value": 4.0, "is_me": False},
            {"inst": "우리병원", "devices": 15, "beds": 500, "value": 3.0, "is_me": True},
        ],
        unit="per_100_beds",
        peer_median=3.5,
    ).to_dict()
    assert len(detail["layer"]) == 3  # 막대 + 값 글자 + 가운데 값 세로선
    assert all(size >= 13 for size in _walk_font_sizes(detail))


def _open(page: Path, tab: str):
    """그 탭을 연 채로 화면을 돈다(탭은 열려 있을 때만 그려진다)."""

    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(page), default_timeout=30)
    app.session_state["radar_tab"] = tab
    return app.run()


def _radar_fixture(monkeypatch, tmp_path: Path):
    """도입 추세 스냅샷(병원 7곳)을 준비하고 (화면 경로, 스냅샷 경로)를 돌려준다. 병원 납품 사본은 아직 없다."""

    import streamlit as st

    from purchase_price.services import equipment_radar as radar
    from purchase_price.services import purchase_notices as hp
    from purchase_price.services import track_b_hospital_index as hospital_index
    from purchase_price.ui import award_history

    def _row(inst, model, count, major_code="B301", major="자기공명영상진단기"):
        return [inst, f"병원{inst}", "상급종합병원", "서울", "종로구", major, major_code, "3.0T 이상", "x", model, "수허1-1호", count]

    def _frame(rows):
        frame = pd.DataFrame(rows, columns=trends.HIRA_COLUMNS)
        frame["count"] = frame["count"].astype(int)
        return frame

    inst_ids = [chr(65 + i) * 24 for i in range(7)]
    frames = {
        2023: _frame([_row(inst_ids[0], "MAGNETOM Vida", 2), _row(inst_ids[1], "SIGNA Premier", 1)]),
        2025: _frame([
            *(_row(iid, "MAGNETOM Vida", 2 + idx) for idx, iid in enumerate(inst_ids)),
            *(_row(iid, "M1", 10 + idx, "A206", "심전도감시기") for idx, iid in enumerate(inst_ids)),
            *(_row(iid, "V1", 5, "D202", "인공호흡기") for iid in inst_ids[1:]),  # 첫 병원은 0대
        ]),
    }
    beds = {iid: 500 for iid in inst_ids}
    db_path = tmp_path / "trends.sqlite"
    trends.write_sqlite(
        trends.aggregate(frames),
        db_path,
        years=[2023, 2025],
        source="test",
        holdings=trends.holdings(frames[2025], beds),
        holdings_meta={"holdings_year": "2025", "holdings_beds_source": "test-beds"},
    )

    monkeypatch.setattr(award_history, "snapshot_path", lambda: None)
    monkeypatch.setattr(hp, "read_history", lambda *_: [])
    monkeypatch.setattr(radar, "download_current", lambda *_: None)
    monkeypatch.setattr(trends, "download_current", lambda *_: db_path)
    monkeypatch.setattr(hospital_index, "hospital_snapshot", lambda *_: (None, None))
    st.cache_data.clear()
    st.cache_resource.clear()

    page = Path(__file__).resolve().parents[1] / "pages" / "22_주요장비_Radar.py"
    return page, db_path


def test_trends_and_holdings_tabs_render_without_exception(monkeypatch, tmp_path: Path) -> None:
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    from purchase_price.services import track_b_hospital_index as hospital_index

    page, db_path = _radar_fixture(monkeypatch, tmp_path)

    app = AppTest.from_file(str(page), default_timeout=30).run()
    assert not app.exception
    for tab in ("도입 추세", "보유 비교"):
        app = _open(page, tab)
        assert not app.exception
        assert not app.tabs[1].warning and not app.tabs[2].warning

    # 거래 통계를 못 읽으면 0건이 아니라 실패라고 쓰고, 읽었으면 0건과 모델 미기재 납품·공고를 보여 준다
    real_selected = compare.selected_value
    monkeypatch.setattr(
        compare, "selected_value", lambda e, p, f: "MAGNETOM Vida" if f == "model" else real_selected(e, p, f)
    )
    app = _open(page, "도입 추세")
    assert not app.exception
    assert compare.TRADE_UNAVAILABLE_MESSAGE in [w.value for w in app.warning]
    assert not any("조달 기록 0건" in m.value for m in app.markdown)

    from purchase_price.services import purchase_deliveries, track_b_model_stats

    delivery = {
        "date": "2026-10-15", "institution": "국군수도병원", "unit_price": 3_172_000_000, "quantity": 1, "unit": "대",
        "model_name": "수요기관규격", "business_name": "MRI 구매", "same_company": True,
    }
    monkeypatch.setattr(hospital_index, "hospital_snapshot", lambda *_: (db_path, {}))
    monkeypatch.setattr(track_b_model_stats, "read_model_stats", lambda *_a, **_k: [])
    monkeypatch.setattr(
        purchase_deliveries, "equipment_codes", lambda *_: {"자기공명영상진단기": {"detail_code": "4220160101"}}
    )
    monkeypatch.setattr(
        purchase_deliveries,
        "unnamed_deliveries",
        lambda *_: [delivery, {**delivery, "institution": "다른 공급사 병원", "same_company": False}],
    )
    st.cache_data.clear()
    st.cache_resource.clear()
    app = _open(page, "도입 추세")
    assert not app.exception
    text = " ".join(m.value for m in app.markdown)
    assert "모델명이 일치하는 조달 기록 0건" in text and "이 기록만으로 MAGNETOM Vida 납품인지는 알 수 없습니다" in text
    assert "거래가 없는 모델" not in text and "나라장터에 나오지 않습니다" not in text
    shown = next(d.value for d in app.dataframe if "모델란" in d.value.columns)
    assert list(shown["병원"]) == ["국군수도병원"]  # 다른 공급사 납품은 넣지 않는다
    monkeypatch.setattr(compare, "selected_value", real_selected)
    app = _open(page, "보유 비교")

    # 보유 비교 탭에서 첫 병원을 골라 위치도와 미보유 목록이 오류 없이 그려지는지 확인
    holdings_tab = app.tabs[2]
    inst_box = holdings_tab.selectbox[0]
    inst_box.select_index(0).run()
    assert not app.exception
    assert not app.tabs[1].warning and not app.tabs[2].warning

    st.cache_data.clear()
    st.cache_resource.clear()


def test_equipment_names_carry_common_abbreviations_for_search() -> None:
    assert compare.searchable_name("자기공명영상진단기") == "자기공명영상진단기 (MRI)"
    assert compare.searchable_name("전산화단층촬영장치") == "전산화단층촬영장치 (CT)"
    assert compare.searchable_name("인공호흡기") == "인공호흡기"
    assert compare.searchable_name("콘 빔(Cone beam) CT") == "콘 빔(Cone beam) CT"


def _hospital_copy(monkeypatch, db_path: Path) -> list[int]:
    """병원 납품 사본이 있는 것으로 꾸미고, 사본을 받으러 간 횟수를 세는 목록을 돌려준다."""

    from purchase_price.services import track_b_hospital_index as hospital_index

    calls: list[int] = []
    monkeypatch.setattr(
        hospital_index,
        "hospital_snapshot",
        lambda *_: (calls.append(1), (db_path, {"data_as_of": "2026-12-30"}))[1],
    )
    return calls


def test_a_closed_tab_reads_and_computes_nothing_and_the_copy_is_read_once(monkeypatch, tmp_path: Path) -> None:
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    from purchase_price.services import track_b_model_stats

    page, db_path = _radar_fixture(monkeypatch, tmp_path)
    copies = _hospital_copy(monkeypatch, db_path)
    counts = {"trends": 0, "stats": 0, "full_table": 0}
    real_download, real_stats, real_table = trends.download_current, track_b_model_stats.read_model_stats, trends.model_table

    def counted(name, real):
        def call(*args, **kwargs):
            counts[name] += 1
            return real(*args, **kwargs)

        return call

    monkeypatch.setattr(trends, "download_current", counted("trends", real_download))
    monkeypatch.setattr(track_b_model_stats, "read_model_stats", counted("stats", real_stats))
    monkeypatch.setattr(trends, "model_table", counted("full_table", real_table))

    app = AppTest.from_file(str(page), default_timeout=30).run()  # 처음 열 때: 첫 탭만
    assert not app.exception
    assert counts == {"trends": 0, "stats": 0, "full_table": 0} and copies == []

    app = _open(page, "도입 추세")
    assert not app.exception
    assert counts["trends"] == 1 and counts["stats"] == 1 and len(copies) == 1
    assert counts["full_table"] == 0  # 접힌 「전체 모델 보기」는 표를 만들지 않는다
    assert not any(d.value is not None and "모델" in d.value.columns for d in app.tabs[1].dataframe)

    app = AppTest.from_file(str(page), default_timeout=30)
    app.session_state["radar_tab"] = "도입 추세"
    app.session_state["trends_full_models"] = True
    app.run()
    assert not app.exception and counts["full_table"] == 1
    assert any("모델" in d.value.columns for d in app.tabs[1].dataframe)

    app = _open(page, "보유 비교")  # 다른 탭을 열어도 사본은 한 번만 받는다(10분 캐시)
    assert not app.exception and len(copies) == 1
    st.cache_data.clear()
    st.cache_resource.clear()


def test_values_chosen_in_each_tab_survive_visits_to_the_other_tabs(monkeypatch, tmp_path: Path) -> None:
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    page, db_path = _radar_fixture(monkeypatch, tmp_path)
    _hospital_copy(monkeypatch, db_path)
    app = AppTest.from_file(str(page), default_timeout=30)

    def go(tab: str) -> None:
        app.session_state["radar_tab"] = tab
        app.run()
        assert not app.exception, tab
        assert all("불러오지 못했" not in w.value and "Session State" not in w.value for w in app.warning), tab

    def choose(tab: str, widget) -> None:
        app.session_state["radar_tab"] = tab  # AppTest 는 위젯을 누를 때 탭을 처음 값으로 되돌린다
        widget.run()
        assert not app.exception, tab

    go("도입 추세")
    choose("도입 추세", app.selectbox(key="trends_major").select("A206"))
    choose("도입 추세", app.multiselect(key="trends_kinds").set_value(["상급종합병원"]))
    choose("도입 추세", app.segmented_control(key="trends_sort").set_value("많이 가진 순"))
    go("보유 비교")
    choose("보유 비교", app.selectbox(key="holdings_inst").select_index(1))
    choose("보유 비교", app.checkbox(key="holdings_same_sido").check())
    go("병상당 비교")
    choose("병상당 비교", app.segmented_control(key="bed_mode").set_value("병원 기준"))
    choose("병상당 비교", app.selectbox(key="bed_inst").select_index(2))
    choose("병상당 비교", app.text_input(key="bed_find").set_value("MRI"))
    picked = {key: app.session_state[key] for key in ("holdings_inst", "bed_inst", "bed_find", "bed_mode")}

    for tab in ("병원 구매 현황", "도입 추세", "보유 비교", "병상당 비교", "도입 추세", "병상당 비교"):
        go(tab)
    go("도입 추세")
    assert app.selectbox(key="trends_major").value == "A206"
    assert app.multiselect(key="trends_kinds").value == ["상급종합병원"]
    assert app.segmented_control(key="trends_sort").value == "많이 가진 순"
    go("보유 비교")
    assert app.selectbox(key="holdings_inst").value == picked["holdings_inst"]
    assert app.checkbox(key="holdings_same_sido").value is True
    go("병상당 비교")
    assert app.segmented_control(key="bed_mode").value == "병원 기준"
    assert app.selectbox(key="bed_inst").value == picked["bed_inst"]
    assert app.text_input(key="bed_find").value == "MRI"
    st.cache_data.clear()
    st.cache_resource.clear()


def test_a_closed_detail_dialog_is_not_reopened_after_visiting_another_tab_but_opens_on_a_new_click(
    monkeypatch, tmp_path: Path
) -> None:
    import streamlit as st

    from purchase_price.services import track_b_model_stats

    page, db_path = _radar_fixture(monkeypatch, tmp_path)
    _hospital_copy(monkeypatch, db_path)
    monkeypatch.setattr(track_b_model_stats, "read_model_stats", lambda *_a, **_k: [])
    clicked = {"model": "MAGNETOM Vida"}
    real_selected = compare.selected_value
    monkeypatch.setattr(
        compare, "selected_value", lambda e, p, f: clicked["model"] if f == "model" else real_selected(e, p, f)
    )

    def dialog_is_open(app) -> bool:
        return any("모델명이 일치하는 조달 기록" in m.value for m in app.markdown)

    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(page), default_timeout=30)

    def go(tab: str):
        app.session_state["radar_tab"] = tab
        app.run()
        assert not app.exception, tab
        return dialog_is_open(app)

    assert go("도입 추세") is True  # 줄을 눌러 창이 열린다
    assert go("도입 추세") is False  # 같은 선택이 남아 있어도 다시 열리지 않는다
    assert go("보유 비교") is False and go("병상당 비교") is False
    assert go("도입 추세") is False  # 탭을 돌아와도 닫은 창은 닫힌 채
    clicked["model"] = None  # 탭을 떠나 있는 동안 그림의 선택이 지워진 것과 같다
    assert go("도입 추세") is False
    clicked["model"] = "MAGNETOM Vida"  # 같은 줄을 다시 누른다
    assert go("도입 추세") is True
    st.cache_data.clear()
    st.cache_resource.clear()
