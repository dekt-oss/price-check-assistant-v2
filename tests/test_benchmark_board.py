"""병원 경영 비교 화면 위쪽 답 세 칸: 순수 함수 시험과 화면 시험(저장소의 실제 공시 자료)."""

from __future__ import annotations

import importlib
import re
import sys
import types
from decimal import Decimal
from pathlib import Path

from purchase_price.services import hospital_metrics as hm
from purchase_price.ui import benchmark_charts as charts
from purchase_price.ui import result_summary as rs
from purchase_price.ui import theme

AppTest = importlib.import_module("streamlit.testing.v1").AppTest
PAGE = Path(__file__).resolve().parents[1] / "pages" / "21_병원_경영_Benchmark.py"
D = Decimal
NO_PEERS = "비교 병원이 없어"
LABELS = {"revenue_growth": "의료수익 증가율", "medical_margin": "의료이익률", "labor_ratio": "인건비율",
          "material_ratio": "재료비율", "admin_ratio": "관리운영비율"}


def row(key, value, avg, count=5):
    return hm.ComparisonRow(key, LABELS[key], "%", None if value is None else D(value),
                            None if avg is None else D(avg), count, None)


def rows(avgs=True):
    a = (lambda v: v) if avgs else (lambda v: None)
    return [
        row("revenue_growth", "6.2", a("4.0")),
        row("medical_margin", "-3.9", a("-3.4")),
        row("labor_ratio", "48.0", a("45.0")),
        row("material_ratio", "30.5", a("27.7")),
        row("admin_ratio", "12.0", a("12.0")),
    ]


def board(rs_=None, revenue=D("343210000000"), year=2024):
    return theme.board_html(charts.answer_board_cells(rs_ if rs_ is not None else rows(), revenue, year))


def test_three_cells_with_values_notes_and_gaps() -> None:
    first, second, third = charts.answer_board_cells(rows(), D("343210000000"), 2024)
    assert (first.big, first.big_note) == ("3,432.1억원", "1년 전보다 +6.2%")
    assert first.note == "비교군 평균은 1년 전보다 +4.0% · 2024년 공시"
    assert (second.big, second.big_note) == ("-3.9%", "비교군 평균 -3.4%")
    assert second.note == "비교군 평균과의 차이 -0.5%p · 비교 병원 5곳"
    assert (third.big, third.big_note) == ("30.5%", "재료비율 · 비교군 평균보다 +2.8%p")
    assert "의료수익에 대한 비율이라 합이 100%가 아님" in third.note and "오른쪽은 비교군 평균과의 차이" in third.note


def test_zero_gap_is_plus_zero() -> None:
    cells = charts.answer_board_cells([*rows()[:3], row("material_ratio", "30.0", "30.04"), rows()[4]], D(1), 2024)
    assert cells[2].big_note == "재료비율 · 비교군 평균보다 +0.0%p"
    assert "+0.0%p" in cells[2].body_html and "-0.0" not in cells[2].body_html


def test_rank_rows_appear_in_order_with_material_highlighted() -> None:
    html = board()
    names = re.findall(r"<li[^>]*><span>([^<]+)</span>", html)
    assert names == ["재료비율", "인건비율", "관리운영비율"]
    assert html.count("pc-me") == 1 and re.search(r'<li class="pc-me"><span>재료비율', html)
    assert re.findall(r"<em[^>]*>([^<]*)</em>", html) == ["+2.8%p", "+3.0%p", "+0.0%p"]


def test_missing_values_say_no_data_and_invent_no_gap() -> None:
    cells = charts.answer_board_cells(
        [row("revenue_growth", None, "4.0"), row("medical_margin", None, "-3.4"), row("labor_ratio", "48.0", None),
         row("material_ratio", None, "27.7"), row("admin_ratio", None, None)],
        None, 2024,
    )
    assert [c.big for c in cells] == ["자료 없음"] * 3
    assert cells[0].big_note == ""  # 의료수익이 없으면 옆 작은 글도 비운다
    assert "자료 없음" not in cells[0].note and cells[0].note.endswith("2024년 공시")
    assert "차이" not in cells[1].note and cells[2].big_note == "재료비율"
    html = theme.board_html(cells)
    assert re.findall(r"<em[^>]*>([^<]*)</em>", html) == ["", "", ""]


def test_no_reference_values_hide_peer_averages_and_gaps_but_peers_exist() -> None:
    none_rows = [row(k, None, "4.5") for k in LABELS]
    cells = charts.answer_board_cells(none_rows, None, 2018)
    html = theme.board_html(cells)
    assert [c.big for c in cells] == ["자료 없음"] * 3
    assert cells[0].big_note == "" and cells[0].note == "2018년 공시"
    assert cells[1].big_note == "" and cells[1].note == "비교 병원 5곳"
    assert "4.5" not in html and "%p" not in html and NO_PEERS not in html


def test_revenue_without_growth_says_so_and_drops_peer_growth() -> None:
    cells = charts.answer_board_cells([row("revenue_growth", None, "4.0"), *rows()[1:]], D("343210000000"), 2024)
    assert cells[0].big_note == "1년 전 자료 없음" and cells[0].note == "2024년 공시"


def test_peer_average_only_on_growth_row_still_counts_as_having_peers() -> None:
    only = [row("revenue_growth", "6.2", "4.0"), *[row(k, "10", None) for k in LABELS if k != "revenue_growth"]]
    cells = charts.answer_board_cells(only, D(1), 2024)
    assert NO_PEERS not in cells[1].note and NO_PEERS not in cells[2].note


def test_no_rows_at_all_does_not_crash() -> None:
    cells = charts.answer_board_cells([], None, 2024)
    assert len(cells) == 3 and all(c.big == "자료 없음" for c in cells)


def test_no_peers_hospitals_show_values_only_and_say_so() -> None:
    cells = charts.answer_board_cells(rows(avgs=False), D("343210000000"), 2024)
    assert cells[1].big_note == "비교군 평균 없음" and cells[1].note == "비교 병원이 없어 평균과 비교하지 않습니다"
    assert cells[2].big_note == "재료비율" and "비교 병원이 없어 평균과 비교하지 않습니다" in cells[2].note
    assert "%p" not in theme.board_html(cells)
    assert "비교군 평균은" not in cells[0].note


def test_big_text_fits_ten_characters_even_over_one_trillion_won() -> None:
    for revenue in (D("1234560000000"), D("343210000000"), None, D("5000")):
        cells = charts.answer_board_cells(rows(), revenue, 2024)
        assert all(len(c.big) <= 10 for c in cells), [c.big for c in cells]
    assert charts.answer_board_cells(rows(), D("1234560000000"), 2024)[0].big == "12,345.6억원"


def test_no_judgment_words_and_data_text_is_escaped() -> None:
    html = board()
    assert hm.briefing_banned_term(html) is None and rs.has_banned_term(html) is None
    evil = [hm.ComparisonRow("material_ratio", "<b>재료</b>", "%", D("30"), D("20"), 3, None)]
    out = board(evil)
    assert "<b>재료</b>" not in out and "&lt;b&gt;재료&lt;/b&gt;" in out


def _flatten(block):
    for el in block:
        yield el
        children = getattr(el, "children", None)
        if children:
            yield from _flatten(children.values())


def _run() -> AppTest:
    app = AppTest.from_file(str(PAGE), default_timeout=60)
    app.run()
    assert [e.value for e in app.exception] == []
    return app


def _board_html(app: AppTest) -> str:
    return next(str(m.value) for m in app.markdown if "pc-board" in str(m.value))


def test_page_shows_board_above_briefing_with_same_numbers_as_table() -> None:
    app = _run()
    html = _board_html(app)
    assert all(q in html for q in ("얼마나 벌었나", "얼마나 남겼나", "어디에 썼나"))
    order = [
        "board" if el.type == "markdown" and "pc-board" in str(el.value)
        else "brief" if el.type == "subheader" and el.value == "경영 브리핑" else None
        for el in _flatten(app.main)
    ]
    assert "board" in order and "brief" in order and order.index("board") < order.index("brief")
    headline = next(d.value for d in app.dataframe if "지표" in d.value.columns)
    material = headline[headline["지표"] == "재료비율"].iloc[0]
    big = re.search(r'<p class="pc-big">([^<]+)', html.split("어디에 썼나")[1]).group(1)
    assert big == material[headline.columns[1]]
    assert f"비교 병원 {material['비교 병원 수'].removesuffix('곳')}곳" in html


def test_page_survives_a_stale_theme_copy_without_board_parts(monkeypatch) -> None:
    ui = importlib.import_module("purchase_price.ui")
    real = importlib.import_module("purchase_price.ui.theme")
    missing = object()
    mod_name = "purchase_price.ui.benchmark_charts"
    saved_mod = sys.modules.get(mod_name, missing)
    saved_attr = ui.__dict__.get("benchmark_charts", missing)
    stale = types.ModuleType("purchase_price.ui.theme")  # 옛 사본: 표식·BoardCell·RankRow 없음
    stale.__file__ = real.__file__
    monkeypatch.setitem(sys.modules, "purchase_price.ui.theme", stale)
    monkeypatch.setattr(ui, "theme", stale)  # 패키지 속성도 같이 바꿔야 방어 고리가 시험에 걸린다
    try:
        sys.modules.pop(mod_name, None)
        ui.__dict__.pop("benchmark_charts", None)
        app = _run()
        assert "pc-board" in _board_html(app)
    finally:  # 원래 없던 자리는 시험 중 새로 생긴 참조를 지우고, 있던 자리는 그 객체로 되돌린다
        for restore, put, pop in (
            (saved_mod, lambda v: sys.modules.__setitem__(mod_name, v), lambda: sys.modules.pop(mod_name, None)),
            (saved_attr, lambda v: ui.__dict__.__setitem__("benchmark_charts", v),
             lambda: ui.__dict__.pop("benchmark_charts", None)),
        ):
            pop() if restore is missing else put(restore)
