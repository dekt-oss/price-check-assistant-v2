from streamlit.testing.v1 import AppTest


def _row(name, yearly, sort="유지보수", vendor="가상메디칼 주식회사"):
    return {"org": "<가상병원>", "name": name, "sort": sort, "amount": yearly or 5_000, "units": 1, "days": 365,
            "yearly": yearly, "signed": "2026-01-01", "vendor": vendor, "url": "javascript:x", "source": "나라장터"}


def _tab(found, item_names, model, broken=False) -> None:  # runs as its own script
    from unittest.mock import patch

    from purchase_price.ui import maintenance_cost as view

    def load():
        if broken:
            raise OSError("secret detail")
        return "x" if found is not None else None

    with patch.object(view, "snapshot_path", load), patch.object(view.service, "lookup", lambda *a, **k: found):
        view.render(item_names=item_names, model=model, key="t")


def _run(*args, **kwargs):
    app = AppTest.from_function(_tab, args=args, kwargs=kwargs).run(timeout=60)
    assert not app.exception
    return app, " ".join(item.value for item in [*app.markdown, *app.caption])


def test_model_contracts_come_first_and_text_is_escaped():
    mine = [_row("ABC100", 3_000_000)]
    found = {"model_rows": mine, "kind_rows": [*mine, _row("다른", 1_000_000, vendor="<b>업체")]}
    app, text = _run(found, ["초음파영상진단장치"], "<ABC100>")
    assert 'data-scope="model" data-contracts="1"' in text
    assert "1년 유지보수비 · 1대" in text and "3,000,000원" in text and "계약이 적어 참고만 하세요" in text
    assert "초음파영상진단장치 전체 1년 유지보수비" in text
    assert "&lt;b&gt;업체" in text and "<b>업체" not in text
    assert len(app.dataframe) == 1 and app.dataframe[0].value["원문"].isna().all()


def test_same_kind_stands_in_and_says_so():
    found = {"model_rows": [], "kind_rows": [_row("다른", 1_000_000), _row("수리건", None, "수리·부품")]}
    app, text = _run(found, ["자기공명전산화단층촬영장치"], "<X100>")
    assert 'data-scope="kind"' in text and "같은 종류 장비(MRI) 기준입니다." in text
    assert "&lt;X100&gt; 이름이 적힌 유지보수 계약은 찾지 못했습니다." in text
    assert "절반 구간" in text and "최저" not in text and "MRI 전체 기준" in text
    assert len(app.dataframe) == 2
    assert "CT 전체 기준입니다." in _run(found, ["전산화단층엑스선촬영장치"], None)[1]


def test_pacs_has_no_per_unit_label():
    found = {"model_rows": [], "kind_rows": [_row("PACS", 1_000_000)]}
    app, text = _run(found, ["의료영상저장전송장치"], None)
    assert "1년 유지보수비" in text and "1대" not in text
    assert "1년(원)" in app.dataframe[0].value.columns


def test_no_data_and_read_failure_are_different():
    assert "자료가 없습니다." in _run(None, ["CT"], None)[1]
    assert "자료가 없습니다." in _run({"model_rows": [], "kind_rows": []}, ["심장충격기"], None)[1]
    text = _run(None, ["CT"], None, broken=True)[1]
    assert "지금은 유지보수 자료를 불러오지 못했습니다." in text and "secret" not in text


def test_table_shortens_only_the_shown_names():
    from purchase_price.ui import maintenance_cost as view

    assert view.hospital_name("국민건강보험공단 일산병원") == "일산병원"
    assert view.hospital_name("한국보훈복지의료공단 부산보훈병원") == "부산보훈병원"
    assert view.hospital_name("가상공단") == "가상공단"
    row = _row("A", 1, vendor="주식회사 가상코리아, (주)가상메디칼")
    assert view.table_rows([row], per="1대 1년(원)")[0]["업체"] == "가상코리아, 가상메디칼"


def test_kind_word_typed_as_a_model_shows_the_kind():
    _app, text = _run({"model_rows": [], "kind_rows": [_row("다른", 1_000_000)]}, [None], "PACS")
    assert "PACS 전체 기준입니다." in text and "찾지 못했습니다" not in text and "1대" not in text


def _notice(url="https://www.g2b.go.kr/1"):
    return {"posted": "2026-01-01", "org": "가상병원", "name": "CT 유지보수", "work_url": url, "terms_url": None,
            "detail_url": "javascript:x", "url": url}


def test_condition_file_link_sits_next_to_the_contract_name():
    row = {**_row("다른", 1_000_000), "doc_url": "https://www.g2b.go.kr/1"}
    app, text = _run({"model_rows": [], "kind_rows": [row], "model_notices": [], "kind_notices": [_notice()]},
                     ["CT"], None)
    contracts, notices = [frame.value for frame in app.dataframe]
    assert list(contracts.columns)[2:4] == ["계약명", "조건 파일"]
    assert contracts["조건 파일"][0] == "https://www.g2b.go.kr/1"
    assert "세부조건 파일 1건" in text and "같은 종류 장비(CT) 공고입니다." in text and 'data-files="1"' in text
    assert notices["과업지시서"][0] == "https://www.g2b.go.kr/1" and notices["내역서"].isna().all()


def test_notices_show_without_contracts_and_are_left_out_without_notices():
    found = {"model_rows": [], "kind_rows": [], "model_notices": [_notice()], "kind_notices": [_notice()]}
    app, text = _run(found, ["CT"], "X100")
    assert len(app.dataframe) == 1 and "검색한 모델의 공고입니다" in text
    assert "자료가 없습니다." not in text and "1년 비용" not in text.split("나라장터 계약과")[0]
    app, text = _run({"model_rows": [], "kind_rows": [_row("다른", 1_000_000)]}, ["CT"], None)
    assert "세부조건 파일" not in text and 'data-files="0"' in text


def test_comparison_rows_and_summary():
    from purchase_price.ui import maintenance_cost as view

    conditions = {"uptime": 95, "response_hours": 8, "visits": "원문 확인", "tube": "제외", "magnet": "포함"}
    rows = [{**_notice(), "conditions": conditions, "yearly": 100},
            {**_notice(), "conditions": {"uptime": 90, "response_hours": 8, "tube": "포함"}, "work_url": None,
             "detail_url": "https://www.g2b.go.kr/2"},
            {**_notice(), "conditions": conditions, "repeat": 1}]
    table = view.comparison_rows(rows, "CT")
    assert len(table) == 2 and "마그넷" not in table[0]
    assert [table[0][k] for k in ("튜브", "디텍터", "가동률", "수리 착수", "정기점검", "1대 1년(원)")] == [
        "제외", None, "95% 이상", "8시간 이내", "원문 확인", 100]
    assert table[1]["과업지시서"] == "https://www.g2b.go.kr/2"
    assert view.comparison_summary(table, "CT") == [
        "튜브 포함 1건 · 제외 1건", "가동률 95% 이상 1건, 90% 이상 2건", "수리 착수는 8시간 이내가 가장 많음(2건)"]
    assert {"마그넷", "헬륨"} <= set(view.comparison_rows(rows, "MRI")[0])
    assert view.comparison_summary(view.comparison_rows(rows, "MRI"), "MRI")[0] == "마그넷 포함 1건 · 제외 0건"


def test_comparison_replaces_the_file_table_when_a_notice_has_conditions():
    notice = {**_notice(), "conditions": {"uptime": 95}}
    found = {"model_rows": [], "kind_rows": [], "model_notices": [], "kind_notices": [notice]}
    app, text = _run(found, ["CT"], None)
    assert len(app.dataframe) == 1 and "CT 유지보수 조건 비교 1건" in text and "세부조건 파일" not in text
    assert 'data-conditions="1"' in text and "튜브" in app.dataframe[0].value.columns
    assert "가동률 95% 이상 1건" in text
    app, text = _run(found, ["유방촬영용엑스선장치"], None)
    assert "유방촬영장치 유지보수 조건 비교 1건" in text and "튜브" in app.dataframe[0].value.columns
    app, text = _run(found, ["초음파영상진단장치"], None)
    columns = app.dataframe[0].value.columns
    assert "초음파영상진단장치 유지보수 조건 비교 1건" in text and "가동률 95% 이상 1건" in text
    assert "튜브" not in columns and "마그넷" not in columns
    app, text = _run(found, ["의료영상저장전송장치"], None)
    assert "1년(원)" in app.dataframe[0].value.columns and "1대" not in text
    bare = {**found, "kind_notices": [_notice()]}
    text = _run(bare, ["CT"], None)[1]
    assert "세부조건 파일 1건" in text and "조건 비교" not in text and 'data-conditions="0"' in text


def test_tube_cost_needs_three_priced_rows_on_both_sides():
    from purchase_price.ui import maintenance_cost as view

    def rows(side, *costs):
        return [{"튜브": side, "1대 1년(원)": cost} for cost in costs]

    line = view.tube_cost_line(rows("포함", 100, 200, 900, None) + rows("제외", 10, 20, 30, 40))
    assert "튜브 포함 <b>200원</b>(3건) · 튜브 제외 <b>25원</b>(4건)" in line and "<small>" in line
    assert view.tube_cost_line(rows("포함", 100, 200, 900) + rows("제외", 10, 20, None)) == ""


def test_count_is_what_the_tab_lists(monkeypatch):
    from purchase_price.ui import maintenance_cost as view

    def count(found):
        monkeypatch.setattr(view, "snapshot_path", lambda: "x" if found is not None else None)
        monkeypatch.setattr(view.service, "lookup", lambda *a, **k: found)
        return view.count(item_names=["CT"], model="X100")

    rows = [_row("가", 1_000_000), _row("수리건", None, "수리·부품")]
    assert count({"model_rows": [], "kind_rows": rows, "kind_notices": [_notice()]}) == 2
    assert count({"model_rows": [], "kind_rows": [], "kind_notices": [_notice()]}) == 1
    # The comparison leaves out a repeated notice, so the title does too.
    compared = {**_notice(), "conditions": {"uptime": 95}}
    assert count({"model_rows": [], "kind_rows": [], "kind_notices": [compared, {**compared, "repeat": 1}]}) == 1
    assert count(None) == 0
    monkeypatch.setattr(view, "snapshot_path", lambda: 1 / 0)
    assert view.count(item_names=["CT"]) is None
