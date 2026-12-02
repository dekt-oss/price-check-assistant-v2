from __future__ import annotations

import gzip
import hashlib
import io
import os
from pathlib import Path

import pytest

from purchase_price.storage.r2 import R2IntegrityError
from purchase_price.storage.streaming_gzip import write_verified_gzip_body


class _RecordingBody:
    """Like botocore's StreamingBody: read(n) only, and it records every request size."""

    def __init__(self, payload: bytes) -> None:
        self._buffer = io.BytesIO(payload)
        self.requests: list[int | None] = []

    def read(self, amount: int | None = None) -> bytes:
        self.requests.append(amount)
        return self._buffer.read(amount) if amount is not None else self._buffer.read()


def _write(body, destination: Path, sha256: str) -> Path:
    return write_verified_gzip_body(
        body,
        destination,
        expected_sha256=sha256,
        invalid_gzip_message="index is not valid gzip",
        hash_mismatch_prefix="index hash mismatch",
        chunk_bytes=64 * 1024,
    )


def test_streams_large_body_in_bounded_reads(tmp_path: Path) -> None:
    raw = os.urandom(3 * 1024 * 1024) + b"sqlite" * 200_000
    body = _RecordingBody(gzip.compress(raw, compresslevel=1))
    destination = tmp_path / "cache" / "index.sqlite"

    _write(body, destination, hashlib.sha256(raw).hexdigest())

    assert destination.read_bytes() == raw
    # Never one unbounded read of the whole object (that is what ran Production out of memory).
    assert None not in body.requests
    assert max(request for request in body.requests if request is not None) <= 1024 * 1024
    assert len(body.requests) > 3
    assert list(destination.parent.glob("*.tmp")) == []


def test_hash_mismatch_keeps_the_previous_file(tmp_path: Path) -> None:
    destination = tmp_path / "index.sqlite"
    destination.write_bytes(b"previous")

    with pytest.raises(R2IntegrityError, match="index hash mismatch: expected"):
        _write(io.BytesIO(gzip.compress(b"new data")), destination, "0" * 64)

    assert destination.read_bytes() == b"previous"
    assert list(tmp_path.glob("*.tmp")) == []


def test_invalid_gzip_raises_integrity_error(tmp_path: Path) -> None:
    with pytest.raises(R2IntegrityError, match="index is not valid gzip"):
        _write(io.BytesIO(b"not gzip at all"), tmp_path / "index.sqlite", "0" * 64)
    assert list(tmp_path.iterdir()) == []


def test_truncated_gzip_raises_integrity_error(tmp_path: Path) -> None:
    payload = gzip.compress(os.urandom(200_000))
    with pytest.raises(R2IntegrityError, match="index is not valid gzip"):
        _write(io.BytesIO(payload[: len(payload) // 2]), tmp_path / "index.sqlite", "0" * 64)
    assert list(tmp_path.iterdir()) == []


def test_index_stores_use_the_streaming_writer() -> None:
    for path in (
        "src/purchase_price/storage/r2_mfds_identity_index.py",
        "src/purchase_price/storage/r2_serving_index.py",
    ):
        source = Path(path).read_text(encoding="utf-8")
        download = source[source.index("def download_sqlite") :]
        download = download[: download.index("\n    def ", 1)]
        assert "write_verified_gzip_body(" in download
        assert ".read()" not in download
        assert "gzip.decompress" not in download


def test_written_index_is_dropped_from_the_page_cache_as_it_goes(monkeypatch, tmp_path) -> None:
    """Streamlit Cloud counts page cache against the app's memory (2026-10-09 resource-limit stop)."""

    import gzip as _gzip
    import hashlib as _hashlib
    import io as _io
    import os as _os

    from purchase_price.storage import streaming_gzip

    advised: list[int] = []
    synced: list[int] = []
    monkeypatch.setattr(_os, "posix_fadvise", lambda fd, off, length, advice: advised.append(fd), raising=False)
    monkeypatch.setattr(_os, "POSIX_FADV_DONTNEED", 4, raising=False)
    monkeypatch.setattr(_os, "fdatasync", lambda fd: synced.append(fd), raising=False)
    monkeypatch.setattr(streaming_gzip, "DROP_CACHE_EVERY_BYTES", 1000)

    raw = b"y" * 10_500
    streaming_gzip.write_verified_gzip_body(
        _io.BytesIO(_gzip.compress(raw)),
        tmp_path / "index.sqlite",
        expected_sha256=_hashlib.sha256(raw).hexdigest(),
        invalid_gzip_message="bad",
        hash_mismatch_prefix="bad",
        chunk_bytes=500,
    )

    # 10,500 bytes in 500-byte chunks: a drop every 1,000 bytes (10) plus one at the end.
    assert len(advised) == 11 and len(synced) == 11
    assert (tmp_path / "index.sqlite").read_bytes() == raw


def test_drop_file_cache_is_a_no_op_without_posix_fadvise(monkeypatch) -> None:
    import os as _os

    from purchase_price.storage.streaming_gzip import drop_file_cache

    monkeypatch.delattr(_os, "posix_fadvise", raising=False)
    drop_file_cache(0)  # must not raise


# ── Read-ahead download (cold-start plan 2026-12-02) ──

import threading  # noqa: E402
import time  # noqa: E402

from purchase_price.storage import streaming_gzip  # noqa: E402


def _read_ahead_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name == "r2-read-ahead" and t.is_alive()]


@pytest.fixture(params=["parallel", "serial"])
def mode(request, monkeypatch) -> str:
    monkeypatch.setenv(streaming_gzip.PARALLEL_ENV, "1" if request.param == "parallel" else "0")
    return request.param


def test_both_paths_restore_the_file_and_report_their_mode(mode, tmp_path: Path) -> None:
    raw = os.urandom(2 * 1024 * 1024) + b"index" * 300_000
    # Two gzip members: GzipFile keeps reading past the first one on both paths.
    payload = gzip.compress(raw[:1_000_000]) + gzip.compress(raw[1_000_000:])
    with streaming_gzip.collect_download_stats() as stats:
        _write(_RecordingBody(payload), tmp_path / "index.sqlite", hashlib.sha256(raw).hexdigest())

    assert (tmp_path / "index.sqlite").read_bytes() == raw
    assert len(stats) == 1 and stats[0]["mode"] == mode
    assert stats[0]["sha12"] == hashlib.sha256(raw).hexdigest()[:12]
    assert stats[0]["seconds"] >= stats[0]["network_wait"] >= 0
    assert _read_ahead_threads() == []


def test_hash_mismatch_and_bad_gzip_fail_the_same_on_both_paths(mode, tmp_path: Path) -> None:
    destination = tmp_path / "index.sqlite"
    destination.write_bytes(b"previous")
    with pytest.raises(R2IntegrityError, match="index hash mismatch"):
        _write(io.BytesIO(gzip.compress(b"new")), destination, "0" * 64)
    with pytest.raises(R2IntegrityError, match="index is not valid gzip"):
        _write(io.BytesIO(b"not gzip"), destination, "0" * 64)
    assert destination.read_bytes() == b"previous"
    assert list(tmp_path.glob("*.tmp")) == []
    assert _read_ahead_threads() == []


class _FailingBody:
    """Serves a few valid chunks, then the network drops."""

    def __init__(self, payload: bytes, fail_after: int) -> None:
        self._buffer = io.BytesIO(payload)
        self._left = fail_after

    def read(self, amount: int | None = None) -> bytes:
        if self._left == 0:
            raise ConnectionResetError("connection reset by peer")
        self._left -= 1
        return self._buffer.read(amount)


def test_a_network_error_reaches_the_caller_and_leaves_no_thread(mode, tmp_path: Path) -> None:
    payload = gzip.compress(os.urandom(1_000_000))
    with pytest.raises(ConnectionResetError):
        _write(_FailingBody(payload, fail_after=3), tmp_path / "index.sqlite", "0" * 64)
    assert list(tmp_path.iterdir()) == []
    assert _read_ahead_threads() == []


class _EndlessBody:
    """A body that never ends: each read returns bytes until close() is called."""

    def __init__(self, first: bytes, filler: bytes) -> None:
        self._first = first
        self._filler = filler
        self.reads = 0
        self.closed = threading.Event()

    def read(self, amount: int | None = None) -> bytes:
        self.reads += 1
        if self._first:
            data, self._first = self._first, b""
            return data
        if self.closed.is_set():
            return b""
        return self._filler

    def close(self) -> None:
        self.closed.set()


def test_a_write_failure_stops_a_reader_waiting_on_a_full_queue(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv(streaming_gzip.PARALLEL_ENV, "1")
    # A valid gzip stream the reader can keep queuing while the writer has already failed.
    stream = gzip.compress(os.urandom(4 * 1024 * 1024), compresslevel=1)
    body = _EndlessBody(stream, os.urandom(64 * 1024))
    monkeypatch.setattr(streaming_gzip, "DROP_CACHE_EVERY_BYTES", 1)

    def disk_full(_fileno: int) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(streaming_gzip, "drop_file_cache", disk_full)
    started = time.monotonic()
    with pytest.raises(OSError, match="No space left"):
        _write(body, tmp_path / "index.sqlite", "0" * 64)
    assert time.monotonic() - started < 5
    assert list(tmp_path.iterdir()) == []
    assert _read_ahead_threads() == []


def test_bad_gzip_stops_a_reader_still_pulling_from_the_network(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv(streaming_gzip.PARALLEL_ENV, "1")
    body = _EndlessBody(b"definitely not gzip", b"x" * 1024)
    started = time.monotonic()
    with pytest.raises(R2IntegrityError, match="not valid gzip"):
        _write(body, tmp_path / "index.sqlite", "0" * 64)
    assert time.monotonic() - started < 5
    assert body.closed.is_set()
    assert _read_ahead_threads() == []


def test_read_ahead_queues_at_most_its_chunk_limit_however_compressible() -> None:
    # The queue holds compressed chunks only; a slow consumer bounds the reader at max_chunks.
    body = _EndlessBody(b"", b"\0" * 1024)
    reader = streaming_gzip._ReadAhead(body, 1024, max_chunks=4)
    try:
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and body.reads < 5:
            time.sleep(0.01)
        time.sleep(0.3)
        # 4 queued + 1 read and waiting to be queued.
        assert body.reads <= 5
        assert reader.read(1024) == b"\0" * 1024
    finally:
        reader.close()
    assert _read_ahead_threads() == []


def test_highly_compressible_index_is_restored_on_the_read_ahead_path(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv(streaming_gzip.PARALLEL_ENV, "1")
    raw = b"\0" * (32 * 1024 * 1024)
    body = _RecordingBody(gzip.compress(raw, compresslevel=9))
    _write(body, tmp_path / "index.sqlite", hashlib.sha256(raw).hexdigest())
    assert (tmp_path / "index.sqlite").stat().st_size == len(raw)


def test_the_switch_reads_common_off_values(monkeypatch) -> None:
    for value, expected in (("", True), ("1", True), ("0", False), ("off", False), (" False ", False)):
        monkeypatch.setenv(streaming_gzip.PARALLEL_ENV, value)
        assert streaming_gzip.parallel_download_enabled() is expected


def test_bad_gzip_stops_a_blocked_reader_also_under_progress_reporting(monkeypatch, tmp_path: Path) -> None:
    """The start-up prefetch wraps the body for progress; close() must still reach the network."""

    monkeypatch.setenv(streaming_gzip.PARALLEL_ENV, "1")

    class _BlockingBody:
        def __init__(self) -> None:
            self.closed = threading.Event()
            self._first = True

        def read(self, amount: int | None = None) -> bytes:
            if self._first:
                self._first = False
                return b"definitely not gzip"
            self.closed.wait(30)  # blocked on the network until close()
            return b""

        def close(self) -> None:
            self.closed.set()

    body = _BlockingBody()
    progress: list[int] = []
    started = time.monotonic()
    with streaming_gzip.report_progress_to(lambda done, _total: progress.append(done)):
        with pytest.raises(R2IntegrityError, match="not valid gzip"):
            _write(body, tmp_path / "index.sqlite", "0" * 64)
    assert time.monotonic() - started < 5
    assert body.closed.is_set()
    assert progress and progress[0] == len(b"definitely not gzip")
    assert _read_ahead_threads() == []
