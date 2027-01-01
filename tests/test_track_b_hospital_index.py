"""Hospital-only copy of the Track B serving index: same answers as the full index, published after it, safe to fail."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from test_track_b_search_index_sync import (
    FakeArtifactStore,
    FakeStateStore,
    _line,
    _v3_file,
    store_factory,
)

from purchase_price.db import Base
from purchase_price.models import TrackBDeliveryLine
from purchase_price.scripts import sync_g2b_track_b_r2_index as sync_script
from purchase_price.services import purchase_deliveries as deliveries
from purchase_price.services import track_b_hospital_index as hospital_index
from purchase_price.services import track_b_model_stats as model_stats
from purchase_price.services.track_b_pipeline_state import (
    SERVING_INDEX_STATE_NAME,
    STATE_NAME,
    TrackBPipelineState,
)

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 12, 26)
POINTER = hospital_index.HOSPITAL_INDEX_STATE_NAME


def _source(path: Path) -> Path:
    """Full-index stand-in: hospital and other institutions, 42 and other codes, changed and cancelled orders."""

    engine = create_engine(f"sqlite+pysqlite:///{path}")
    Base.metadata.create_all(engine, tables=[TrackBDeliveryLine.__table__])
    number = 0

    def line(**changes):
        nonlocal number
        number += 1
        row = _line(
            number, title="초음파영상진단장치", product_class="초음파영상진단장치", model="Voluson E10",
            supplier="메디컬상사", when=date(2026, 5, 10),
        )
        row.demand_institution, row.detail_code, row.unit_price, row.unit = "서울대학교병원", "4220170101", 80_000_000, "대"
        row.business_name = "산부인과 초음파영상진단장치 구매"
        for name, value in changes.items():
            setattr(row, name, value)
        return row

    with Session(engine) as session, session.begin():
        session.add_all(
            [
                line(delivery_request_number="D-OK"),
                line(delivery_request_number="D-OTHER-INSTITUTION", demand_institution="경상남도"),
                line(delivery_request_number="D-OTHER-CODE", detail_code="4111540101"),
                line(delivery_request_number="D-OLD", transaction_date=date(2024, 3, 1)),
                line(delivery_request_number="D-CONFLICT", identity_conflict=True),
                line(delivery_request_number="D-UNNAMED", model_name="수요기관규격", model_key=None),
                # 1차 납품 뒤 최신 차수가 취소(수량 0): 이전 차수를 가려 둘 다 없다.
                line(delivery_request_number="D-CANCEL", quantity=1),
                line(
                    delivery_request_number="D-CANCEL", quantity=0, change_order="01", change_order_number=1,
                    item_sha256="c" * 64,
                ),
            ]
        )
        session.flush()
    with engine.begin() as connection:
        model_stats.ensure_model_stats(connection, trade_rows=8)
    engine.dispose()
    return path


def _table(path: Path) -> list[tuple]:
    with sqlite3.connect(path) as db:
        return db.execute(
            "SELECT delivery_request_number, change_order_number, detail_code FROM track_b_delivery_lines"
        ).fetchall()


def test_copy_answers_the_four_readers_like_the_full_index(tmp_path: Path) -> None:
    source = _source(tmp_path / "full.sqlite")
    copy = tmp_path / "copy.sqlite"
    assert hospital_index.build(source, copy) == {"rows": 6, "models": 1}

    # 병원이 아닌 기관과 42 밖의 줄은 없고, 다른 기간·충돌·취소·변경차수 줄은 그대로 있다.
    assert {row[0] for row in _table(copy)} == {
        "D-OK", "D-OLD", "D-CONFLICT", "D-UNNAMED", "D-CANCEL",
    }
    assert len(_table(copy)) == 6
    assert all(row[2].startswith("42") for row in _table(copy))

    original = deliveries.read_deliveries(source, today=TODAY)
    assert [row["delivery_request_number"] for row in original] == ["D-OK"]  # 취소된 최신 차수가 이전 차수를 가린다
    assert deliveries.read_deliveries(copy, today=TODAY) == original
    assert deliveries.unnamed_deliveries(copy, "4220170101", "메디컬상사") == deliveries.unnamed_deliveries(
        source, "4220170101", "메디컬상사"
    )
    assert [r["delivery_request_number"] for r in deliveries.unnamed_deliveries(copy, "4220170101")] == ["D-UNNAMED"]
    stats = model_stats.read_model_stats(source, expected_rows=None)
    assert stats and model_stats.read_model_stats(copy, expected_rows=None) == stats

    trends = tmp_path / "trends.sqlite"
    with sqlite3.connect(trends) as db:
        db.execute("CREATE TABLE trends (major, model)")
        db.executemany("INSERT INTO trends VALUES (?, ?)", [("초음파", f"m{i}") for i in range(3)])
    assert deliveries.equipment_codes(trends, model_stats.read_model_stats(copy, expected_rows=None)) == (
        deliveries.equipment_codes(trends, stats)
    )


def test_same_source_builds_the_same_copy_and_an_old_index_without_the_model_table_copies_none(tmp_path: Path) -> None:
    source = _source(tmp_path / "full.sqlite")
    hospital_index.build(source, tmp_path / "a.sqlite")
    hospital_index.build(source, tmp_path / "b.sqlite")
    dump = lambda path: list(sqlite3.connect(path).iterdump())  # noqa: E731
    assert dump(tmp_path / "a.sqlite") == dump(tmp_path / "b.sqlite")

    with sqlite3.connect(source) as db:
        db.execute(f"DROP TABLE {model_stats.MODEL_STATS_TABLE}")
        db.execute(f"DROP TABLE {model_stats.MODEL_STATS_META}")
    assert hospital_index.build(source, tmp_path / "c.sqlite") == {"rows": 6, "models": 0}
    assert model_stats.read_model_stats(tmp_path / "c.sqlite", expected_rows=None) is None


class RecordingState(FakeStateStore):
    def __init__(self, payloads: dict | None = None, events: list | None = None) -> None:
        super().__init__(payloads or {})
        self.events = events if events is not None else []

    def write_json(self, name: str, payload: object) -> None:
        self.events.append(("write", name))
        super().write_json(name, payload)


class RecordingArtifacts(FakeArtifactStore):
    def __init__(self, tmp_path: Path, events: list) -> None:
        super().__init__({}, tmp_path)
        self.events = events

    def delete(self, key: str) -> None:
        self.events.append(("delete", key))
        super().delete(key)


def _publish(state, artifacts, source: Path, sha: str, as_of: str | None = "2026-12-30"):
    return hospital_index.publish(
        state_store=state, artifact_store=artifacts, source_db=source, source_sha256=sha, data_as_of=as_of
    )


def test_publish_uploads_once_per_source_and_only_refreshes_the_pointer_when_the_date_moves(tmp_path: Path) -> None:
    source = _source(tmp_path / "full.sqlite")
    events: list = []
    state, artifacts = RecordingState(events=events), RecordingArtifacts(tmp_path / "up", events)

    first = _publish(state, artifacts, source, "a" * 64)
    assert first["status"] == "PUBLISHED" and first["rows"] == 6
    pointer = state.payloads[POINTER]
    assert (pointer["source_sha256"], pointer["format_version"], pointer["data_as_of"]) == (
        "a" * 64, hospital_index.HOSPITAL_INDEX_VERSION, "2026-12-30",
    )
    assert _publish(state, artifacts, source, "a" * 64)["status"] == "UNCHANGED"
    assert _publish(state, artifacts, source, "a" * 64, "2027-01-02")["status"] == "POINTER_REFRESHED"
    assert len(artifacts.uploads) == 1
    assert state.payloads[POINTER]["data_as_of"] == "2027-01-02" and state.payloads[POINTER]["key"] == pointer["key"]

    # 형식 버전이 다르면 같은 원본이라도 다시 올린다.
    state.payloads[POINTER] = {**state.payloads[POINTER], "format_version": "old"}
    assert _publish(state, artifacts, source, "a" * 64)["status"] == "PUBLISHED"
    assert len(artifacts.uploads) == 2


def test_the_previous_copy_is_deleted_only_after_the_new_pointer_and_never_when_the_key_is_unchanged(
    tmp_path: Path,
) -> None:
    source = _source(tmp_path / "full.sqlite")
    events: list = []
    state, artifacts = RecordingState(events=events), RecordingArtifacts(tmp_path / "up", events)
    _publish(state, artifacts, source, "a" * 64)
    old_key = state.payloads[POINTER]["key"]
    events.clear()
    _publish(state, artifacts, source, "b" * 64)
    assert events == [("write", POINTER), ("delete", old_key)]

    same_key = state.payloads[POINTER]["key"]
    artifacts.put_sqlite = lambda path: SimpleNamespace(key=same_key, sha256="0" * 64, stored_bytes=1, uncompressed_bytes=1)
    events.clear()
    _publish(state, artifacts, source, "c" * 64)
    assert events == [("write", POINTER)]

    def refuse(_key: str) -> None:
        raise PermissionError("no delete")

    artifacts.delete = refuse  # 정리 실패는 새 사본을 막지 않는다
    state.payloads[POINTER] = {**state.payloads[POINTER], "key": "derived/v1/track-b-hospital/zz/old.sqlite.gz"}
    assert _publish(state, artifacts, source, "d" * 64)["status"] == "PUBLISHED"


def _sync(monkeypatch, tmp_path: Path, state, artifacts, name: str, factory=None) -> tuple[dict, object]:
    factory = factory or store_factory(artifacts, tmp_path)
    monkeypatch.setattr(sync_script, "Settings", lambda: SimpleNamespace(r2_configured=True))
    monkeypatch.setattr(sync_script.R2OperationalStateStore, "from_settings", lambda _s: state)
    monkeypatch.setattr(sync_script.R2RawEvidenceReader, "from_settings", lambda _s: object())
    monkeypatch.setattr(sync_script.R2ServingIndexStore, "from_settings", factory)
    output = tmp_path / name
    assert sync_script.sync(max_bootstrap_objects=10, output=output) == 0
    return json.loads(output.read_text(encoding="utf-8")), factory.hospital


def _published_state(tmp_path: Path) -> tuple[FakeStateStore, FakeArtifactStore]:
    key = "derived/v1/track-b-serving/aa/previous.sqlite.gz"
    state = FakeStateStore(
        {
            STATE_NAME: TrackBPipelineState.bootstrap().to_payload(),
            SERVING_INDEX_STATE_NAME: {
                "schema": sync_script.POINTER_SCHEMA, "key": key, "sha256": "a" * 64, "stored_bytes": 1,
                "uncompressed_bytes": 1,
            },
        }
    )
    return state, FakeArtifactStore({key: _v3_file(tmp_path / "previous.sqlite")}, tmp_path)


def test_sync_publishes_the_copy_after_the_main_index_and_on_no_change_only_when_it_is_missing_or_stale(
    tmp_path: Path, monkeypatch
) -> None:
    state, artifacts = _published_state(tmp_path)
    first, hospital = _sync(monkeypatch, tmp_path, state, artifacts, "first.json")
    assert first["status"] == "SUCCESS" and first["hospital_index"]["status"] == "PUBLISHED"
    main_sha = state.payloads[SERVING_INDEX_STATE_NAME]["sha256"]
    assert state.payloads[POINTER]["source_sha256"] == main_sha and len(hospital.uploads) == 1

    second, hospital = _sync(monkeypatch, tmp_path, state, artifacts, "second.json")
    assert second["status"] == "NO_CHANGE" and second["hospital_index"]["status"] == "UNCHANGED"
    assert hospital.uploads == []  # 새 공장 가짜: 다시 올리지 않았다

    del state.payloads[POINTER]  # 사본 포인터가 아직 없는 첫 게시 전
    third, hospital = _sync(monkeypatch, tmp_path, state, artifacts, "third.json")
    assert third["status"] == "NO_CHANGE" and third["hospital_index"]["status"] == "PUBLISHED" and len(hospital.uploads) == 1

    state.payloads[POINTER] = {**state.payloads[POINTER], "source_sha256": "f" * 64}  # 원본이 달라졌다
    fourth, hospital = _sync(monkeypatch, tmp_path, state, artifacts, "fourth.json")
    assert fourth["hospital_index"]["status"] == "PUBLISHED" and len(hospital.uploads) == 1
    assert state.payloads[POINTER]["source_sha256"] == main_sha


def _raise(error: Exception):
    def fail(*_args, **_keywords):
        raise error

    return fail


@pytest.mark.parametrize("broken", ["build", "upload", "pointer", "store"])
def test_any_failure_of_the_copy_is_reported_and_never_fails_or_blocks_the_main_index(
    tmp_path: Path, monkeypatch, broken: str
) -> None:
    state, artifacts = _published_state(tmp_path)
    factory = store_factory(artifacts, tmp_path)
    if broken == "build":
        monkeypatch.setattr(hospital_index, "build", _raise(sqlite3.OperationalError("disk")))
    if broken == "upload":
        factory.hospital.put_sqlite = _raise(OSError("r2"))
    if broken == "pointer":
        plain_write = state.write_json
        state.write_json = lambda name, payload: (
            _raise(PermissionError("denied"))() if name == POINTER else plain_write(name, payload)
        )
    if broken == "store":
        hospital = factory.hospital
        plain = factory
        factory = lambda settings, **keywords: _raise(RuntimeError("no bucket"))() if keywords else plain(settings)  # noqa: E731
        factory.hospital = hospital
    result, _ = _sync(monkeypatch, tmp_path, state, artifacts, "out.json", factory)
    assert result["status"] == "SUCCESS" and result["hospital_index"]["status"] == "FAILED"
    assert result["hospital_index"]["error"]
    assert state.payloads[SERVING_INDEX_STATE_NAME]["key"] != "derived/v1/track-b-serving/aa/previous.sqlite.gz"


def test_snapshot_reads_the_copy_and_only_falls_back_to_the_full_index_before_the_first_publish(
    tmp_path: Path, monkeypatch
) -> None:
    from purchase_price.services import equipment_radar, track_b_r2_quote_index

    full = []
    monkeypatch.setattr(
        track_b_r2_quote_index, "_local_index_snapshot", lambda settings: full.append(1) or (tmp_path / "full", {"k": 1})
    )
    seen = {}

    def download(settings, cache_dir, **keywords):
        seen.update(keywords)
        return found[0]

    monkeypatch.setattr(equipment_radar, "download_current", download)
    found = [(tmp_path / "copy.sqlite", {"data_as_of": "2026-12-30"})]
    assert hospital_index.hospital_snapshot(object(), tmp_path) == found[0] and full == []
    assert seen["state_name"] == POINTER and seen["prefix"] == hospital_index.HOSPITAL_INDEX_PREFIX
    assert seen["schema"] == hospital_index.HOSPITAL_INDEX_SCHEMA

    found[0] = None  # 사본 포인터가 아직 없다
    assert hospital_index.hospital_snapshot(object(), tmp_path) == (tmp_path / "full", {"k": 1}) and full == [1]

    def down(*_a, **_k):
        raise ConnectionError("r2")

    monkeypatch.setattr(equipment_radar, "download_current", down)  # 읽기 오류는 「자료 없음」으로 바뀌지 않는다
    with pytest.raises(ConnectionError):
        hospital_index.hospital_snapshot(object(), tmp_path)
    assert full == [1]


def test_collection_job_can_import_the_module_and_the_sync_script_without_pandas_or_streamlit() -> None:
    code = (
        "import sys\n"
        "class Block:\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        "        if name.split('.')[0] in ('pandas', 'streamlit', 'numpy', 'altair'):\n"
        "            raise ImportError('not installed in the collection job: ' + name)\n"
        "sys.meta_path.insert(0, Block())\n"
        f"sys.path.insert(0, {str(ROOT / 'src')!r})\n"
        "import purchase_price.services.track_b_hospital_index\n"
        "import purchase_price.scripts.sync_g2b_track_b_r2_index\n"
        "print('IMPORT OK')\n"
    )
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 and "IMPORT OK" in done.stdout, done.stderr


def test_an_order_is_copied_whole_when_its_newest_change_order_has_no_hospital_institution(tmp_path: Path) -> None:
    source = _source(tmp_path / "full.sqlite")
    with sqlite3.connect(source) as db:  # D-CANCEL 최신 차수(취소)의 수요기관이 비었다
        db.execute(
            "UPDATE track_b_delivery_lines SET demand_institution=NULL "
            "WHERE delivery_request_number='D-CANCEL' AND change_order_number=1"
        )
    copy = tmp_path / "copy.sqlite"
    hospital_index.build(source, copy)
    assert len([row for row in _table(copy) if row[0] == "D-CANCEL"]) == 2
    assert deliveries.read_deliveries(copy, today=TODAY) == deliveries.read_deliveries(source, today=TODAY)
    assert [r["delivery_request_number"] for r in deliveries.read_deliveries(copy, today=TODAY)] == ["D-OK"]


def test_a_failed_cleanup_of_the_previous_copy_is_reported_by_type_only(tmp_path: Path) -> None:
    source = _source(tmp_path / "full.sqlite")
    events: list = []
    state, artifacts = RecordingState(events=events), RecordingArtifacts(tmp_path / "up", events)
    assert "cleanup_error" not in _publish(state, artifacts, source, "a" * 64)

    def refuse(_key: str) -> None:
        raise PermissionError("secret-host.example")

    artifacts.delete = refuse
    result = _publish(state, artifacts, source, "b" * 64)
    assert result["status"] == "PUBLISHED" and result["cleanup_error"] == "PermissionError"
    assert "secret-host" not in str(result)


def test_an_empty_pointer_is_an_error_and_never_falls_back_to_the_full_index(tmp_path: Path, monkeypatch) -> None:
    from purchase_price.storage import r2_state
    from purchase_price.services import track_b_r2_quote_index

    full = []
    monkeypatch.setattr(track_b_r2_quote_index, "_local_index_snapshot", lambda settings: full.append(1))
    monkeypatch.setattr(
        r2_state.R2OperationalStateStore, "from_settings", classmethod(lambda cls, settings: SimpleNamespace(read_json=lambda name: {}))
    )
    with pytest.raises(KeyError):
        hospital_index.hospital_snapshot(object(), tmp_path)
    assert full == []
