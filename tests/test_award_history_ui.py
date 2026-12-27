from pathlib import Path

from streamlit.testing.v1 import AppTest

from purchase_price.ui import award_history as view

ROWS = [
    {"notice_no": "R1", "posted": "2026-06-03", "institution": "강릉시보건소", "title": "초음파영상진단장치 구매",
     "detail_name": "초음파영상진단장치", "quantity": "2", "unit": "대", "budget": 150_000_000, "estimate": None,
     "spec_urls": '["https://www.g2b.go.kr/spec"]', "url": "https://www.g2b.go.kr/x", "notice_kind": "등록공고",
     "awarded": 1, "award_date": "2026-06-20", "award_amount": 140_000_000, "award_raw": "140000000",
     "award_lots": 1, "winner": "가상메디칼"},
    {"notice_no": "R2", "posted": "2026-05-03", "institution": "가상의료원", "title": "초음파 3종 구매",
     "detail_name": "초음파영상진단장치", "quantity": "1", "unit": "식", "budget": None, "estimate": 90_000_000,
     "spec_urls": "[]", "url": None, "notice_kind": "재공고", "awarded": 1, "award_date": "2026-05-20",
     "award_amount": 60_000_000, "award_raw": "60000000", "award_lots": 3, "winner": "가상메디칼, 가상의료기"},
    {"notice_no": "R3", "posted": "2026-04-03", "institution": "가상대학교병원", "title": "초음파 구매",
     "detail_name": "초음파영상진단장치", "quantity": "1", "unit": "대", "budget": None, "estimate": None,
     "spec_urls": "[]", "url": None, "notice_kind": "등록공고", "awarded": 0, "award_date": None,
     "award_amount": None, "award_raw": None, "award_lots": None, "winner": None},
    {"notice_no": "R4", "posted": "2026-03-03", "institution": "가상소방서", "title": "젤 단가계약",
     "detail_name": "초음파영상진단장치", "quantity": "100", "unit": "개", "budget": 2_000_000, "estimate": None,
     "spec_urls": "[]", "url": None, "notice_kind": "등록공고", "awarded": 1, "award_date": "2026-03-20",
     "award_amount": None, "award_raw": "8500", "award_lots": 1, "winner": "가상약품"},
]


def test_summary_counts_and_range_use_only_awards_of_ten_thousand_won_or_more() -> None:
    assert view.summary(ROWS) == {"notices": 4, "awards": 3, "low": 60_000_000, "high": 140_000_000}
    assert view.summary(ROWS[2:3]) == {"notices": 1, "awards": 0, "low": None, "high": None}
    assert view.heading(ROWS, since="2023-12-24") == "이 품목의 공공 입찰 기록 — 공고 4건 · 낙찰 3건 (2023-12-24 이후) · 공고 총액이며 제품 단가 아님"
    assert "(받은 기간 전체)" in view.heading(ROWS[:1], since="")


def test_table_shows_totals_as_numbers_and_says_what_each_row_is() -> None:
    first, split, unawarded, unit_price = view.table_rows(ROWS)
    assert (first["수량"], first["배정예산(원)"], first["낙찰총액(원)"], first["비고"]) == ("2 대", 150_000_000, 140_000_000, "")
    assert (first["규격서"], first["원문"]) == ("https://www.g2b.go.kr/spec", "https://www.g2b.go.kr/x")
    assert (split["배정예산(원)"], split["비고"]) == (90_000_000, "분할 3건 합계 · 재공고")
    assert (unawarded["낙찰총액(원)"], unawarded["비고"], unawarded["규격서"]) == (None, "낙찰 기록 없음", None)
    assert unit_price["낙찰총액(원)"] == 8_500  # 1만 원 미만: 원문대로 보이되 최저~최고에는 안 들어간다


def test_switch_turns_the_box_off(monkeypatch) -> None:
    assert view.enabled()
    monkeypatch.setenv("PRICE_CHECK_AWARD_HISTORY", "0")
    assert not view.enabled()


def _box(rows) -> None:  # runs as its own script: only what it imports and is handed exists (CI has no `tests` package)
    from purchase_price.ui import award_history

    award_history.render(rows, since="2023-12-24", data_as_of="2026-12-23")


def test_box_draws_the_reference_note_the_range_and_the_table() -> None:
    app = AppTest.from_function(_box, args=(ROWS,)).run(timeout=60)
    assert not app.exception
    assert app.expander[0].label == "이 품목의 공공 입찰 기록 — 공고 4건 · 낙찰 3건 (2023-12-24 이후) · 공고 총액이며 제품 단가 아님"
    assert "견적 판정에 쓰지 않음" in app.caption[0].value
    assert "60,000,000원 ~ 140,000,000원" in app.markdown[0].value
    assert len(app.dataframe[0].value) == 4
    assert 'id="award-history-v1" data-notices="4" data-awards="3"' in app.markdown[-1].value


def test_price_screen_adds_the_award_line_on_both_layouts() -> None:
    # 답 칸 화면(같은 제품 거래 1건 이상)에는 결론 카드가 없어, 참고 줄 자리에 같은 한 줄을 잇는다.
    page = Path("pages/1_대시보드.py").read_text(encoding="utf-8")
    body = page[page.index("def draw_lead(award_html") : page.index("    draw_lead()\n")]
    board_branch = body[:body.index('        markup =')]
    assert "lead_slot.markdown(award_html, unsafe_allow_html=True)" in board_branch
    assert 'after_price_html + award_html' not in board_branch
    assert "after_price_html=after_price_html + award_html" in body
    assert "award_line = result_layout_ui.award_reference_html(award_summary)" in page
    assert "draw_lead(award_line)" in page
    # 거래 없는 모델은 결론 상자가 아니라 참고 구역의 입찰 기록 바로 위에 같은 한 줄을 둔다.
    assert "'<div id=\"cm-reference-awards\"></div>' + award_line" in page
