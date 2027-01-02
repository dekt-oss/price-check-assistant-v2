from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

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


def test_traded_major_table(monkeypatch) -> None:
    monkeypatch.setenv("PUBLIC_APP_URL", "https://example.test/")
    peers = compare.traded_major_table([
        {"model": "SIGNA Premier", "registered_company": "GE", "trades": 9, "latest_devices": 30}
    ])
    assert peers[0]["모델명 일치 거래"] == 9 and str(peers[0]["가격 조사"]).startswith("https://example.test/?q=")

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


def test_dumbbell_narrow_width_keeps_a_forward_range() -> None:
    row = {"model": "Vida", "start": 1000, "end": 1234, "delta": 234, "label": "1,234대 (+234)"}
    spec = compare.trend_dumbbell_chart([row], first_year=2023, last_year=2025).to_dict()
    start, end = spec["layer"][1]["encoding"]["x"]["scale"]["range"]
    assert start["expr"] == "width < 480 ? 10 : 190" and end["expr"] == "width - 100"
    assert eval(end["expr"], {"width": 310}) > 10
    assert spec["layer"][-1]["mark"]["size"]["expr"] == "width < 480 ? 50 : 34"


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


def test_trends_and_compare_tabs_render_without_exception(monkeypatch, tmp_path: Path) -> None:
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    from purchase_price.services import track_b_hospital_index as hospital_index

    page, db_path = _radar_fixture(monkeypatch, tmp_path)

    app = AppTest.from_file(str(page), default_timeout=30).run()
    assert not app.exception
    for tab in ("도입 추세", "병원 비교"):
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

    app = _open(page, "병원 비교")  # 다른 탭을 열어도 사본은 한 번만 받는다(10분 캐시)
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
    go("병원 비교")
    choose("병원 비교", app.selectbox(key="cmp_inst").select_index(2))
    choose("병원 비교", app.selectbox(key="cmp_target").set_value("병원 직접 고르기"))
    choose("병원 비교", app.multiselect(key="cmp_others").set_value(["A" * 24]))
    choose("병원 비교", app.text_input(key="cmp_find").set_value("MRI"))
    picked = {key: app.session_state[key] for key in ("cmp_inst", "cmp_others")}

    for tab in ("병원 구매 현황", "도입 추세", "병원 비교", "병원 구매 현황", "병원 비교"):
        go(tab)
    go("도입 추세")
    assert app.selectbox(key="trends_major").value == "A206"
    assert app.multiselect(key="trends_kinds").value == ["상급종합병원"]
    assert app.segmented_control(key="trends_sort").value == "많이 가진 순"
    go("병원 비교")
    assert app.selectbox(key="cmp_inst").value == picked["cmp_inst"]
    assert app.selectbox(key="cmp_target").value == "병원 직접 고르기"
    assert app.multiselect(key="cmp_others").value == picked["cmp_others"]
    assert app.text_input(key="cmp_find").value == "MRI"
    # 지운 병원은 기본값으로 되살아나지 않는다
    choose("병원 비교", app.selectbox(key="cmp_inst").set_value(None))
    go("도입 추세")
    go("병원 비교")
    assert app.selectbox(key="cmp_inst").value is None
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
    assert go("병원 비교") is False and go("병원 구매 현황") is False
    assert go("도입 추세") is False  # 탭을 돌아와도 닫은 창은 닫힌 채
    clicked["model"] = None  # 탭을 떠나 있는 동안 그림의 선택이 지워진 것과 같다
    assert go("도입 추세") is False
    clicked["model"] = "MAGNETOM Vida"  # 같은 줄을 다시 누른다
    assert go("도입 추세") is True
    st.cache_data.clear()
    st.cache_resource.clear()


def _open_compare_detail(page: Path, monkeypatch, major_code: str = "B301"):
    real_selected = compare.selected_value
    monkeypatch.setattr(
        compare, "selected_value", lambda e, p, f: major_code if f == "major_code" else real_selected(e, p, f)
    )
    app = _open(page, "병원 비교")
    assert not app.exception
    app.session_state["radar_tab"] = "병원 비교"
    app.selectbox(key="cmp_inst").select_index(0).run()
    assert not app.exception
    return app


def _link_compare_purchases(monkeypatch, db_path: Path) -> dict:
    import streamlit as st

    from purchase_price.services import purchase_deliveries, track_b_model_stats
    from purchase_price.services import purchase_notices as hp
    from purchase_price.services import track_b_hospital_index as hospital_index
    from purchase_price.ui import award_history

    named_row = {
        "date": "2026-11-01",
        "institution": "서울대학교병원",
        "product_class": "자기공명영상진단기",
        "manufacturer": "지멘스",
        "model_name": "MAGNETOM Vida",
        "unit_price": 2_500_000_000,
        "quantity": 1,
        "unit": "대",
        "supplier": "지멘스헬시니어스",
        "business_name": "MRI 구매",
        "delivery_request_number": "R1",
        "product_sequence": "1",
        "change_order_number": 0,
        "detail_code": "4220160101",
    }
    unnamed_older = {
        "date": "2025-05-01",
        "institution": "국군수도병원",
        "unit_price": 3_172_000_000,
        "quantity": 1,
        "unit": "대",
        "model_name": "수요기관규격",
        "business_name": "MRI 구매",
        "delivery_request_number": "U1",
        "product_sequence": "1",
        "same_company": True,
    }
    unnamed_newer = {
        **unnamed_older,
        "date": "2026-10-15",
        "institution": "다른병원",
        "unit_price": 3_000_000_000,
        "unit": "식",
        "model_name": "",
        "business_name": "MRI 도입",
        "delivery_request_number": "U2",
        "same_company": False,
    }
    notice_row = {
        "kind": "bid",
        "notice_no": "N1",
        "posted": "2026-10-20",
        "institution": "전북대학교병원",
        "title": "MRI 구매",
        "detail_name": "자기공명영상진단기",
        "detail_code": "4220160101",
        "category": "equipment",
        "url": "https://www.g2b.go.kr/n1",
    }
    monkeypatch.setattr(hospital_index, "hospital_snapshot", lambda *_: (db_path, {}))
    monkeypatch.setattr(track_b_model_stats, "read_model_stats", lambda *_a, **_k: [])
    monkeypatch.setattr(
        purchase_deliveries, "equipment_codes", lambda *_: {"자기공명영상진단기": {"detail_code": "4220160101"}}
    )
    monkeypatch.setattr(
        purchase_deliveries,
        "load_deliveries",
        lambda *_a, **_k: (
            [named_row, {**named_row, "detail_code": "9999999999", "model_name": "OTHER"}],
            "2026-12-30",
        ),
    )
    monkeypatch.setattr(purchase_deliveries, "unnamed_deliveries", lambda *_: [unnamed_older, unnamed_newer])
    monkeypatch.setattr(award_history, "snapshot_path", lambda: Path("award.sqlite"))
    monkeypatch.setattr(hp, "read_history", lambda *_: [notice_row])
    st.cache_data.clear()
    st.cache_resource.clear()
    return notice_row


def test_compare_detail_dialog_shows_purchases_for_linked_unlinked_unavailable_and_empty(
    monkeypatch, tmp_path: Path
) -> None:
    import streamlit as st

    from purchase_price.services import purchase_deliveries, track_b_model_stats
    from purchase_price.services import purchase_notices as hp
    from purchase_price.services import track_b_hospital_index as hospital_index
    from purchase_price.ui import model_links

    monkeypatch.setenv("PUBLIC_APP_URL", "https://example.test/")
    page, db_path = _radar_fixture(monkeypatch, tmp_path)

    # 자료를 못 읽은 경우(index_path is None)
    app = _open_compare_detail(page, monkeypatch)
    assert "구매 기록을 불러오지 못했습니다." in [w.value for w in app.warning]
    assert not any("나라장터 분류와 확실하게 이어지지 않아" in m.value for m in app.markdown)

    # 자료는 읽었지만 장비가 이어지지 않은 경우
    monkeypatch.setattr(hospital_index, "hospital_snapshot", lambda *_: (db_path, {}))
    monkeypatch.setattr(track_b_model_stats, "read_model_stats", lambda *_a, **_k: [])
    monkeypatch.setattr(purchase_deliveries, "equipment_codes", lambda *_: {})
    st.cache_data.clear()
    st.cache_resource.clear()
    app = _open_compare_detail(page, monkeypatch)
    assert any(
        "이 장비는 나라장터 분류와 확실하게 이어지지 않아 구매 기록을 보이지 않습니다. 다른 장비의 가격이 섞일 수 있습니다."
        in m.value
        for m in app.markdown
    )
    assert "구매 기록을 불러오지 못했습니다." not in [w.value for w in app.warning]

    # 이어진 장비: 세 표와 가격 보기 링크
    notice_row = _link_compare_purchases(monkeypatch, db_path)
    app = _open_compare_detail(page, monkeypatch)
    assert not app.warning
    text = " ".join(m.value for m in app.markdown)
    assert "**같은 장비 구매 기록**" in text
    assert "구성과 수량이 달라 금액을 그대로 비교할 수 없습니다." in text
    assert "**모델이 적힌 납품 1건** (작년·올해)" in text
    assert "**모델이 안 적힌 납품 2건** (전체 기간)" in text
    assert "**입찰·낙찰 공고 1건**" in text

    named_df = next(d.value for d in app.dataframe if model_links.LINK_COLUMN in d.value.columns)
    assert named_df.columns[0] == "날짜"
    assert list(named_df["모델"]) == ["MAGNETOM Vida"]
    assert list(named_df[model_links.LINK_COLUMN]) == ["https://example.test/?q=MAGNETOM%20Vida"]

    unnamed_df = next(d.value for d in app.dataframe if "모델란" in d.value.columns)
    assert list(unnamed_df["병원"]) == ["다른병원", "국군수도병원"]

    notice_df = next(d.value for d in app.dataframe if "공고" in d.value.columns)
    assert list(notice_df["병원"]) == ["전북대학교병원"]

    # 모두 0건이고 실패도 없는 경우
    monkeypatch.setattr(purchase_deliveries, "load_deliveries", lambda *_a, **_k: ([], "2026-12-30"))
    monkeypatch.setattr(purchase_deliveries, "unnamed_deliveries", lambda *_: [])
    monkeypatch.setattr(hp, "read_history", lambda *_: [{**notice_row, "detail_code": "9999999999"}])
    st.cache_data.clear()
    st.cache_resource.clear()
    app = _open_compare_detail(page, monkeypatch)
    assert not app.warning
    text = " ".join(m.value for m in app.markdown)
    assert "찾은 기록이 없습니다. 물품분류를 다르게 적은 구매는 빠질 수 있습니다." in text
    assert "구성과 수량이 달라 금액을 그대로 비교할 수 없습니다." not in text
    assert "모델이 적힌 납품" not in text
    assert "모델이 안 적힌 납품" not in text
    assert "입찰·낙찰 공고 0건" not in text
    st.cache_data.clear()
    st.cache_resource.clear()


@pytest.mark.parametrize(
    ("failing", "expected_warning"),
    [
        ("delivery", "납품 자료를 불러오지 못했습니다 (납품 자료(RuntimeError))."),
        ("unnamed", "모델 미기재 납품을 불러오지 못했습니다 (RuntimeError)."),
        ("notice", "입찰·낙찰 공고를 모두 불러오지 못했습니다."),
    ],
)
def test_compare_detail_dialog_does_not_cache_purchase_failures(
    monkeypatch, tmp_path: Path, failing: str, expected_warning: str
) -> None:
    import streamlit as st

    from purchase_price.services import purchase_deliveries
    from purchase_price.services import purchase_notices as hp

    page, db_path = _radar_fixture(monkeypatch, tmp_path)
    notice_row = _link_compare_purchases(monkeypatch, db_path)
    calls = {"delivery": 0, "unnamed": 0, "notice": 0}

    def _deliveries(*_a, **_k):
        calls["delivery"] += 1
        if failing == "delivery":
            raise RuntimeError("boom")
        return [], "2026-12-30"

    def _unnamed(*_a):
        calls["unnamed"] += 1
        if failing == "unnamed":
            raise RuntimeError("boom")
        return []

    def _history(*_a):
        calls["notice"] += 1
        if failing == "notice":
            raise RuntimeError("boom")
        return [{**notice_row, "detail_code": "9999999999"}]

    monkeypatch.setattr(purchase_deliveries, "load_deliveries", _deliveries)
    monkeypatch.setattr(purchase_deliveries, "unnamed_deliveries", _unnamed)
    monkeypatch.setattr(hp, "read_history", _history)

    for expected_rerun in (1, 2):
        app = _open_compare_detail(page, monkeypatch)
        assert [w.value for w in app.warning] == [expected_warning]
        assert not any("찾은 기록이 없습니다" in m.value for m in app.markdown)
        assert calls["delivery"] == (expected_rerun if failing == "delivery" else 1)
        assert calls["notice"] == (expected_rerun if failing == "notice" else 1)
    st.cache_data.clear()
    st.cache_resource.clear()
