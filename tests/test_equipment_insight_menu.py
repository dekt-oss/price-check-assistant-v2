"""「장비 마켓 인사이트」: 사이드 메뉴 한 줄 아래 공고·도입 동향과 허가·안전 조회 두 화면."""

from pathlib import Path

from purchase_price.ui import equipment_radar as view

ROOT = Path(__file__).resolve().parents[1]


def test_both_insight_tabs_point_at_existing_pages_and_both_pages_show_them():
    assert view.INSIGHT_TITLE == "장비 마켓 인사이트"
    assert [label for _, label in view.INSIGHT_TABS] == ["공고·도입 동향", "허가·안전 조회"]
    for path, _ in view.INSIGHT_TABS:
        source = (ROOT / path).read_text(encoding="utf-8")
        assert (ROOT / path).exists() and "INSIGHT_TABS" in source and "page_link" in source


def test_sidebar_shows_one_insight_entry_and_the_device_page_only_when_the_radar_is_off():
    home = (ROOT / "Home.py").read_text(encoding="utf-8")
    sidebar = home[home.index("with st.sidebar:") :]
    insight = sidebar.index('st.page_link(radar_page, label="장비 마켓 인사이트"')
    fallback = sidebar.index('st.page_link(medical_page, label="의료기기 허가·안전"')
    assert sidebar.index("if radar_enabled():") < insight < sidebar.index("else:") < fallback
    assert sidebar.count("medical_page") == 1  # 켜져 있을 때 허가·안전 메뉴가 따로 보이지 않는다


def _home_card_titles(monkeypatch, radar: str) -> str:
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("PRICE_CHECK_EQUIPMENT_RADAR", radar)
    app = AppTest.from_file(str(ROOT / "pages" / "0_홈.py"), default_timeout=30).run()
    assert not app.exception
    return " ".join(str(m.value) for m in app.markdown)


def test_home_shows_one_equipment_card_for_either_switch_state(monkeypatch):
    on = _home_card_titles(monkeypatch, "1")
    assert "<h4>장비 마켓 인사이트</h4>" in on and "<h4>의료기기 허가·안전</h4>" not in on
    off = _home_card_titles(monkeypatch, "0")
    assert "<h4>의료기기 허가·안전</h4>" in off and "<h4>장비 마켓 인사이트</h4>" not in off
