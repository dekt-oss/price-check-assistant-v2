from streamlit.testing.v1 import AppTest

from purchase_price.ui import spec_conditions as view

ITEM = {
    "name": "인공호흡기", "institutions": 41, "since": "2022-01-20", "until": "2026-12-23",
    "conditions": [{"group": "계약 조건", "name": "무상보증", "found": 1, "note": "", "values": [
        {"label": "3년", "count": 1, "quotes": [{"text": "3년 무상 </script><b>", "institution": "가상의료원",
                                                "posted": "2026-01-02", "url": "https://www.g2b.go.kr/x"}]}]}],
}


def test_only_items_of_the_searched_codes_are_shown() -> None:
    assert view.matching({"4227220901": ITEM}, ["4227220901", "4227220901", "1"]) == [ITEM]
    assert view.matching({"4227220901": ITEM}, ["1"]) == []


def test_a_category_word_finds_the_item_by_name() -> None:
    items = {"4227220901": ITEM}
    assert view.matching(items, (), "인공 호흡기") == [ITEM]
    assert view.matching(items, (), "심장충격기") == view.matching(items, (), "기") == view.matching(items, ()) == []


def test_a_tender_sentence_cannot_close_the_script_tag() -> None:
    page = view.page_html(ITEM)
    assert "__DATA__" not in page
    assert page.count("</script>") == 1
    assert "3년 무상 \\u003c/script>" in page


def test_the_page_starts_short_and_can_shrink_again() -> None:
    page = view.page_html(ITEM)
    assert "SHOWN=3" in page and "나머지 ${n-SHOWN}곳 더 보기" in page and "'닫기'" in page
    assert "ResizeObserver" in page and "빠진 곳이 있을 수 있습니다" in page and "원문은 ${n}곳만" in page
    assert "aria-expanded" in page and "tabIndex:0" in page and "max-height:480px" in page and "scrollHeight>w.clientHeight" in page
    assert "2*t.count>c.found" in page and "pct(t.count,c.found)>50" not in page
    assert "${D.institutions}곳 중 ${x.found}곳이 적음" in page and "c.found<5" in page and "'대다수':'가장 많음'" in page
    assert ".list .bar{display:none}" in page
    assert "all||w.scrollHeight" not in page and "new ResizeObserver(()=>{reach();" in page and "removeAttribute" in page
    assert 'id="draft"' not in page and "담기" not in page and "clipboard" not in page


def test_at_most_three_boxes_exact_name_then_widest_first() -> None:
    items = {str(i): {**ITEM, "name": f"감시장치{i}", "institutions": i} for i in range(5)}
    items["x"] = {**ITEM, "name": "환자감시장치", "institutions": 1}
    assert [i["institutions"] for i in view.matching(items, (), "감시장치")] == [4, 3, 2]
    assert view.matching(items, (), "환자 감시장치")[0]["name"] == "환자감시장치"
    assert [i["institutions"] for i in view.matching(items, list(items))] == [4, 3, 2]
    assert view.STATE_NAME == "spec-conditions-v2" and view.SPEC_CONDITIONS_V4


def test_a_name_with_spaces_is_found_and_ranked_as_exact() -> None:
    carm = {**ITEM, "name": "이미지인텐시화이어엑스선투시촬영장치(C arm)", "institutions": 1}
    other = {**ITEM, "name": "이미지인텐시화이어엑스선투시촬영장치(C arm)보조", "institutions": 9}
    assert view.matching({"a": carm}, (), "이미지인텐시화이어엑스선투시촬영장치(C arm)") == [carm]
    assert view.matching({"a": other, "b": carm}, (), "이미지인텐시화이어엑스선투시촬영장치(Carm)")[0] is carm


def test_an_unknown_file_layout_or_a_missing_file_gives_no_items(monkeypatch) -> None:
    for payload, expected in ((None, {}), ({"schema": "other", "items": {"1": ITEM}}, {}), ({"schema": view.SCHEMA, "items": {"1": ITEM}}, {"1": ITEM})):
        store = type("Store", (), {"read_json": lambda self, name, payload=payload: payload})()
        monkeypatch.setattr(view.R2OperationalStateStore, "from_settings", lambda settings, store=store: store)
        assert view.load.__wrapped__() == expected


def test_switch_turns_the_box_off(monkeypatch) -> None:
    monkeypatch.setenv("PRICE_CHECK_SPEC_CONDITIONS", "0")
    monkeypatch.setattr(view, "load", lambda: 1 / 0)  # not even read
    view.render(["4227220901"])


def _box(items, fails=False) -> None:
    from purchase_price.ui import spec_conditions

    def load():
        if fails:
            raise RuntimeError("R2")
        return items

    spec_conditions.load = load
    spec_conditions.render(["4227220901"])


def test_box_names_the_item_and_a_read_failure_draws_nothing(monkeypatch) -> None:
    monkeypatch.setattr(view, "load", view.load)  # _box replaces it: put it back after the test
    app = AppTest.from_function(_box, args=({"4227220901": ITEM},)).run(timeout=60)
    assert not app.exception
    assert [box.label for box in app.expander] == ["다른 병원 규격 조건 — 인공호흡기 · 의료기관 41곳의 규격서"]
    failed = AppTest.from_function(_box, args=({}, True)).run(timeout=60)
    assert not failed.exception and not failed.expander
