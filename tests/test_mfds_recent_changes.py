from __future__ import annotations

import sqlite3
import time
from datetime import date, timedelta
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from purchase_price.clients.data_go_kr import PublicDataClientError
from purchase_price.config import Settings
from purchase_price.services import mfds_identity_r2, mfds_item_status_r2, mfds_recall
from purchase_price.services.matching import normalize_text
from purchase_price.services.medical_lookup_handoff import (
    MEDICAL_LOOKUP_HANDOFF_KEY,
    WIDGET_MANUFACTURER,
    WIDGET_MODEL,
    WIDGET_PRODUCT,
    WIDGET_SAFETY_MODEL,
    WIDGET_SAFETY_PERMITS,
    WIDGET_UDI,
)
from purchase_price.services.mfds_identity_index import create_identity_schema
from purchase_price.services.mfds_item_status_index import create_item_status_schema
from purchase_price.services.mfds_recall import (
    MFDS_RECALL_BASE_URL,
    MFDS_RECALL_MODEL_OPERATION,
    MfdsRecallRecord,
    list_recent_recalls,
)
from purchase_price.services.mfds_recent_changes import (
    KIND_CANCELLED,
    KIND_NEW_PERMIT,
    filter_equipment,
    filter_items_by_bucket,
    is_medical_equipment,
    load_recent_changes,
    load_recent_changes_from_sqlite,
    weekly_buckets,
)
from purchase_price.ui import device_page as dev
from purchase_price.ui import theme
from purchase_price.ui.result_summary import has_banned_term

TODAY = date(2026, 12, 26)


# ---------------------------------------------------------------- 의료장비 분류 정규식


@pytest.mark.parametrize(
    "name",
    [
        "저출력심장충격기",
        "범용초음파영상진단장치",
        "환자감시장치",
        "인공호흡기",
        "전동식의료용침대",
        "의료영상검출·진단보조소프트웨어",
        "전산화단층엑스선촬영장치",
        "의약품주입펌프",
        "고압증기멸균기",
        "전동식수술대",
        "연성위내시경",
        "혈액투석시스템",
        "심전계",
        "뇌파계",
        "자동전자혈압계",
        "전자체온계",
        "카테터형초음파프로브",
        "수동식 의료용 침대",
        "수동식인공호흡기",
        "비이식형요실금신경근전기자극장치",
        "비디오연성대장경",
        "범용전동식진료대",
        "펄스옥시미터",
        "혈액냉장고",
        "임상화학분석장비",
        "흡인기[수동식-1,전동식-2]",
    ],
)
def test_medical_equipment_classifier_keeps_hospital_devices(name: str) -> None:
    assert is_medical_equipment(name) is True


@pytest.mark.parametrize(
    "name",
    [
        "치과용임플란트고정체",
        "치과용진료장치및의자",
        "매일착용소프트콘택트렌즈",
        "안경렌즈",
        "체외진단용시약",
        "의료용겸자",
        "수술용가위",
        "정형외과용부목",
        "의료용밴드",
        "귀걸이형보청기",
        "라텍스콘돔",
        "수술용장갑",
        "골절합용나사",
        "혈관내카테터",
        "치과용인상재료",
        "일회용주사기",
        "수동식골수술기",
        "수동식 재사용가능 의료용 천자기",
        "비강 확장기",
        "재사용가능 의료용 봉합기",
        "방사선 방어용 칸막이",
        "이식형심장박동기",
        "혈관내혈압계",
        "비경",
        "일회용수동식인공호흡기",
        "",
        None,
    ],
)
def test_medical_equipment_classifier_excludes_consumables_dental_and_eyewear(
    name: str | None,
) -> None:
    assert is_medical_equipment(name) is False


# ---------------------------------------------------------------- SQLite 조회 & identity 조인


def _make_item_status_db(path: Path, rows: list[tuple]) -> Path:
    conn = sqlite3.connect(path)
    try:
        create_item_status_schema(conn)
        conn.executemany(
            """
            INSERT INTO mfds_item_status (
                item_key, item_number, product_name, permission_type, permit_date,
                domestic_active, cancellation_status, cancellation_date, export_only,
                last_seen_cycle
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
            """,
            rows,
        )
        conn.commit()
    finally:
        conn.close()
    return path


def _make_identity_db(path: Path, rows: list[tuple]) -> Path:
    conn = sqlite3.connect(path)
    try:
        create_identity_schema(conn)
        conn.executemany(
            """
            INSERT INTO mfds_identity (
                row_key, udi_di, product_name, product_key, classification_no, grade,
                permit_number, permit_key, permit_date, model_name, model_key, trade_name,
                registered_company, company_key, source_payload_sha256, last_seen_cycle
            ) VALUES (?, NULL, ?, ?, NULL, ?, ?, ?, NULL, ?, ?, ?, ?, ?, NULL, 1)
            """,
            rows,
        )
        conn.commit()
    finally:
        conn.close()
    return path


def _id_row(idx: int, permit: str, product: str, model: str, company: str, grade: str = "3") -> tuple:
    return (
        f"k-{idx}",
        product,
        normalize_text(product),
        grade,
        permit,
        normalize_text(permit),
        model,
        normalize_text(model),
        "",
        company,
        normalize_text(company),
    )


def test_recent_changes_filters_dates_excludes_future_and_joins_identity(tmp_path: Path) -> None:
    status_db = _make_item_status_db(
        tmp_path / "status.sqlite",
        [
            # Valid cancelled equipment (10 days ago)
            ("제허20-100호", "제허 20-100 호", "환자감시장치", "허가", "2020-01-01", 0, "3", "2026-12-16", 0),
            # Valid cancelled non-equipment (today)
            ("수신21-200호", "수신 21-200 호", "치과용임플란트고정체", "신고", "2021-01-01", 0, "1", "2026-12-26", 0),
            # Valid cancelled unmatched in identity (boundary: today - 84 days = 2026-10-03)
            ("제허18-300호", "제허 18-300 호", "인공호흡기", "허가", "2018-05-01", 0, "2", "2026-10-03", 0),
            # Excluded: future sentinel date 9999-12-31
            ("제허19-400호", "제허 19-400 호", "인공호흡기", "허가", "2019-01-01", 0, "3", "9999-12-31", 0),
            # Excluded: scheduled tomorrow
            ("제허19-401호", "제허 19-401 호", "인공호흡기", "허가", "2019-01-01", 0, "3", "2026-12-27", 0),
            # Excluded: older than 84 days (2026-10-02)
            ("제허19-402호", "제허 19-402 호", "인공호흡기", "허가", "2019-01-01", 0, "3", "2026-10-02", 0),
            # Excluded: export-only without cancellation_status
            ("제허19-403호", "제허 19-403 호", "인공호흡기", "허가", "2019-01-01", 0, None, "2026-12-20", 1),
            # Excluded from cancelled: domestic_active=1 even if cancellation_status has leftover code
            ("제허19-404호", "제허 19-404 호", "인공호흡기", "허가", "2019-01-01", 1, "3", "2026-12-20", 0),
            # Valid new permit
            ("제허26-500호", "제허 26-500 호", "범용초음파영상진단장치", "허가", "2026-12-20", 1, None, None, 0),
            # Excluded new permit: future date
            ("제허26-501호", "제허 26-501 호", "범용초음파영상진단장치", "허가", "2027-01-05", 1, None, None, 0),
        ],
    )
    identity_db = _make_identity_db(
        tmp_path / "identity.sqlite",
        [
            _id_row(1, "제허20-100호", "환자감시장치", "M40", "(주)메디아나", "3"),
            _id_row(2, "제허 20-100 호", "환자감시장치", "M50", "(주)메디아나", "3"),
            _id_row(3, "제허26-500호", "범용초음파영상진단장치", "US-900", "삼성메디슨", "2"),
        ],
    )

    snap = load_recent_changes_from_sqlite(
        status_db, identity_db, verified_cycles=1, item_count=10, today=TODAY
    )

    assert snap.status == "ok"
    assert snap.cancelled_verified is True
    assert snap.identity_linked is True
    assert [i.item_number for i in snap.cancelled] == [
        "수신 21-200 호",
        "제허 20-100 호",
        "제허 18-300 호",
    ]
    assert [i.item_number for i in snap.new_permits] == ["제허 26-500 호"]

    # Joined models & company & grade
    matched = next(i for i in snap.cancelled if i.item_number == "제허 20-100 호")
    assert matched.models == ("M40", "M50")
    assert matched.model_summary == "M40 외 1개"
    assert matched.company == "(주)메디아나"
    assert matched.grade == "3"
    assert matched.kind == KIND_CANCELLED

    # Unmatched row keeps model/company/grade blank (never invented)
    unmatched = next(i for i in snap.cancelled if i.item_number == "제허 18-300 호")
    assert unmatched.models == ()
    assert unmatched.model_summary == ""
    assert unmatched.company == ""
    assert unmatched.grade == ""

    # Equipment default filter vs show_all
    equip_only = filter_equipment(snap.cancelled, show_all=False)
    assert [i.item_number for i in equip_only] == ["제허 20-100 호", "제허 18-300 호"]
    assert len(filter_equipment(snap.cancelled, show_all=True)) == 3
    assert snap.new_permits[0].kind == KIND_NEW_PERMIT


def test_unverified_cycles_hides_cancelled_list_but_keeps_new_permits(tmp_path: Path) -> None:
    status_db = _make_item_status_db(
        tmp_path / "status.sqlite",
        [
            ("제허20-100호", "제허 20-100 호", "환자감시장치", "허가", "2020-01-01", 0, "3", "2026-12-16", 0),
            ("제허26-500호", "제허 26-500 호", "범용초음파영상진단장치", "허가", "2026-12-20", 1, None, None, 0),
        ],
    )

    snap = load_recent_changes_from_sqlite(
        status_db, None, verified_cycles=0, item_count=2, today=TODAY
    )

    assert snap.status == "ok"
    assert snap.cancelled_verified is False
    assert snap.cancelled == ()
    assert len(snap.new_permits) == 1
    assert snap.identity_linked is False


def test_load_recent_changes_distinguishes_unavailable_and_not_ingested(monkeypatch) -> None:
    def boom(_settings):
        raise RuntimeError("R2 down")

    monkeypatch.setattr(mfds_item_status_r2, "_snapshot", boom)
    unavailable = load_recent_changes(settings=Settings(), today=TODAY)
    assert unavailable.status == "unavailable"

    monkeypatch.setattr(mfds_item_status_r2, "_snapshot", lambda _s: (None, 0, 0))
    not_ingested = load_recent_changes(settings=Settings(), today=TODAY)
    assert not_ingested.status == "not_ingested"


def test_load_recent_changes_reads_both_snapshots(tmp_path: Path, monkeypatch) -> None:
    status_db = _make_item_status_db(
        tmp_path / "status.sqlite",
        [("제허26-1호", "제허 26-1 호", "인공호흡기", "허가", "2026-12-25", 1, None, None, 0)],
    )
    identity_db = _make_identity_db(
        tmp_path / "identity.sqlite",
        [_id_row(1, "제허 26-1 호", "인공호흡기", "V-100", "업체A", "3")],
    )
    monkeypatch.setattr(mfds_item_status_r2, "_snapshot", lambda _s: (status_db, 2, 1))
    monkeypatch.setattr(mfds_identity_r2, "_local_index_path", lambda _s: identity_db)

    snap = load_recent_changes(settings=Settings(), today=TODAY)
    assert snap.status == "ok"
    assert snap.new_permits[0].models == ("V-100",)
    assert snap.new_permits[0].company == "업체A"


# ---------------------------------------------------------------- 12주 버킷 집계


def test_weekly_buckets_cover_full_84_day_window_without_drops(tmp_path: Path) -> None:
    dates = [
        (TODAY - timedelta(days=offset)).isoformat()
        for offset in (0, 1, 6, 7, 14, 40, 83, 84)
    ]
    out_of_range = [
        (TODAY - timedelta(days=85)).isoformat(),
        (TODAY + timedelta(days=1)).isoformat(),
        "9999-12-31",
        "",
        None,
    ]
    buckets = weekly_buckets([*dates, *out_of_range], today=TODAY)

    assert len(buckets) == 12
    assert sum(b.count for b in buckets) == len(dates)
    assert buckets[-1].week_end == TODAY.isoformat()
    assert buckets[0].week_start == (TODAY - timedelta(days=84)).isoformat()

    status_db = _make_item_status_db(
        tmp_path / "s.sqlite",
        [
            (f"제허26-{i}호", f"제허 26-{i} 호", "인공호흡기", "허가", day, 1, None, None, 0)
            for i, day in enumerate(dates)
        ],
    )
    snap = load_recent_changes_from_sqlite(status_db, None, verified_cycles=1, today=TODAY)
    for bucket in buckets:
        assert len(filter_items_by_bucket(snap.new_permits, bucket)) == bucket.count


# ---------------------------------------------------------------- list_recent_recalls (가짜 client)


def _recall_payload(items: list[dict], *, total_count: int | None, page_no: int = 1) -> dict:
    body: dict[str, object] = {
        "pageNo": page_no,
        "numOfRows": 100,
        "items": {"item": items},
    }
    if total_count is not None:
        body["totalCount"] = total_count
    return {
        "response": {
            "header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
            "body": body,
        }
    }


class FakeRecallPortal:
    def __init__(self, pages: dict[int, dict | Exception], *, delay: float = 0.0) -> None:
        self.pages = pages
        self.delay = delay
        self.calls: list[tuple[str, str, dict]] = []

    def get_json(self, base_url: str, endpoint: str, **params):
        self.calls.append((base_url, endpoint, params))
        if self.delay:
            time.sleep(self.delay)
        page_no = int(params["pageNo"])
        result = self.pages[page_no]
        if isinstance(result, Exception):
            raise result
        return result


def test_list_recent_recalls_fetches_all_pages_without_type_name_and_sorts_by_date() -> None:
    portal = FakeRecallPortal(
        {
            1: _recall_payload(
                [
                    {"RECALL_ITEM_SEQ": "1", "TYPE_NAME": "OLD", "REPORT_SUBMIT_DATE": "20260110"},
                    {"RECALL_ITEM_SEQ": "2", "TYPE_NAME": "MID", "REPORT_SUBMIT_DATE": "20260615"},
                ],
                total_count=5,
                page_no=1,
            ),
            2: _recall_payload(
                [
                    {"RECALL_ITEM_SEQ": "3", "TYPE_NAME": "NEWEST", "REPORT_SUBMIT_DATE": "2026-12-20"},
                    {"RECALL_ITEM_SEQ": "4", "TYPE_NAME": "NONE_DATE", "REPORT_SUBMIT_DATE": ""},
                ],
                total_count=5,
                page_no=2,
            ),
            3: _recall_payload(
                [
                    {"RECALL_ITEM_SEQ": "5", "TYPE_NAME": "SECOND", "REPORT_SUBMIT_DATE": "20261101"},
                ],
                total_count=5,
                page_no=3,
            ),
        }
    )

    result = list_recent_recalls(client=portal, num_of_rows=2, max_pages=10, max_workers=4)

    assert result.status == "success"
    assert result.complete is True
    assert result.total_count == 5
    assert [r.model_name for r in result.records] == ["NEWEST", "SECOND", "MID", "OLD", "NONE_DATE"]
    assert all(
        base == MFDS_RECALL_BASE_URL
        and op == MFDS_RECALL_MODEL_OPERATION
        and "type_name" not in params
        for base, op, params in portal.calls
    )


def test_list_recent_recalls_returns_partial_when_total_count_not_fully_received() -> None:
    # 1) Capped by max_pages
    capped_portal = FakeRecallPortal(
        {
            1: _recall_payload([{"RECALL_ITEM_SEQ": "1", "REPORT_SUBMIT_DATE": "20261201"}], total_count=500),
            2: _recall_payload([{"RECALL_ITEM_SEQ": "2", "REPORT_SUBMIT_DATE": "20261202"}], total_count=500),
        }
    )
    capped = list_recent_recalls(client=capped_portal, num_of_rows=1, max_pages=2)
    assert capped.status == "partial"
    assert capped.partial is True
    assert capped.status_label == "일부만 확인"
    assert len(capped.records) == 2

    # 2) One subsequent page fails
    failing_portal = FakeRecallPortal(
        {
            1: _recall_payload(
                [{"RECALL_ITEM_SEQ": "1", "REPORT_SUBMIT_DATE": "20261201"}],
                total_count=2,
            ),
            2: PublicDataClientError("HTTP 502 serviceKey=TOPSECRET999"),
        }
    )
    failed_mid = list_recent_recalls(client=failing_portal, num_of_rows=1, max_pages=5)
    assert failed_mid.status == "partial"
    assert "TOPSECRET999" not in (failed_mid.error_message or "")

    # 3) Budget exceeded after page 1
    slow_portal = FakeRecallPortal(
        {
            1: _recall_payload([{"RECALL_ITEM_SEQ": "1", "REPORT_SUBMIT_DATE": "20261201"}], total_count=2),
            2: _recall_payload([{"RECALL_ITEM_SEQ": "2", "REPORT_SUBMIT_DATE": "20261202"}], total_count=2),
        },
        delay=0.15,
    )
    timed_out = list_recent_recalls(
        client=slow_portal, num_of_rows=1, max_pages=5, budget_seconds=0.2
    )
    assert timed_out.status == "partial"


def test_list_recent_recalls_handles_errors_authorization_empty_and_missing_key() -> None:
    unconfigured = list_recent_recalls(
        settings=Settings(
            mfds_recall_service_key=None,
            mfds_service_key=None,
            data_go_kr_market_service_key=None,
            data_go_kr_service_key=None,
            g2b_research_service_key=None,
        )
    )
    assert unconfigured.status == "not_configured"

    unauth = list_recent_recalls(
        client=FakeRecallPortal(
            {
                1: PublicDataClientError(
                    "https://apis.data.go.kr/x?serviceKey=SECRET_KEY_123 "
                    "SERVICE_KEY_IS_NOT_REGISTERED_ERROR code=30"
                )
            }
        )
    )
    assert unauth.status == "not_authorized"
    assert "SECRET_KEY_123" not in (unauth.error_message or "")
    assert "https://" not in (unauth.error_message or "")

    empty = list_recent_recalls(client=FakeRecallPortal({1: _recall_payload([], total_count=0)}))
    assert empty.status == "success_0"
    assert empty.complete is True
    assert empty.records == ()


def test_recent_recall_list_with_unknown_fields_fails_after_one_call_and_shows_the_field_names() -> None:
    row = {f"unknownFieldName{i:02d}": "secret-value" for i in range(25)}
    portal = FakeRecallPortal({1: _recall_payload([row], total_count=15215)})
    result = list_recent_recalls(client=portal)
    assert result.status == "failure" and result.records == () and len(portal.calls) == 1
    assert result.error_type == "MfdsRecallUnreadableError"
    screen = dev.recall_feed_error_html(result.status, result.error_message or "")
    assert "unknownFieldName00" in screen and "unknownFieldName19" in screen
    assert "unknownFieldName20" not in screen and "secret-value" not in screen


def test_recent_recall_list_is_partial_when_any_row_could_not_be_read() -> None:
    good, bad = {"TYPE_NAME": "M1"}, {"unknown": "value"}
    one_page = FakeRecallPortal({1: _recall_payload([good, bad], total_count=2)})
    later_page = FakeRecallPortal(
        {1: _recall_payload([good], total_count=2), 2: _recall_payload([bad], total_count=2, page_no=2)}
    )
    for portal, rows in ((one_page, 2), (later_page, 1)):
        result = list_recent_recalls(client=portal, num_of_rows=rows)
        assert result.status == "partial"
        assert [r.model_name for r in result.records] == ["M1"]


def test_slow_last_page_does_not_use_up_the_time_for_the_front_pages() -> None:
    class SlowLastPage(FakeRecallPortal):
        def get_json(self, base_url: str, endpoint: str, **params):
            if params["pageNo"] > 1:
                time.sleep(1.5 if params["pageNo"] == 5 else 0.1)
            return super().get_json(base_url, endpoint, **params)

    portal = SlowLastPage(
        {n: _recall_payload([{"TYPE_NAME": str(n)}], total_count=5, page_no=n) for n in range(1, 6)}
    )
    result = list_recent_recalls(client=portal, num_of_rows=1, max_pages=2, budget_seconds=0.8)
    assert result.status == "partial"
    assert sorted(r.model_name for r in result.records) == ["1", "2"]


@pytest.mark.parametrize(("newest_last", "expected"), [(True, ["5", "4"]), (False, ["1", "2"])])
def test_capped_recall_list_reads_from_the_newer_end(newest_last: bool, expected: list[str]) -> None:
    def _day(page: int) -> str:
        return f"202612{page if newest_last else 6 - page:02d}"

    portal = FakeRecallPortal(
        {
            n: _recall_payload([{"TYPE_NAME": str(n), "REPORT_SUBMIT_DATE": _day(n)}], total_count=5, page_no=n)
            for n in range(1, 6)
        }
    )
    result = list_recent_recalls(client=portal, num_of_rows=1, max_pages=2)
    assert result.status == "partial"
    assert [r.model_name for r in result.records] == expected


@pytest.mark.parametrize(("oldest_first", "expected"), [(True, ["5", "4"]), (False, ["1", "2"])])
def test_failed_last_page_is_retried_only_when_page_one_is_old(oldest_first: bool, expected: list[str]) -> None:
    class FlakyLastPage(FakeRecallPortal):
        def get_json(self, base_url: str, endpoint: str, **params):
            if params["pageNo"] == 5 and not any(c[2]["pageNo"] == 5 for c in self.calls):
                self.calls.append((base_url, endpoint, params))
                raise PublicDataClientError("timeout")
            return super().get_json(base_url, endpoint, **params)

    def _day(page: int) -> str:
        if oldest_first:
            return "20110101" if page == 1 else (date.today() - timedelta(days=5 - page)).strftime("%Y%m%d")
        return (date.today() - timedelta(days=page)).strftime("%Y%m%d")

    portal = FlakyLastPage(
        {
            n: _recall_payload([{"TYPE_NAME": str(n), "REPORT_SUBMIT_DATE": _day(n)}], total_count=5, page_no=n)
            for n in range(1, 6)
        }
    )
    result = list_recent_recalls(client=portal, num_of_rows=1, max_pages=2)
    assert result.status == "partial"
    assert [r.model_name for r in result.records] == expected


# ---------------------------------------------------------------- UI 헬퍼 & 안전 규칙


def test_weekly_chart_highlights_one_week_and_the_hit_area_covers_the_date_label() -> None:
    buckets = weekly_buckets([TODAY.isoformat()], today=TODAY)
    spec = dev.build_recent_weekly_chart(buckets, selected_week=buckets[-1].week_start).to_dict()
    bars, unread_box, unread_text, counts, dates, hit = spec["layer"]
    # 「확인 전」 주는 막대가 아닌 점선 빈 칸이고, 숫자 글자 층에서는 빠져 0건과 섞이지 않는다
    assert unread_box["mark"]["strokeDash"] == [4, 3] and "확인 전" in unread_box["transform"][0]["filter"]
    assert "!==" in counts["transform"][0]["filter"] and unread_text["encoding"]["text"]["field"] == "표시"

    assert bars["mark"]["size"] == 14
    assert counts["mark"]["fontSize"] >= 13 and dates["mark"]["fontSize"] >= 13
    assert bars["encoding"]["color"]["value"] == theme.MUTED
    assert bars["encoding"]["color"]["condition"]["value"] == theme.PRIMARY
    low, high = bars["encoding"]["y"]["scale"]["domain"]
    assert low < dates["encoding"]["y"]["datum"] < 0
    assert (hit["encoding"]["y"]["datum"], hit["encoding"]["y2"]["datum"]) == (low, high)
    params = [p for p in spec["params"] if p["name"] == "week_pick"]
    assert params[0]["select"]["fields"] == ["week_start"]
    assert len({str(layer["encoding"]["x"]["sort"]) for layer in (bars, counts, dates, hit)}) == 1


def test_weeks_after_the_last_source_record_are_not_shown_as_zero() -> None:
    buckets = weekly_buckets(["2026-12-10"], today=TODAY)
    spec = dev.build_recent_weekly_chart(buckets, known_until="2026-12-10").to_dict()
    rows = next(iter(spec["datasets"].values()))
    assert [row["표시"] for row in rows][-4:] == ["0", "1", "확인 전", "확인 전"]
    # 다 받은 회수 목록(known_until 없음)의 빈 주는 진짜 0건이다.
    assert not dev.week_is_unread(buckets[-1], None)


def test_week_click_toggles_and_gives_the_chart_and_table_new_keys() -> None:
    event = {"selection": {"week_pick": [{"week_start": "2026-11-01"}]}}
    assert dev.extract_selected_week(event) == "2026-11-01"
    assert dev.extract_selected_week({"selection": {"week_pick": []}}) is None
    assert dev.extract_selected_row_index({"selection": {"rows": [2]}}) == 2
    assert dev.extract_selected_row_index({"selection": {"rows": []}}) is None

    state: dict = {}
    dev.select_week(state, "2026-11-01")
    assert state[dev.RECENT_WEEK_KEY] == "2026-11-01"
    dev.select_week(state, "2026-11-01")
    assert state[dev.RECENT_WEEK_KEY] is None
    assert state[dev.RECENT_CHART_NO_KEY] == state[dev.RECENT_TABLE_NO_KEY] == 2


def test_detail_title_and_fields_are_escaped() -> None:
    assert dev.dialog_title(None, " ", "A_1 [x]") == r"A\_1 \[x\]"
    assert dev.dialog_title("") == "품목명 미확인"
    fields = dev.detail_fields_html([("업체", "<b>"), ("등급", "")])
    assert "&lt;b&gt;" in fields and "미확인" in fields


@pytest.fixture
def change_page(monkeypatch, tmp_path):
    """The real page over one 15-day-old cancellation."""

    day = (dev.kst_now().date() - timedelta(days=15)).isoformat()
    status = _make_item_status_db(
        tmp_path / "s.sqlite",
        [("k0", "제허 26-0 호", "인공호흡기", "허가", "2020-01-01", 0, "1", day, 0)],
    )
    monkeypatch.setattr(mfds_item_status_r2, "_snapshot", lambda settings: (status, 1, 1))
    monkeypatch.setattr(mfds_identity_r2, "_local_index_path", lambda settings: None)
    page = Path(__file__).resolve().parents[1] / "pages" / "4_의료기기_조회.py"
    st.cache_data.clear()
    yield AppTest.from_file(str(page), default_timeout=30)
    st.cache_data.clear()  # 다른 시험의 같은 화면에 이 자료가 남지 않게


def test_page_opens_the_row_detail_and_filling_the_form_closes_it(change_page, monkeypatch) -> None:
    app = change_page
    # 첫 번호의 표에서만 첫 줄이 눌려 있다: 번호가 바뀌면 선택이 사라지는 실제 동작과 같다.
    monkeypatch.setattr(
        dev,
        "extract_selected_row_index",
        lambda event: None if st.session_state.get(dev.RECENT_TABLE_NO_KEY) else 0,
    )
    app.run()
    assert not app.exception
    text = " ".join(str(el.value) for el in app.markdown)
    assert "제허 26-0 호" in text and "취소·취하일" in text
    assert list(app.dataframe[0].value.columns) == ["날짜", "품목", "모델", "업체"]
    next(b for b in app.button if b.label == "아래 조회칸에 넣기").click().run()
    assert not app.exception
    assert app.session_state[dev.RECENT_TABLE_NO_KEY] == 1
    assert not [b for b in app.button if b.label == "아래 조회칸에 넣기"]
    assert app.text_input(key=WIDGET_PRODUCT).value == "인공호흡기"


def test_page_says_an_unread_week_is_not_zero(change_page) -> None:
    app = change_page
    app.session_state[dev.RECENT_WEEK_KEY] = (dev.kst_now().date() - timedelta(days=6)).isoformat()
    app.run()
    assert not app.exception
    text = " ".join(str(el.value) for el in app.markdown)
    assert "이 주의 자료는 아직 들어오지 않았습니다." in text and "· 0건" not in text
    next(b for b in app.button if b.label == "전체 주 보기").click().run()
    assert app.dataframe[0].value["모델"].tolist() == ["미확인"]


def test_stage_and_apply_pending_fill_sets_existing_widget_keys() -> None:
    state: dict = {}
    dev.stage_lookup_fill(
        state,
        product_name="심장충격기",
        model_name="DFM100",
        company="필립스",
        permit_number="수허 15-1338 호",
    )
    assert dev.apply_pending_fill(state) is True
    assert state[WIDGET_PRODUCT] == "심장충격기"
    assert state[WIDGET_MODEL] == "DFM100"
    assert state[WIDGET_MANUFACTURER] == "필립스"
    assert state[WIDGET_SAFETY_PERMITS] == "수허 15-1338 호"
    # Consumed once so subsequent reruns do not overwrite user edits.
    assert dev.apply_pending_fill(state) is False


def test_filling_a_second_product_leaves_nothing_of_the_first() -> None:
    state: dict = {}
    dev.stage_lookup_fill(state, product_name="A", model_name="A1", company="가업체", permit_number="제허 26-1호")
    dev.apply_pending_fill(state)
    state["device_market_v1"] = state["device_recall_v1"] = {"params": "A1"}
    state["device_recall_v1::retry"] = True
    state[WIDGET_UDI] = "0880"
    state[MEDICAL_LOOKUP_HANDOFF_KEY] = {"token": "old"}
    dev.stage_lookup_fill(state, product_name="B", model_name="B1")
    dev.apply_pending_fill(state)
    assert {k: v for k, v in state.items() if v} == {
        WIDGET_PRODUCT: "B",
        WIDGET_MODEL: "B1",
        WIDGET_SAFETY_MODEL: "B1",
        "medical_safety_product": "B",
    }


def _recall(seq: str, name: str) -> MfdsRecallRecord:
    today = dev.kst_now().date().strftime("%Y%m%d")
    return MfdsRecallRecord(seq, f"M{seq}", None, None, name, "2", "업체", None, None, today, None, None, None, None, None)


@pytest.mark.parametrize("bad_status", ["partial", "failure"])
def test_incomplete_recall_list_is_refetched_only_on_request(change_page, monkeypatch, bad_status) -> None:
    records = (_recall("1", "인공호흡기"), _recall("2", "일회용주사기"))
    good = mfds_recall.MfdsRecentRecallsResult("success", records, total_count=2)
    bad = mfds_recall.MfdsRecentRecallsResult(
        bad_status, records[:1] if bad_status == "partial" else (), total_count=2
    )
    calls: list[int] = []

    def _list(**_kwargs):
        calls.append(1)
        return bad if len(calls) == 1 else good

    monkeypatch.setattr(mfds_recall, "list_recent_recalls", _list)
    app = change_page
    app.session_state["device_recent_mode"] = dev.RECENT_TAB_RECALL
    app.run()
    app.run()
    assert not app.exception and len(calls) == 1
    next(b for b in app.button if b.label == dev.RELOAD_BUTTON).click().run()
    assert not app.exception and len(calls) == 2
    # 안전 정보라서 처음부터 전부 보이고, 원할 때만 의료장비로 거른다.
    assert app.dataframe[0].value["모델"].tolist() == ["M1", "M2"]
    app.run()
    assert len(calls) == 2 and not [b for b in app.button if b.label == dev.RELOAD_BUTTON]
    app.toggle(key="device_recent_recall_equipment_only").set_value(True).run()
    assert app.dataframe[0].value["모델"].tolist() == ["M1"]


def test_recall_feed_notices_follow_safety_wording_rules() -> None:
    for status in ("failure", "not_authorized", "not_configured"):
        html_text = dev.recall_feed_error_html(status, "https://x?serviceKey=SECRET99")
        assert "회수·판매중지 목록을 확인하지 못했습니다" in html_text
        assert "없음" not in html_text
        assert "0건" not in html_text
        assert "SECRET99" not in html_text

    partial_html = dev.recall_feed_partial_html(100, 500)
    assert "일부만 확인" in partial_html
    assert "최근" not in partial_html

    for text in (
        dev.UNVERIFIED_CANCELLED_TEXT,
        dev.data_notes_markdown(),
        dev.recent_changes_unavailable_html(),
        dev.handoff_caption_text("신의료기술 고시"),
    ):
        assert has_banned_term(text) is None, text


def test_recent_recall_rows_format_fields_cleanly() -> None:
    record = MfdsRecallRecord(
        recall_item_seq="1",
        model_name="M-1",
        product_name=None,
        classification_no="A01",
        classification_name="환자감시장치",
        grade="3",
        manufacturer_name="업체A",
        report_state_code=None,
        report_state_name="회수중",
        report_submit_date="20261220",
        report_kind_code=None,
        report_kind_name="자발적 회수",
        reason="사유",
        pack_unit=None,
        valid_term=None,
    )
    rows = dev.recent_recall_rows([record])
    assert rows == [
        {
            "날짜": "2026-12-20",
            "품목": "환자감시장치",
            "모델": "M-1",
            "업체": "업체A",
        }
    ]
    assert dev.safe_http_url("https://emedi.mfds.go.kr/recall/MNU20265") == (
        "https://emedi.mfds.go.kr/recall/MNU20265"
    )
    assert dev.safe_http_url("javascript:alert(1)") == ""
