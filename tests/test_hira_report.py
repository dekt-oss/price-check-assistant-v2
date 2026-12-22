import csv
import json
import shutil
from pathlib import Path

import pandas as pd
import pytest

from purchase_price.scripts import build_hira_report as builder
from purchase_price.services import hira_report as report
from purchase_price.services.hira_report import ReportStatus

HEADER = ["암호화요양기호", "요양기관명", "종별", "시도", "시군구", "대분류", "대분류코드", "세분류", "세분류코드", "모델명",
          "허가번호", "장비수"]
CSV_NAME = "의료장비_상세_현황_20251231.csv"


def _row(inst, permit, minor_code="A20600", minor="심전도감시기", major="심전도감시기", count=1):
    return [inst, f"병원{inst}", "의원", "서울", "종로구", major, minor_code[:4], minor, minor_code, "M1", permit, count]


def _source(folder: Path, rows, name=CSV_NAME) -> Path:
    path = folder / name
    pd.DataFrame(rows, columns=HEADER).to_csv(path, index=False, encoding="cp949")
    return path


@pytest.fixture
def built(tmp_path, monkeypatch):
    """가짜 원본 행으로 조회표를 만들고 조회 함수가 그 표를 읽게 한다."""

    def run(rows) -> Path:
        output = tmp_path / "hira_report"
        monkeypatch.setattr(report, "DEFAULT_DATA_DIR", output)
        builder.main([str(_source(tmp_path, rows))])
        report._load.cache_clear()
        return output

    yield run
    report._load.cache_clear()


def _read(path: Path):
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.reader(file))


# --- 허가번호 정리 ---


@pytest.mark.parametrize("text", ["제인 23-5024 호", "제인23-5024호", "제인23-5024", " 제인\u00a023-5024\n호 "])
def test_permit_key_accepts_the_same_number_in_every_spacing(text) -> None:
    assert report.permit_key(text) == "제인23-5024"


@pytest.mark.parametrize("text", [
    None, "", "  ", "호", "임시23-A1-1", "제9호", "D 제허 25-9 호", "체외제허23-1호", "제허23-0호", "제허23-000",
    "제허2023-1호", "제허23-1호호", "제허23-1호외", "제허２３-1호",
])
def test_permit_key_does_not_repair_other_shapes(text) -> None:
    assert report.permit_key(text) is None


# --- 자료 만들기 ---


def test_build_aggregates_sorts_and_renames_missing_minor(built) -> None:
    output = built([
        _row("A", "제허 23-2 호", "C30400", "없음", major="로봇보조 보행치료기", count=2),
        _row("B", "제허23-2호", count=3),
        _row("B", "제허23-2호", count=4),  # 같은 기관의 두 번째 행
        _row("A", "수신23-1호"),
        _row("C", "임시23-A1-1", count=5),  # 허가번호 표에서는 빠지고 분류 표에는 남는다
        _row("C", None),
    ])
    assert _read(output / "permits.csv") == [
        report.PERMIT_COLUMNS,
        ["수신23-1", "A20600", "1", "1", "1", "1"],
        ["제허23-2", "A20600", "2", "1", "7", "2"],
        ["제허23-2", "C30400", "1", "1", "2", "2"],
    ]
    assert _read(output / "classes.csv") == [
        report.CLASS_COLUMNS,
        ["A206", "심전도감시기", "A20600", "심전도감시기", "3", "14"],
        ["C304", "로봇보조 보행치료기", "C30400", "로봇보조 보행치료기", "1", "2"],
    ]
    assert json.loads((output / "meta.json").read_text(encoding="utf-8")) == {
        "source": builder.SOURCE, "data_as_of": "2025-12-31", "source_rows": 6, "used_rows": 4,
        "skipped_rows": 2, "permits": 2, "permit_class_rows": 3, "classes": 2,
    }


def test_same_rows_give_the_same_bytes_in_any_order(built) -> None:
    rows = [_row(i, f"제허23-{n}호", code) for i in "ABC" for n in (1, 2, 10) for code in ("A20600", "A20700")]
    first = {p.name: p.read_bytes() for p in built(rows).iterdir()}
    second = {p.name: p.read_bytes() for p in built(rows[::-1]).iterdir()}
    assert first == second and set(first) == {"permits.csv", "classes.csv", "meta.json"}
    assert not any(b"\r" in content for content in first.values())


def test_failed_build_keeps_the_old_files(tmp_path, built, monkeypatch) -> None:
    output = built([_row("A", "제허23-1호")])
    before = {p.name: p.read_bytes() for p in output.iterdir()}
    new = _source(tmp_path, [_row("A", "제허23-9호")])

    def broken(_directory):
        raise report.HiraReportDataError("검사 실패")

    with monkeypatch.context() as patch:
        patch.setattr(report, "check_data", broken)
        with pytest.raises(SystemExit):
            builder.main([str(new)])
    assert {p.name: p.read_bytes() for p in output.iterdir()} == before

    real_rename = Path.rename

    for error, raised in ((OSError("바꿔 넣기 실패"), SystemExit), (KeyboardInterrupt(), KeyboardInterrupt)):

        def rename(self, target, error=error):
            if self.name == "new":
                raise error
            return real_rename(self, target)

        with monkeypatch.context() as patch:
            patch.setattr(Path, "rename", rename)
            with pytest.raises(raised):
                builder.main([str(new)])
        assert {p.name: p.read_bytes() for p in output.iterdir()} == before
    assert not list(tmp_path.glob(".hira_report-*"))


@pytest.mark.parametrize(("rows", "message"), [
    ([_row(None, "제허23-1호")], "빈 행"),
    ([_row("A", "제허23-1호", minor="")], "빈 행"),
    ([_row("A", "모름")], "허가번호가 하나도"),
    ([_row("A", "제허23-1호"), _row("B", "제허23-1호", minor="다른 이름")], "이름이 여러 개"),
    ([_row("A", "제허23-1호", count=-1)], "negative"),
])
def test_broken_source_stops_the_build(tmp_path, monkeypatch, rows, message) -> None:
    output = tmp_path / "out"
    monkeypatch.setattr(report, "DEFAULT_DATA_DIR", output)
    with pytest.raises(SystemExit, match=message):
        builder.main([str(_source(tmp_path, rows))])
    assert not output.exists()


def test_data_date_comes_from_the_file_name() -> None:
    assert builder.data_date("15051055_의료장비_20251231.csv").isoformat() == "2025-12-31"
    for name in ("의료장비.csv", "의료장비_20251341.csv", "의료장비_20241231_20251231.csv"):
        with pytest.raises(ValueError, match="기준일"):
            builder.data_date(name)


# --- 상태 판정 ---


def test_one_institution_in_two_classes_is_counted_once(built) -> None:
    built([_row("A", "제허23-1호", "A20700", "홀터감시기"), _row("A", "제허23-1호")])
    result = report.lookup_permit("제허23-1호")
    assert result.institutions == 1 and result.status is ReportStatus.FEW
    assert [c.minor_code for c in result.classes] == ["A20600", "A20700"]  # 행 수가 같으면 코드 순


@pytest.mark.parametrize(("institutions", "status"), [(2, ReportStatus.FEW), (3, ReportStatus.FOUND)])
def test_institution_boundary(built, institutions, status) -> None:
    built([_row(i, "제허23-1호") for i in range(institutions)])
    assert report.lookup_permit("제허23-1호").status is status


@pytest.mark.parametrize(("top", "status"), [(89, ReportStatus.MIXED), (90, ReportStatus.FOUND)])
def test_share_boundary(built, top, status) -> None:
    built([_row(i, "제허23-1호", *(("C10100", "적외선조사기") if i < top else ())) for i in range(100)])
    result = report.lookup_permit("제허23-1호")
    assert (result.status, result.top_share) == (status, top / 100)
    assert result.classes[0].minor_code == "C10100"  # 코드 순이 아니라 행 수가 많은 순


def test_few_institutions_wins_over_split_classes(built) -> None:
    built([_row("A", "제허23-1호"), _row("B", "제허23-1호", "A20700", "홀터감시기")])
    result = report.lookup_permit("제허23-1호")
    assert result.status is ReportStatus.FEW and result.top_share == 0.5


# --- 자료 오류는 "사례 없음"이 아니다 ---


def _cut_last_line(folder: Path, name: str) -> None:
    lines = (folder / name).read_text(encoding="utf-8").splitlines(keepends=True)
    (folder / name).write_text("".join(lines[:-1]), encoding="utf-8")


def _replace(folder: Path, name: str, old: str, new: str) -> None:
    text = (folder / name).read_text(encoding="utf-8")
    assert old in text
    (folder / name).write_text(text.replace(old, new, 1), encoding="utf-8")


@pytest.mark.parametrize("damage", [
    lambda d: shutil.rmtree(d),
    lambda d: (d / "permits.csv").unlink(),
    lambda d: (d / "classes.csv").unlink(),
    lambda d: (d / "meta.json").unlink(),
    lambda d: (d / "permits.csv").write_bytes(b""),
    lambda d: (d / "permits.csv").write_bytes(b"\xff\xfe\x00"),
    lambda d: (d / "meta.json").write_text("[]", encoding="utf-8"),
    lambda d: _replace(d, "permits.csv", "permit_key", "permit"),
    lambda d: _replace(d, "classes.csv", "institutions", "count"),
    lambda d: _replace(d, "permits.csv", "제허23-1,", "제허23-X,"),
    lambda d: _replace(d, "permits.csv", "A20600,1,", "A20600,0,"),
    lambda d: _cut_last_line(d, "permits.csv"),
    lambda d: _cut_last_line(d, "classes.csv"),
])
def test_missing_or_broken_data_raises(built, damage) -> None:
    damage(built([_row("A", "제허23-1호"), _row("A", "제허23-2호", "A20700", "홀터감시기")]))
    for call in (lambda: report.lookup_permit("제허99-9호"), lambda: report.search_classes("없는이름"), report.load_meta):
        with pytest.raises(report.HiraReportDataError):
            call()


# --- 커밋한 실제 자료(2025-12-31). 자료를 갱신하면 기대값도 같은 PR 에서 고친다 ---


@pytest.mark.parametrize(("text", "status", "institutions", "codes", "share"), [
    ("제인 23-5024 호", ReportStatus.FOUND, 1384, ["A24300"], 1.0),
    ("제허14-388", ReportStatus.FOUND, 3927, ["F20400", "F20500"], 0.9997),
    ("제허97-91호", ReportStatus.MIXED, 6087, ["C10100", "F20200"], 0.739),
    ("수신00-1181호", ReportStatus.FEW, 1, ["A10901"], 1.0),
    ("수신00-143호", ReportStatus.FEW, 2, ["A21201", "A21301"], 0.5),
    ("제허99-99999호", ReportStatus.NOT_FOUND, 0, [], None),
    ("임시23-A1-1", ReportStatus.UNSUPPORTED, 0, [], None),
    ("", ReportStatus.UNSUPPORTED, 0, [], None),
])
def test_real_data_lookup(text, status, institutions, codes, share) -> None:
    result = report.lookup_permit(text)
    assert (result.permit, result.status, result.institutions) == (text, status, institutions)
    assert [c.minor_code for c in result.classes] == codes
    assert result.top_share == (None if share is None else pytest.approx(share, abs=0.001))


def test_real_data_names_and_totals() -> None:
    first = report.lookup_permit("제인 23-5024 호").classes[0]
    assert (first.major, first.minor) == ("지속적 혈압측정기", "지속적 혈압측정기")
    assert report.lookup_permit(None).status is ReportStatus.UNSUPPORTED
    assert report.load_meta().data_as_of == "2025-12-31"
    statuses = [report.lookup_permit(key).status for key in report._load(report.DEFAULT_DATA_DIR).permits]
    assert [statuses.count(s) for s in (ReportStatus.FOUND, ReportStatus.MIXED, ReportStatus.FEW)] == [8472, 728, 3991]


@pytest.mark.parametrize(("text", "count"), [("인공호흡", 1), ("초음파", 8), ("환자감시", 0), ("인퓨전", 0), (" ", 0)])
def test_real_data_class_search(text, count) -> None:
    assert len(report.search_classes(text)) == count


def test_class_search_ignores_spacing_and_case_and_honours_limit() -> None:
    assert [r.minor_code for r in report.search_classes("지속적혈압")] == ["A24300"]
    assert report.search_classes("eecp") == report.search_classes("EECP") != ()
    assert len(report.search_classes("기", limit=3)) == 3


def test_committed_files_have_no_institution_columns_and_match_the_writer(tmp_path) -> None:
    folder = report.DEFAULT_DATA_DIR
    assert {p.name for p in folder.iterdir()} == {"permits.csv", "classes.csv", "meta.json"}
    assert _read(folder / "permits.csv")[0] == report.PERMIT_COLUMNS
    assert _read(folder / "classes.csv")[0] == report.CLASS_COLUMNS
    # 원본 없이 확인할 수 있는 만큼: 커밋한 자료를 스크립트로 다시 쓰면 글자까지 같다.
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    frames = [pd.read_csv(folder / name, dtype=str) for name in ("permits.csv", "classes.csv")]
    builder.write(*frames, meta, tmp_path / "again")
    for path in folder.iterdir():
        assert (tmp_path / "again" / path.name).read_text(encoding="utf-8") == path.read_text(encoding="utf-8")
