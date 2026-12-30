from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from purchase_price.services import supplier_contact as svc
from purchase_price.ui import category_market as cm_ui
from purchase_price.ui import result_board as rb
from purchase_price.ui import supplier_contact as ui


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")


def test_build_and_lookup_prioritizes_usr_info_fills_masked_from_award_and_excludes_ceo(tmp_path: Path) -> None:
    targets = tmp_path / "targets.json"
    targets.write_text(
        json.dumps(
            {
                "unique_norm_to_bizno": {
                    "한결메디칼": "1111111111",
                    "이음헬스케어": "2222222222",
                    "다온바이오": "3333333333",
                },
                "ambiguous_norm_names": ["세움메디텍"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    usr_jsonl = tmp_path / "usr.jsonl"
    _write_jsonl(
        usr_jsonl,
        [
            {
                "bizno": "1111111111",
                "status": "ok",
                "fetched_at": "2026-12-30",
                "data": {
                    "corpNm": "(주)한결메디칼",
                    "telNo": "02-1234-5678",
                    "adrs": "서울특별시 강남구 테헤란로 24",
                    "dtlAdrs": "401호",
                    "hmpgAdrs": "www.hangyeol.co.kr",
                    "ceoNm": "홍길동",
                },
            },
            {
                "bizno": "2222222222",
                "status": "ok",
                "fetched_at": "2026-12-30",
                "data": {
                    "corpNm": "이음헬스케어",
                    "telNo": "031-***-****",
                    "adrs": "경기도 성남시 분당구 판교로 48",
                    "dtlAdrs": "",
                    "hmpgAdrs": "javascript:alert(1)",
                },
            },
            {
                "bizno": "3333333333",
                "status": "ok",
                "fetched_at": "2026-12-30",
                "data": {
                    "corpNm": "다온바이오",
                    "telNo": "***-****-****",
                    "adrs": "대전광역시 유성구 대덕대로 16",
                    "dtlAdrs": "",
                    "hmpgAdrs": "",
                },
            },
        ],
    )
    award_jsonl = tmp_path / "award.jsonl"
    _write_jsonl(
        award_jsonl,
        [
            {
                "bizno": "1111111111",
                "status": "ok",
                "fetched_at": "2026-12-29",
                "data": {"bidwinnrTelNo": "02-9999-9999", "bidwinnrAdrs": "다른 주소"},
            },
            {
                "bizno": "2222222222",
                "status": "ok",
                "fetched_at": "2026-12-29",
                "data": {"bidwinnrTelNo": "031-777-8888", "bidwinnrAdrs": "낙찰 주소"},
            },
        ],
    )

    out_db = tmp_path / "supplier-contact.sqlite"
    meta = svc.build(targets, usr_jsonl, out_db, award_contacts_jsonl=award_jsonl)
    assert meta["schema"] == svc.SCHEMA
    assert meta["suppliers_ok"] == 3
    assert meta["suppliers_with_tel"] == 2
    assert meta["ambiguous_names"] == 1

    # ceoNm must never appear anywhere in the built SQLite file
    assert "홍길동".encode() not in out_db.read_bytes()

    found = svc.lookup(out_db, ["주식회사 한결메디칼", "이음헬스케어", "다온바이오", "세움메디텍", "없는업체"])
    # 1. usr_info wins over award
    c1 = found["한결메디칼"]
    assert c1.status == "ok"
    assert c1.tel == "02-1234-5678"
    assert c1.tel_source == svc.SOURCE_USR_INFO
    assert c1.address == "서울특별시 강남구 테헤란로 24 401호"
    assert c1.homepage == "https://www.hangyeol.co.kr"

    # 2. masked usr_info tel is filled from award; unsafe javascript: homepage is rejected
    c2 = found["이음헬스케어"]
    assert c2.tel == "031-777-8888"
    assert c2.tel_source == svc.SOURCE_AWARD
    assert c2.address == "경기도 성남시 분당구 판교로 48"
    assert c2.address_source == svc.SOURCE_USR_INFO
    assert c2.homepage == ""

    # 3. masked tel with no award fallback stays empty
    c3 = found["다온바이오"]
    assert c3.tel == ""
    assert c3.address == "대전광역시 유성구 대덕대로 16"

    # 4. ambiguous homonymous company has no contact guessed
    c4 = found["세움메디텍"]
    assert c4.status == "ambiguous"
    assert c4.tel == "" and c4.bizno == ""

    assert "없는업체" not in found


def test_result_board_suppliers_with_contacts_keeps_history_link_and_adds_contact_column() -> None:
    contacts = {
        "한결메디칼": svc.SupplierContact(
            norm_name="한결메디칼",
            status="ok",
            tel="02-1234-5678",
            tel_source=svc.SOURCE_USR_INFO,
            tel_fetched_at="2026-12-30",
            address="서울특별시 강남구 테헤란로 24",
            address_source=svc.SOURCE_USR_INFO,
            address_fetched_at="2026-12-30",
            homepage="https://hangyeol.co.kr",
            homepage_source=svc.SOURCE_USR_INFO,
            homepage_fetched_at="2026-12-30",
            fetched_at="2026-12-30",
        ),
        "다온바이오": svc.SupplierContact(
            norm_name="다온바이오",
            status="ok",
            tel="",
            address="대전광역시 유성구 대덕대로 16",
            address_source=svc.SOURCE_USR_INFO,
            address_fetched_at="2026-12-30",
            fetched_at="2026-12-30",
        ),
        "세움메디텍": svc.SupplierContact(norm_name="세움메디텍", status="ambiguous"),
    }
    rows = [
        {"공급업체": "(주)한결메디칼", "직접거래건수": 4, "최근거래일": "2026-12-24"},
        {"공급업체": "다온바이오", "직접거래건수": 2, "최근거래일": "2026-12-09"},
        {"공급업체": "세움메디텍", "직접거래건수": 1, "최근거래일": "2026-11-27"},
    ]
    priced = [
        SimpleNamespace(supplier="(주)한결메디칼", unit_price=Decimal("28400000")),
        SimpleNamespace(supplier="다온바이오", unit_price=Decimal("29600000")),
    ]
    html = rb.suppliers_section_html(
        rows,
        priced_trades=priced,
        url=lambda name: f"https://app/?q={name}&exact=1",
        contacts=contacts,
    )
    assert 'class="pc-who-contacts"' in html
    assert "<th>연락처</th>" in html
    assert "02-1234-5678" in html
    assert "tel:0212345678" in html
    assert "공개된 번호 없음" in html
    assert "동명 업체로 사업자번호를 특정할 수 없어" in html
    assert 'href="https://app/?q=(주)한결메디칼&amp;exact=1"' in html
    assert "납품 이력 새 탭" in html
    assert "조달청 사용자정보" in html


def test_category_market_recent_and_supplier_rows_integrate_contacts() -> None:
    trade = SimpleNamespace(
        transaction_date="2026-12-24",
        institution="서울병원",
        supplier="(주)한결메디칼",
        model_label="AX-700",
        manufacturer="제조사A",
        unit_price=Decimal("28400000"),
        quantity=Decimal("1"),
        unit="대",
        business_name="장비 구매",
        source_record_id="delivery:R26|change:00|line:1",
        raw_object_key="",
        contract_type="총액계약",
        product_title="AX-700",
    )
    market = SimpleNamespace(
        detail_codes=("4218000001",),
        detail_names=("심전도감시기",),
        period_label="최근 3년",
        period_start="2023-12-30",
        data_as_of="2026-12-30",
        trades=(SimpleNamespace(trade=trade, kind="equipment"),),
        equipment=(trade,),
        exclusions=(),
        suppliers=(SimpleNamespace(name="(주)한결메디칼", count=4, latest="2026-12-24", institutions=3, models=("AX-700",)),),
        companies=(),
        institutions=1,
        outside_period=0,
        traded_models=1,
    )
    contacts = {
        "한결메디칼": svc.SupplierContact(
            norm_name="한결메디칼",
            status="ok",
            tel="02-1234-5678",
            tel_source=svc.SOURCE_USR_INFO,
            tel_fetched_at="2026-12-30",
            address="서울특별시 강남구 테헤란로 24",
            address_source=svc.SOURCE_USR_INFO,
            address_fetched_at="2026-12-30",
            homepage="https://hangyeol.co.kr",
            fetched_at="2026-12-30",
        ),
    }

    recent = cm_ui.recent_html(market, contacts=contacts)
    assert "판매사 (주)한결메디칼 · 02-1234-5678" in recent
    assert "서울특별시 강남구 테헤란로 24" in recent

    rows = cm_ui.supplier_rows(market, contacts=contacts)
    assert rows[0]["대표전화"] == "02-1234-5678"
    assert ui.tel_summary_text(None) == "—"

    card = ui.contact_card_html("(주)한결메디칼", contacts["한결메디칼"], performance="4건 · 최근 2026-12-24")
    assert "02-1234-5678" in card and "4건 · 최근 2026-12-24" in card


def test_review_regressions_url_safety_mixed_dates_and_schema_rejection(tmp_path: Path) -> None:
    import sqlite3

    import pytest

    # 1. Malformed IPv6-like URL must not raise ValueError
    assert svc.safe_homepage("https://[invalid") == ""
    assert svc.safe_homepage("javascript:alert(1)") == ""

    # 2. Unsafe history_url scheme must be stripped from href
    c = svc.SupplierContact(
        norm_name="이음헬스케어",
        status="ok",
        tel="031-777-8888",
        tel_source=svc.SOURCE_AWARD,
        tel_fetched_at="2026-12-30",
        address="경기도 성남시 분당구 판교로 48",
        address_source=svc.SOURCE_USR_INFO,
        address_fetched_at="2026-12-29",
        homepage="",
        fetched_at="2026-12-30",
    )
    cell = ui.contact_cell_html(c, history_url="javascript:alert(1)")
    assert "javascript:" not in cell
    assert "납품 이력 새 탭" not in cell

    # 3. Mixed source dates must not misattribute award's 12-30 date to usr_info's 12-29
    assert "조달청 낙찰자료 (2026-12-30)" in cell
    assert "조달청 사용자정보 (2026-12-29)" in cell
    assert "조달청 사용자정보 (2026-12-30)" not in cell

    # 4. Wrong SQLite schema must raise ValueError
    bad_db = tmp_path / "bad.sqlite"
    with sqlite3.connect(bad_db) as con:
        con.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
        con.execute("INSERT INTO meta VALUES ('schema', 'wrong-schema-v0')")
        con.commit()
    with pytest.raises(ValueError, match="Invalid supplier contact schema"):
        svc.lookup(bad_db, ["이음헬스케어"])

    # 5. Overlap between unique_norm_to_bizno and ambiguous_norm_names must fail-closed to ambiguous
    overlap_targets = tmp_path / "overlap.json"
    overlap_targets.write_text(
        json.dumps(
            {
                "unique_norm_to_bizno": {"중복업체": "1111111111"},
                "ambiguous_norm_names": ["중복업체"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    usr_jsonl = tmp_path / "overlap_usr.jsonl"
    _write_jsonl(
        usr_jsonl,
        [{"bizno": "1111111111", "status": "ok", "fetched_at": "2026-12-30", "data": {"telNo": "02-1111-2222"}}],
    )
    overlap_db = tmp_path / "overlap.sqlite"
    svc.build(overlap_targets, usr_jsonl, overlap_db)
    got = svc.lookup(overlap_db, ["중복업체"])["중복업체"]
    assert got.status == "ambiguous"
    assert got.tel == "" and got.bizno == ""


