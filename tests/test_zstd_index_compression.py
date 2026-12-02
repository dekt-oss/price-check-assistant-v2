"""zstd R2 indexes (plan docs/plans/2026-12-02-zstd-index-compression.md)."""

from __future__ import annotations

import gzip
import hashlib
import io
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
import zstandard
from botocore.exceptions import ClientError

from purchase_price.scripts import recompress_r2_index as rc
from purchase_price.storage import streaming_gzip
from purchase_price.storage.r2 import R2IntegrityError
from purchase_price.storage.r2_mfds_identity_index import R2MfdsIdentityIndexStore
from purchase_price.storage.r2_serving_index import R2ServingIndexRef, R2ServingIndexStore


class FakeClient:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, dict[str, str], dict]] = {}

    def head_object(self, *, Bucket: str, Key: str):  # noqa: N803
        if Key not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "HeadObject")
        body, metadata, _ = self.objects[Key]
        return {"ContentLength": len(body), "Metadata": metadata}

    def put_object(self, *, Bucket: str, Key: str, Body, Metadata: dict[str, str], **kwargs):  # noqa: N803
        body = Body.read() if hasattr(Body, "read") else Body
        self.objects[Key] = (body, dict(Metadata), kwargs)
        return {}

    def get_object(self, *, Bucket: str, Key: str):  # noqa: N803
        body, metadata, _ = self.objects[Key]
        return {"Body": io.BytesIO(body), "Metadata": metadata, "ContentLength": len(body)}


def _index(tmp_path: Path) -> Path:
    source = tmp_path / "index.sqlite"
    source.write_bytes(os.urandom(300_000) + b"sqlite page " * 200_000)
    return source


@pytest.fixture(params=["parallel", "serial"])
def mode(request, monkeypatch) -> str:
    monkeypatch.setenv(streaming_gzip.PARALLEL_ENV, "1" if request.param == "parallel" else "0")
    return request.param


@pytest.mark.parametrize(
    "make_store",
    [
        lambda client: R2ServingIndexStore(client=client, bucket="bucket"),
        lambda client: R2MfdsIdentityIndexStore(client=client, bucket="bucket"),
    ],
    ids=["track-b", "mfds"],
)
def test_zstd_index_round_trips_with_its_own_key_and_metadata(make_store, mode, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv(streaming_gzip.COMPRESSION_ENV, "zstd")
    client = FakeClient()
    store = make_store(client)
    source = _index(tmp_path)

    with streaming_gzip.collect_download_stats() as stats:
        ref = store.put_sqlite(source)
        store.download_sqlite(ref, tmp_path / "restored.sqlite")

    assert ref.key.endswith(".sqlite.zst")
    body, metadata, put_kwargs = client.objects[ref.key]
    assert metadata["compression"] == "zstd"
    assert "ContentEncoding" not in put_kwargs  # no HTTP layer may decode it on the way
    assert zstandard.ZstdDecompressor().decompressobj().decompress(body) == source.read_bytes()
    assert (tmp_path / "restored.sqlite").read_bytes() == source.read_bytes()
    assert ref.sha256 == hashlib.sha256(source.read_bytes()).hexdigest()
    assert stats[-1]["compression"] == "zstd" and stats[-1]["mode"] == mode


def test_without_the_switch_publishing_is_byte_for_byte_the_old_gzip(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv(streaming_gzip.COMPRESSION_ENV, raising=False)
    client = FakeClient()
    source = _index(tmp_path)
    ref = R2ServingIndexStore(client=client, bucket="bucket").put_sqlite(source)

    body, metadata, put_kwargs = client.objects[ref.key]
    assert ref.key.endswith(".sqlite.gz")
    assert "compression" not in metadata
    assert put_kwargs["ContentEncoding"] == "gzip"
    before = gzip.compress(source.read_bytes(), compresslevel=6, mtime=0)
    assert body[:9] == before[:9] and body[10:] == before[10:]  # byte 9 is the platform OS code


def test_an_unknown_publish_format_fails_instead_of_falling_back(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv(streaming_gzip.COMPRESSION_ENV, "brotli")
    with pytest.raises(ValueError, match="PRICE_CHECK_INDEX_COMPRESSION"):
        R2ServingIndexStore(client=FakeClient(), bucket="bucket").put_sqlite(_index(tmp_path))


def _stored(client: FakeClient, raw: bytes, body: bytes, suffix: str, metadata: dict | None = None) -> R2ServingIndexRef:
    digest = hashlib.sha256(raw).hexdigest()
    key = f"derived/v1/track-b-serving/{digest[:2]}/{digest}.sqlite{suffix}"
    client.objects[key] = (body, {"sha256": digest, "schema": "track-b-serving-sqlite-v3", **(metadata or {})}, {})
    return R2ServingIndexRef(key=key, sha256=digest, stored_bytes=len(body), uncompressed_bytes=len(raw))


def test_bad_or_truncated_zstd_is_an_integrity_error_and_keeps_the_old_file(mode, tmp_path) -> None:
    client = FakeClient()
    store = R2ServingIndexStore(client=client, bucket="bucket")
    raw = os.urandom(500_000)
    frame = zstandard.ZstdCompressor(write_checksum=True).compress(raw)
    destination = tmp_path / "index.sqlite"
    destination.write_bytes(b"previous")

    for body in (b"not zstd at all", frame[: len(frame) // 2]):
        ref = _stored(client, raw, body, ".zst", {"compression": "zstd"})
        with pytest.raises(R2IntegrityError):
            store.download_sqlite(ref, destination)
        assert destination.read_bytes() == b"previous"
        assert list(tmp_path.glob("*.tmp")) == []


def test_key_and_metadata_must_agree_on_the_format(tmp_path) -> None:
    client = FakeClient()
    raw = b"sqlite"
    ref = _stored(client, raw, gzip.compress(raw), ".zst", {"compression": "gzip"})
    with pytest.raises(R2IntegrityError, match="compression mismatch"):
        R2ServingIndexStore(client=client, bucket="bucket").download_sqlite(ref, tmp_path / "x.sqlite")


def test_several_zstd_frames_are_read_to_the_end(tmp_path) -> None:
    client = FakeClient()
    raw = os.urandom(200_000)
    body = zstandard.ZstdCompressor().compress(raw[:100_000]) + zstandard.ZstdCompressor().compress(raw[100_000:])
    ref = _stored(client, raw, body, ".zst", {"compression": "zstd"})
    R2ServingIndexStore(client=client, bucket="bucket").download_sqlite(ref, tmp_path / "x.sqlite")
    assert (tmp_path / "x.sqlite").read_bytes() == raw


# ── recompress_r2_index ──


class FakeStates:
    def __init__(self, pointer: dict) -> None:
        self.pointer = dict(pointer)
        self.writes: list[dict] = []

    def read_json(self, name: str):
        return dict(self.pointer)

    def write_json(self, name: str, payload):
        self.pointer = dict(payload)
        self.writes.append(dict(payload))


def _published_gzip(tmp_path: Path) -> tuple[FakeClient, R2ServingIndexStore, dict]:
    client = FakeClient()
    store = R2ServingIndexStore(client=client, bucket="bucket")
    ref = store.put_sqlite(_index(tmp_path), compression="gzip")
    pointer = {
        "schema": "track-b-serving-index-pointer-v1",
        "key": ref.key,
        "sha256": ref.sha256,
        "stored_bytes": ref.stored_bytes,
        "uncompressed_bytes": ref.uncompressed_bytes,
        "row_count": 42,
        "data_as_of": "2026-11-04",
    }
    return client, store, pointer


def test_recompress_switches_only_the_wrapper_and_switches_back(tmp_path) -> None:
    client, store, pointer = _published_gzip(tmp_path)
    states = FakeStates(pointer)
    now = datetime(2026, 12, 2, 15, 0, tzinfo=UTC)

    dry = rc.recompress("track-b", "zstd", dry_run=True, state_store=states, artifact_store=store)
    assert dry["action"] == "dry-run" and states.writes == []

    out = rc.recompress("track-b", "zstd", dry_run=False, state_store=states, artifact_store=store, now=now)
    switched = states.pointer
    assert out["action"] == "switched" and switched["key"].endswith(".sqlite.zst")
    assert switched["previous_key"] == pointer["key"]
    assert "updated_at" not in switched and switched["recompressed_at"].startswith("2026-12-02")
    changed = {"key", "stored_bytes", "previous_key", "recompressed_at"}
    assert {k: v for k, v in switched.items() if k not in changed} == {
        k: v for k, v in pointer.items() if k not in changed
    }
    restored = tmp_path / "restored.sqlite"
    store.download_sqlite(R2ServingIndexRef(switched["key"], switched["sha256"], switched["stored_bytes"], 0), restored)
    assert hashlib.sha256(restored.read_bytes()).hexdigest() == pointer["sha256"]

    objects_before = len(client.objects)
    back = rc.recompress("track-b", "gzip", dry_run=False, state_store=states, artifact_store=store, now=now)
    assert back["action"] == "switched" and states.pointer["key"] == pointer["key"]
    assert len(client.objects) == objects_before  # the gzip object was reused, not uploaded again
    assert rc.recompress("track-b", "gzip", dry_run=False, state_store=states, artifact_store=store)["action"] == "already"


def test_recompress_leaves_a_pointer_a_publisher_changed_meanwhile(tmp_path) -> None:
    _client, store, pointer = _published_gzip(tmp_path)

    class RacingStates(FakeStates):
        reads = 0

        def read_json(self, name: str):
            self.reads += 1
            if self.reads > 1:  # a collector published a new index during the re-compression
                return {**self.pointer, "key": "derived/v1/track-b-serving/ab/new.sqlite.gz"}
            return dict(self.pointer)

    states = RacingStates(pointer)
    out = rc.recompress("track-b", "zstd", dry_run=False, state_store=states, artifact_store=store)
    assert out["action"].startswith("skipped") and states.writes == []


def test_switched_pointer_refuses_a_different_hash() -> None:
    class Ref:
        key, sha256, stored_bytes = "k.zst", "b" * 64, 1

    with pytest.raises(ValueError, match="hash differs"):
        rc.switched_pointer({"key": "k.gz", "sha256": "a" * 64}, Ref(), datetime.now(UTC))
