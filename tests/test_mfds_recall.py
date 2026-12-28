from __future__ import annotations

from purchase_price.clients.data_go_kr import PublicDataClientError
from purchase_price.config import Settings
from purchase_price.services import mfds_recall as module
from purchase_price.services.mfds_recall import (
    MFDS_RECALL_BASE_URL,
    MFDS_RECALL_MODEL_OPERATION,
    MFDS_RECALL_PRODUCT_OPERATION,
    MfdsRecallClient,
    lookup_mfds_recall,
    parse_model_recall_record,
)


class FakePortal:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[tuple[str, str, dict[str, object]]] = []

    def get_json(self, base_url: str, endpoint: str, **params):
        self.calls.append((base_url, endpoint, params))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def _payload(items):
    return {
        "response": {
            "header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
            "body": {
                "pageNo": 1,
                "numOfRows": 100,
                "totalCount": len(items),
                "items": {"item": items},
            },
        }
    }


def test_parse_model_recall_record_uses_service04_fields() -> None:
    record = parse_model_recall_record(
        {
            "RECALL_ITEM_SEQ": "R-1",
            "TYPE_NAME": "DFM100",
            "MEA_CLASS_NO": "A12345.01",
            "MEA_CLASS_NAME": "심장충격기",
            "GRADE": "3",
            "MANUF_NAME": "Example Medical",
            "REPORT_STATE_CODE": "20",
            "REPORT_STATE_NAME": "회수중",
            "REPORT_SUBMIT_DATE": "20260920",
            "REPORT_KIND_CODE": "01",
            "REPORT_KIND_NAME": "회수",
            "RTRVL_RESN_CN": "품질 이상",
            "PACK_UNIT": "1 EA",
            "VALID_TERM": "36개월",
        }
    )

    assert record.recall_item_seq == "R-1"
    assert record.model_name == "DFM100"
    assert record.classification_no == "A12345.01"
    assert record.manufacturer_name == "Example Medical"
    assert record.report_state_name == "회수중"
    assert record.report_kind_name == "회수"
    assert record.reason == "품질 이상"


def test_model_lookup_uses_current_service04_contract_and_exact_filter() -> None:
    portal = FakePortal(
        [
            _payload(
                [
                    {"RECALL_ITEM_SEQ": "1", "TYPE_NAME": "DFM100"},
                    {"RECALL_ITEM_SEQ": "2", "TYPE_NAME": "DFM100 Plus"},
                ]
            )
        ]
    )
    client = MfdsRecallClient("test-key", client=portal)

    records = client.search_model("DFM100")

    assert [item.recall_item_seq for item in records] == ["1"]
    assert portal.calls == [
        (
            MFDS_RECALL_BASE_URL,
            MFDS_RECALL_MODEL_OPERATION,
            {"type_name": "DFM100", "pageNo": 1, "numOfRows": 100},
        )
    ]


def test_product_lookup_uses_current_service04_contract_and_exact_filter() -> None:
    portal = FakePortal(
        [
            _payload(
                [
                    {"RECALL_ITEM_SEQ": "1", "ITEM_NAME": "심장충격기"},
                    {"RECALL_ITEM_SEQ": "2", "ITEM_NAME": "심장충격기용전극"},
                ]
            )
        ]
    )
    client = MfdsRecallClient("test-key", client=portal)

    records = client.search_product("심장충격기")

    assert [item.recall_item_seq for item in records] == ["1"]
    assert portal.calls == [
        (
            MFDS_RECALL_BASE_URL,
            MFDS_RECALL_PRODUCT_OPERATION,
            {"item_name": "심장충격기", "pageNo": 1, "numOfRows": 100},
        )
    ]


def test_lookup_without_service_key_is_not_configured() -> None:
    result = lookup_mfds_recall(
        model_name="DFM100",
        settings=Settings(
            mfds_recall_service_key=None,
            mfds_service_key=None,
            data_go_kr_market_service_key=None,
            data_go_kr_service_key=None,
        ),
    )

    assert result.status == "not_configured"
    assert result.checked_at is None


def test_service_key_not_registered_is_not_authorized_not_zero() -> None:
    class UnauthorizedClient:
        def search_model(self, model_name: str):
            raise PublicDataClientError(
                "Public Data Portal request failed: HTTP 403 "
                "error=SERVICE_KEY_IS_NOT_REGISTERED_ERROR code=30"
            )

    result = lookup_mfds_recall(
        model_name="DFM100",
        client=UnauthorizedClient(),  # type: ignore[arg-type]
    )

    assert result.status == "not_authorized"
    assert result.records == ()
    assert result.checked_at
    assert "code=30" in (result.error_message or "")


def test_generic_api_failure_is_failure_not_zero() -> None:
    class BrokenClient:
        def search_model(self, model_name: str):
            raise PublicDataClientError("synthetic failure")

    result = lookup_mfds_recall(
        model_name="DFM100",
        client=BrokenClient(),  # type: ignore[arg-type]
    )

    assert result.status == "failure"
    assert result.records == ()
    assert result.checked_at


def test_successful_empty_query_is_success_zero() -> None:
    class EmptyClient:
        def search_model(self, model_name: str):
            return ()

    result = lookup_mfds_recall(
        model_name="DFM100",
        client=EmptyClient(),  # type: ignore[arg-type]
    )

    assert result.status == "success_0"
    assert result.checked_at


def test_lookup_accepts_legacy_settings_without_new_recall_fields(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class LegacySettings:
        def __init__(self) -> None:
            self.mfds_service_key = "legacy-mfds-key"
            self.data_go_kr_market_service_key = None
            self.data_go_kr_service_key = None
            self.mfds_request_timeout_seconds = 7.0
            self.mfds_max_retries = 1

    class FakeRecallClient:
        def __init__(
            self,
            service_key: str,
            *,
            base_url: str,
            timeout_seconds: float,
            max_retries: int,
        ) -> None:
            captured.update(
                service_key=service_key,
                base_url=base_url,
                timeout_seconds=timeout_seconds,
                max_retries=max_retries,
            )

        def search_model(self, model_name: str):
            return ()

    monkeypatch.setattr(module, "MfdsRecallClient", FakeRecallClient)

    result = module.lookup_mfds_recall(
        model_name="DFM100",
        settings=LegacySettings(),  # type: ignore[arg-type]
    )

    assert result.status == "success_0"
    assert captured["service_key"] == "legacy-mfds-key"
    assert captured["base_url"] == MFDS_RECALL_BASE_URL
    assert captured["timeout_seconds"] == 7.0
    assert captured["max_retries"] == 1


def test_lookup_does_not_require_settings_dunder_dict(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class HotReloadSettings:
        mfds_service_key = "legacy-mfds-key"
        data_go_kr_market_service_key = None
        data_go_kr_service_key = None
        mfds_request_timeout_seconds = 9.0
        mfds_max_retries = 2

        def __getattribute__(self, name: str):
            if name == "__dict__":
                raise AttributeError("simulated pydantic hot-reload object")
            return object.__getattribute__(self, name)

    class FakeRecallClient:
        def __init__(
            self,
            service_key: str,
            *,
            base_url: str,
            timeout_seconds: float,
            max_retries: int,
        ) -> None:
            captured.update(
                service_key=service_key,
                base_url=base_url,
                timeout_seconds=timeout_seconds,
                max_retries=max_retries,
            )

        def search_model(self, model_name: str):
            return ()

    monkeypatch.setattr(module, "MfdsRecallClient", FakeRecallClient)

    result = module.lookup_mfds_recall(
        model_name="DFM100",
        settings=HotReloadSettings(),  # type: ignore[arg-type]
    )

    assert result.status == "success_0"
    assert captured["service_key"] == "legacy-mfds-key"
    assert captured["base_url"] == MFDS_RECALL_BASE_URL
    assert captured["timeout_seconds"] == 9.0
    assert captured["max_retries"] == 2


def test_search_time_budget_turns_a_slow_recall_api_into_a_failure() -> None:
    import time

    from purchase_price.services.mfds_recall import TIMEOUT_ERROR_TYPE, lookup_mfds_recall_within

    class SlowClient:
        def search_model(self, model_name, **_kwargs):
            time.sleep(1.0)
            return ()

    started = time.monotonic()
    result = lookup_mfds_recall_within(model_name="DFM100", budget_seconds=0.2, client=SlowClient())
    assert time.monotonic() - started < 0.8
    assert result.status == "failure"
    assert result.error_type == TIMEOUT_ERROR_TYPE
    assert result.query == "DFM100"
    assert not result.checked
    assert result.late.result(timeout=5).status == "success_0"  # the late answer is kept, not discarded


def test_search_time_budget_keeps_a_fast_answer() -> None:
    from purchase_price.services.mfds_recall import lookup_mfds_recall_within

    class FastClient:
        def search_model(self, model_name, **_kwargs):
            return ()

    result = lookup_mfds_recall_within(model_name="DFM100", budget_seconds=5, client=FastClient())
    assert result.status == "success_0"


def _lookup(payload, **query):
    return lookup_mfds_recall(client=MfdsRecallClient("k", client=FakePortal([payload])), **query)


def test_rows_wrapped_in_item_are_read() -> None:
    result = _lookup(_payload([{"item": {"RECALL_ITEM_SEQ": "1", "TYPE_NAME": "DFM100"}}]), model_name="DFM100")
    assert result.status == "success"


def test_unreadable_rows_are_a_failure_with_field_names_only_not_zero() -> None:
    row = {f"field{i}": f"value{i}" for i in range(25)}
    for query in ({"model_name": "DFM100"}, {"product_name": "심장충격기"}):
        result = _lookup(_payload([row]), **query)
        assert result.status == "failure"
        assert result.error_type == "MfdsRecallUnreadableError"
        assert "field0, field1" in result.error_message and "field19" in result.error_message
        assert "field20" not in result.error_message and "value" not in result.error_message


def test_rows_without_the_searched_name_field_are_not_zero() -> None:
    row = {"RECALL_ITEM_SEQ": "1", "REPORT_SUBMIT_DATE": "20261201"}
    assert _lookup(_payload([row]), model_name="DFM100").status == "failure"
    assert _lookup(_payload([row]), product_name="심장충격기").status == "failure"


def test_a_row_without_a_readable_name_blocks_zero_but_never_hides_a_match() -> None:
    for field, query in (("TYPE_NAME", "model_name"), ("ITEM_NAME", "product_name")):
        unread = {"unknown": "value"}
        result = _lookup(_payload([{field: "OTHER"}, unread]), **{query: "TARGET"})
        assert result.status == "failure" and result.error_type == "MfdsRecallUnreadableError"
        assert "받은 항목: unknown" in result.error_message
        assert _lookup(_payload([{field: "TARGET"}, unread]), **{query: "TARGET"}).status == "success"
        assert _lookup(_payload([{field: "OTHER"}]), **{query: "TARGET"}).status == "success_0"


def test_page_cap_without_a_match_is_a_failure_not_zero() -> None:
    for field, query in (("TYPE_NAME", "model_name"), ("ITEM_NAME", "product_name")):
        for last_name, status in (("OTHER", "failure"), ("TARGET", "success")):
            pages = [_payload([{field: "OTHER"}] * 100) for _ in range(2)]
            pages.append(_payload([{field: "OTHER"}] * 99 + [{field: last_name}]))
            for page in pages:
                page["response"]["body"]["totalCount"] = 1234
            portal = FakePortal(pages)
            result = lookup_mfds_recall(client=MfdsRecallClient("k", client=portal), **{query: "TARGET"})
            assert result.status == status and len(portal.calls) == 3
            if status == "failure":
                assert "전체 1,234건 중 300건만 확인해" in result.error_message


def test_missing_rows_are_zero_only_when_the_service_says_zero() -> None:
    assert _lookup(_payload([]), model_name="DFM100").status == "success_0"
    counted = _payload([])
    counted["response"]["body"]["totalCount"] = 3
    assert _lookup(counted, model_name="DFM100").status == "failure"
    assert _lookup({"unexpected": {}}, model_name="DFM100").status == "failure"


def test_live_shaped_answer_is_found_with_a_readable_date() -> None:
    """2026-12-26 시험 서버: 줄이 item 으로 한 번 더 싸이고 보고일이 14자리라 회수가 0건으로 보였다."""

    class Live:
        def get_json(self, *_args, **_kwargs):
            row = {"TYPE_NAME": "MAGNETOM Vida", "REPORT_SUBMIT_DATE": "20261224121949"}
            return {"body": {"items": [{"item": row}], "totalCount": 1}}

    result = lookup_mfds_recall(model_name="MAGNETOM Vida", client=MfdsRecallClient("k", client=Live()))

    assert result.status == "success"
    assert result.records[0].report_submit_date == "2026-12-24"
