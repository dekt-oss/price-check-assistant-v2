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
    assert table == [{"모델": "Vida", "허가업체": "", "2025년": 1}]  # 새 스냅샷은 업체가 빈칸이어도 열이 보인다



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


def _permit_row(inst, model, count, permit, major="B301"):
    row = _row(inst, model, count, major=major)
    row[10] = permit
    return row


def _index(tmp_path: Path, pairs) -> Path:
    import sqlite3

    path = tmp_path / "mfds.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE mfds_identity (permit_number TEXT, registered_company TEXT, model_name TEXT)")
        db.executemany("INSERT INTO mfds_identity VALUES (?, ?, ?)", [(*p, None) if len(p) == 2 else p for p in pairs])
    db.close()
    return path


def test_permit_key_matches_spelling_variants() -> None:
    same = ["제허 19-527 호", "제허19-527", "제허 제19-0527호", "제허19527호"]
    assert len({trends.permit_key(v) for v in same}) == 1
    assert trends.permit_key("수허1-1") == trends.permit_key("수허 1-1 호")  # 1자리 연도는 글자 비교
    assert trends.permit_key("임시-3") != trends.permit_key("제허 19-527 호")


def test_company_is_the_one_with_most_matched_devices_and_unmatched_stay_blank(tmp_path: Path) -> None:
    index = _index(tmp_path, [("제허 19-527 호", "에이상사"), ("제허 20-1 호", "비상사"), ("제허 20-1 호", "  ")])
    frames = {2025: _frame([
        _permit_row("A", "Vida", 2, "제허19-527"),       # 에이상사 2대
        _permit_row("B", "Vida", 5, "제허20-1호"),        # 비상사 5대 -> 최다
        _permit_row("C", "Vida", 90, "임시-9"),           # 미일치 90대는 업체 선정에 안 들어간다
        _permit_row("A", "Avanto", 3, "임시-1"),
        _permit_row("A", "모델명 미기재", 4, "제허19-527호"),           # 모델명 미기재는 업체 없음
    ])}
    rows = trends.aggregate(frames, permit_companies=trends.load_permit_companies(index))
    by_model = {r["model"]: r["registered_company"] for r in rows}
    assert by_model == {"Vida": "비상사", "Avanto": "", "모델명 미기재": ""}
    path = tmp_path / "t.sqlite"
    trends.write_sqlite(rows, path, years=[2025], source="test")
    table = {r["모델"]: r for r in trends.model_table(trends.rows_for(path, "B301"), major_code="B301", kinds=["상급종합병원"])}
    assert table["Vida"]["허가업체"] == "비상사" and table["Avanto"]["허가업체"] == ""


def test_company_ties_go_by_name_and_do_not_depend_on_kind_filter(tmp_path: Path) -> None:
    index = _index(tmp_path, [("제허 1-1 호", "다상사"), ("제허 1-2 호", "가상사")])
    frames = {2025: _frame([_permit_row("A", "Vida", 1, "제허1-1"), _permit_row("B", "Vida", 1, "제허1-2")])}
    frames[2025].loc[1, "kind"] = "의원"
    rows = trends.aggregate(frames, permit_companies=trends.load_permit_companies(index))
    only_clinic = trends.model_table(rows, major_code="B301", kinds=["의원"])
    assert only_clinic[0]["허가업체"] == "가상사"  # 필터로 걸러진 행이 아니라 전체 행에서 정한 값


def test_old_snapshot_without_company_column_still_reads_and_hides_the_column(tmp_path: Path) -> None:
    import sqlite3

    path = tmp_path / "old.sqlite"
    old = tuple(c for c in trends.COLUMNS if c != "registered_company")
    with sqlite3.connect(path) as db:
        db.execute(f"CREATE TABLE trends ({', '.join(old)})")
        db.execute(f"INSERT INTO trends VALUES ({', '.join('?' for _ in old)})", (2025, "상급종합병원", "B301", "MRI", "3T", "Vida", 3, 1, 3))
        db.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        db.executemany("INSERT INTO meta VALUES (?, ?)", [("schema", trends.TRENDS_SCHEMA), ("years", "2025")])
    db.close()
    rows, _ = trends.read_sqlite(path)
    assert trends.model_table(rows, major_code="B301", kinds=["상급종합병원"]) == [{"모델": "Vida", "2025년": 3}]


def test_publish_dry_run_joins_company_from_given_index_and_needs_an_index_file(tmp_path: Path, monkeypatch, capsys) -> None:
    import json
    import sys

    from purchase_price.scripts import publish_equipment_trends as publish

    csv = _csv(tmp_path, [_permit_row("A", "Vida", 2, "제허19-527"), _permit_row("B", "Avanto", 1, "임시-1")])
    index = _index(tmp_path, [("제허 19-527 호", "에이상사")])
    out = tmp_path / "out.sqlite"
    monkeypatch.setattr(sys, "argv", ["x", str(csv), "--dry-run", "--output", str(out), "--mfds-index", str(index)])
    publish.main()
    summary = json.loads(capsys.readouterr().out)
    assert summary["models_with_company"] == 1 and summary["models_without_company"] == 1
    assert trends.meta(out)["schema"] == trends.TRENDS_SCHEMA
    assert {r["model"]: r["registered_company"] for r in trends.query(out, "SELECT * FROM trends")} == {"Vida": "에이상사", "Avanto": ""}

    monkeypatch.setattr(sys, "argv", ["x", str(csv), "--dry-run", "--mfds-index", str(tmp_path / "missing.sqlite")])
    try:
        publish.main()
    except SystemExit as exc:
        assert "색인" in str(exc)
    else:
        raise AssertionError("missing index file must stop the publish")


def test_permit_shared_by_two_companies_resolves_by_model_or_stays_blank(tmp_path: Path) -> None:
    index = _index(tmp_path, [("제허 95-1 호", "서치메디컬", "봉합사 A"), ("제허 95-1 호", "에이상사", "IRH-3000")])
    frames = {2025: _frame([
        _permit_row("A", "IRH-3000", 7, "제허95-1호"),   # 모델이 에이상사 행과만 맞는다 -> 에이상사
        _permit_row("A", "F202 Other", 9, "제허95-1호"),  # 어느 행과도 안 맞는다 -> 빈칸
    ])}
    rows = trends.aggregate(frames, permit_companies=trends.load_permit_companies(index))
    assert {r["model"]: r["registered_company"] for r in rows} == {"IRH-3000": "에이상사", "F202 Other": ""}


def test_shared_permit_with_blank_hira_model_key_stays_blank(tmp_path: Path) -> None:
    index = _index(tmp_path, [("제허 95-1 호", "에이상사"), ("제허 95-1 호", "비상사", "IRH-3000")])  # 에이상사는 model_name NULL
    frames = {2025: _frame([_permit_row("A", "-", 7, "제허95-1호")])}
    rows = trends.aggregate(frames, permit_companies=trends.load_permit_companies(index))
    path = tmp_path / "t.sqlite"
    trends.write_sqlite(rows, path, years=[2025], source="test")
    assert {r["model"]: r["registered_company"] for r in trends.rows_for(path, "B301")} == {"-": ""}


def test_company_column_stays_when_new_snapshot_has_no_match_but_hides_for_old(tmp_path: Path) -> None:
    rows = trends.aggregate({2025: _frame([_permit_row("A", "Vida", 2, "임시-1")])}, permit_companies={})
    table = trends.model_table(rows, major_code="B301", kinds=["상급종합병원"])
    assert table[0]["허가업체"] == ""
    old = [{k: v for k, v in r.items() if k != "registered_company"} for r in rows]
    assert "허가업체" not in trends.model_table(old, major_code="B301", kinds=["상급종합병원"])[0]
