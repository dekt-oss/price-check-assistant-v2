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

    a, b = "A" * 80, "B" * 80
    csv = _csv(tmp_path, [_permit_row(a, "Vida", 2, "제허19-527"), _permit_row(b, "Avanto", 1, "임시-1")])
    index = _index(tmp_path, [("제허 19-527 호", "에이상사")])
    out = tmp_path / "out.sqlite"
    facility = _facility_csv(tmp_path, {a: 500, b: 300})
    monkeypatch.setattr(sys, "argv", ["x", str(csv), "--dry-run", "--output", str(out), "--mfds-index", str(index),
                                      "--facility-csv", str(facility)])
    publish.main()
    summary = json.loads(capsys.readouterr().out)
    assert summary["models_with_company"] == 1 and summary["models_without_company"] == 1
    assert trends.meta(out)["schema"] == trends.TRENDS_SCHEMA and trends.meta(out)["holdings_year"] == "2025"
    assert {r["model"]: r["registered_company"] for r in trends.query(out, "SELECT * FROM trends")} == {"Vida": "에이상사", "Avanto": ""}
    assert summary["holdings_institutions"] == 2 and summary["holdings_institutions_without_beds"] == 0
    assert [(i["inst_id"], i["beds"]) for i in trends.holding_institutions(out)] == [(a, 500), (b, 300)]

    def refused(argv: list[str], word: str) -> None:
        monkeypatch.setattr(sys, "argv", ["x", str(csv), "--dry-run", *argv])
        try:
            publish.main()
        except SystemExit as exc:
            assert word in str(exc)
        else:
            raise AssertionError(f"publish must stop: {argv}")

    refused(["--mfds-index", str(tmp_path / "missing.sqlite"), "--facility-csv", str(facility)], "색인")
    # 병상이 대부분 안 이어지면(다른 시설정보 파일 등) 올리지 않는다
    refused(["--mfds-index", str(index), "--facility-csv", str(_facility_csv(tmp_path, {"Z" * 80: 100}))], "보유 비교")


def test_permit_shared_by_two_companies_resolves_by_model_or_stays_blank(tmp_path: Path) -> None:
    index = _index(tmp_path, [("제허 95-1 호", "서치메디컬", "봉합사 A"), ("제허 95-1 호", "에이상사", "IRH-3000")])
    frames = {2025: _frame([
        _permit_row("A", "IRH-3000", 7, "제허95-1호"),   # 모델이 에이상사 행과만 맞는다 -> 에이상사
        _permit_row("A", "F202 Other", 9, "제허95-1호"),  # 어느 행과도 안 맞는다 -> 빈칸
    ])}
    rows = trends.aggregate(frames, permit_companies=trends.load_permit_companies(index))
    assert {r["model"]: r["registered_company"] for r in rows} == {"IRH-3000": "에이상사", "F202 Other": ""}


def test_permit_converted_to_certification_links_only_when_the_model_matches(tmp_path: Path) -> None:
    index = _index(tmp_path, [
        ("제인 97-91 호", "에이상사", "INFRALUX-300"), ("제인 97-4 호", "비상사", "STE-90F"), ("수인 97-91 호", "씨상사", "Vida"),
        ("서울 체외 수신 03-313 호", "디상사", "LAB-1"), ("제인 20-7 호", "이상사", "DUO"), ("경인 제신 20-7 호", "에프상사", "DUO"),
        ("제인 21-8 호", "지상사", None),
    ])
    frames = {2025: _frame([
        _permit_row("A", "INFRALUX 300", 7, "제허97-91호"),  # 허가 -> 인증, 모델 같음
        _permit_row("A", "ECG-310A", 5, "제허97-4호"),       # 번호만 같은 다른 제품
        _permit_row("A", "Vida", 3, "제허97-91호"),          # 모델은 수입(수인) 쪽에만 있다
        _permit_row("A", "LAB-1", 2, "수신03-313호"),        # 지역·체외가 빠진 번호
        _permit_row("A", "DUO", 1, "제허20-7호"),            # 두 업체가 맞는다
        _permit_row("A", "-", 1, "제허21-8호"),              # 빈 모델 키
    ])}
    rows = trends.aggregate(frames, permit_companies=trends.load_permit_companies(index))
    assert {r["model"]: r["registered_company"] for r in rows} == {
        "INFRALUX 300": "에이상사", "ECG-310A": "", "Vida": "", "LAB-1": "디상사", "DUO": "", "-": "",
    }


def test_model_match_under_the_converted_number_beats_the_only_company_of_the_same_number(tmp_path: Path) -> None:
    index = _index(tmp_path, [
        ("제신 15-158 호", "에이상사", "BED-1"), ("서울 제신 15-158 호", "비상사", "AFIAS-6"),
        ("경인 제신 15-158 호", "씨상사", "DUO"), ("부산 제신 15-158 호", "디상사", "DUO"),
    ])
    frames = {2025: _frame([
        _permit_row("A", "AFIAS-6", 5, "제신15-158호"),  # 같은 번호의 업체는 하나지만 모델은 비상사 것이다
        _permit_row("A", "BED-1", 3, "제신15-158호"),    # 같은 번호에서 모델까지 맞는다
        _permit_row("A", "BED-9", 2, "제신15-158호"),    # 어디에도 없는 모델 -> 같은 번호의 하나뿐인 업체
        _permit_row("A", "DUO", 1, "제신15-158호"),      # 다른 두 업체가 맞는다 -> 빈칸
    ])}
    rows = trends.aggregate(frames, permit_companies=trends.load_permit_companies(index))
    assert {r["model"]: r["registered_company"] for r in rows} == {
        "AFIAS-6": "비상사", "BED-1": "에이상사", "BED-9": "에이상사", "DUO": "",
    }


def test_devices_linked_by_the_converted_number_count_toward_the_top_company(tmp_path: Path) -> None:
    index = _index(tmp_path, [("제허 19-527 호", "에이상사", "Vida"), ("제인 97-91 호", "비상사", "Vida")])
    frames = {2025: _frame([_permit_row("A", "Vida", 2, "제허19-527호"), _permit_row("B", "Vida", 5, "제허97-91호")])}
    rows = trends.aggregate(frames, permit_companies=trends.load_permit_companies(index))
    assert {r["registered_company"] for r in rows} == {"비상사"}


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


def _facility_csv(tmp_path: Path, beds: dict[str, int]) -> Path:
    columns = ["암호화요양기호", "요양기관명", *trends.BED_COLUMNS, "분만실병상수"]
    rows = [[key, f"병원{key}", n - 10, 10, *([0] * (len(trends.BED_COLUMNS) - 2)), 99] for key, n in beds.items()]
    path = tmp_path / "시설정보.csv"
    pd.DataFrame(rows, columns=columns).to_csv(path, index=False, encoding="cp949")
    return path


def test_facility_beds_sum_inpatient_columns_only(tmp_path: Path) -> None:
    assert trends.read_facility_csv(_facility_csv(tmp_path, {"A": 500, "Z": 10})) == {"A": 500, "Z": 10}
    bad = tmp_path / "bad.csv"
    pd.DataFrame([["A", 1]], columns=["암호화요양기호", "총병상"]).to_csv(bad, index=False, encoding="cp949")
    try:
        trends.read_facility_csv(bad)
    except ValueError as exc:
        assert "시설정보" in str(exc)
    else:
        raise AssertionError("a file without bed columns must be refused")


def _holding(inst, major, devices, beds, kind="상급종합병원", sido="서울"):
    return {"inst_id": inst, "inst": f"병원{inst}", "kind": kind, "sido": sido, "sigungu": "", "major_code": major, "major": f"장비{major}",
            "devices": devices, "beds": beds}


def test_holdings_keep_big_hospital_kinds_sum_models_and_skip_placeholder_ids() -> None:
    a, c = "A" * 80, "C" * 80
    closed = "2026.1.1. 이후 폐업된 요양기관 등"  # 2025 파일에서 폐업 기관 여럿이 같이 쓰는 자리표시
    frame = _frame([_row(a, "Vida", 2), _row(a, "Avanto", 1), _row(c, "Vida", 1, kind="의원"), _row(closed, "Vida", 5)])
    assert trends.holdings(frame, {a: 800}) == [
        {"inst_id": a, "inst": f"병원{a}", "kind": "상급종합병원", "sido": "서울", "sigungu": "종로구", "major_code": "B301",
         "major": "자기공명영상진단기", "devices": 3, "beds": 800}
    ]


def test_compare_holdings_per_bed_medians_over_holders_and_common_missing_equipment() -> None:
    rows = [
        _holding("ME", "MRI", 4, 1000),
        _holding("P1", "MRI", 2, 500), _holding("P2", "MRI", 6, 1000), _holding("P3", "CT", 3, None),
        _holding("P1", "CT", 1, 500), _holding("P2", "PET", 1, 1000),
        _holding("P4", "MRI", 9, 900, kind="종합병원"), _holding("P5", "MRI", 1, 300, sido="부산"),
    ]
    table, peers = trends.compare_holdings(rows, "ME")
    assert peers == 4  # P1·P2·P3·P5 (종합병원 P4 는 빠짐)
    by = {r["장비"]: r for r in table}
    assert set(by) == {"장비MRI", "장비CT"}  # PET 은 4곳 중 1곳만 있어 빠짐, CT 는 2곳(절반)이라 보임
    assert by["장비MRI"]["우리 병원 병상 100개당"] == 0.4 and by["장비MRI"]["보유 병원 가운데 값(대수)"] == 2
    assert by["장비MRI"]["보유 병원 병상 100개당 가운데 값"] == 0.4 and by["장비MRI"]["보유 병원 비율(%)"] == 75
    assert by["장비CT"]["우리 병원 대수"] == 0 and by["장비CT"]["보유 병원 병상 100개당 가운데 값"] == 0.2  # 병상 없는 P3 는 병상당 계산에서 빠짐
    assert [r["장비"] for r in table] == ["장비MRI", "장비CT"]
    _, seoul = trends.compare_holdings(rows, "ME", same_sido=True)
    assert seoul == 3
    assert trends.compare_holdings(rows, "없음") == ([], 0)


def test_old_snapshot_without_holdings_lists_no_institutions(tmp_path: Path) -> None:
    path = tmp_path / "t.sqlite"
    trends.write_sqlite(trends.aggregate({2025: _frame([_row("A", "Vida", 1)])}), path, years=[2025], source="test")
    assert trends.holding_institutions(path) == []


def test_trend_models_keeps_cohort_and_total_separate_and_excludes_unknown() -> None:
    frames = {
        2023: _frame([
            _row("A", "Vida", 2),
            _row("B", "Avanto", 5),
            _row("A", "모델명 미기재", 10),
        ]),
        2025: _frame([
            _row("A", "Vida", 6),          # cohort: 2 -> 6 (+4)
            _row("B", "Avanto", 3),        # cohort: 5 -> 3 (-2)
            _row("C", "Avanto", 20),       # 신규 기관 C: 전체는 23대지만 cohort 에는 안 들어간다
            _row("A", "모델명 미기재", 15),
        ]),
    }
    rows = trends.aggregate(frames)

    growth, years = trends.trend_models(rows, major_code="B301", kinds=["상급종합병원"], sort_by="growth")
    assert years == [2023, 2025]
    assert [r["model"] for r in growth] == ["Vida", "Avanto"]
    assert growth[0]["basis"] == "cohort" and growth[0]["start"] == 2 and growth[0]["end"] == 6
    assert growth[0]["label"] == "6대 (+4)"
    assert growth[1]["start"] == 5 and growth[1]["end"] == 3 and growth[1]["label"] == "3대 (-2)"

    total, _ = trends.trend_models(rows, major_code="B301", kinds=["상급종합병원"], sort_by="total")
    assert [r["model"] for r in total] == ["Avanto", "Vida"]
    assert total[0]["basis"] == "total" and total[0]["start"] == 5 and total[0]["end"] == 23
    assert total[0]["label"] == "23대 (+18)"


def test_model_detail_sums_institutions_by_kind_and_lists_traded_peers(tmp_path: Path) -> None:
    import sqlite3

    from purchase_price.services import track_b_model_stats as model_stats

    frames = {
        2023: _frame([_row("A", "MAGNETOM Vida", 2), _row("D", "SIGNA Premier", 1, kind="종합병원")]),
        2025: _frame([
            _row("A", "MAGNETOM Vida", 3),
            _row("B", "MAGNETOM Vida", 1),
            _row("D", "MAGNETOM Vida", 2, kind="종합병원"),
            _row("D", "SIGNA Premier", 4, kind="종합병원"),
        ]),
    }
    rows = trends.aggregate(frames)
    detail = trends.model_detail(
        rows, major_code="B301", model="MAGNETOM Vida", kinds=["상급종합병원", "종합병원"]
    )
    assert detail["total_institutions"] == 3
    assert [(k["kind"], k["institutions"], k["devices"]) for k in detail["institutions_by_kind"]] == [
        ("상급종합병원", 2, 4),
        ("종합병원", 1, 2),
    ]
    assert [(y["year"], y["devices"]) for y in detail["yearly"]] == [(2023, 2), (2025, 6)]

    stats_db = tmp_path / "stats.sqlite"
    with sqlite3.connect(stats_db) as db:
        db.execute(
            f"CREATE TABLE {model_stats.MODEL_STATS_TABLE} "
            "(model_key TEXT PRIMARY KEY, model_name TEXT NOT NULL, trades INTEGER NOT NULL, "
            "main_maker TEXT, makers INTEGER NOT NULL, detail_code TEXT, product_class TEXT, code_share REAL NOT NULL)"
        )
        db.execute(
            f"INSERT INTO {model_stats.MODEL_STATS_TABLE} VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("signapremier", "SIGNA Premier", 7, "GE", 1, "42201601", "MRI", 1.0),
        )
        db.execute(f"CREATE TABLE {model_stats.MODEL_STATS_META} (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.executemany(
            f"INSERT INTO {model_stats.MODEL_STATS_META} VALUES (?, ?)",
            [("version", model_stats.MODEL_STATS_VERSION), ("trade_rows", "100")],
        )
    db.close()

    stats = model_stats.read_model_stats(stats_db, expected_rows=None)
    counts = trends.model_trade_counts(stats)
    assert trends.lookup_model_trades("MAGNETOM Vida", counts) == 0
    assert trends.lookup_model_trades("SIGNA Premier", counts) == 7
    assert trends.lookup_model_trades("MAGNETOM Vida", None) is None  # 통계 읽기 실패와 0건 구별

    peers = trends.traded_models_for_major(
        rows, major_code="B301", trade_counts=counts, exclude_model="MAGNETOM Vida"
    )
    assert [(p["model"], p["trades"]) for p in peers] == [("SIGNA Premier", 7)]
    assert trends.traded_models_for_major(rows, major_code="B301", trade_counts=None) == []


def test_mid_rank_percentile_handles_ties_and_requires_five_peers() -> None:
    assert trends.mid_rank_percentile(5.0, [1.0, 2.0, 3.0, 4.0]) is None
    assert trends.mid_rank_percentile(3.0, [1.0, 2.0, 3.0, 4.0, 5.0]) == 50.0
    assert trends.mid_rank_percentile(2.0, [2.0, 2.0, 2.0, 2.0, 2.0]) == 50.0
    assert trends.mid_rank_percentile(2.0, [2.0, 2.0, 2.0, 4.0, 6.0]) == 30.0
    assert trends.mid_rank_percentile(0.5, [1.0, 2.0, 3.0, 4.0, 5.0]) == 0.0
    assert trends.mid_rank_percentile(9.0, [1.0, 2.0, 3.0, 4.0, 5.0]) == 100.0

    for pct in (0.0, 24.9, 25.0, 50.0, 75.0, 75.1, 100.0):
        label = trends.position_label(pct)
        for forbidden in ("부족", "과잉", "적정", "비싸", "싸"):
            assert forbidden not in label


def _named_holding(inst, code, major, devices, beds, *, kind="상급종합병원", sido="서울"):
    return {
        "inst_id": inst,
        "inst": f"병원{inst}",
        "kind": kind,
        "sido": sido,
        "sigungu": "",
        "major_code": code,
        "major": major,
        "devices": devices,
        "beds": beds,
    }


def test_holding_comparison_for_zero_three_and_ten_peers_and_missing_beds() -> None:
    # 0 peers
    only_me = [_named_holding("ME", "A206", "심전도감시기", 40, 500)]
    comp0 = trends.holding_comparison(only_me, "ME", unit="per_100_beds")
    assert comp0 is not None and comp0.peer_count == 0
    assert comp0.chart_items == () and len(comp0.few_peer_items) == 1 and comp0.missing_items == ()

    # 3 peers (예: 같은 시도만 고름) -> 백분위 미계산, few_peer_items 로 이동
    rows3 = [
        _named_holding("ME", "A206", "심전도감시기", 40, 500),
        _named_holding("P1", "A206", "심전도감시기", 30, 500),
        _named_holding("P2", "A206", "심전도감시기", 50, 500),
        _named_holding("P3", "A206", "심전도감시기", 40, None),  # 병상 없음
        _named_holding("P1", "D202", "인공호흡기", 10, 500),
        _named_holding("P2", "D202", "인공호흡기", 12, 500),
    ]
    comp3 = trends.holding_comparison(rows3, "ME", unit="per_100_beds")
    assert comp3 is not None and comp3.peer_count == 3
    assert comp3.chart_items == ()
    assert len(comp3.few_peer_items) == 1
    assert comp3.few_peer_items[0].percentile is None
    assert comp3.few_peer_items[0].holder_count == 2  # 병상 없는 P3 제외
    assert [name for name, _ in comp3.few_peer_items[0].peer_values] == ["병원P2", "병원P1"]
    assert len(comp3.missing_items) == 1 and comp3.missing_items[0].holder_pct == 67

    # 10 peers + 큰 장비(MRI)는 병상당 그림 맨 아래, 대수 그림에서는 원래 정렬
    rows10 = [
        _named_holding("ME", "A206", "심전도감시기", 10, 500),         # 2.0 / 100병상 (가장 적은 쪽 -> gap 50)
        _named_holding("ME", "D201", "보육기", 5, 500),              # 1.0 / 100병상 (가운데 근처)
        _named_holding("ME", "B301", "자기공명영상진단기", 10, 500),  # 2.0 / 100병상 (gap 50 이지만 큰 장비 -> 맨 아래)
    ]
    for i in range(1, 11):
        rows10.append(_named_holding(f"P{i}", "A206", "심전도감시기", 15 + i, 500))
        rows10.append(_named_holding(f"P{i}", "D201", "보육기", i, 500))
        rows10.append(_named_holding(f"P{i}", "B301", "자기공명영상진단기", 2, 500))
        if i <= 8:  # 8/10 = 80% 보유, 우리 0대
            rows10.append(_named_holding(f"P{i}", "D202", "인공호흡기", 10, 500))
        if i <= 4:  # 4/10 = 40% -> 절반 미만이라 미보유 목록에서 제외
            rows10.append(_named_holding(f"P{i}", "D205", "제세동기", 5, 500))

    comp10_bed = trends.holding_comparison(rows10, "ME", unit="per_100_beds", sort_by="gap")
    assert comp10_bed is not None and comp10_bed.peer_count == 10
    assert [i.major for i in comp10_bed.chart_items] == ["심전도감시기", "보육기", "자기공명영상진단기"]
    assert comp10_bed.chart_items[-1].count_recommended is True
    assert [(m.major, m.holder_pct) for m in comp10_bed.missing_items] == [("인공호흡기", 80)]

    comp10_count = trends.holding_comparison(rows10, "ME", unit="count", sort_by="gap")
    assert comp10_count is not None
    # 대수 기준에서는 MRI 가 맨 아래로 밀리지 않는다
    assert comp10_count.chart_items[-1].major == "보육기"

    # 우리 병원 병상 없음 -> 병상당은 my_beds_missing, 대수는 정상 계산
    no_bed_rows = [
        _named_holding("ME", "A206", "심전도감시기", 20, None),
        *(_named_holding(f"P{i}", "A206", "심전도감시기", 10 + i, 500) for i in range(1, 7)),
    ]
    nb_bed = trends.holding_comparison(no_bed_rows, "ME", unit="per_100_beds")
    assert nb_bed is not None and nb_bed.my_beds_missing is True and nb_bed.chart_items == ()
    nb_cnt = trends.holding_comparison(no_bed_rows, "ME", unit="count")
    assert nb_cnt is not None and nb_cnt.my_beds_missing is False and len(nb_cnt.chart_items) == 1


def test_gap_order_puts_common_equipment_before_rare() -> None:
    rows = [
        _named_holding("ME", "R1", "드문 장비", 5, 1000),  # 가운데 값 0.1/100병상, 차이는 가장 크다
        _named_holding("ME", "H1", "절반 미만 장비", 90, 1000),
        _named_holding("ME", "C1", "흔한 장비", 13, 1000),
    ]
    for i in range(1, 13):
        rows.append(_named_holding(f"P{i}", "R1", "드문 장비", 1, 1000))
        rows.append(_named_holding(f"P{i}", "C1", "흔한 장비", 10 + i, 1000))
        if i <= 5:
            rows.append(_named_holding(f"P{i}", "H1", "절반 미만 장비", 20, 1000))
    for unit in ("per_100_beds", "count"):
        comp = trends.holding_comparison(rows, "ME", unit=unit)
        assert comp is not None
        assert comp.chart_items[0].major == "흔한 장비" and len(comp.chart_items) == 3  # 뒤로 보낼 뿐 숨기지 않는다


def test_equipment_holding_detail_rank_truncation_and_zero_owned() -> None:
    rows = [_named_holding("ME", "A206", "심전도감시기", 5, 500)]
    for i in range(1, 50):  # 49개 비교 병원(모두 우리보다 많음 -> 우리 순위 50위, 상위 40 제한에도 우리 병원 포함)
        rows.append(_named_holding(f"P{i:02d}", "A206", "심전도감시기", 10 + i, 500))
    rows.append(_named_holding("P_NOBED", "A206", "심전도감시기", 20, None))

    detail = trends.equipment_holding_detail(rows, "ME", "A206", unit="per_100_beds", limit=40)
    assert detail is not None
    assert detail["rank"] == 50 and detail["ranked_total"] == 50
    assert detail["excluded_no_beds"] == 1
    assert detail["truncated"] is True and len(detail["hospitals"]) == 41  # 40곳 + 우리
    assert detail["hospitals"][-1]["is_me"] and len(detail["all_hospitals"]) == 50

    # 우리 병원이 0대인 장비 상세
    missing_rows = [
        _named_holding("ME", "A206", "심전도감시기", 5, 500),
        *(_named_holding(f"P{i}", "D202", "인공호흡기", 10 + i, 500) for i in range(1, 6)),
    ]
    miss_detail = trends.equipment_holding_detail(missing_rows, "ME", "D202", unit="count")
    assert miss_detail is not None
    assert miss_detail["my_devices"] == 0 and miss_detail["rank"] is None
    assert miss_detail["peer_holder_count"] == 5 and miss_detail["holder_pct"] == 100
    assert len(miss_detail["hospitals"]) == 5
