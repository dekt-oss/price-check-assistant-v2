"""의료기술 지도 화면 시험 (plan 2026-12-17 Run 2). 숫자는 고정 자료(tests/fixtures/medtech)와 기준일에만 건다."""

from __future__ import annotations

import importlib
import json
import re
from datetime import date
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
from purchase_price.ui.theme import esc

AppTest = importlib.import_module("streamlit.testing.v1").AppTest
ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "pages" / "23_의료기술_지도.py"
FIXTURES = Path(__file__).parent / "fixtures" / "medtech"
EXPECTED = json.loads((FIXTURES / "expected.json").read_text(encoding="utf-8"))
TODAY = date(2026, 12, 17)
SCRIPT = "<script>alert(1)</script>"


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
    assert "의료기술 지도" not in [link.label for link in home.sidebar.get("page_link")]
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
    assert "의료기술 지도" in [link.label for link in home.sidebar.get("page_link")]
    page = AppTest.from_file(str(PAGE), default_timeout=30).run()
    assert not page.exception
    assert view.OFF_TEXT not in _text(page) and "64건" in _text(page)


def test_empty_secrets_value_with_environment_0_turns_the_map_on_for_menu_and_address(monkeypatch, tmp_path, fixture_dir):
    # 설정 파일의 빈 값은 Streamlit 이 환경변수를 지우므로(여기서는 환경변수 0 이 이미 덮어써진 상태) 켜진다.
    _use_secrets_file(monkeypatch, tmp_path, f'{view.SWITCH} = ""\n', env="0")
    monkeypatch.setattr(m, "DEFAULT_DATA_DIR", fixture_dir)
    monkeypatch.setattr(view, "today_kst", lambda: TODAY)
    assert view.enabled() is True
    home = AppTest.from_file(str(ROOT / "Home.py"), default_timeout=60).run()
    assert not home.exception
    assert "의료기술 지도" in [link.label for link in home.sidebar.get("page_link")]
    page = AppTest.from_file(str(PAGE), default_timeout=30).run()
    assert not page.exception
    assert view.OFF_TEXT not in _text(page) and "64건" in _text(page)


def test_switch_off_shows_only_a_notice_even_with_a_tech_address(monkeypatch):
    monkeypatch.setenv(view.SWITCH, "0")
    app = AppTest.from_file(str(PAGE), default_timeout=30)
    app.query_params["tech"] = "defer-58"
    app.run()
    assert not app.exception
    assert [el.value for el in app.info] == [view.OFF_TEXT]
    assert not app.button and not app.markdown


def test_home_registers_the_page_always_and_shows_the_menu_group_only_when_on():
    text = (ROOT / "Home.py").read_text(encoding="utf-8")
    assert 'st.Page("pages/23_의료기술_지도.py"' in text and 'url_path="medtech-map"' in text
    assert "        medtech_page,\n" in text  # 항상 등록
    assert 'if medtech_enabled():\n        st.markdown(sidebar_group_html("탐색")' in text


def test_menu_shows_the_explore_group_unless_the_switch_is_0(monkeypatch):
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
    assert "탐색" in groups_default[0] and links_default[:2] == ["홈", "의료기술 지도"]
    groups_on, links_on = sidebar("1")
    assert (groups_on, links_on) == (groups_default, links_default)
    for off in ("0", " 0 "):
        groups_off, links_off = sidebar(off)
        assert not any("탐색" in g for g in groups_off) and "의료기술 지도" not in links_off
        assert [x for x in links_on if x != "의료기술 지도"] == links_off  # 나머지 메뉴는 그대로
    monkeypatch.delenv(view.SWITCH, raising=False)
    monkeypatch.setattr(view.st, "secrets", {view.SWITCH: 0})  # TOML 숫자 0
    groups_secret, links_secret = sidebar(None)
    assert not any("탐색" in g for g in groups_secret) and "의료기술 지도" not in links_secret


def test_default_on_page_opens_without_any_setting(monkeypatch, fixture_dir):
    monkeypatch.delenv(view.SWITCH, raising=False)
    monkeypatch.setattr(view.st, "secrets", {})
    monkeypatch.setattr(m, "DEFAULT_DATA_DIR", fixture_dir)
    monkeypatch.setattr(view, "today_kst", lambda: TODAY)
    app = AppTest.from_file(str(PAGE), default_timeout=30).run()
    assert not app.exception
    assert view.OFF_TEXT not in _text(app) and "64건" in _text(app)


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
    assert "의료기술 지도" in [link.label for link in app.sidebar.get("page_link")]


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


def test_home_screen_counts_active_items_and_has_no_error(fixture_app):
    app = fixture_app()
    assert not app.exception
    text = _text(app)
    assert "64건" in text  # 고시 기간 중인 기술
    assert "이름과 분야를 확인하는 중입니다" in text  # 확인된 항목이 없으면 분야 판 대신 한 줄
    assert not [b for b in app.button if str(b.key).startswith("area::")]
    assert "분류 전 (94건)" in [e.label for e in app.expander]  # 길면 접어 둔다
    assert "2026년 12월 17일" in text  # 자료 기준일
    for banned in ("미지정", "기간 안"):
        assert banned not in text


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
    assert [b.label for b in app.button] == ["← 지도로 돌아가기"]


def test_ended_item_says_the_period_ended_without_calling_it_unusable(fixture_app):
    ended = next(i for i in _fixture_items() if m.period_status(i, TODAY) == "ended")
    text = _text(fixture_app(tech=ended.tech_id))
    assert "고시상 종료일 지남 · 현재 상태 확인 필요" in text
    assert "기간 안" not in text and "사용 불가" not in text


def test_search_not_found_names_the_as_of_date(fixture_app):
    app = fixture_app(q="없는기술이름")
    assert not app.exception
    text = _text(app)
    assert "2026년 12월 17일까지 모은 자료에서 '없는기술이름'을(를) 찾지 못했습니다" in text
    assert "미지정" not in text
    assert "./?q=%EC%97%86%EB%8A%94%EA%B8%B0%EC%88%A0%EC%9D%B4%EB%A6%84" in text  # 가격 조사 링크


def test_search_lists_hits_and_ai_finds_the_text_with_the_korean_word(fixture_app):
    app = fixture_app(q="심전도")
    assert not app.exception
    opens = [b for b in app.button if str(b.key).startswith("open::search::")]
    assert len(opens) >= 8
    assert "'심전도' 검색 결과" in _text(app)
    ai = fixture_app(q="AI")
    assert [b for b in ai.button if str(b.key).startswith("open::search::")]


def test_model_name_search_with_digit_dash_digit_reaches_the_screen(fixture_app):
    app = fixture_app(q="VN-C-12")
    assert [b.key for b in app.button if str(b.key).startswith("open::search::")]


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
    assert "건" not in _text(app).replace(view.LOAD_ERROR_TEXT, "")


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


def test_real_data_opens_and_shows_the_state_its_curation_is_in(monkeypatch):
    monkeypatch.setenv(view.SWITCH, "1")
    for params in ({}, {"area": "heart"}, {"q": "심전도"}, {"q": "GT-BC2-1"}):
        app = AppTest.from_file(str(PAGE), default_timeout=30)
        for key, value in params.items():
            app.query_params[key] = value
        app.run()
        assert not app.exception, params
        assert not app.error, params
    home = AppTest.from_file(str(PAGE), default_timeout=30).run()
    cards = m.load_catalog(m.DEFAULT_DATA_DIR)
    unclassified = sum(card.curation is None for card in cards)
    # 건수는 고정하지 않는다: 확인된 줄이 하나도 없을 때만 안내가 나오고, 확인 전 줄이 있을 때만 묶음이 있다.
    assert ("이름과 분야를 확인하는 중입니다" in _text(home)) == (unclassified == len(cards))
    assert any(e.label.startswith("분류 전 (") for e in home.expander) == (unclassified > 0)
