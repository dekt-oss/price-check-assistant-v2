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
    assert "SHOWN=1" in page and '<div class="draft" id="draft" hidden>' in page
    assert "ResizeObserver" in page and "빠진 곳이 있을 수 있습니다" in page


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
