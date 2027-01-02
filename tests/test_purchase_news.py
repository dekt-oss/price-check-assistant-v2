"""구매 소식 서비스·화면 시험. 시험 자료는 모두 지어낸 이름(가병원·나업체 등)을 쓴다."""

from __future__ import annotations

import ast
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import streamlit as st
from streamlit.testing.v1 import AppTest

from purchase_price.services import medtech, mfds_recall, purchase_news
from purchase_price.services.mfds_recall import MfdsRecallRecord, MfdsRecentRecallsResult
from purchase_price.ui import purchase_feed

PAGE = Path(__file__).resolve().parents[1] / "pages" / "25_구매_소식.py"
NEWS_PAGE = Path(__file__).resolve().parents[1] / "pages" / "20_병원_News_Radar.py"


def _recall(
    *,
    day: str | None = "2026-12-20",
    product: str | None = "초음파영상진단장치",
    model: str | None = "M-1",
    maker: str | None = "나업체",
    state: str | None = "진행중",
    reason: str | None = "부품 오류",
    classification: str | None = None,
) -> MfdsRecallRecord:
    return MfdsRecallRecord(
        recall_item_seq="1",
        model_name=model,
        product_name=product,
        classification_no=None,
        classification_name=classification,
        grade="2",
        manufacturer_name=maker,
        report_state_code=None,
        report_state_name=state,
        report_submit_date=day,
        report_kind_code=None,
        report_kind_name="회수",
        reason=reason,
        pack_unit=None,
        valid_term=None,
    )


def _notice(**kw):
    base = {
        "notice_no": "N-1",
        "posted": "2026-12-18",
        "institution": "가병원",
        "title": "초음파영상진단장치 1대 구매",
        "detail_name": "초음파영상진단장치",
        "detail_code": "4220171201",
        "category": "equipment",
        "budget": 50_000_000,
        "awarded": True,
        "award_date": "2026-12-22",
        "award_amount": 45_000_000,
        "winner": "나업체",
        "url": "https://example.test/notice/1",
    }
    return {**base, **kw}


def _card(
    tech_id: str = "t-1",
    *,
    title: str = "고시 기술명",
    easy_name: str | None = "쉬운 기술명",
    start: date = date(2026, 12, 21),
    url: str = "https://example.test/medtech/1",
    notice_no: str = "제2026-10호",
) -> medtech.TechCard:
    item = medtech.NoticeItem(
        tech_id=tech_id,
        track="deferred",
        number=1,
        title=title,
        purpose="목적",
        target="대상",
        method="방법",
        start=start,
        end=start + timedelta(days=365),
        institution="가병원",
        remarks="",
        products=(),
    )
    cur = medtech.Curation(easy_name, ("heart",), "ai") if easy_name else None
    return medtech.TechCard(item, cur, notice_no, url, date(2026, 12, 25))


def test_recall_events_group_models_and_split_by_reason_and_maker() -> None:
    records = [
        _recall(model="M-1", maker="나업체", reason="사유 가"),
        _recall(model="m-1", maker="나업체", reason="사유 가"),  # 같은 모델 중복은 한 번만
        _recall(model="M-2", maker="나업체", reason="사유 가"),
        _recall(model="M-3", maker="나업체", reason="사유 가"),
        _recall(model="M-4", maker="다업체", reason="사유 나"),
        _recall(model="M-5", maker="라업체", reason="사유 나"),  # 제조사가 다르면 who 빈 글
        _recall(day="2026-12-01", model="OLD", reason="사유 가"),  # 기간 밖
    ]
    rows = purchase_news.recall_events(
        records,
        "2026-12-10",
        url="https://example.test/recall",
    )
    assert len(rows) == 2
    by_reason = {r["detail"].split(" · ")[-1]: r for r in rows}
    first = by_reason["사유 가"]
    assert first["title"] == "초음파영상진단장치"
    assert first["detail"] == "M-1 외 2개 모델 · 진행중 · 사유 가"
    assert first["who"] == "나업체"
    assert first["url"] == "https://example.test/recall"
    assert first["amount"] is None
    assert first["is_equipment"] is True

    second = by_reason["사유 나"]
    assert second["detail"] == "M-4 외 1개 모델 · 진행중 · 사유 나"
    assert second["who"] == ""


def test_notice_events_emit_both_bid_and_award_and_filter_equipment_and_urls() -> None:
    rows = purchase_news.notice_events(
        [
            _notice(),
            _notice(
                notice_no="N-2",
                title="초음파영상진단장치 유지보수 용역",
                awarded=False,
                award_date=None,
                url="javascript:alert(1)",
            ),
            _notice(
                notice_no="N-3",
                category="supply",
                title="소모품 구매",
                awarded=False,
                award_date=None,
                url="ftp://example.test/file",
            ),
            _notice(
                notice_no="N-4",
                posted="2026-11-01",
                award_date="2026-12-19",
                awarded=True,
                title="심전도계 구매",
            ),
        ],
        "2026-12-15",
    )
    assert [(r["kind"], r["date"], r["title"]) for r in rows] == [
        ("공고", "2026-12-18", "초음파영상진단장치 1대 구매"),
        ("낙찰", "2026-12-22", "초음파영상진단장치 1대 구매"),
        ("공고", "2026-12-18", "초음파영상진단장치 유지보수 용역"),
        ("공고", "2026-12-18", "소모품 구매"),
        ("낙찰", "2026-12-19", "심전도계 구매"),
    ]
    assert rows[0]["amount"] == 50_000_000 and rows[0]["detail"] == "초음파영상진단장치"
    assert rows[1]["amount"] == 45_000_000 and rows[1]["detail"] == "초음파영상진단장치 · 나업체"
    assert rows[2]["is_equipment"] is False and rows[2]["url"] is None
    assert rows[3]["is_equipment"] is False and rows[3]["url"] is None
    assert rows[4]["is_equipment"] is True


def test_medtech_events_respect_range_and_easy_name() -> None:
    cards = [
        _card("in-easy", easy_name="심장 검사 기술", start=date(2026, 12, 20)),
        _card("in-raw", easy_name=None, title="원문 기술명", start=date(2026, 12, 21)),
        _card("too-old", start=date(2026, 12, 1)),
        _card("future", start=date(2026, 12, 30)),
        _card("bad-url", start=date(2026, 12, 22), url="mailto:a@example.test"),
    ]
    rows = purchase_news.medtech_events(cards, "2026-12-10", "2026-12-25")
    assert [(r["title"], r["who"], r["detail"], r["url"], r["is_equipment"]) for r in rows] == [
        ("심장 검사 기술", "보건복지부", "신의료기술 · 제2026-10호", "https://example.test/medtech/1", True),
        ("원문 기술명", "보건복지부", "신의료기술 · 제2026-10호", "https://example.test/medtech/1", True),
        ("쉬운 기술명", "보건복지부", "신의료기술 · 제2026-10호", None, True),
    ]


def test_merge_orders_by_date_kind_title_and_drops_invalid_or_future_dates() -> None:
    sample = [
        {"date": "2026-12-20", "kind": "고시", "title": "가", "who": "", "detail": "", "amount": None, "url": None, "is_equipment": True},
        {"date": "2026-12-20", "kind": "회수", "title": "다", "who": "", "detail": "", "amount": None, "url": None, "is_equipment": True},
        {"date": "2026-12-20", "kind": "회수", "title": "가", "who": "", "detail": "", "amount": None, "url": None, "is_equipment": True},
        {"date": "2026-12-22", "kind": "공고", "title": "나", "who": "", "detail": "", "amount": None, "url": None, "is_equipment": True},
        {"date": "2026-12-20", "kind": "낙찰", "title": "가", "who": "", "detail": "", "amount": None, "url": None, "is_equipment": True},
        {"date": "2026-12-26", "kind": "공고", "title": "미래", "who": "", "detail": "", "amount": None, "url": None, "is_equipment": True},
        {"date": "", "kind": "공고", "title": "빈날짜", "who": "", "detail": "", "amount": None, "url": None, "is_equipment": True},
        {"date": "2026/12/20", "kind": "공고", "title": "오류", "who": "", "detail": "", "amount": None, "url": None, "is_equipment": True},
        {"date": None, "kind": "공고", "title": "없음", "who": "", "detail": "", "amount": None, "url": None, "is_equipment": True},
    ]
    merged = purchase_news.merge(sample, today="2026-12-25")
    assert [(r["date"], r["kind"], r["title"]) for r in merged] == [
        ("2026-12-22", "공고", "나"),
        ("2026-12-20", "회수", "가"),
        ("2026-12-20", "회수", "다"),
        ("2026-12-20", "낙찰", "가"),
        ("2026-12-20", "고시", "가"),
    ]
    assert purchase_news.counts(merged) == {"회수": 2, "공고": 1, "낙찰": 1, "고시": 1}
    assert purchase_news.counts([]) == {"회수": 0, "공고": 0, "낙찰": 0, "고시": 0}


def _today_kst() -> date:
    return datetime.now(ZoneInfo("Asia/Seoul")).date()


def _patch_sources(monkeypatch, *, recalls=None, notices=None, cards=None) -> None:
    today = _today_kst()
    today_iso = today.isoformat()
    if recalls is None:
        recalls = MfdsRecentRecallsResult(
            status="success",
            records=(_recall(day=today_iso, product="초음파영상진단장치", model="U-1", maker="나업체"),),
        )
    if notices is None:
        notices = [
            _notice(
                posted=today_iso,
                award_date=today_iso,
                awarded=True,
                title="인공호흡기 1대 구매",
                institution="가병원",
                winner="다업체",
            )
        ]
    if cards is None:
        cards = (_card("t-1", easy_name="가상 심전도 기술", start=today),)

    monkeypatch.setattr(mfds_recall, "list_recent_recalls", lambda **_kw: recalls)
    monkeypatch.setattr(purchase_feed, "load_notices", lambda *_a, **_kw: (notices, f"전국 병원 {today_iso}까지", []))
    monkeypatch.setattr(medtech, "load_catalog", lambda *_a, **_kw: cards)
    st.cache_data.clear()
    st.cache_resource.clear()


def test_page_shows_four_kinds_and_pills_filter_rows(monkeypatch) -> None:
    _patch_sources(monkeypatch)
    app = AppTest.from_file(str(PAGE), default_timeout=30).run()
    assert [e.value for e in app.exception] == []
    assert not app.warning

    table = app.dataframe[0].value
    assert set(table["구분"]) == {"회수", "공고", "낙찰", "고시"}
    assert len(table) == 4

    app.pills(key="purchase_news_kind").set_value("회수").run()
    assert [e.value for e in app.exception] == []
    filtered = app.dataframe[0].value
    assert list(filtered["구분"]) == ["회수"]
    st.cache_data.clear()
    st.cache_resource.clear()


def test_page_fixes_amount_column_width_and_keeps_format(monkeypatch) -> None:
    _patch_sources(monkeypatch)
    app = AppTest.from_file(str(PAGE), default_timeout=30).run()
    columns = json.loads(app.dataframe[0].proto.columns)
    assert columns["금액(원)"]["width"] == 130
    assert columns["금액(원)"]["type_config"]["format"] == "localized"
    assert columns["원문"]["type_config"]["type"] == "link"
    names = ("날짜", "구분", "내용", "기관·업체", "설명", "금액(원)", "원문")
    widths = [columns[name]["width"] for name in names]
    assert all(isinstance(width, int) for width in widths)
    assert sum(widths) <= 1036


def test_page_warns_when_recalls_fail_and_still_shows_other_sources(monkeypatch) -> None:
    failed = MfdsRecentRecallsResult(status="failure", error_type="RuntimeError")
    _patch_sources(monkeypatch, recalls=failed)
    app = AppTest.from_file(str(PAGE), default_timeout=30).run()
    assert [e.value for e in app.exception] == []
    assert any("불러오지 못한 자료" in w.value and "회수" in w.value for w in app.warning)

    table = app.dataframe[0].value
    assert set(table["구분"]) == {"공고", "낙찰", "고시"}
    st.cache_data.clear()
    st.cache_resource.clear()


def test_page_treats_partial_old_recalls_as_not_checked(monkeypatch) -> None:
    old = MfdsRecentRecallsResult(
        status="partial",
        records=(_recall(day="2011-01-01", product="초음파영상진단장치", model="O-1", maker="나업체"),),
    )
    _patch_sources(monkeypatch, recalls=old)
    app = AppTest.from_file(str(PAGE), default_timeout=30).run()
    assert [e.value for e in app.exception] == []
    assert any("불러오지 못한 자료" in w.value and "회수" in w.value for w in app.warning)
    assert any("회수 확인 안 됨" in option for option in app.pills(key="purchase_news_kind").options)
    st.cache_data.clear()
    st.cache_resource.clear()


def test_page_reload_button_clears_held_recall_failure(monkeypatch) -> None:
    today_iso = _today_kst().isoformat()
    failed = MfdsRecentRecallsResult(status="failure", error_type="RuntimeError")
    recovered = MfdsRecentRecallsResult(
        status="success",
        records=(_recall(day=today_iso, product="초음파영상진단장치", model="R-1", maker="나업체"),),
    )
    _patch_sources(monkeypatch, recalls=failed)
    app = AppTest.from_file(str(PAGE), default_timeout=30).run()
    assert [e.value for e in app.exception] == []
    assert any("불러오지 못한 자료" in w.value and "회수" in w.value for w in app.warning)
    reload_button = app.button(key="purchase_news_reload")
    assert reload_button.label == "다시 불러오기"

    monkeypatch.setattr(mfds_recall, "list_recent_recalls", lambda **_kw: recovered)
    reload_button.click().run()
    assert [e.value for e in app.exception] == []
    assert not app.warning
    table = app.dataframe[0].value
    assert set(table["구분"]) == {"회수", "공고", "낙찰", "고시"}
    st.cache_data.clear()
    st.cache_resource.clear()


def test_page_search_finds_hidden_third_recall_model(monkeypatch) -> None:
    today_iso = _today_kst().isoformat()
    recalls = MfdsRecentRecallsResult(
        status="success",
        records=(
            _recall(day=today_iso, product="초음파영상진단장치", model="M-1", maker="나업체", reason="부품 오류"),
            _recall(day=today_iso, product="초음파영상진단장치", model="M-2", maker="나업체", reason="부품 오류"),
            _recall(day=today_iso, product="초음파영상진단장치", model="M-3", maker="나업체", reason="부품 오류"),
        ),
    )
    _patch_sources(monkeypatch, recalls=recalls)
    app = AppTest.from_file(str(PAGE), default_timeout=30).run()
    assert [e.value for e in app.exception] == []

    # 화면에는 "M-1 외 2개 모델" 로 접혀 보이므로 세 번째 모델 이름은 글에 보이지 않는다.
    app.text_input(key="purchase_news_query").set_value("M-3").run()
    assert [e.value for e in app.exception] == []
    filtered = app.dataframe[0].value
    assert len(filtered) == 1
    assert list(filtered["구분"]) == ["회수"]
    assert "M-3" not in filtered.iloc[0]["설명"]
    assert filtered.iloc[0]["설명"] == "M-1 외 2개 모델 · 진행중 · 부품 오류"
    st.cache_data.clear()
    st.cache_resource.clear()


def _literal_constant(path: Path, name: str):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    return ast.literal_eval(node.value)
    raise AssertionError(f"{name} not found in {path}")


def test_news_tabs_match_between_pages() -> None:
    purchase_tabs = _literal_constant(PAGE, "NEWS_TABS")
    news_tabs = _literal_constant(NEWS_PAGE, "NEWS_TABS")
    assert purchase_tabs == news_tabs
    assert purchase_tabs == (
        ("pages/25_구매_소식.py", "구매 소식"),
        ("pages/20_병원_News_Radar.py", "병원 뉴스"),
    )


def test_page_source_never_imports_news_radar() -> None:
    tree = ast.parse(PAGE.read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            imported.append(module)
            imported.extend(f"{module}.{alias.name}" for alias in node.names)
    assert not any("news_radar" in name for name in imported), imported
