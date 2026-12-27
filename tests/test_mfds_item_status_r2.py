from __future__ import annotations

import ast
import importlib
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from purchase_price import config
from purchase_price.scripts import sync_mfds_item_status_index as sync_module
from purchase_price.services import mfds_api_keys, mfds_device_intelligence, mfds_recall
from purchase_price.services import mfds_item_status_r2 as r2
from purchase_price.services.mfds_item_status_index import MfdsItemStatus
from purchase_price.ui import category_market, product_identity, result_summary
from purchase_price.ui import same_item_compare as same


def _status(*, active: bool, cancelled: bool = False, export: bool | None = False) -> MfdsItemStatus:
    return MfdsItemStatus(
        item_number="제허 1 호",
        product_name="심장충격기",
        permission_type="허가",
        permit_date="2020-01-01",
        domestic_active=active,
        cancellation_status="3" if cancelled else None,
        cancellation_date=None,
        export_only=export,
    )


def test_state_names_match_the_collector() -> None:
    assert r2.ITEM_STATUS_POINTER_STATE == sync_module.POINTER_STATE
    assert r2.ITEM_STATUS_POINTER_SCHEMA == sync_module.POINTER_SCHEMA
    assert r2.ITEM_STATUS_PIPELINE_STATE == sync_module.PIPELINE_STATE


def test_labels_are_fail_closed_until_a_cycle_is_verified() -> None:
    assert r2.item_status_label(_status(active=True), cycle_verified=False) == "국내 정상(품목)"
    assert r2.item_status_label(_status(active=False, cancelled=True), cycle_verified=False) is None
    assert r2.item_status_label(_status(active=False, cancelled=True), cycle_verified=True) == "취소·취하(품목)"
    assert r2.item_status_label(_status(active=False, export=True), cycle_verified=True) == "수출용(품목)"
    assert r2.item_status_label(_status(active=False, export=None), cycle_verified=True) is None
    assert r2.item_status_label(None, cycle_verified=True) is None


def test_code_6_without_a_date_is_to_be_checked_not_cancelled() -> None:
    """MAGNETOM Vida(수인 17-4584 호): 코드 6, 취소일 없음. 취소라는 근거가 없지만 국내 정상으로도 올리지 않는다."""

    def shown(status: MfdsItemStatus) -> tuple[str, tuple[str, str], str]:
        label = r2.item_status_label(status, cycle_verified=True) or ""
        plain = result_summary.plain_status(label)
        assert category_market._status_word(label) == plain  # 같은 품목 표와 결과 화면이 같은 말을 쓴다
        states = {product_identity.permit_status(permit="x", status_label=text) for text in (label, plain)}
        assert len(states) == 1
        return label, states.pop(), plain

    vida = replace(_status(active=False), cancellation_status="6")
    assert shown(vida) == ("상태 확인 필요(품목)", ("상태 확인 필요", "warn"), "상태 확인 필요(허가 기준)")
    assert r2.item_status_label(vida, cycle_verified=False) is None

    cancelled = ("취소·취하(품목)", ("취소됨", "danger"), "취소됨(허가 기준)")
    assert shown(replace(vida, cancellation_date="2024-05-01")) == cancelled
    for code in "1235":
        assert shown(replace(vida, cancellation_status=code)) == cancelled


def test_lookup_never_raises(monkeypatch) -> None:
    r2.reset_cache_for_tests()

    def boom(_settings):
        raise RuntimeError("R2 down")

    monkeypatch.setattr(r2, "_snapshot", boom)
    assert r2.lookup_item_status_from_r2(["제허 1 호"]).status == "unavailable"


def _link(model, permit, company, count, price="1,000,000 ~ 1,200,000원"):
    return {
        "유형": "허가",
        "식약처 품목번호": permit,
        "모델": model,
        "현재 모델": "",
        "품목 책임주체": company,
        "나라장터 직접거래": count,
        "나라장터 가격범위": price if count else "직접 동일성 확인 거래 0건",
        "최근거래": "",
        "실제 조달 공급업체": "",
    }


def test_item_status_fills_unknown_rows_and_hides_definitive_inactive() -> None:
    links = [_link("A", "제허 1 호", "가", 3), _link("B", "제허 2 호", "가", 2), _link("C", "제허 3 호", "나", 1)]
    view = same.build_same_item_rows(
        links,
        None,
        item_status_labels={"제허1호": "국내 정상(품목)", "제허2호": "취소·취하(품목)"},
    )

    assert [(r["모델"], r["식약처 상태"]) for r in view.rows] == [("A", "국내 정상(품목)"), ("C", "상태 미확인")]
    assert view.hidden_inactive == 1
    assert view.status_loaded is True


def test_price_gap_note_flags_rows_three_times_apart() -> None:
    links = [
        _link("AED", "제허 1 호", "가", 5, "1,650,000 ~ 1,980,000원"),
        _link("Pro", "제허 2 호", "나", 2, "10,000,000 ~ 12,000,000원"),
    ]
    view = same.build_same_item_rows(links, None, reference_price=Decimal("11550000"))

    assert view.price_gap_count == 1
    assert "1개 모델은 검색한 모델(중앙값 11,550,000원)과 값이 3배 넘게" in same.price_gap_note(view)
    assert same.price_bounds("직접 동일성 확인 거래 0건") is None


def test_dashboard_wires_item_status_part_warning_and_note_order() -> None:
    source = Path("pages/1_대시보드.py").read_text(encoding="utf-8")

    assert "mfds_item_status_service.lookup_item_status_from_r2(" in source
    assert "item_status_labels=item_status_labels" in source
    assert '"median_price": stats.median_price,' in source  # 탭마다 부르는 두 호출이 같은 인자 묶음을 쓴다
    assert "reference_price=median_price" in source
    assert 'if "부품" in procurement_spec:' in source
    assert source.index("same_item_ui.current_model_note(summary_view)") < source.index(
        "result_summary_ui.same_item_summary_rows(summary_view.rows)"
    )
    assert source.index("same_item_ui.current_model_note(full_view)") < source.index(
        "result_summary_ui.display_rows(full_view.rows)"
    )
    assert '(same_item_ui, "ITEM_STATUS_AWARE")' in source
    assert 'id="purchase-workspace-runtime-v15"' in source


@pytest.mark.parametrize("page", ["pages/4_의료기기_시장조사.py", "pages/5_의료기기_안전_공급사.py"])
@pytest.mark.parametrize(("cancelled_on", "expected"), [("", "상태 확인 필요"), ("20240501", "취소·취하 또는 수출전용")])
def test_lookup_pages_do_not_call_code_6_cancelled(monkeypatch, page, cancelled_on, expected) -> None:
    record = mfds_device_intelligence.parse_model_record(
        {
            "MEDDEV_ITEM_NO": "수인 17-4584 호",
            "PRDLST_NM": "자기공명전산화단층촬영장치",
            "MODEL_NM": "MAGNETOM Vida",
            "TYPE_NM": "MAGNETOM Vida",
            "RTRCN_DSCTN_DIVS_CD": "6",
            "DSCTN_RTRCN_YMD": cancelled_on,
        }
    )
    record = replace(record, model_name="MAGNETOM Vida")
    settings = config.Settings(
        _env_file=None, mfds_service_key="k", mfds_recall_service_key="", g2b_service_key="", data_go_kr_service_key=""
    )
    monkeypatch.setattr(config, "get_settings", lambda: settings)
    monkeypatch.setattr(mfds_api_keys, "mfds_service_key_candidates", lambda _s: ("k",))
    monkeypatch.setattr(mfds_device_intelligence.MfdsModelInfoClient, "search_models", lambda *_a, **_k: (record,))
    monkeypatch.setattr(mfds_recall.MfdsRecallClient, "search_model", lambda *_a, **_k: ())  # no live call

    app = AppTest.from_file(str(Path(page).resolve()), default_timeout=60).run()
    app.text_input[0].input("자기공명전산화단층촬영장치")
    app.text_input[1].input("MAGNETOM Vida")
    app.button[0].click().run()

    assert not app.exception
    texts = [box.value for box in (*app.error, *app.warning) if "exact 등록은 확인됐지만" in box.value]
    assert len(texts) == 1 and expected in texts[0]
    if not cancelled_on:
        assert "취소" not in texts[0]
        if "시장조사" in page:
            assert app.dataframe[0].value.iloc[0]["등록상태"] == "상태 확인 필요"


def test_every_price_page_reload_marker_exists() -> None:
    """이름이 바뀐 표식이 남으면 가격 조사가 화면을 그릴 때마다 그 모듈을 다시 읽는다."""

    markers = next(
        ast.literal_eval(node.value)
        for node in ast.parse(Path("pages/1_대시보드.py").read_text(encoding="utf-8")).body
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "_UI_RUNTIME_MARKERS"
    )
    assert [m for m in markers if not hasattr(importlib.import_module(m[0]), m[1])] == []
