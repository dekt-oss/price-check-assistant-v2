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



def test_model_gone_in_newest_year_shows_zero_and_the_drop() -> None:
    rows = trends.aggregate({2023: _frame([_row("A", "Avanto", 2), _row("A", "Vida", 1)]), 2025: _frame([_row("A", "Vida", 1)])})
    table = {r["모델"]: r for r in trends.model_table(rows, major_code="B301", kinds=["상급종합병원"], years=[2023, 2025])}
    assert table["Avanto"]["2025년"] == 0 and table["Avanto"]["증감(2023→2025, 같은 기관)"] == -2


def test_institution_missing_in_a_middle_year_is_not_in_the_cohort() -> None:
    frames = {2023: _frame([_row("A", "Vida", 1), _row("B", "Vida", 1)]), 2024: _frame([_row("A", "Vida", 1)]),
              2025: _frame([_row("A", "Vida", 2), _row("B", "Vida", 9)])}
    table = trends.model_table(trends.aggregate(frames), major_code="B301", kinds=["상급종합병원"])
    assert table[0]["증감(2023→2025, 같은 기관)"] == 1  # only A counts


def _csv(tmp_path: Path, rows, name="x_20251231.csv") -> Path:
    path = tmp_path / name
    pd.DataFrame(rows, columns=trends.HIRA_COLUMNS).to_csv(path, index=False, encoding="cp949")
    return path


def test_real_csv_parsing_labels_blank_models_and_rejects_bad_counts(tmp_path: Path) -> None:
    frame = trends.read_hira_csv(_csv(tmp_path, [_row("A", "", "3")]))
    assert frame.loc[0, "model"] == "모델명 미기재" and frame.loc[0, "count"] == 3
    for bad in ("", "-1", "1.5", "abc"):
        try:
            trends.read_hira_csv(_csv(tmp_path, [_row("A", "Vida", bad)]))
        except ValueError:
            continue
        raise AssertionError(f"accepted 장비수 {bad!r}")
