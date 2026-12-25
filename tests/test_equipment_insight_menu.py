"""「의료장비 최신동향」: 사이드 메뉴 한 줄 아래 공고·도입 동향과 허가·안전 조회 두 화면."""

from pathlib import Path

from purchase_price.ui import equipment_radar as view

ROOT = Path(__file__).resolve().parents[1]


def test_both_insight_tabs_point_at_existing_pages_and_both_pages_show_them():
    assert view.INSIGHT_TITLE == "의료장비 최신동향"
    assert [label for _, label in view.INSIGHT_TABS] == ["공고·도입 동향", "허가·안전 조회"]
    for path, _ in view.INSIGHT_TABS:
        source = (ROOT / path).read_text(encoding="utf-8")
        assert (ROOT / path).exists() and "INSIGHT_TABS" in source and "page_link" in source


def test_sidebar_shows_one_insight_entry_and_the_device_page_only_when_the_radar_is_off():
    home = (ROOT / "Home.py").read_text(encoding="utf-8")
    sidebar = home[home.index("with st.sidebar:") :]
    insight = sidebar.index('_menu_link(radar_page, "의료장비 최신동향"')
    fallback = sidebar.index('_menu_link(medical_page, "의료기기 허가·안전"')
    assert sidebar.index("if radar_enabled():") < insight < sidebar.index("else:") < fallback
    assert sidebar.count("_menu_link(medical_page") == 1  # 켜져 있을 때 허가·안전 메뉴가 따로 보이지 않는다
    # 허가·안전 조회 탭을 열었을 때는 부모 메뉴 「의료장비 최신동향」을 지금 위치로 칠한다
    assert '_menu_link(radar_page, "의료장비 최신동향", ":material/monitor_heart:", medical_page)' in sidebar
    theme = (ROOT / "src/purchase_price/ui/theme.py").read_text(encoding="utf-8")
    assert "'_current' if current else ''" in home and '_current"]' in theme


def test_every_page_gets_its_own_browser_tab_title():
    home = (ROOT / "Home.py").read_text(encoding="utf-8")
    assert home.index("page = st.navigation(") < home.index("st.set_page_config(page_title=page.title") < home.index("page.run()")


def _home_html(monkeypatch, radar: str) -> str:
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("PRICE_CHECK_EQUIPMENT_RADAR", radar)
    app = AppTest.from_file(str(ROOT / "pages" / "0_홈.py"), default_timeout=30).run()
    assert not app.exception
    return " ".join(str(m.value) for m in app.markdown)


def test_home_draws_without_the_move_cards_for_either_switch_state(monkeypatch):
    on = _home_html(monkeypatch, "1")
    off = _home_html(monkeypatch, "0")
    assert "pc-home-card" not in on and "pc-home-card" not in off  # 이동 카드 묶음이 없다
    assert "<h4>의료장비 최신동향</h4>" not in on and "<h4>의료기기 허가·안전</h4>" not in on
    assert "<h4>의료기기 허가·안전</h4>" not in off and "<h4>의료장비 최신동향</h4>" not in off
    assert "<h4>병원 뉴스</h4>" in on and "<h4>병원 뉴스</h4>" in off  # 스위치와 상관없이 같은 화면
