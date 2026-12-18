"""makers.csv 를 만드는 스크립트 시험. 가짜 클라이언트만 쓴다(네트워크·서비스키 없음)."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from purchase_price.clients.data_go_kr import PublicDataClientError
from purchase_price.scripts import build_medtech_makers as b
from purchase_price.services import medtech
from purchase_price.ui import medtech_notices_view as nv

ROOT = Path(__file__).resolve().parents[1]


def _page(*items: dict) -> dict:
    return {"response": {"header": {"resultCode": "00"}, "body": {"items": list(items), "totalCount": len(items)}}}


class FakeClient:
    """PERMIT_NO / FOML_INFO 요청을 받아 준비된 줄을 돌려준다. 서버 거르기가 틀려도(엉뚱한 줄이 섞여도) 시험할 수 있다."""

    def __init__(self, by_permit=None, by_model=None, fail=None):
        self.by_permit, self.by_model, self.fail = by_permit or {}, by_model or {}, fail
        self.calls: list[dict] = []

    def get_json(self, base_url, endpoint, **params):
        self.calls.append(dict(params))
        if self.fail:
            raise self.fail
        if "PERMIT_NO" in params:
            return _page(*self.by_permit.get(params["PERMIT_NO"], []))
        return _page(*self.by_model.get(params.get("FOML_INFO"), []))


def _item(permit, company, product, **extra):
    return {"PERMIT_NO": permit, "MNFT_IPRT_ENTP_NM": company, "PRDT_NM_INFO": product, "PRDLST_NM": "품목명은 제품명이 아님", **extra}


def test_permit_is_sent_in_the_form_the_server_stores_and_matched_without_spaces():
    assert b.request_permit("제허 21-709호") == "제허 21-709 호"
    assert b.request_permit("체외 제허 19-5호") == "체외 제허 19-5 호"
    assert b.request_permit("D 제허 25-9호") == "D 제허 25-9 호"
    assert b.permit_key("제허 21-709 호") == b.permit_key("제허 21-709호") == nv.permit_key("제허 21-709호")


def test_lookup_uses_company_and_trade_name_never_the_item_class_name():
    client = FakeClient({"제허 21-709 호": [_item("제허 21-709 호", "주식회사 뷰노", "VUNO Med-DeepCARS"), _item("제허 21-709 호", "주식회사 뷰노", "VUNO Med-DeepCARS")]})
    row = b.lookup_permit(client, "제허 21-709호", "", "2026-12-18")
    assert (row.company, row.product_name, row.reason) == ("주식회사 뷰노", "VUNO Med-DeepCARS", "")
    assert row.source == b.SOURCE and row.checked_on == "2026-12-18"
    assert "품목명" not in row.product_name
    assert client.calls == [{"pageNo": 1, "numOfRows": b.PAGE_ROWS, "PERMIT_NO": "제허 21-709 호"}]


def test_a_row_for_another_permit_is_never_taken_even_if_the_server_returns_it():
    client = FakeClient({"제허 1-1 호": [_item("제허 1-10 호", "다른 업체", "다른 제품"), _item("D 제허 1-1 호", "또 다른 업체", "또 다른 제품")]})
    row = b.lookup_permit(client, "제허 1-1호", "", "2026-12-18")
    assert (row.company, row.product_name) == ("", "") and "없음" in row.reason


def test_model_name_is_the_fallback_but_the_permit_must_still_match():
    client = FakeClient(
        by_model={"MODEL-1": [_item("제허 5-5 호", "맞는 업체", "맞는 제품"), _item("제허 6-6 호", "남의 업체", "남의 제품")]}
    )
    row = b.lookup_permit(client, "제허 5-5호", "MODEL-1", "2026-12-18")
    assert (row.company, row.product_name) == ("맞는 업체", "맞는 제품")
    assert [sorted(call) for call in client.calls] == [["PERMIT_NO", "numOfRows", "pageNo"], ["FOML_INFO", "numOfRows", "pageNo"]]
    assert b.lookup_permit(FakeClient(), "제허 5-5호", "", "2026-12-18").company == ""  # 모델명이 없으면 두 번째 요청이 없다


def test_missing_and_partial_rows_say_why_and_stay_blank():
    none = b.lookup_permit(FakeClient(), "D 제허 25-9호", "", "2026-12-18")
    assert none.company == "" and "D 또는 체외" in none.reason
    no_product = b.lookup_permit(FakeClient({"제허 1-1 호": [_item("제허 1-1 호", "업체", None)]}), "제허 1-1호", "", "2026-12-18")
    assert (no_product.company, no_product.product_name) == ("업체", "") and "제품명이 비어" in no_product.reason
    lines = b.summary_lines([none, no_product])
    assert lines[0] == "채운 허가번호 1 / 전체 2, 못 채운 것 1" and any("D 제허 25-9호" in line for line in lines)


def test_consecutive_errors_stop_the_run_and_leave_makers_csv_alone(tmp_path):
    (tmp_path / "notices.json").write_text(_notices_json(["제허 1-1호", "제허 2-2호", "제허 3-3호", "제허 4-4호"]), encoding="utf-8")
    (tmp_path / "makers.csv").write_text("OLD", encoding="utf-8")
    client = FakeClient(fail=PublicDataClientError("boom"))
    with pytest.raises(b.LookupStopped):
        b.run(tmp_path, client, "2026-12-18", sleep=lambda _s: None)
    assert (tmp_path / "makers.csv").read_text(encoding="utf-8") == "OLD"
    assert len(client.calls) == b.MAX_CONSECUTIVE_ERRORS  # 계속 틀리면 더 두드리지 않는다


def test_one_error_between_good_rows_is_recorded_and_the_run_goes_on():
    class Flaky(FakeClient):
        def get_json(self, base_url, endpoint, **params):
            if params.get("PERMIT_NO") == "제허 2-2 호":
                raise PublicDataClientError("once")
            return super().get_json(base_url, endpoint, **params)

    client = Flaky({"제허 1-1 호": [_item("제허 1-1 호", "A", "a")], "제허 3-3 호": [_item("제허 3-3 호", "C", "c")]})
    rows = b.build_rows(client, [("제허 1-1호", ""), ("제허 2-2호", ""), ("제허 3-3호", "")], "2026-12-18", sleep=lambda _s: None)
    assert [r.company for r in rows] == ["A", "", "C"] and "조회 오류" in rows[1].reason


def test_requests_are_paced_one_per_permit_in_order():
    pauses: list[float] = []
    client = FakeClient()
    b.build_rows(client, [("제허 1-1호", ""), ("제허 2-2호", ""), ("제허 3-3호", "")], "2026-12-18", sleep=pauses.append)
    assert [c["PERMIT_NO"] for c in client.calls] == ["제허 1-1 호", "제허 2-2 호", "제허 3-3 호"]
    assert pauses == [b.REQUEST_PAUSE_SECONDS] * 2


def _notices_json(permits: list[str], models: dict[str, str] | None = None) -> str:
    products = [
        {"raw_text": f"x({p})", "model_name": (models or {}).get(p, ""), "permit_number": p} for p in permits
    ]
    item = {
        "tech_id": "defer-1", "track": "deferred", "number": 1, "title": "t", "purpose": "", "target": "", "method": "",
        "start": "2026-01-01", "end": "2028-12-31", "institution": "", "remarks": "", "products": products,
    }
    return json.dumps({"notices": [{"track": "deferred", "items": [item, {**item, "tech_id": "defer-2"}]}]}, ensure_ascii=False)


def test_permits_are_collected_once_in_order_with_their_model_names(tmp_path):
    path = tmp_path / "notices.json"
    path.write_text(_notices_json(["제허 1-1호", "제허 2-2호"], {"제허 2-2호": "M2"}), encoding="utf-8")
    assert b.permits_from_notices(path) == (("제허 1-1호", ""), ("제허 2-2호", "M2"))


def test_run_writes_the_csv_the_ui_can_load(tmp_path):
    (tmp_path / "notices.json").write_text(_notices_json(["제허 1-1호", "D 제허 2-2호"]), encoding="utf-8")
    client = FakeClient({"제허 1-1 호": [_item("제허 1-1 호", "주식회사 가", "나")]})
    rows = b.run(tmp_path, client, "2026-12-18", sleep=lambda _s: None)
    assert [r.permit_number for r in rows] == ["제허 1-1호", "D 제허 2-2호"]
    text = (tmp_path / "makers.csv").read_text(encoding="utf-8")
    assert text.splitlines()[0] == "permit_number,company,product_name,source,checked_on"
    loaded = nv.load_makers(tmp_path)
    assert loaded[nv.permit_key("제허 1-1호")].company == "주식회사 가"
    assert loaded[nv.permit_key("D 제허 2-2호")].company == ""  # 못 채운 줄은 빈 칸으로 남는다


def test_main_without_a_service_key_stops_without_writing(monkeypatch, tmp_path, capsys):
    import purchase_price.services.mfds_api_keys as keys

    monkeypatch.setattr(keys, "build_mfds_json_client", lambda *a, **k: None)
    (tmp_path / "notices.json").write_text(_notices_json(["제허 1-1호"]), encoding="utf-8")
    assert b.main(["--data-dir", str(tmp_path)]) == 2
    assert not (tmp_path / "makers.csv").exists()
    assert "서비스키" in capsys.readouterr().err


def test_committed_makers_csv_covers_every_permit_in_the_real_notices():
    data_dir = medtech.DEFAULT_DATA_DIR
    permits = [p for p, _ in b.permits_from_notices(data_dir / "notices.json")]
    with (data_dir / "makers.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert list(rows[0]) == b.HEADER
    assert [r["permit_number"] for r in rows] == permits and len(permits) == len(set(nv.permit_key(p) for p in permits))
    assert all(r["checked_on"] for r in rows)
    filled = [r for r in rows if r["company"]]
    assert all(r["source"] == b.SOURCE for r in filled) and not [r for r in rows if not r["company"] and r["source"]]
    # 채운 수 / 못 채운 수(2026-12-18 조회). 자료를 다시 만들면 이 숫자를 새 결과로 고친다.
    assert (len(filled), len(rows) - len(filled)) == (53, 20)
    secrets = [v for v in ("DATA_GO_KR", "serviceKey", "ServiceKey") if v in (data_dir / "makers.csv").read_text(encoding="utf-8")]
    assert not secrets  # 키 흔적이 없다


# ---------------------------------------------------------------- Run 5: 오류 때 옛 줄 유지, 임시 파일 후 교체


OLD_CSV = (
    "permit_number,company,product_name,source,checked_on\n"
    "제허 1-1호,옛 업체 가,옛 제품 가,옛 출처,2026-11-01\n"
    "제허 2-2호,,,,2026-11-01\n"
    "제허 3-3호,옛 업체 다,옛 제품 다,옛 출처,2026-11-01\n"
)


def _flaky(*bad: str, **by_permit):
    """bad 에 든 허가번호(식약처 모양)만 한 번 오류를 낸다."""

    class Flaky(FakeClient):
        def get_json(self, base_url, endpoint, **params):
            if params.get("PERMIT_NO") in bad:
                raise PublicDataClientError("once")
            return super().get_json(base_url, endpoint, **params)

    return Flaky(by_permit)


def test_a_lookup_error_keeps_the_previously_filled_row_while_not_found_and_success_follow_the_new_answer(tmp_path):
    (tmp_path / "notices.json").write_text(_notices_json(["제허 1-1호", "제허 2-2호", "제허 3-3호"]), encoding="utf-8")
    (tmp_path / "makers.csv").write_text(OLD_CSV, encoding="utf-8")
    client = _flaky("제허 1-1 호", **{"제허 3-3 호": [_item("제허 3-3 호", "새 업체 다", "새 제품 다")]})
    rows = b.run(tmp_path, client, "2026-12-19", sleep=lambda _s: None)
    kept, blank, fresh = rows
    assert (kept.company, kept.product_name, kept.source, kept.checked_on) == ("옛 업체 가", "옛 제품 가", "옛 출처", "2026-11-01")
    assert "조회 오류" in kept.reason and "그대로" in kept.reason  # 출력에는 남긴다
    assert (blank.company, blank.checked_on) == ("", "2026-12-19")  # 옛 줄도 비어 있었으면 빈 칸(새 조회일)
    assert (fresh.company, fresh.checked_on) == ("새 업체 다", "2026-12-19")  # 성공은 새 값
    loaded = nv.load_makers(tmp_path)
    assert loaded[nv.permit_key("제허 1-1호")] == nv.Maker("옛 업체 가", "옛 제품 가", "옛 출처", "2026-11-01")
    assert any("제허 1-1호" in line and "조회 오류" in line for line in b.summary_lines(rows))


def test_not_found_is_an_answer_so_it_clears_the_old_row_but_an_error_does_not(tmp_path):
    (tmp_path / "notices.json").write_text(_notices_json(["제허 1-1호", "제허 3-3호"]), encoding="utf-8")
    (tmp_path / "makers.csv").write_text(OLD_CSV, encoding="utf-8")
    rows = b.run(tmp_path, _flaky("제허 3-3 호"), "2026-12-19", sleep=lambda _s: None)  # 1-1 은 서버가 「없음」, 3-3 은 오류
    assert rows[0].company == "" and "없음" in rows[0].reason
    assert rows[1].company == "옛 업체 다"


def test_an_error_without_any_old_row_stays_blank_as_before(tmp_path):
    (tmp_path / "notices.json").write_text(_notices_json(["제허 1-1호"]), encoding="utf-8")
    rows = b.run(tmp_path, _flaky("제허 1-1 호"), "2026-12-19", sleep=lambda _s: None)
    assert (rows[0].company, rows[0].source) == ("", "") and "조회 오류" in rows[0].reason


def test_existing_makers_are_read_leniently_and_a_broken_file_is_just_empty(tmp_path):
    path = tmp_path / "makers.csv"
    assert b.load_existing_makers(path) == {}  # 없음
    path.write_text(OLD_CSV, encoding="utf-8")
    old = b.load_existing_makers(path)
    assert list(old) == [b.permit_key("제허 1-1호"), b.permit_key("제허 3-3호")]  # 채워진 줄만
    for text in ("OLD", "permit_number,company\n제허 1-1호,x\n", "", "permit_number,company,product_name,source,checked_on\n제허 1-1호\n"):
        path.write_text(text, encoding="utf-8")
        assert b.load_existing_makers(path) == {}, text
    path.write_bytes(b"\xff\xfe\x00bad")
    assert b.load_existing_makers(path) == {}
    path.write_text("permit_number,company,product_name,source,checked_on\n제허 1-1호,업체\n", encoding="utf-8")
    assert b.load_existing_makers(path) == {}  # 열이 모자란 줄은 믿지 않는다


def test_a_damaged_old_makers_file_does_not_stop_a_new_run(tmp_path):
    (tmp_path / "notices.json").write_text(_notices_json(["제허 1-1호"]), encoding="utf-8")
    (tmp_path / "makers.csv").write_text("OLD", encoding="utf-8")
    rows = b.run(tmp_path, FakeClient({"제허 1-1 호": [_item("제허 1-1 호", "업체", "제품")]}), "2026-12-19", sleep=lambda _s: None)
    assert rows[0].company == "업체" and nv.load_makers(tmp_path)[nv.permit_key("제허 1-1호")].company == "업체"


def test_makers_csv_is_replaced_through_a_temp_file_in_the_same_folder(monkeypatch, tmp_path):
    path = tmp_path / "makers.csv"
    path.write_text("OLD", encoding="utf-8")
    seen = {}
    real_replace = b.os.replace

    def spy(src, dst):
        seen["src"], seen["dst"], seen["old_still_there"] = Path(src), Path(dst), path.read_text(encoding="utf-8") == "OLD"
        return real_replace(src, dst)

    monkeypatch.setattr(b.os, "replace", spy)
    b.write_makers(path, [b.MakerRow("제허 1-1호", "업체", "제품", b.SOURCE, "2026-12-19")])
    assert seen["old_still_there"] and seen["src"].parent == seen["dst"].parent == tmp_path and seen["src"] != seen["dst"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["makers.csv"]  # 임시 파일이 남지 않는다
    assert path.read_text(encoding="utf-8").splitlines()[1].startswith("제허 1-1호,업체,제품")


def test_a_failure_while_writing_leaves_the_old_file_and_no_temp_file(monkeypatch, tmp_path):
    path = tmp_path / "makers.csv"
    path.write_text("OLD", encoding="utf-8")

    def broken_rows():
        yield b.MakerRow("제허 1-1호", "업체", "제품", b.SOURCE, "2026-12-19")
        raise OSError("disk full")

    with pytest.raises(OSError):
        b.write_makers(path, broken_rows())
    assert path.read_text(encoding="utf-8") == "OLD" and sorted(p.name for p in tmp_path.iterdir()) == ["makers.csv"]
    monkeypatch.setattr(b.os, "replace", lambda *a: (_ for _ in ()).throw(PermissionError("locked")))
    with pytest.raises(PermissionError):
        b.write_makers(path, [])
    assert path.read_text(encoding="utf-8") == "OLD" and sorted(p.name for p in tmp_path.iterdir()) == ["makers.csv"]


def test_a_row_with_only_a_product_name_is_kept_and_an_error_keeps_every_field(tmp_path):
    (tmp_path / "notices.json").write_text(_notices_json(["제허 1-1호"]), encoding="utf-8")
    (tmp_path / "makers.csv").write_text(
        "permit_number,company,product_name,source,checked_on\n제허 1-1호,,옛 제품만,옛 출처,2026-11-01\n", encoding="utf-8"
    )
    assert list(b.load_existing_makers(tmp_path / "makers.csv")) == [b.permit_key("제허 1-1호")]
    rows = b.run(tmp_path, _flaky("제허 1-1 호"), "2026-12-19", sleep=lambda _s: None)
    assert (rows[0].company, rows[0].product_name, rows[0].source, rows[0].checked_on) == ("", "옛 제품만", "옛 출처", "2026-11-01")
    assert nv.load_makers(tmp_path)[nv.permit_key("제허 1-1호")] == nv.Maker("", "옛 제품만", "옛 출처", "2026-11-01")


def test_a_csv_syntax_error_in_the_old_file_is_just_empty_not_a_half_read(tmp_path):
    path = tmp_path / "makers.csv"
    header = "permit_number,company,product_name,source,checked_on\n"
    path.write_text(header + '제허 1-1호,"업체"x,제품,출처,2026-11-01\n', encoding="utf-8")  # 닫는 따옴표 뒤에 글자
    assert b.load_existing_makers(path) == {}
