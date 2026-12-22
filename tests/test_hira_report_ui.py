import importlib
from pathlib import Path

import pytest

from purchase_price.services import hira_report as report
from purchase_price.services.hira_report import ReportStatus
from purchase_price.services.mfds_identity_index import MfdsIdentityLookup, MfdsIdentityRecord
from purchase_price.ui import device_page as dev
from purchase_price.ui import hira_report as view
from purchase_price.ui.result_summary import has_banned_term

AppTest = importlib.import_module("streamlit.testing.v1").AppTest
ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "pages" / "4_의료기기_조회.py"
UI_SOURCE = ROOT / "src" / "purchase_price" / "ui" / "hira_report.py"
SOURCE_TEXT = "출처: 건강보험심사평가원 의료장비 상세 현황 · 기준일 2025-12-31 · 이후 바뀐 내용은 반영되지 않음"


def _identity(*permits, match_type="model", status="success"):
    records = tuple(
        MfdsIdentityRecord(None, "품목", None, None, permit, None, "M1", None, "업체") for permit in permits
    )
    return MfdsIdentityLookup(status, "M1", match_type, records)


def _line(identity, model_name="M1") -> str:
    return view.confirmed_permits_html(identity, model_name=model_name)


@pytest.fixture
def broken_data(tmp_path, monkeypatch):
    monkeypatch.setattr(report, "DEFAULT_DATA_DIR", tmp_path / "없는폴더")
    report._load.cache_clear()
    yield
    report._load.cache_clear()


# --- 탭: 허가번호 ---


def test_permit_search_shows_status_institutions_and_class_table() -> None:
    found = view.search_view("제인 23-5024 호")
    assert "신고 사례 있음" in found.notice and "신고 기관 1,384곳" in found.notice
    assert view.STATUS_NOTE_HTML[ReportStatus.FOUND] in found.notice
    assert found.rows == (
        {"대분류": "지속적 혈압측정기", "세분류": "지속적 혈압측정기", "코드": "A24300", "신고 행 수": 4679, "기관 수": 1384},
    )
    assert SOURCE_TEXT in found.source


@pytest.mark.parametrize(("text", "status", "rows"), [
    ("제허97-91호", ReportStatus.MIXED, 2),
    ("수신00-143호", ReportStatus.FEW, 2),
    ("제허99-99999호", ReportStatus.NOT_FOUND, 0),
])
def test_each_permit_status_has_its_own_words_and_the_source(text, status, rows) -> None:
    found = view.search_view(text)
    assert f"<b>{view.STATUS_TEXT[status]}</b>" in found.notice and view.STATUS_NOTE_HTML[status] in found.notice
    assert len(found.rows) == rows and SOURCE_TEXT in found.source


def test_share_is_cut_not_rounded_up() -> None:
    assert "적외선조사기 73.9% 외 1개 분류" in view.search_view("제허97-91호").notice
    assert "전기침시술기 99.9% 외 1개 분류" in view.search_view("제허14-388").notice


# --- 탭: 장비 종류 이름 ---


def test_name_search_shows_national_counts() -> None:
    found = view.search_view("인공호흡")
    assert [row["세분류"] for row in found.rows] == ["인공호흡기"]
    assert list(found.rows[0]) == ["대분류", "세분류", "코드", "전국 기관 수", "전국 대수"]
    assert SOURCE_TEXT in found.source


def test_name_search_does_not_hide_results_past_the_default_limit() -> None:
    found = view.search_view("검사")
    assert len(found.rows) == 80 and "80건" in found.notice


def test_name_without_a_class_names_another_word_and_escapes_the_input() -> None:
    found = view.search_view("환자감시")
    assert "0건" in found.notice and view.NAME_NOT_FOUND_TEXT in found.notice and "심전도감시기" in found.notice
    assert found.rows == () and SOURCE_TEXT in found.source
    assert "<script>" not in view.search_view("<script>").notice


# --- 첫 탭의 한 줄: 확인된 허가번호만 ---


@pytest.mark.parametrize("match_type", ["model", "udi", "permit"])
def test_confirmed_permit_line(match_type) -> None:
    html = _line(_identity("제인 23-5024 호", match_type=match_type))
    assert "제인 23-5024 호 · <b>신고 사례 있음</b>" in html and "지속적 혈압측정기" in html
    assert view.STATUS_NOTE_HTML[ReportStatus.FOUND] in html and SOURCE_TEXT in html


@pytest.mark.parametrize("match_type", ["product", "company"])
def test_similar_candidates_are_not_used(match_type) -> None:
    html = _line(_identity("제인 23-5024 호", match_type=match_type))
    assert "확인할 허가번호 없음" in html and "5024" not in html


@pytest.mark.parametrize("identity", [
    None, _identity(status="unavailable", match_type=None), _identity(status="not_ingested", match_type=None),
    _identity(status="empty", match_type=None),
])
def test_unfinished_mfds_lookup_is_pending_not_missing(identity) -> None:
    html = _line(identity)
    assert "<b>확인 전</b>" in html and "신고 사례 없음" not in html and view.TAB_HINT in html


def test_no_model_or_no_registration() -> None:
    assert "모델명을 넣으면" in _line(None, model_name=" ")
    assert "확인할 허가번호 없음" in _line(_identity(status="success_0", match_type=None))


def test_several_permits_stay_separate_and_each_status_is_explained_once() -> None:
    html = _line(_identity("제인 23-5024 호", "제인23-5024호", "제허14-388호", "제허97-91호", "제허99-99999호"))
    assert html.count("23-5024") == 1  # 띄어쓰기만 다른 번호
    for text in ("1,384곳", "3,927곳", "6,087곳", "제허99-99999호 · <b>신고 사례 없음</b>"):
        assert text in html
    for status in (ReportStatus.FOUND, ReportStatus.MIXED, ReportStatus.NOT_FOUND):
        assert html.count(view.STATUS_NOTE_HTML[status]) == 1
    assert html.count("출처:") == 1


# --- 자료 오류, 문구 ---


def test_broken_data_never_reads_as_no_report(broken_data) -> None:
    for html in (view.search_view("제허14-388").notice, view.search_view("초음파").notice, _line(_identity("제허14-388"))):
        assert "자료를 읽지 못했습니다" in html
        assert "사례 없음" not in html and "0건" not in html


def test_forbidden_words_are_not_in_the_screen_code() -> None:
    for path in (UI_SOURCE, PAGE):
        text = path.read_text(encoding="utf-8")
        for word in ("신고 대상입니다", "비대상", "신고 불필요", "신고 의무 없음"):
            assert word not in text, (path.name, word)
    for text in (*view.STATUS_TEXT.values(), *view.STATUS_NOTE_HTML.values(), view.NAME_NOT_FOUND_TEXT):
        assert has_banned_term(text) is None


# --- 실제 화면 ---


def _text(app) -> str:
    return " ".join(str(el.value) for el in app.markdown)


def _search(app, text):
    app.text_input(key="medical_hira_report_text").set_value(text)
    next(b for b in app.button if b.label == view.SEARCH_BUTTON).click()
    app.run()
    assert not app.exception
    return app


def test_page_tab_searches_and_keeps_the_result_on_rerun() -> None:
    app = AppTest.from_file(str(PAGE), default_timeout=30).run()
    assert [tab.label for tab in app.tabs] == list(dev.TAB_NAMES)
    _search(app, " 제인 23-5024 호 ")
    assert "신고 기관 1,384곳" in _text(app) and app.dataframe[0].value["세분류"].tolist() == ["지속적 혈압측정기"]
    app.run()
    assert "신고 기관 1,384곳" in _text(app)
    _search(app, "환자감시")
    assert "심전도감시기" in _text(app) and not app.dataframe
    _search(app, " ")
    assert "이름을 넣어 주세요" in _text(app) and "0건" not in _text(app)


def test_page_opens_with_broken_data(broken_data) -> None:
    app = _search(AppTest.from_file(str(PAGE), default_timeout=30).run(), "제허14-388")
    assert "자료를 읽지 못했습니다" in _text(app) and "사례 없음" not in _text(app)


def test_first_tab_shows_the_line_under_registered_items() -> None:
    app = AppTest.from_file(str(PAGE), default_timeout=30)
    params = dev.MarketParams(product_name="혈압계", model_name="M1")
    result = dev.MarketResult(params=params, identity=_identity("제인 23-5024 호"))
    app.session_state["device_market_v1"] = {"params": params, "result": result}
    app.run()
    assert not app.exception
    text = _text(app)
    assert text.index("식약처 등록 품목") < text.index("신고 기관 1,384곳") < text.index("더 찾아볼 곳")
