from pathlib import Path

from streamlit.testing.v1 import AppTest

from purchase_price.ui import award_history as view

ROWS = [
    {"notice_no": "R1", "posted": "2026-06-03", "institution": "강릉시보건소", "title": "초음파영상진단장치 구매",
     "detail_name": "초음파영상진단장치", "quantity": "2", "unit": "대", "budget": 150_000_000, "estimate": None,
     "spec_url": "https://www.g2b.go.kr/spec", "url": "https://www.g2b.go.kr/x", "notice_kind": "등록공고",
     "awarded": 1, "award_date": "2026-06-20", "award_amount": 140_000_000, "award_raw": "140000000",
     "award_lots": 1, "winner": "가상메디칼"},
    {"notice_no": "R2", "posted": "2026-05-03", "institution": "가상의료원", "title": "초음파 3종 구매",
     "detail_name": "초음파영상진단장치", "quantity": "1", "unit": "식", "budget": None, "estimate": 90_000_000,
     "spec_url": None, "url": None, "notice_kind": "재공고", "awarded": 1, "award_date": "2026-05-20",
     "award_amount": 60_000_000, "award_raw": "60000000", "award_lots": 3, "winner": "가상메디칼, 가상의료기"},
    {"notice_no": "R3", "posted": "2026-04-03", "institution": "가상대학교병원", "title": "초음파 구매",
     "detail_name": "초음파영상진단장치", "quantity": "1", "unit": "대", "budget": None, "estimate": None,
     "spec_url": None, "url": None, "notice_kind": "등록공고", "awarded": 0, "award_date": None,
     "award_amount": None, "award_raw": None, "award_lots": None, "winner": None},
    {"notice_no": "R4", "posted": "2026-03-03", "institution": "가상소방서", "title": "젤 단가계약",
     "detail_name": "초음파영상진단장치", "quantity": "100", "unit": "개", "budget": 2_000_000, "estimate": None,
     "spec_url": None, "url": None, "notice_kind": "등록공고", "awarded": 1, "award_date": "2026-03-20",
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


def _box(rows, expanded=False) -> None:  # runs as its own script: only what it imports and is handed exists (CI has no `tests` package)
    from unittest.mock import patch

    from purchase_price.ui import award_history

    with patch.object(award_history, 'detail_path', return_value=None):
        award_history.render(rows, since="2023-12-24", data_as_of="2026-12-23", key="test_awards", expanded=expanded)


def test_box_draws_the_reference_note_the_range_and_the_table() -> None:
    app = AppTest.from_function(_box, args=(ROWS,)).run(timeout=60)
    assert not app.exception
    assert app.expander[0].label == "이 품목의 공공 입찰 기록 — 공고 4건 · 낙찰 3건 (2023-12-24 이후) · 공고 총액이며 제품 단가 아님"
    assert "견적 판정에 쓰지 않음" in app.caption[0].value
    assert "60,000,000원 ~ 140,000,000원" in app.markdown[0].value
    assert len(app.dataframe[0].value) == 4
    assert 'id="award-history-v1" data-notices="4" data-awards="3"' in app.markdown[-1].value
    assert '참여업체 수' in app.dataframe[0].value.columns


def test_result_box_starts_open_with_short_heading_and_keeps_period_and_marker():
    app = AppTest.from_function(_box, args=(ROWS, True)).run(timeout=60)
    assert not app.exception
    assert app.expander[0].label == "입찰 기록 — 공고 4건 · 낙찰 3건"
    assert app.expander[0].proto.expanded
    assert "2023-12-24 이후" in app.caption[-1].value
    assert "낙찰총액은 제품 단가가 아니며" in app.caption[-1].value
    assert 'id="award-history-v1" data-notices="4" data-awards="3"' in app.markdown[-1].value


def test_specs_one_many_and_fallback():
    row = dict(ROWS[0], participants='4')
    single = view.table_rows([row], {'R1': (1, 'https://example.org/spec')})[0]
    assert single['참여업체 수'] == 4 and single['규격서'] == 'https://example.org/spec'
    multiple = view.table_rows([row], {'R1': (2, 'https://example.org/spec')})[0]
    assert multiple['규격서'] is None and multiple['비고'] == '규격서 2개'
    assert view.table_rows([row])[0]['규격서'] == row['spec_url']


def _selected_box(row, mode):
    from types import SimpleNamespace
    from unittest.mock import patch

    import streamlit as st

    from purchase_price.ui import award_history as ui

    original = st.dataframe
    bidder = dict(rank=1, company='가상업체[*]', amount=12345, rate=90, remark='', lot=None)

    def frame(*args, **kwargs):
        original(*args, **kwargs)
        return SimpleNamespace(selection=SimpleNamespace(rows=[0]))

    def live(*_args):
        st.text('FAKE LIVE CALLED')
        if mode == 'failure':
            raise RuntimeError('private fake error')
        return [] if mode == 'empty' else [bidder]

    def path():
        if mode == 'bad_snapshot':
            raise OSError('private path')
        return 'fake.sqlite'

    specs = [dict(name='규격[*].pdf', url='https://example.org/spec'),
             dict(name='bad', url='javascript:alert(1)')]
    with patch.object(ui, 'detail_path', side_effect=path), patch.object(ui.bid_detail, 'spec_counts', return_value={}), \
         patch.object(ui.bid_detail, 'detail', return_value=([bidder] if mode == 'stored' else [], specs)), \
         patch.object(ui, '_live_bidders', side_effect=live), patch.object(st, 'dataframe', side_effect=frame):
        ui.render([row], since='', data_as_of='2026-12-23', key='selected')


def test_selected_stored_bidders_specs_and_safe_external_text():
    app = AppTest.from_function(_selected_box, args=(ROWS[0], 'stored')).run(timeout=60)
    assert not app.exception
    assert len(app.dataframe) == 2
    assert '분할' not in app.dataframe[1].value.columns
    assert app.dataframe[1].value.iloc[0]['업체'] == '가상업체[*]'
    assert app.get('link_button')[0].label == r'규격\[\*\]\.pdf'
    assert len(app.get('link_button')) == 1
    assert not any(t.value == 'FAKE LIVE CALLED' for t in app.text)


def test_selected_live_success_failure_empty_and_no_award():
    for row, mode, message, tables in [
        (ROWS[0], 'success', None, 2),
        (ROWS[0], 'failure', view.LOOKUP_FAILED, 1),
        (ROWS[0], 'empty', '나라장터에 공개된 참여업체 명단이 없습니다.', 1),
        (ROWS[2], 'failure', '나라장터에 낙찰 기록이 없는 공고라 참여업체를 알 수 없습니다.', 1),
        (ROWS[0], 'bad_snapshot', None, 2),
    ]:
        app = AppTest.from_function(_selected_box, args=(row, mode)).run(timeout=60)
        assert not app.exception
        assert len(app.dataframe) == tables
        if message:
            assert app.info[0].value == message
        called = any(t.value == 'FAKE LIVE CALLED' for t in app.text)
        assert called == bool(row['awarded'])


def test_live_success_cache_and_failure_retry(monkeypatch):
    from types import SimpleNamespace

    calls = []
    monkeypatch.setattr(view, 'get_settings', lambda: SimpleNamespace(resolved_g2b_research_service_key='fake'))

    def live(*args):
        calls.append(args)
        if len(calls) <= 1:
            raise RuntimeError('fake')
        return []

    monkeypatch.setattr(view.bid_detail, 'live_bidders', live)
    view._live_bidders.clear()
    import pytest

    with pytest.raises(RuntimeError):
        view._live_bidders('R1', 0)
    assert view._live_bidders('R1', 0) == []
    assert view._live_bidders('R1', 0) == [] and len(calls) == 2
    view._live_bidders.clear()
    monkeypatch.setattr(view, 'get_settings', lambda: SimpleNamespace(resolved_g2b_research_service_key=None))
    with pytest.raises(ValueError):
        view._live_bidders('R1', 0)


def test_price_screen_places_open_specs_and_awards_in_the_fourth_tab():
    source = Path("pages/1_대시보드.py").read_text(encoding="utf-8")
    result = source[source.index("def _render_search_result("):]
    specs = result[result.index('        with spec_tab:'):result.index('    # ── 2단계')]
    assert specs.index('spec_conditions_ui.render(codes, expanded=True)') < specs.index('award_history_ui.render(')
    assert 'expanded=True' in specs and 'key=f"award_history::{quote_key}"' in specs
    assert 'draw_lead(award_line)' not in result

def test_links_outside_the_box_use_the_only_spec_file_and_never_pick_among_several(monkeypatch) -> None:
    rows = [{"notice_no": n, "spec_url": "https://example.org/old"} for n in ("one", "many", "none")]
    counts = {"one": (1, "https://example.org/spec"), "many": (3, "https://example.org/first")}
    monkeypatch.setattr(view, "detail_path", lambda: "fake")
    monkeypatch.setattr(view.bid_detail, "spec_counts", lambda path, numbers: counts)
    assert [r["spec_url"] for r in view.with_spec_urls(rows)] == ["https://example.org/spec", None, "https://example.org/old"]

    def broken() -> str:
        raise OSError

    monkeypatch.setattr(view, "detail_path", broken)
    assert {r["spec_url"] for r in view.with_spec_urls(rows)} == {"https://example.org/old"}


def test_rate_column_and_detail_line_show_only_stored_values() -> None:
    row = dict(ROWS[0], award_rate="87.74512", deadline="2026-06-10", estimate=136_000_000)
    assert view.table_rows([row])[0]["낙찰률(%)"] == 87.745
    assert list(view.table_rows([row])[0]).index("낙찰률(%)") == list(view.table_rows([row])[0]).index("낙찰총액(원)") + 1
    assert view.table_rows([ROWS[0]])[0]["낙찰률(%)"] is None
    assert view._bid_values(row) == (
        "입찰 마감일 2026-06-10 · 배정예산 150,000,000원 · 추정가격 136,000,000원 · 낙찰률 87.745% · 참고 · 견적 판정에 쓰지 않음"
    )
    assert view._bid_values(ROWS[1]) == "추정가격 90,000,000원 · 참고 · 견적 판정에 쓰지 않음"
    assert view._bid_values(ROWS[2]) == ""

    app = AppTest.from_function(_selected_box, args=(row, "stored")).run(timeout=60)
    assert not app.exception
    assert any(t.value == view._bid_values(row) for t in app.text)
