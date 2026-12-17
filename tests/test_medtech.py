"""의료기술 자료 읽기·기간·검색 시험. 숫자는 고정 자료(tests/fixtures/medtech)와 기준일에만 건다."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from purchase_price.scripts.build_medtech_notices import parse_notice
from purchase_price.services import medtech as m

FIXTURES = Path(__file__).parent / "fixtures" / "medtech"
EXPECTED = json.loads((FIXTURES / "expected.json").read_text(encoding="utf-8"))
TODAY = date(2026, 12, 17)  # 계획서 7장의 기준일. 함수 안에서 오늘을 읽지 않는다
SYNONYMS_CSV = "term,same_as\nAI,인공지능\nCT,전산화단층촬영|컴퓨터단층촬영\n"


def _item(tech_id="t-1", *, title="기술", purpose="목적", target="대상", method="방법",
          start=date(2026, 1, 1), end=date(2026, 12, 31), products=(), track="deferred"):
    return m.NoticeItem(tech_id, track, 1, title, purpose, target, method, start, end,
                        "기관", "", tuple(products))


def _product(raw="업체, 제품", permit="제허 24-530호", model=""):
    return m.NoticeProduct(raw, model, permit)


def _card(item=None, curation=None, **kwargs):
    return m.TechCard(item or _item(**kwargs), curation, "제2026-1호", "https://example.test",
                      date(2026, 12, 17))


def _write_data(tmp_path, items, curation_rows="", synonyms=SYNONYMS_CSV):
    notice = {"track": "deferred", "notice_no": "제2026-1호", "effective_date": "2026-01-01",
              "source_url": "https://example.test", "source_sha256": "0" * 64,
              "data_as_of": "2026-12-17", "items": [m.item_to_json(i) for i in items]}
    (tmp_path / "notices.json").write_text(json.dumps({"notices": [notice]}), encoding="utf-8")
    (tmp_path / "curation.csv").write_text(
        "tech_id,easy_name,areas,kind,reviewed\n" + curation_rows, encoding="utf-8")
    (tmp_path / "synonyms.csv").write_text(synonyms, encoding="utf-8")
    return tmp_path


@pytest.fixture(scope="module")
def fixture_cards():
    items = []
    for name, track in (("innovative_tech", "innovative_tech"), ("deferred", "deferred")):
        text = (FIXTURES / f"{name}.txt").read_text(encoding="utf-8")
        items += parse_notice(text, track=track)
    return tuple(_card(i) for i in items)


@pytest.fixture(scope="module")
def fixture_synonyms(tmp_path_factory):
    return m.load_synonyms(_write_data(tmp_path_factory.mktemp("syn"), []))


# ---------------------------------------------------------------- AC3: 계획서 7장의 숫자


def test_plan_numbers_on_fixture(fixture_cards, fixture_synonyms):
    counts = EXPECTED["counts"]
    status = [m.period_status(c.item, TODAY) for c in fixture_cards]
    assert len(fixture_cards) == counts["items"] == 94
    assert (status.count("active"), status.count("ended")) == (64, 30)
    assert status.count("upcoming") == 0

    products = [p for c in fixture_cards for p in c.item.products]
    permits = {p.permit_number.replace(" ", "").removesuffix("호") for p in products}
    assert (len(products), len(permits)) == (79, 76)

    active = [c.item for c in fixture_cards if m.period_status(c.item, TODAY) == "active"]
    with_ai = [i for i in active if "인공지능" in (i.title + i.purpose + i.target + i.method)]
    assert len(with_ai) == counts["active_with_ai_text"] == 35  # 기술명·사용목적·대상·방법

    assert len(m.ending_soon(fixture_cards, TODAY)) == counts["ending_within_90_days"] == 9

    for query, tech_ids in EXPECTED["title_hits"].items():
        hits = m.search(fixture_cards, query, fixture_synonyms, today=TODAY)
        titled = {h.card.item.tech_id for h in hits if h.matched_on == "title"}
        assert titled == set(tech_ids), query
    assert len(EXPECTED["title_hits"]["심전도"]) == 8 and len(EXPECTED["title_hits"]["CT"]) == 10


def test_fixture_area_counts_are_empty_before_review(fixture_cards):
    assert set(m.area_counts(fixture_cards, TODAY)) == set(m.AREA_LABELS)
    assert sum(m.area_counts(fixture_cards, TODAY).values()) == 0  # 분류 전은 분야 수에서 뺀다


# ---------------------------------------------------------------- 기간 경계 (AC5)


def test_period_status_includes_both_end_days():
    item = _item(start=date(2026, 3, 1), end=date(2026, 3, 31))
    assert m.period_status(item, date(2026, 2, 28)) == "upcoming"
    assert m.period_status(item, date(2026, 3, 1)) == "active"
    assert m.period_status(item, date(2026, 3, 31)) == "active"
    assert m.period_status(item, date(2026, 4, 1)) == "ended"


def test_ending_soon_boundaries():
    today = date(2026, 6, 1)
    cards = [
        _card(_item("end-today", end=today)),
        _card(_item("end-90", end=today + timedelta(days=90))),
        _card(_item("end-91", end=today + timedelta(days=91))),
        _card(_item("ended", end=today - timedelta(days=1))),
        _card(_item("future", start=today + timedelta(days=1), end=today + timedelta(days=30))),
    ]
    assert [c.item.tech_id for c in m.ending_soon(cards, today)] == ["end-today", "end-90"]
    assert [c.item.tech_id for c in m.ending_soon(cards, today, days=91)][-1] == "end-91"


def test_recently_started_orders_by_start_then_title_and_limits():
    today = date(2026, 6, 1)
    cards = [
        _card(_item("a", title="나", start=date(2026, 5, 1))),
        _card(_item("b", title="가", start=date(2026, 5, 1))),
        _card(_item("c", title="다", start=date(2026, 5, 20))),
        _card(_item("d", title="라", start=date(2026, 7, 1), end=date(2026, 12, 31))),
        _card(_item("e", title="마", start=date(2025, 1, 1), end=date(2025, 12, 31))),
    ]
    assert [c.item.tech_id for c in m.recently_started(cards, today)] == ["c", "b", "a"]
    assert [c.item.tech_id for c in m.recently_started(cards, today, limit=1)] == ["c"]


def test_area_counts_use_reviewed_active_cards_and_count_both_areas():
    heart_eye = m.Curation("쉬운 이름", ("heart", "eye"), "ai")
    cards = [
        _card(_item("both"), heart_eye),
        _card(_item("ended", end=date(2026, 1, 31)), m.Curation("x", ("heart",), "test")),
        _card(_item("before-review")),
    ]
    counts = m.area_counts(cards, date(2026, 6, 1))
    assert counts["heart"] == counts["eye"] == 1
    assert sum(counts.values()) == 2


# ---------------------------------------------------------------- 자료 규칙 (AC4)


def test_load_catalog_reads_reviewed_rows_and_marks_the_rest_unclassified(tmp_path):
    items = [_item("defer-1"), _item("defer-2"), _item("defer-3"), _item("defer-4")]
    rows = ("defer-1,쉬운 이름,heart|eye,ai,true\n"
            "defer-2,초안,heart,ai,false\n"
            "defer-3,초안,heart,ai,\n")
    cards = {c.item.tech_id: c for c in m.load_catalog(_write_data(tmp_path, items, rows))}
    assert cards["defer-1"].curation == m.Curation("쉬운 이름", ("heart", "eye"), "ai")
    assert cards["defer-2"].curation is None  # reviewed 가 true 가 아니다
    assert cards["defer-3"].curation is None
    assert cards["defer-4"].curation is None  # curation.csv 에 없다
    assert cards["defer-1"].notice_no == "제2026-1호"
    assert cards["defer-1"].data_as_of == date(2026, 12, 17)
    assert cards["defer-1"].item == items[0]  # 저장했다 읽어도 같다


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ("ghost-9,이름,heart,ai,true\n", "고시에 없는 tech_id"),
        ("defer-1,이름,no_such_area,ai,true\n", "없는 분야 코드"),
        ("defer-1,이름,heart|no_such_area,ai,false\n", "없는 분야 코드"),
        ("defer-1,이름,heart,no_such_kind,true\n", "없는 종류"),
        ("defer-1,이름,heart,ai,true\ndefer-1,이름2,eye,ai,true\n", "겹침"),
        ("defer-1,,heart,ai,true\n", "비었음"),
    ],
)
def test_load_catalog_rejects_bad_curation(tmp_path, rows, message):
    with pytest.raises(m.MedtechDataError, match=message):
        m.load_catalog(_write_data(tmp_path, [_item("defer-1")], rows))


@pytest.mark.parametrize("name", ["notices.json", "curation.csv", "synonyms.csv"])
def test_load_catalog_needs_all_three_files(tmp_path, name):
    data_dir = _write_data(tmp_path, [_item("defer-1")])
    (data_dir / name).unlink()
    with pytest.raises(m.MedtechDataError, match="자료 파일이 없습니다"):
        m.load_catalog(data_dir)


def test_load_catalog_rejects_broken_notices_and_duplicate_ids(tmp_path):
    with pytest.raises(m.MedtechDataError, match="겹침"):
        m.load_catalog(_write_data(tmp_path, [_item("defer-1"), _item("defer-1")]))
    (tmp_path / "notices.json").write_text('{"notices": [{"items": 1}]}', encoding="utf-8")
    with pytest.raises(m.MedtechDataError):
        m.load_catalog(tmp_path)


def test_load_synonyms_works_in_both_directions(tmp_path):
    synonyms = m.load_synonyms(_write_data(tmp_path, []))
    assert synonyms["ai"] == ("인공지능",)
    assert synonyms["인공지능"] == ("AI",)
    assert set(synonyms["ct"]) == {"전산화단층촬영", "컴퓨터단층촬영"}
    assert set(synonyms["컴퓨터단층촬영"]) == {"CT", "전산화단층촬영"}


# ---------------------------------------------------------------- 검색 (AC5)


def _search(cards, query, synonyms=None):
    return m.search(cards, query, synonyms or {}, today=TODAY)


def test_short_roman_word_must_match_a_whole_roman_token():
    eye = _card(_item("eye", title="x", products=[_product("DrNoon, Reti-CVD, eye-CT, 소프트웨어")]))
    jlk = _card(_item("jlk", title="x", products=[_product("㈜제이엘케이, JLK-CTP, JLK-CTP")]))
    plain = _card(_item("plain", title="CT 영상 분석"))
    korean = _card(_item("korean", title="CT검사 보조"))
    hits = _search([eye, jlk, plain, korean], "CT")
    assert {h.card.item.tech_id for h in hits} == {"eye", "plain", "korean"}
    assert _search([jlk], "ctp") != ()  # 4글자 이상은 일반 부분 일치
    assert _search([eye], "eye-ct") != ()


def test_synonyms_find_in_both_directions_but_not_inside_other_words(tmp_path):
    synonyms = m.load_synonyms(_write_data(tmp_path, []))
    korean = _card(_item("kr", title="인공지능기반 안저 검사"))
    roman = _card(_item("ai", title="AI 소프트웨어"))
    aitrics = _card(_item("aitrics", title="x", products=[_product("AITRICS-VC, 소프트웨어")]))
    aitiaas = _card(_item("aitiaas", title="x", products=[_product("AiTiAAS, 소프트웨어")]))
    cards = [korean, roman, aitrics, aitiaas]
    assert {h.card.item.tech_id for h in _search(cards, "AI", synonyms)} == {"kr", "ai"}
    assert {h.card.item.tech_id for h in _search(cards, "인공지능", synonyms)} == {"kr", "ai"}
    assert {h.card.item.tech_id for h in _search(cards, "ai")} == {"ai"}  # 동의어 없이도 같다
    ct_cards = [_card(_item("a", title="전산화단층촬영 영상")), _card(_item("b", title="CT 영상"))]
    for query in ("CT", "전산화단층촬영", "컴퓨터단층촬영"):
        assert len(_search(ct_cards, query, synonyms)) == 2, query


def test_words_are_anded_and_each_word_ors_its_synonyms(tmp_path):
    synonyms = m.load_synonyms(_write_data(tmp_path, []))
    both = _card(_item("both", title="인공지능 심전도 분석"))
    only = _card(_item("only", title="심전도 분석"))
    assert [h.card.item.tech_id for h in _search([both, only], "AI 심전도", synonyms)] == ["both"]
    assert len(_search([both, only], "심전도", synonyms)) == 2
    assert _search([both], "심전도 없는말", synonyms) == ()


def test_blank_or_punctuation_query_returns_nothing():
    cards = [_card(_item(title="심전도"))]
    for query in ("", "   ", "-", " . , "):
        assert _search(cards, query) == ()


def test_permit_number_search_ignores_spaces_punctuation_and_trailing_ho():
    # 제품 줄 원문에는 번호가 없고 permit_number 에만 있어도 허가번호로 찾는다
    d = _card(_item("d", products=[_product("a, b, c", permit="D 제허 25-9호")]))
    vuno = _card(_item("vuno", products=[_product("뷰노, VN-C-12", permit="제허 24-530호")]))
    other = _card(_item("other", products=[_product("x", permit="제허 24-531호")]))
    cards = [d, vuno, other]
    for query in ("제허24-530", "제허 24-530호", "제허 24-530", "제허24530호"):
        hits = _search(cards, query)
        assert [(h.card.item.tech_id, h.matched_on) for h in hits] == [("vuno", "product")], query
    for query in ("D 제허 25-9호", "d제허25-9", "D제허25-9"):
        hits = _search(cards, query)
        assert [(h.card.item.tech_id, h.matched_on) for h in hits] == [("d", "product")], query
    assert _search(cards, "제허24-999") == ()
    assert _search(cards, "제허") == ()  # 숫자가 없으면 허가번호로 찾지 않는다


def test_permit_search_needs_the_same_digits_not_just_the_same_start():
    vuno = _card(_item("vuno", products=[_product("뷰노, VN-C-12", permit="제허 24-530호")]))
    d_permit = _card(_item("d", products=[_product("x", permit="D 제허 24-530호")]))
    cards = [vuno, d_permit]
    assert _search(cards, "제허 24-53호") == ()  # 앞부분만 같다
    assert _search(cards, "제허 24-5301호") == ()
    assert _search(cards, "4-530") == ()  # 24 와 4 는 다르다
    for query in ("24-530", "제허24-530", "제허 24-530호"):
        assert {h.card.item.tech_id for h in _search(cards, query)} == {"vuno", "d"}, query
    assert [h.card.item.tech_id for h in _search(cards, "D제허24-530")] == ["d"]
    # 허가번호 검색이면 제품 줄 원문의 부분 일치로 다시 맞게 하지 않는다
    raw = _card(_item("raw", products=[_product("업체, 24-530 모델, 기타", permit="제허 1-1호")]))
    assert _search([raw], "24-530") == ()


def test_spaced_words_are_anded_and_whole_phrase_comes_first_within_a_place():
    phrase = _card(_item("phrase", title="좌심실기능부전 선별 검사", start=date(2025, 1, 1)))
    scattered = _card(_item("scattered", title="좌심실 수축 기능부전 평가", start=date(2026, 6, 1)))
    cards = [scattered, phrase]
    assert [h.card.item.tech_id for h in _search(cards, "좌심실기능부전")] == ["phrase"]
    hits = _search(cards, "좌심실 기능부전")  # 띄어 쓰면 낱말마다 찾는다(AND)
    assert [h.card.item.tech_id for h in hits] == ["phrase", "scattered"]  # 시작일은 scattered 가 최신
    assert {h.matched_on for h in hits} == {"title"}


def test_matched_on_is_the_earliest_place_that_holds_every_word():
    card = _card(_item("x", title="심전도 분석", purpose="부정맥 선별",
                       products=[_product("업체, 제품 ZXC-1")]))
    assert _search([card], "심전도")[0].matched_on == "title"
    assert _search([card], "ZXC-1")[0].matched_on == "product"
    assert _search([card], "부정맥")[0].matched_on == "body"
    # 낱말이 서로 다른 자리에 흩어져 있으면 body
    assert _search([card], "심전도 부정맥")[0].matched_on == "body"
    assert _search([card], "심전도 분석")[0].matched_on == "title"


def test_easy_name_is_searched_only_after_review():
    curation = m.Curation("뇌졸중 영상 보조", ("brain",), "ai")
    reviewed = _card(_item("r", title="고시 기술명"), curation)
    draft = _card(_item("d", title="고시 기술명"))
    hits = _search([reviewed, draft], "뇌졸중")
    assert [(h.card.item.tech_id, h.matched_on) for h in hits] == [("r", "title")]


def test_results_sort_by_place_then_active_then_newest_start():
    old_active = _card(_item("old", title="심전도", start=date(2025, 1, 1)))
    new_active = _card(_item("new", title="심전도", start=date(2026, 6, 1)))
    ended = _card(_item("ended", title="심전도", start=date(2026, 9, 1), end=date(2026, 9, 30)))
    body = _card(_item("body", title="x", purpose="심전도", start=date(2026, 12, 1)))
    hits = _search([body, ended, old_active, new_active], "심전도")
    assert [h.card.item.tech_id for h in hits] == ["new", "old", "ended", "body"]


MODEL_QUERIES = ("GT-BC2-1", "BI-700-02000", "CX100-1W1C775", "VN-C-12")


def test_model_names_with_digit_dash_digit_are_searched_as_text_not_permits():
    cards = [
        _card(_item(f"m{n}", products=[_product(f"업체, 제품, {model}, 기타", permit="제허 24-530호")]))
        for n, model in enumerate(MODEL_QUERIES)
    ]
    cards.append(_card(_item("permit-only", products=[_product("x", permit="제허 2-1호")])))
    for n, query in enumerate(MODEL_QUERIES):
        hits = _search(cards, query)
        assert [(h.card.item.tech_id, h.matched_on) for h in hits] == [(f"m{n}", "product")], query
        assert [h.card.item.tech_id for h in _search(cards, query.lower())] == [f"m{n}"]
    # 모델명 끝의 `2-1` 이 허가번호 `제허 2-1호` 와 같아도 허가번호로 찾지 않는다
    assert "permit-only" not in {h.card.item.tech_id for h in _search(cards, "GT-BC2-1")}


def test_only_a_whole_permit_shaped_query_is_a_permit_search():
    vuno = _card(_item("vuno", products=[_product("뷰노", permit="제허 24-530호")]))
    ext = _card(_item("ext", products=[_product("x", permit="체외 제허 26-91호")]))
    typo = _card(_item("typo", products=[_product("x", permit="체외 체신 25-3호")]))
    cards = [vuno, ext, typo]
    for query in ("24-530", "24-530호", " 제허 24-530 호 ", "제허24-530"):
        assert [h.card.item.tech_id for h in _search(cards, query)] == ["vuno"], query
    for query in ("체외 제허 26-91호", "체외제허26-91", "체외 제허26-91"):
        assert [h.card.item.tech_id for h in _search(cards, query)] == ["ext"], query
    assert [h.card.item.tech_id for h in _search(cards, "체외 체신 25-3호")] == ["typo"]
    # 모양을 벗어난 앞말·뒷말이 붙으면 허가번호 검색이 아니라 보통 낱말 검색이다
    assert _search(cards, "제허24-530 심전도") == ()
    assert _search(cards, "XX제허24-530") == ()
    assert _search(cards, "제허24-530A") == ()


def test_permit_search_uses_the_same_space_free_text_to_judge_and_to_read_the_number():
    vuno = _card(_item("vuno", products=[_product("뷰노", permit="제허 24-530호")]))
    for query in ("제허 2 4-5 3 0호", "제 허 24 - 530 호", "2 4-530"):
        assert [h.card.item.tech_id for h in _search([vuno], query)] == ["vuno"], query
    assert _search([vuno], "제허 24-53호") == ()
    assert _search([vuno], "제허 2 4-5 3호") == ()


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("curation.csv", "tech_id,easy,areas,kind,reviewed\n"),
        ("curation.csv", ""),
        ("synonyms.csv", "word,same_as\nAI,인공지능\n"),
        ("synonyms.csv", ""),
    ],
)
def test_broken_csv_header_is_a_data_error_not_an_empty_list(tmp_path, name, text):
    data_dir = _write_data(tmp_path, [_item("defer-1")])
    (data_dir / name).write_text(text, encoding="utf-8")
    with pytest.raises(m.MedtechDataError, match="열 이름"):
        m.load_catalog(data_dir)
    if name == "synonyms.csv":
        with pytest.raises(m.MedtechDataError, match="열 이름"):
            m.load_synonyms(data_dir)


@pytest.mark.parametrize(
    ("name", "text", "message"),
    [
        ("synonyms.csv", 'term,same_as\nAI,"인공지능\nCT,전산화단층촬영\n', "읽지 못했습니다"),
        ("synonyms.csv", "term,same_as\nAI\nCT,전산화단층촬영\n", "열이 1개"),
        ("synonyms.csv", "term,same_as\nAI,인공지능,남는열\n", "열이 3개"),
        ("curation.csv", "tech_id,easy_name,areas,kind,reviewed\ndefer-1,이름,heart,test\n", "열이 4개"),
    ],
)
def test_broken_csv_body_is_a_data_error_not_a_partial_read(tmp_path, name, text, message):
    data_dir = _write_data(tmp_path, [_item("defer-1")])
    (data_dir / name).write_text(text, encoding="utf-8")
    with pytest.raises(m.MedtechDataError, match=message):
        m.load_catalog(data_dir)
    if name == "synonyms.csv":
        with pytest.raises(m.MedtechDataError, match=message):
            m.load_synonyms(data_dir)


def test_blank_csv_lines_are_skipped(tmp_path):
    data_dir = _write_data(tmp_path, [_item("defer-1")], synonyms="term,same_as\n\nAI,인공지능\n\n")
    assert m.load_synonyms(data_dir)


# ---------------------------------------------------------------- 실제 자료 (AC6)


def test_real_data_directory_loads_without_error():
    cards = m.load_catalog(m.DEFAULT_DATA_DIR)  # 건수는 고정하지 않는다
    synonyms = m.load_synonyms(m.DEFAULT_DATA_DIR)
    assert cards
    assert len({c.item.tech_id for c in cards}) == len(cards)
    assert {c.item.track for c in cards} == {"innovative_tech", "deferred"}
    assert all(c.item.start <= c.item.end for c in cards)
    assert "인공지능" in synonyms["ai"] and "AI" in synonyms["인공지능"]
    assert {"전산화단층촬영", "컴퓨터단층촬영"} <= set(synonyms["ct"])
    m.area_counts(cards, TODAY)
    m.ending_soon(cards, TODAY)
    assert m.search(cards, "심전도", synonyms, today=TODAY)
    assert m.search(cards, "AI", synonyms, today=TODAY)
