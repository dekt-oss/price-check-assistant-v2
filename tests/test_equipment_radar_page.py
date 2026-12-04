from datetime import date

from purchase_price.ui import equipment_radar as view


def _row(**kw):
    base = {"kind": "bid", "category": "equipment", "institution": "서울대학교병원", "posted": "2026-12-01",
            "title": "[의료기기] VENTILATOR 1SET", "detail_name": "인공호흡기", "budget": None, "estimate": 50_000_000,
            "award_amount": None, "winner": None, "deadline": "2026-12-10", "spec_urls": '["https://www.g2b.go.kr/a"]'}
    return {**base, **kw}


def test_default_filter_shows_equipment_only_and_respects_period_and_text() -> None:
    rows = [_row(), _row(category="supply", title="의약품 단가계약"), _row(posted="2026-01-01"), _row(title="초음파 1대")]
    shown = view.filter_rows(rows, categories=["equipment"], kinds=list(view.KIND_LABELS), since=date(2026, 11, 1))
    assert len(shown) == 2
    assert view.filter_rows(rows, categories=["equipment"], kinds=["bid"], text="초음파") == [rows[3]]


def test_table_labels_amount_kind_and_spec_link() -> None:
    row = view.table_rows([_row()])[0]
    assert row["금액"] == "추정가격 50,000,000원" and row["단계"] == "입찰공고" and row["규격서"] == "https://www.g2b.go.kr/a"
    assert view.table_rows([_row(estimate=None, spec_urls="[]")])[0]["금액"] == "금액 미기재"
    assert view.table_rows([_row(award_amount=40_000_000, winner="A")])[0]["금액"] == "낙찰총액 40,000,000원"


def test_closing_soon_lists_prespecs_within_a_week() -> None:
    rows = [_row(kind="prespec", deadline="2026-12-06"), _row(kind="prespec", deadline="2026-12-30"), _row(deadline="2026-12-05")]
    assert [r["deadline"] for r in view.closing_soon(rows, today=date(2026, 12, 4))] == ["2026-12-06"]


def test_switch_off_hides_the_radar(monkeypatch) -> None:
    monkeypatch.setenv("PRICE_CHECK_EQUIPMENT_RADAR", "0")
    assert not view.enabled()
    monkeypatch.delenv("PRICE_CHECK_EQUIPMENT_RADAR")
    assert view.enabled()
