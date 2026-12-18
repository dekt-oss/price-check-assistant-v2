"""신의료기술 고시 화면 시험 (plan 2026-12-17 Run 2·4). 숫자는 고정 자료(tests/fixtures/medtech)와 기준일에만 건다."""

from __future__ import annotations

import csv
import importlib
import io
import json
import re
from datetime import date
from html import unescape
from pathlib import Path

import pytest

from purchase_price.scripts.build_medtech_notices import parse_notice
from purchase_price.services import medtech as m
from purchase_price.services.medical_lookup_handoff import (
    MEDICAL_LOOKUP_APPLIED_KEY,
    MEDICAL_LOOKUP_HANDOFF_KEY,
    WIDGET_MODEL,
    WIDGET_PRODUCT,
    MedicalLookupHandoff,
)
from purchase_price.ui import medtech_map as view
from purchase_price.ui import medtech_notices_view as nv
from purchase_price.ui.theme import esc

AppTest = importlib.import_module("streamlit.testing.v1").AppTest
ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "pages" / "23_의료기술_지도.py"
FIXTURES = Path(__file__).parent / "fixtures" / "medtech"
EXPECTED = json.loads((FIXTURES / "expected.json").read_text(encoding="utf-8"))
TODAY = date(2026, 12, 17)
SCRIPT = "<script>alert(1)</script>"
MENU_LABEL = "신의료기술 고시"


def _fixture_items():
    items = []
    for name in ("innovative_tech", "deferred"):
        text = (FIXTURES / f"{name}.txt").read_text(encoding="utf-8")
        items += parse_notice(text, track=name)
    return items


def _write_data(path: Path, items) -> Path:
    notice = {
        "track": "deferred", "notice_no": "제2026-1호", "effective_date": "2026-01-01",
        "source_url": "https://example.test/notice", "source_sha256": "0" * 64,
        "data_as_of": "2026-12-17", "items": [m.item_to_json(i) for i in items],
    }
    (path / "notices.json").write_text(json.dumps({"notices": [notice]}), encoding="utf-8")
    (path / "curation.csv").write_text("tech_id,easy_name,areas,kind,reviewed\n", encoding="utf-8")
    (path / "synonyms.csv").write_text(
        "term,same_as\nAI,인공지능\nCT,전산화단층촬영|컴퓨터단층촬영\n", encoding="utf-8"
    )
    return path


@pytest.fixture(scope="module")
def fixture_dir(tmp_path_factory):
    return _write_data(tmp_path_factory.mktemp("medtech-map"), _fixture_items())


@pytest.fixture
def fixture_app(monkeypatch, fixture_dir):
    """스위치를 켜고 시험용 자료와 기준일 2026-12-17 로 화면을 연다."""
    monkeypatch.setenv(view.SWITCH, "1")
    monkeypatch.setattr(m, "DEFAULT_DATA_DIR", fixture_dir)
    monkeypatch.setattr(view, "today_kst", lambda: TODAY)

    def run(**params):
        app = AppTest.from_file(str(PAGE), default_timeout=30)
        for key, value in params.items():
            app.query_params[key] = value
        return app.run()

    return run


def _text(app) -> str:
    return " ".join(str(el.value) for el in (*app.markdown, *app.info, *app.caption, *app.error))


# ---------------------------------------------------------------- AC1: 스위치


@pytest.mark.parametrize(
    ("env", "expected"), [("1", True), (" 1 ", True), ("0", False), (" 0 ", False), ("true", True), ("off", True)]
)
def test_switch_is_off_only_for_0(monkeypatch, env, expected):
    monkeypatch.setenv(view.SWITCH, env)
    monkeypatch.setattr(view.st, "secrets", {})  # 설정값이 없으면 환경변수를 본다
    assert view.enabled() is expected


def test_switch_is_on_when_nothing_is_set(monkeypatch):
    monkeypatch.delenv(view.SWITCH, raising=False)
    monkeypatch.setattr(view.st, "secrets", {})
    assert view.enabled() is True


@pytest.mark.parametrize(
    ("env", "secret", "expected"),
    [
        (None, "0", False), (None, 0, False), (None, " 0 ", False), (None, "1", True), (None, 1, True),
        ("", "0", False), ("   ", 0, False), ("", None, True),
        ("1", 0, False), ("0", 1, True), ("1", "0", False), ("0", "1", True),  # 설정값이 환경변수보다 먼저
        ("0", None, False), ("1", None, True),  # 설정 파일에 키가 없을 때만 환경변수
        ("0", "", True), ("0", "  ", True), ("1", "", True), ("1", "  ", True),  # 키가 있으면 빈 값·공백도 설정값이 이긴다(켬)
    ],
)
def test_switch_reads_secrets_first_then_the_environment(monkeypatch, env, secret, expected):
    if env is None:
        monkeypatch.delenv(view.SWITCH, raising=False)
    else:
        monkeypatch.setenv(view.SWITCH, env)
    monkeypatch.setattr(view.st, "secrets", {} if secret is None else {view.SWITCH: secret})
    assert view.enabled() is expected


def test_switch_falls_back_to_the_environment_when_the_secrets_file_is_missing(monkeypatch):
    class NoFile:
        def get(self, key):
            raise FileNotFoundError(key)

    monkeypatch.setattr(view.st, "secrets", NoFile())
    monkeypatch.delenv(view.SWITCH, raising=False)
    assert view.enabled() is True
    monkeypatch.setenv(view.SWITCH, "0")
    assert view.enabled() is False


def _use_secrets_file(monkeypatch, tmp_path, text: str, env: str) -> None:
    """실제 임시 secrets.toml 을 읽는 Streamlit 의 Secrets 로 바꾼다. Secrets 는 최상위 값을 os.environ 에 덮어쓴다.

    환경변수는 monkeypatch 가 먼저 잡아 두므로 시험이 끝나면 덮어쓰기까지 함께 되돌아간다.
    """
    from streamlit import config
    from streamlit.runtime.secrets import Secrets

    path = tmp_path / "secrets.toml"
    path.write_text(text, encoding="utf-8")
    monkeypatch.setenv(view.SWITCH, env)
    real_get_option = config.get_option
    monkeypatch.setattr(config, "get_option", lambda key: [str(path)] if key == "secrets.files" else real_get_option(key))
    monkeypatch.setattr(view.st, "secrets", Secrets())


def test_secrets_file_value_0_beats_environment_1_for_menu_and_address(monkeypatch, tmp_path, fixture_dir):
    _use_secrets_file(monkeypatch, tmp_path, f'{view.SWITCH} = "0"\n', env="1")
    assert view.enabled() is False
    home = AppTest.from_file(str(ROOT / "Home.py"), default_timeout=60).run()
    assert not home.exception
    assert not any("탐색" in str(el.value) for el in home.sidebar.markdown if "pc-navgroup" in str(el.value))
    assert MENU_LABEL not in [link.label for link in home.sidebar.get("page_link")]
    page = AppTest.from_file(str(PAGE), default_timeout=30)
    page.query_params["tech"] = "defer-58"
    page.run()
    assert not page.exception
    assert [el.value for el in page.info] == [view.OFF_TEXT]
    assert not page.button and not page.markdown


def test_secrets_file_value_1_beats_environment_0_and_shows_the_map(monkeypatch, tmp_path, fixture_dir):
    _use_secrets_file(monkeypatch, tmp_path, f'{view.SWITCH} = "1"\n', env="0")
    monkeypatch.setattr(m, "DEFAULT_DATA_DIR", fixture_dir)
    monkeypatch.setattr(view, "today_kst", lambda: TODAY)
    assert view.enabled() is True
    home = AppTest.from_file(str(ROOT / "Home.py"), default_timeout=60).run()
    assert not home.exception
    assert MENU_LABEL in [link.label for link in home.sidebar.get("page_link")]
    page = AppTest.from_file(str(PAGE), default_timeout=30).run()
    assert not page.exception
    assert view.OFF_TEXT not in _text(page) and "기간 중·예정 기술 64건" in _text(page)


def test_empty_secrets_value_with_environment_0_turns_the_map_on_for_menu_and_address(monkeypatch, tmp_path, fixture_dir):
    # 설정 파일의 빈 값은 Streamlit 이 환경변수를 지우므로(여기서는 환경변수 0 이 이미 덮어써진 상태) 켜진다.
    _use_secrets_file(monkeypatch, tmp_path, f'{view.SWITCH} = ""\n', env="0")
    monkeypatch.setattr(m, "DEFAULT_DATA_DIR", fixture_dir)
    monkeypatch.setattr(view, "today_kst", lambda: TODAY)
    assert view.enabled() is True
    home = AppTest.from_file(str(ROOT / "Home.py"), default_timeout=60).run()
    assert not home.exception
    assert MENU_LABEL in [link.label for link in home.sidebar.get("page_link")]
    page = AppTest.from_file(str(PAGE), default_timeout=30).run()
    assert not page.exception
    assert view.OFF_TEXT not in _text(page) and "기간 중·예정 기술 64건" in _text(page)


def test_switch_off_shows_only_a_notice_even_with_a_tech_address(monkeypatch):
    monkeypatch.setenv(view.SWITCH, "0")
    app = AppTest.from_file(str(PAGE), default_timeout=30)
    app.query_params["tech"] = "defer-58"
    app.run()
    assert not app.exception
    assert [el.value for el in app.info] == [view.OFF_TEXT]
    assert not app.button and not app.markdown


def test_home_registers_the_page_always_and_shows_the_menu_entry_only_when_on():
    text = (ROOT / "Home.py").read_text(encoding="utf-8")
    assert 'st.Page("pages/23_의료기술_지도.py"' in text and 'url_path="medtech-map"' in text
    assert f'title="{MENU_LABEL}"' in text
    assert "        medtech_page,\n" in text  # 항상 등록
    assert 'if medtech_enabled():\n        st.page_link(medtech_page, label="신의료기술 고시"' in text
    assert "탐색" not in text.split("apply_app_theme()")[1]  # 「탐색」 묶음은 없앴다


def test_menu_shows_the_notices_link_last_in_the_purchase_group_unless_the_switch_is_0(monkeypatch):
    monkeypatch.setattr(view.st, "secrets", {})  # 이 PC 의 설정 파일이 끼어들지 않게

    def sidebar(value):
        if value is None:
            monkeypatch.delenv(view.SWITCH, raising=False)
        else:
            monkeypatch.setenv(view.SWITCH, value)
        app = AppTest.from_file(str(ROOT / "Home.py"), default_timeout=60).run()
        assert not app.exception
        groups = [str(el.value) for el in app.sidebar.markdown if "pc-navgroup" in str(el.value)]
        return groups, [link.label for link in app.sidebar.get("page_link")]

    groups_default, links_default = sidebar(None)  # 값이 없으면 켜진다
    assert [re.sub("<[^>]+>", "", g) for g in groups_default] == ["구매 업무", "병원 경영 정보"]
    assert links_default[0] == "홈" and links_default.index(MENU_LABEL) == links_default.index("병원 뉴스") - 1
    groups_on, links_on = sidebar("1")
    assert (groups_on, links_on) == (groups_default, links_default)
    for off in ("0", " 0 "):
        groups_off, links_off = sidebar(off)
        assert not any("탐색" in g for g in groups_off) and MENU_LABEL not in links_off
        assert [x for x in links_on if x != MENU_LABEL] == links_off  # 나머지 메뉴는 그대로
    monkeypatch.delenv(view.SWITCH, raising=False)
    monkeypatch.setattr(view.st, "secrets", {view.SWITCH: 0})  # TOML 숫자 0
    groups_secret, links_secret = sidebar(None)
    assert not any("탐색" in g for g in groups_secret) and MENU_LABEL not in links_secret


def test_default_on_page_opens_without_any_setting(monkeypatch, fixture_dir):
    monkeypatch.delenv(view.SWITCH, raising=False)
    monkeypatch.setattr(view.st, "secrets", {})
    monkeypatch.setattr(m, "DEFAULT_DATA_DIR", fixture_dir)
    monkeypatch.setattr(view, "today_kst", lambda: TODAY)
    app = AppTest.from_file(str(PAGE), default_timeout=30).run()
    assert not app.exception
    assert view.OFF_TEXT not in _text(app) and "기간 중·예정 기술 64건" in _text(app)


def test_footer_has_no_contact_line():
    html = view.footer_html(TODAY)
    for word in ("연락", "신고", "@", "문의"):
        assert word not in html


def test_home_names_the_marker_and_the_module_has_it():
    assert "MEDTECH_MAP_DEFAULT_ON_V1" in (ROOT / "Home.py").read_text(encoding="utf-8")
    assert view.MEDTECH_MAP_DEFAULT_ON_V1 is True


def test_home_reloads_an_old_medtech_module_that_lacks_the_marker(monkeypatch):
    """운영 프로세스에 남은 옛 모듈(표식 없음)을 Home.py 가 다시 읽는다. 실제 모듈에서 표식만 지운다(가짜 모듈 아님)."""
    monkeypatch.delenv(view.SWITCH, raising=False)
    monkeypatch.setattr(view.st, "secrets", {})
    monkeypatch.delattr(view, "MEDTECH_MAP_DEFAULT_ON_V1")
    assert not hasattr(view, "MEDTECH_MAP_DEFAULT_ON_V1")
    app = AppTest.from_file(str(ROOT / "Home.py"), default_timeout=60).run()
    assert not app.exception
    assert view.MEDTECH_MAP_DEFAULT_ON_V1 is True  # 다시 읽어서 돌아왔다
    assert MENU_LABEL in [link.label for link in app.sidebar.get("page_link")]


# ---------------------------------------------------------------- 화면 상태, 자료 열쇠


def test_screen_state_uses_one_value_in_priority_order():
    assert view.screen_state({"tech": "inno-11", "q": "심전도", "area": "heart"}) == view.Screen("tech", "inno-11")
    assert view.screen_state({"q": " 심전도 ", "area": "heart"}) == view.Screen("search", "심전도")
    assert view.screen_state({"area": "heart"}) == view.Screen("area", "heart")
    assert view.screen_state({"area": "nowhere"}) == view.Screen("home")
    assert view.screen_state({}) == view.Screen("home")
    assert view.screen_state({"tech": "  ", "q": ""}) == view.Screen("home")


def test_today_is_a_korean_date():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    assert abs((view.today_kst() - datetime.now(ZoneInfo("Asia/Seoul")).date()).days) <= 1


def test_data_stamp_changes_when_any_of_the_three_files_changes(tmp_path):
    _write_data(tmp_path, [])
    before = view.data_stamp(tmp_path)
    assert len(before) == 3 and None not in before
    (tmp_path / "synonyms.csv").write_text("term,same_as\nAI,인공지능|machine\n", encoding="utf-8")
    after = view.data_stamp(tmp_path)
    assert after[:2] == before[:2]
    (tmp_path / "curation.csv").unlink()
    assert view.data_stamp(tmp_path)[1] is None


# ---------------------------------------------------------------- AC2: 시험용 자료의 숫자


def test_fixture_numbers_for_the_map():
    cards = tuple(m.TechCard(i, None, "n", "u", TODAY) for i in _fixture_items())
    assert sum(m.period_status(c.item, TODAY) == "active" for c in cards) == 64
    synonyms = m.load_synonyms(_write_data_dir_for_synonyms())
    for query, expected in (("심전도", 8), ("CT", 10)):
        titled = [h for h in m.search(cards, query, synonyms, today=TODAY) if h.matched_on == "title"]
        assert len(titled) == expected == len(EXPECTED["title_hits"][query])


def _write_data_dir_for_synonyms() -> Path:
    import tempfile

    return _write_data(Path(tempfile.mkdtemp()), [])


def _set(app, **widgets):
    """검색칸과 체크를 채우고 다시 돌린다."""
    for key, value in widgets.items():
        {"query": app.text_input[0], "ended": app.checkbox[0]}[key].set_value(value)
    return app.run()


def _open_buttons(app):
    return [b for b in app.button if str(b.key).startswith("open::list::")]


def test_first_screen_is_the_notice_table_with_no_map_wording_or_area_filters(fixture_app):
    app = fixture_app()
    assert not app.exception
    text = _text(app)
    assert nv.TITLE in text and nv.SUBTITLE in text and nv.EYEBROW in text
    assert "제2026-1호" in text and "https://example.test/notice" in text and "자료 기준일 2026.12.17" in text
    assert "기간 중·예정 기술 64건" in text  # 기본은 기간 중·예정만
    assert [t.placeholder for t in app.text_input] == [nv.SEARCH_PLACEHOLDER]
    assert [c.label for c in app.checkbox] == [nv.SHOW_ENDED_LABEL] and app.checkbox[0].value is False
    assert not app.radio and not app.expander and not app.sidebar.radio  # 종류 라디오·분류 전 접기 없음
    assert not [b for b in app.button if str(b.key).startswith("area::")]  # 분야 칩 없음
    assert len(_open_buttons(app)) == 64
    assert "지도" not in text and "분야별" not in text
    for banned in ("미지정", "기간 안", "분류 전", "이름과 분야를 확인하는 중입니다"):
        assert banned not in text
    assert app.get("download_button")[0].label == nv.DOWNLOAD_LABEL


def test_ended_items_show_only_when_the_checkbox_is_on(fixture_app):
    app = _set(fixture_app(), ended=True)
    assert not app.exception
    assert "전체 기술 94건" in _text(app) and len(_open_buttons(app)) == 94
    assert len(_open_buttons(_set(app, ended=False))) == 64


def test_table_rows_are_ordered_by_start_date_newest_first(fixture_app):
    app = _set(fixture_app(), ended=True)
    by_id = {i.tech_id: i for i in _fixture_items()}
    starts = [by_id[b.key.rsplit("::", 1)[1]].start for b in _open_buttons(app)]
    assert starts == sorted(starts, reverse=True) and len(starts) == 94


def test_pressing_a_row_opens_the_detail_and_back_keeps_the_search(fixture_app):
    app = _set(fixture_app(), query="VN-C-12")
    keys = [b.key for b in _open_buttons(app)]
    assert "open::list::defer-58" in keys
    app.button(key="open::list::defer-58").click().run()
    assert not app.exception and app.query_params["tech"] == "defer-58"
    keys_here = [b.key for b in app.button if str(b.key).startswith("handoff::")]
    assert keys_here == ["handoff::defer-58::0", "handoff::defer-58::1"]
    assert "업체(식약처)" not in _text(app) and "식약처 자료에서 업체·제품명을 찾지 못했습니다." in _text(app)
    app.button(key="back-top").click().run()
    assert not app.exception and "tech" not in app.query_params
    assert app.text_input[0].value == "VN-C-12" and "open::list::defer-58" in [b.key for b in _open_buttons(app)]


def test_search_with_no_match_says_so_in_the_table_screen(fixture_app):
    app = _set(fixture_app(), query="없는기술이름")
    assert not app.exception
    text = _text(app)
    assert "'없는기술이름' 검색 결과 0건" in text and "'없는기술이름'을(를) 찾지 못했습니다" in text
    assert "./?q=%EC%97%86%EB%8A%94%EA%B8%B0%EC%88%A0%EC%9D%B4%EB%A6%84" in text  # 가격 조사 링크
    assert not _open_buttons(app) and not app.exception


def test_search_hits_also_end_with_the_price_research_link(fixture_app):
    app = _set(fixture_app(), query="심전도")
    assert not app.exception and _open_buttons(app)
    assert view.price_search_link_html("심전도") in _text(app)
    assert "가격 조사에서" not in _text(fixture_app())  # 검색어가 없으면 링크도 없다


def test_direct_address_with_q_prefills_the_search_box(fixture_app):
    typed = _set(fixture_app(), query="심전도")
    app = fixture_app(q="심전도")
    assert not app.exception
    assert app.text_input[0].value == "심전도"
    assert [b.key for b in _open_buttons(app)] == [b.key for b in _open_buttons(typed)] and _open_buttons(app)
    assert "'심전도' 검색 결과" in _text(app) and view.price_search_link_html("심전도") in _text(app)
    cleared = _set(app, query="")  # 비우면 ?q= 가 다시 채우지 않는다
    assert cleared.text_input[0].value == "" and "기간 중·예정 기술 64건" in _text(cleared)
    assert fixture_app(q="  ").text_input[0].value == ""


# ---------------------------------------------------------------- AC3, AC4: 카드와 검색


def test_card_with_two_products_has_two_lookup_buttons(fixture_app):
    app = fixture_app(tech="defer-58")
    assert not app.exception
    keys = [b.key for b in app.button if str(b.key).startswith("handoff::")]
    assert keys == ["handoff::defer-58::0", "handoff::defer-58::1"]
    text = _text(app)
    assert view.NO_MODEL_TEXT in text  # 모델명이 없는 제품 하나
    assert esc(view.LOOKUP_GUIDE_TEXT) in text
    assert "자료 기준일" in text and "제2026-1호" in text and "https://example.test/notice" in text


def test_innovative_tech_card_says_no_product_names(fixture_app):
    app = fixture_app(tech="inno-11")
    assert not app.exception
    assert not [b for b in app.button if str(b.key).startswith("handoff::")]
    assert view.NO_PRODUCT_TEXT in _text(app)


def test_unknown_tech_shows_a_notice_and_a_way_back(fixture_app):
    app = fixture_app(tech="nope-1")
    assert not app.exception
    assert "'nope-1' 번호의 기술을 찾지 못했습니다" in _text(app)
    assert [b.label for b in app.button] == [nv.BACK_TEXT]


def test_ended_item_says_the_period_ended_without_calling_it_unusable(fixture_app):
    ended = next(i for i in _fixture_items() if m.period_status(i, TODAY) == "ended")
    text = _text(fixture_app(tech=ended.tech_id))
    assert "고시상 종료일 지남 · 현재 상태 확인 필요" in text
    assert "기간 안" not in text and "사용 불가" not in text


def test_search_lists_hits_and_ai_finds_the_text_with_the_korean_word(fixture_app):
    app = _set(fixture_app(), query="심전도")
    assert not app.exception
    assert len(_open_buttons(app)) >= 8
    assert "'심전도' 검색 결과" in _text(app)
    assert _open_buttons(_set(fixture_app(), query="AI"))


def test_model_name_search_with_digit_dash_digit_reaches_the_screen(fixture_app):
    app = _set(fixture_app(), query="VN-C-12")
    assert [b.key for b in _open_buttons(app)]


# ---------------------------------------------------------------- AC5: 자료 오류


@pytest.mark.parametrize("damage", ["missing", "broken_json", "empty_items"])
def test_broken_data_shows_an_error_not_zero_results(monkeypatch, tmp_path, damage):
    monkeypatch.setenv(view.SWITCH, "1")
    monkeypatch.setattr(m, "DEFAULT_DATA_DIR", tmp_path)
    if damage != "missing":
        _write_data(tmp_path, [] if damage == "empty_items" else _fixture_items()[:3])
    if damage == "broken_json":
        (tmp_path / "notices.json").write_text("{not json", encoding="utf-8")
    app = AppTest.from_file(str(PAGE), default_timeout=30).run()
    assert not app.exception
    assert view.LOAD_ERROR_TEXT in _text(app)
    assert not app.button
    assert "0건" not in _text(app)


@pytest.mark.parametrize(
    "synonyms",
    ['term,same_as\nAI,"인공지능\nCT,전산화단층촬영\n', "term,same_as\nAI\nCT,전산화단층촬영\n"],
)
def test_damaged_csv_body_shows_an_error_not_a_shorter_result_list(monkeypatch, tmp_path, synonyms):
    monkeypatch.setenv(view.SWITCH, "1")
    monkeypatch.setattr(m, "DEFAULT_DATA_DIR", _write_data(tmp_path, _fixture_items()))
    (tmp_path / "synonyms.csv").write_text(synonyms, encoding="utf-8")
    app = AppTest.from_file(str(PAGE), default_timeout=30)
    app.query_params["q"] = "AI"
    app.run()
    assert not app.exception
    assert view.LOAD_ERROR_TEXT in _text(app)
    assert not app.button
    assert "건" not in _text(app).replace(view.LOAD_ERROR_TEXT, "").replace(nv.SUBTITLE, "")


# ---------------------------------------------------------------- AC6: 단추가 넘기는 값


def test_handoff_carries_only_the_pressed_product():
    with_model = m.NoticeProduct("뷰노, 제품, VN-C-12", "VN-C-12", "제허 24-530호")
    no_model = m.NoticeProduct("업체, 제품, 여러 모델", "", "수허 25-1호")
    assert view.product_handoff(with_model) == MedicalLookupHandoff(
        model_name="VN-C-12", permit_numbers=("제허 24-530호",), source="신의료기술 고시"
    )
    assert view.product_handoff(no_model) == MedicalLookupHandoff(
        model_name="", permit_numbers=("수허 25-1호",), source="신의료기술 고시"
    )
    assert view.handoff_note(with_model) == view.LOOKUP_GUIDE_TEXT
    assert view.NO_MODEL_TEXT in view.handoff_note(no_model)


def test_staging_a_handoff_clears_the_inputs_left_by_an_earlier_product():
    state = {
        WIDGET_PRODUCT: "앞서 본 품목", WIDGET_MODEL: "OLD-1", "medical_safety_product": "앞서 본 품목",
        "medical_safety_company": "옛 업체", MEDICAL_LOOKUP_APPLIED_KEY: "tok", "unrelated": 1,
    }
    handoff = view.product_handoff(m.NoticeProduct("x", "", "제허 1-1호"))
    view.stage_handoff(state, handoff)
    assert state == {"unrelated": 1, MEDICAL_LOOKUP_HANDOFF_KEY: handoff.to_state()}
    assert state[MEDICAL_LOOKUP_HANDOFF_KEY]["model_name"] == ""
    assert state[MEDICAL_LOOKUP_HANDOFF_KEY]["permit_numbers"] == ["제허 1-1호"]


def test_staged_result_slots_match_the_device_page():
    """의료기기 화면이 저장칸 이름을 바꾸면 이 시험이 깨진다(그 화면은 상수를 내보내지 않는다)."""
    source = (ROOT / "pages" / "4_의료기기_조회.py").read_text(encoding="utf-8")
    page_slots = set(re.findall(r'^\w+_SLOT = "([^"]+)"', source, re.MULTILINE))
    assert page_slots == set(view._RESULT_SLOTS)
    assert 'f"{slot}::retry"' in source  # 다시 시도 표시의 이름 규칙
    assert 'key="medical_safety_product"' in source  # 안전 탭 품목명 입력칸


def test_staging_a_handoff_after_a_failed_lookup_leaves_no_old_result_or_retry_state():
    state = {
        view._RESULT_SLOTS[0]: {"params": "OLD-MODEL", "result": "failure"},
        f"{view._RESULT_SLOTS[1]}::retry": True,
        view._RESULT_SLOTS[1]: {"params": "OLD-MODEL", "result": "failure"},
        view._RESULT_SLOTS[2]: "옛 업체 결과",
        view._RESULT_SLOTS[3]: {"params": "OLD-UDI"},
        "device_service_states_v1": {"recall": "ready"},
    }
    view.stage_handoff(state, view.product_handoff(m.NoticeProduct("x", "", "제허 26-3000호")))
    assert not [k for k in state if k.startswith(("device_market", "device_recall", "device_company", "device_udi"))]
    assert state[MEDICAL_LOOKUP_HANDOFF_KEY]["permit_numbers"] == ["제허 26-3000호"]
    assert state["device_service_states_v1"] == {"recall": "ready"}  # 조회 결과가 아니라 서비스 연결 상태


def test_pressing_a_button_stages_that_product_and_switches_pages(monkeypatch, fixture_app):
    staged = {}
    original = view.stage_handoff
    monkeypatch.setattr(view, "stage_handoff", lambda state, handoff: (staged.update(h=handoff), original(state, handoff)))
    app = fixture_app(tech="defer-58")
    products = next(i for i in _fixture_items() if i.tech_id == "defer-58").products
    assert len(products) == 2
    app.button(key="handoff::defer-58::1").click()
    try:
        app.run()
    except Exception:  # AppTest 는 다른 화면으로 가는 st.switch_page 를 지원하지 않을 수 있다
        pass
    assert staged["h"] == view.product_handoff(products[1])
    assert staged["h"].model_name == products[1].model_name
    assert staged["h"].permit_numbers == (products[1].permit_number,)
    assert staged["h"].source == "신의료기술 고시"


# ---------------------------------------------------------------- AC7: HTML 이스케이프


def test_every_html_function_escapes_script_text():
    item = m.NoticeItem(
        SCRIPT, "deferred", 1, SCRIPT, SCRIPT, SCRIPT, SCRIPT, date(2026, 1, 1), date(2026, 12, 31),
        SCRIPT, SCRIPT, (m.NoticeProduct(SCRIPT, SCRIPT, SCRIPT),),
    )
    curation = m.Curation(SCRIPT, ("heart",), "ai")
    card = m.TechCard(item, curation, SCRIPT, "javascript:alert(1)", TODAY)
    plain = m.TechCard(item, None, SCRIPT, "https://x.test/?a=<b>", TODAY)
    product = item.products[0]
    pieces = [
        view.row_html(card, TODAY, "title"), view.row_html(plain, TODAY), view.card_head_html(card),
        view.card_head_html(plain), view.card_use_html(card), view.product_html(product),
        view.handoff_note_html(product), view.card_period_html(card, TODAY), view.card_institution_html(card),
        view.card_source_html(card), view.card_source_html(plain), view.not_found_html(SCRIPT, TODAY),
        view.unknown_tech_html(SCRIPT), view.price_search_link_html(SCRIPT), view.load_error_html(SCRIPT),
        view.footer_html(TODAY),
    ]
    for html_text in pieces:
        assert "<script" not in html_text.lower()
    assert "href=" not in view.card_source_html(card)  # http(s) 가 아닌 주소는 링크로 만들지 않는다
    assert "&lt;script&gt;" in view.row_html(card, TODAY)
    assert view._multiline("가\n\n나") == "가<br><br>나"  # 줄바꿈 글자가 남지 않는다  # 빈 줄이 HTML 덩어리를 끊지 않는다


# ---------------------------------------------------------------- AC8: 실제 자료


def test_real_data_opens_and_the_unknown_company_rows_match_the_filled_makers(monkeypatch):
    monkeypatch.setenv(view.SWITCH, "1")
    app = AppTest.from_file(str(PAGE), default_timeout=30).run()
    assert not app.exception and not app.error
    cards = m.load_catalog(m.DEFAULT_DATA_DIR)
    makers = nv.load_makers(m.DEFAULT_DATA_DIR)
    today = view.today_kst()
    rows = nv.table_rows(cards, makers, today, include_ended=True)
    # 독립 계산: 제품 줄이 있는데 식약처 값도 고시 글의 업체도 없는 항목 수
    unknown = [
        c for c in cards
        if c.item.products
        and not any(
            (makers.get(nv.permit_key(p.permit_number)) and makers[nv.permit_key(p.permit_number)].company)
            or nv.notice_company(p.raw_text)
            for p in c.item.products
        )
    ]
    assert nv.unknown_company_count(rows) == len(unknown) == 0  # makers.csv 가 업체 없던 17줄을 모두 채웠다
    by_id = {r.tech_id: r for r in rows}
    assert by_id["defer-44"].company == "(주)이지다이아텍 외 1"  # (주)·㈜ 두 모양은 한 회사, 한국애보트(유)가 둘째
    assert "외" not in by_id["defer-45"].company and "외" not in by_id["defer-60"].company  # 스카이브·브이픽스메디칼은 한 회사
    visible = nv.table_rows(cards, makers, today, include_ended=False)
    assert f"기간 중·예정 기술 {len(visible)}건" in _text(app) and len(_open_buttons(app)) == len(visible)
    for query in ("심전도", "GT-BC2-1", "뷰노", "Lunit"):
        found = _set(AppTest.from_file(str(PAGE), default_timeout=30).run(), query=query)
        assert not found.exception and not found.error, query


# ---------------------------------------------------------------- Run 4: 업체·제품 칸, 검색, 엑셀 받기


def _product(raw: str, permit: str = "제허 1-1호", model: str = "") -> m.NoticeProduct:
    return m.NoticeProduct(raw, model, permit)


def _card(*products: m.NoticeProduct, start=date(2026, 6, 1), curation=None, tech_id="defer-1") -> m.TechCard:
    item = m.NoticeItem(
        tech_id, "deferred", 1, "원래 기술명", "목적", "대상", "방법", start, date(2028, 5, 31), "기관", "", products
    )
    return m.TechCard(item, curation, "제2026-1호", "https://example.test/n", TODAY)


def test_company_in_the_notice_text_is_taken_only_when_it_is_certain():
    assert nv.notice_company("㈜베르티스ㆍMasto Check, BM_1BCM program(체외 제허 19-5호, 2019.1.3.)") == "㈜베르티스"
    assert nv.notice_company("한국애보트(유), 일반면역검사시약, ARCHITECT TBI (체외 수허 25-106호, 2025. 7. 21.)") == "한국애보트(유)"
    assert nv.notice_company("㈜알피(D 제허 24-1179호, 2024. 1. 9.)") == "㈜알피"
    assert nv.notice_company("딥카디오 주식회사 (D제허 26-3000호, 2026. 3. 12.)") == "딥카디오 주식회사"
    for unsure in (
        "VUNO Med－DeepCARS, 생체신호분석소프트웨어, VN-C-01(제허 21-709호, 2021.8.23.)",
        "Women care, 질세정기, CHD-5000(제인 18-4591호, 2018.7.26.)",
        "흡인용튜브ㆍ카테터, 체인지튜브(제신 19-733호, 2019.6.5.)",
    ):
        assert nv.notice_company(unsure) == ""


def test_product_text_from_the_notice_drops_the_company_and_the_permit_tail():
    raw = "㈜베르티스ㆍMasto Check(마스토 첵), 암진단검사소프트웨어, BM_1BCM program(체외 제허 19-5호, 2019.1.3.)"
    assert nv.notice_product_text(raw) == "Masto Check(마스토 첵), 암진단검사소프트웨어, BM_1BCM program"
    assert nv.notice_product_text("㈜알피(D 제허 24-1179호, 2024. 1. 9.)") == ""
    assert nv.notice_product_text("VUNO Med－DeepCARS, 생체신호분석소프트웨어, VN-C-01(제허 21-709호, 2021.8.23.)") == (
        "VUNO Med－DeepCARS, 생체신호분석소프트웨어, VN-C-01"
    )


def test_company_and_product_cells_follow_the_order_makers_then_notice_then_unknown():
    makers = {
        nv.permit_key("제허 1-1호"): nv.Maker("주식회사 식약처업체", "식약처제품, 둘째이름", "src", "2026-12-18"),
        nv.permit_key("제허 2-2호"): nv.Maker("", "", "", "2026-12-18"),  # 조회했지만 못 채움
    }
    a = _product("고시업체A 주식회사, 고시제품A(제허 1-1호, 2020.1.1.)", "제허 1-1호")
    b = _product("고시업체B 주식회사, 고시제품B(제허 2-2호, 2020.1.1.)", "제허 2-2호")
    c = _product("제품만있음, 품목(제허 3-3호, 2020.1.1.)", "제허 3-3호")
    assert nv.company_cell(_card(a), makers) == "주식회사 식약처업체"  # 식약처 먼저
    assert nv.product_cell(_card(a), makers) == "식약처제품"  # 여러 이름이면 첫 이름
    assert nv.company_cell(_card(b), makers) == "고시업체B 주식회사"  # 식약처가 비었으면 고시 글
    assert nv.company_cell(_card(c), makers) == nv.UNKNOWN
    assert nv.company_cell(_card(a, b), makers) == "주식회사 식약처업체 외 1"  # 겹치지 않는 업체 가운데 첫째 + 외 k
    assert nv.company_cell(_card(a, a), makers) == "주식회사 식약처업체"  # 같은 업체는 한 번
    assert nv.product_cell(_card(a, b, c), makers) == "식약처제품 외 2"  # 나머지 제품 줄 수
    assert nv.product_cell(_card(c), makers) == "제품만있음, 품목"
    assert nv.product_cell(_card(_product("업체 주식회사(제허 4-4호, 2020.1.1.)", "제허 4-4호")), makers) == nv.UNKNOWN
    none = _card()
    assert nv.product_cell(none, makers) == "고시에 제품 없음(병원 신고제)" == nv.NO_PRODUCT
    assert nv.company_cell(none, makers) == nv.NO_COMPANY


def test_same_company_written_two_ways_counts_once():
    makers = {
        nv.permit_key("제허 1-1호"): nv.Maker("(주)이지다이아텍", "", "src", "2026-12-18"),
        nv.permit_key("제허 2-2호"): nv.Maker("㈜ 이지다이아텍", "", "src", "2026-12-18"),
        nv.permit_key("제허 3-3호"): nv.Maker("이지다이아텍 주식회사", "", "src", "2026-12-18"),
        nv.permit_key("제허 4-4호"): nv.Maker("한국애보트(유)", "", "src", "2026-12-18"),
        nv.permit_key("제허 5-5호"): nv.Maker("한국애보트 유한회사", "", "src", "2026-12-18"),
    }
    p = [_product(f"x(제허 {n}-{n}호, 2020.1.1.)", f"제허 {n}-{n}호") for n in range(1, 6)]
    assert nv.company_cell(_card(*p[:3]), makers) == "(주)이지다이아텍"  # 처음 쓴 모양 그대로, 외 0
    assert nv.company_cell(_card(*p), makers) == "(주)이지다이아텍 외 1"  # 다른 회사 하나
    assert nv.company_cell(_card(p[3], p[4]), makers) == "한국애보트(유)"
    assert nv.company_key("주식회사") == "주식회사"  # 이름이 표시뿐이면 그대로 비교한다


def test_makers_key_ignores_spaces_so_the_server_form_matches_the_notice_form():
    assert nv.permit_key("제허 21-709호") == nv.permit_key("제허 21-709 호") == nv.permit_key("제허21-709호")
    assert nv.permit_key("D 제허 25-9호") != nv.permit_key("제허 25-9호")  # 접두어가 다르면 다른 번호


def test_load_makers_missing_file_is_empty_but_a_damaged_file_is_an_error(tmp_path):
    assert nv.load_makers(tmp_path) == {} and nv.makers_stamp(tmp_path) is None
    header = "permit_number,company,product_name,source,checked_on\n"
    (tmp_path / "makers.csv").write_text(header + "제허 1-1호,업체,제품,출처,2026-12-18\n제허 2-2호,,,,2026-12-18\n", encoding="utf-8")
    loaded = nv.load_makers(tmp_path)
    assert loaded[nv.permit_key("제허 1-1호")] == nv.Maker("업체", "제품", "출처", "2026-12-18")
    assert loaded[nv.permit_key("제허 2-2호")].company == "" and nv.makers_stamp(tmp_path) is not None
    for text in (
        "permit_number,company\n제허 1-1호,업체\n",  # 헤더가 다름
        header + "제허 1-1호,업체,제품\n",  # 열이 모자람
        header + "제허 1-1호,a,b,c,d\n제허 1-1호,a,b,c,d\n",  # 허가번호가 겹침
        header + ",a,b,c,d\n",  # 허가번호가 빔
    ):
        (tmp_path / "makers.csv").write_text(text, encoding="utf-8")
        with pytest.raises(m.MedtechDataError):
            nv.load_makers(tmp_path)


def test_a_damaged_makers_file_shows_an_error_not_an_empty_company_column(monkeypatch, tmp_path):
    monkeypatch.setenv(view.SWITCH, "1")
    monkeypatch.setattr(m, "DEFAULT_DATA_DIR", _write_data(tmp_path, _fixture_items()))
    (tmp_path / "makers.csv").write_text("permit_number\n제허 1-1호\n", encoding="utf-8")
    app = AppTest.from_file(str(PAGE), default_timeout=30).run()
    assert not app.exception and view.LOAD_ERROR_TEXT in _text(app) and not app.button


def test_notice_meta_has_the_notice_number_effective_date_and_link(tmp_path):
    metas = nv.load_notice_meta(_write_data(tmp_path, _fixture_items()))
    assert metas == (nv.NoticeMeta("deferred", "제2026-1호", date(2026, 1, 1), "https://example.test/notice", date(2026, 12, 17)),)
    html_text = nv.source_html(metas)
    assert "제2026-1호" in html_text and "시행 2026.01.01" in html_text and "자료 기준일 2026.12.17" in html_text
    assert 'href="https://example.test/notice"' in html_text
    assert "href=" not in nv.source_html((nv.NoticeMeta("deferred", "n", date(2026, 1, 1), "javascript:alert(1)", TODAY),))
    (tmp_path / "notices.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(m.MedtechDataError):
        nv.load_notice_meta(tmp_path)


def test_search_finds_the_company_and_the_product_name_from_makers():
    makers = {nv.permit_key("제허 1-1호"): nv.Maker("주식회사 뷰노", "VUNO Med-DeepECG", "src", "2026-12-18")}
    card = _card(_product("고시글에 이름 없음(제허 1-1호, 2020.1.1.)", "제허 1-1호"))
    other = _card(_product("딴 제품(제허 9-9호, 2020.1.1.)", "제허 9-9호"), tech_id="defer-2")
    cards = (card, other)
    assert nv.search_cards(cards, "뷰노", {}, makers, today=TODAY) == [card]
    assert nv.search_cards(cards, "vuno", {}, makers, today=TODAY) == [card]
    assert nv.search_cards(cards, "DeepECG", {}, makers, today=TODAY) == [card]
    assert nv.search_cards(cards, "뷰노 원래", {}, makers, today=TODAY) == [card]  # 낱말은 AND, 기술명 글과 합쳐 찾는다
    assert nv.search_cards(cards, "뷰노", {}, {}, today=TODAY) == []  # 식약처 자료가 없으면 이 이름으로는 못 찾는다
    assert nv.search_cards(cards, "  ", {}, makers, today=TODAY) == list(cards)  # 빈 검색어는 전체
    assert nv.search_cards(cards, "없는이름", {}, makers, today=TODAY) == []


def test_real_data_search_finds_companies_and_products_by_name():
    cards = m.load_catalog(m.DEFAULT_DATA_DIR)
    makers = nv.load_makers(m.DEFAULT_DATA_DIR)
    synonyms = m.load_synonyms(m.DEFAULT_DATA_DIR)
    today = view.today_kst()
    for query in ("뷰노", "Lunit", "루닛", "VUNO", "메디웨일"):
        found = nv.search_cards(cards, query, synonyms, makers, today=today)
        assert found, query
    # 식약처에서 받은 이름으로만 찾아지는 줄이 있다(고시 글에는 없는 이름)
    only_by_makers = [
        c for c in nv.search_cards(cards, "루닛", synonyms, makers, today=today)
        if c not in nv.search_cards(cards, "루닛", synonyms, {}, today=today)
    ]
    assert only_by_makers


def test_csv_holds_exactly_the_rows_and_columns_the_table_shows(monkeypatch, fixture_app):
    shown = {}
    original = nv.csv_bytes
    monkeypatch.setattr(nv, "csv_bytes", lambda rows: (shown.update(rows=list(rows)), original(rows))[1])
    app = _set(fixture_app(), query="심전도")
    assert not app.exception
    ids = [b.key.rsplit("::", 1)[1] for b in _open_buttons(app)]
    assert [r.tech_id for r in shown["rows"]] == ids and len(ids) >= 8  # 보이는 줄과 같은 줄·같은 순서
    parsed = list(csv.reader(io.StringIO(original(shown["rows"]).decode("utf-8-sig"))))
    headers = [c.value for c in app.caption if c.value in nv.COLUMN_TITLES]
    assert headers == list(nv.COLUMN_TITLES) and tuple(parsed[0]) == nv.COLUMN_TITLES  # 화면의 열 이름과 같다
    assert len(parsed) == len(ids) + 1 and all(len(line) == 4 for line in parsed)
    by_id = {r.tech_id: r for r in shown["rows"]}
    first = by_id[ids[0]]
    assert parsed[1] == [first.start_text, first.tech_text, first.company, first.product]
    assert first.start_text == f"{nv.date_dots(first.start)} {nv.STATUS_TEXT[first.status][0]}"  # 상태는 시작일 칸 안에
    pieces = [unescape(t) for t in re.findall(r">([^<]+)<", nv.tech_cell_html(first))]  # 화면 칸의 글 조각 둘
    assert len(pieces) == 2 and pieces == [first.name, first.sub]
    assert parsed[1][1] == "\n".join(pieces) == first.tech_text  # CSV 칸 전체가 화면 글과 같다(괄호 등 덧붙임 없음)
    assert first.original in first.tech_text and first.track in first.tech_text
    shown_text = _text(app)  # 칸의 글자가 화면에 그대로 있다
    assert nv.date_dots(first.start) in shown_text and esc(first.name) in shown_text and first.product in shown_text
    assert original(shown["rows"]).startswith(b"\xef\xbb\xbf")  # 엑셀에서 한글이 깨지지 않는 utf-8-sig
    ended = _set(app, ended=True)
    assert [r.tech_id for r in shown["rows"]] == [b.key.rsplit("::", 1)[1] for b in _open_buttons(ended)]


def test_table_cells_escape_script_text():
    card = _card(_product(f"{SCRIPT} 주식회사, {SCRIPT}(제허 1-1호, 2020.1.1.)", "제허 1-1호"))
    makers = {nv.permit_key("제허 1-1호"): nv.Maker(SCRIPT, SCRIPT, SCRIPT, SCRIPT)}
    row = nv.table_row(m.TechCard(card.item, m.Curation(SCRIPT, ("heart",), "ai"), SCRIPT, SCRIPT, TODAY), makers, TODAY)
    pieces = [
        nv.start_cell_html(row), nv.tech_cell_html(row), nv.plain_cell_html(row.company), nv.plain_cell_html(row.product),
        nv.maker_html(card.item.products[0], makers), nv.maker_html(card.item.products[0], {}), nv.empty_html(SCRIPT),
        nv.source_html((nv.NoticeMeta(SCRIPT, SCRIPT, TODAY, "https://x.test/?a=<b>", TODAY),)),
    ]
    for html_text in pieces:
        assert "<script" not in html_text.lower()
    assert "&lt;script&gt;" in nv.tech_cell_html(row) and "&lt;script&gt;" in nv.plain_cell_html(row.company)


def test_detail_shows_the_company_and_product_name_from_makers(monkeypatch, tmp_path):
    monkeypatch.setenv(view.SWITCH, "1")
    items = _fixture_items()
    monkeypatch.setattr(m, "DEFAULT_DATA_DIR", _write_data(tmp_path, items))
    product = next(i for i in items if i.tech_id == "defer-58").products[0]
    (tmp_path / "makers.csv").write_text(
        "permit_number,company,product_name,source,checked_on\n"
        f"{product.permit_number},주식회사 시험업체,시험제품명,출처,2026-12-18\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(view, "today_kst", lambda: TODAY)
    detail = AppTest.from_file(str(PAGE), default_timeout=30)
    detail.query_params["tech"] = "defer-58"
    text = _text(detail.run())
    assert "업체(식약처) · 주식회사 시험업체" in text and "제품명(식약처) · 시험제품명" in text
    listing = _set(AppTest.from_file(str(PAGE), default_timeout=30).run(), query="시험업체")  # 업체 이름으로 찾는다
    assert [b.key for b in _open_buttons(listing)] == ["open::list::defer-58"]
