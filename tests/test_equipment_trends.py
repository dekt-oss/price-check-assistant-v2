from pathlib import Path

import pandas as pd

from purchase_price.services import equipment_trends as trends


def _frame(rows):
    frame = pd.DataFrame(rows, columns=trends.HIRA_COLUMNS)
    frame["count"] = frame["count"].astype(int)
    return frame


def _row(inst, model, count, kind="상급종합병원", major="B301"):
    return [inst, f"병원{inst}", kind, "서울", "종로구", "자기공명영상진단기", major, "3.0T 이상", "x", model, "수허1-1호", count]


def test_cohort_change_ignores_hospitals_that_enter_the_survey(tmp_path: Path) -> None:
    frames = {
        2023: _frame([_row("A", "Vida", 1), _row("B", "Avanto", 2)]),
        2025: _frame([_row("A", "Vida", 3), _row("B", "Avanto", 1), _row("C", "Vida", 5)]),  # C is new
    }
    rows = trends.aggregate(frames)
    path = tmp_path / "t.sqlite"
    trends.write_sqlite(rows, path, years=[2023, 2025], source="test")
    table = {r["모델"]: r for r in trends.model_table(trends.rows_for(path, "B301"), major_code="B301", kinds=["상급종합병원"])}
    assert table["Vida"]["2023년"] == 1 and table["Vida"]["2025년"] == 8
    assert table["Vida"]["증감(2023→2025, 같은 기관)"] == 2  # C's 5 new devices are not a change
    assert table["Avanto"]["증감(2023→2025, 같은 기관)"] == -1
    assert list(table) == ["Vida", "Avanto"]  # most devices in the newest year first
    assert trends.majors(path) == {"B301": "자기공명영상진단기"}
    assert trends.meta(path)["years"] == "2023,2025"


def test_kind_filter_and_single_year_has_no_change_column(tmp_path: Path) -> None:
    rows = trends.aggregate({2025: _frame([_row("A", "Vida", 1), _row("D", "Vida", 4, kind="의원")])})
    table = trends.model_table(rows, major_code="B301", kinds=["상급종합병원"])
    assert table == [{"모델": "Vida", "2025년": 1}]


def test_missing_model_name_is_labelled() -> None:
    frame = _frame([_row("A", None, 1)])
    frame["model"] = frame["model"].fillna("").str.strip().replace("", "모델명 미기재")
    assert trends.aggregate({2025: frame})[0]["model"] == "모델명 미기재"
