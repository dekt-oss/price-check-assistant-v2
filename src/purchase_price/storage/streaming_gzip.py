"""Write a gzip-compressed R2 object to disk without holding it in memory.

The derived SQLite indexes grew past 1.5 GB uncompressed (MFDS identity, 2026-10-07). Reading the
whole body and calling ``gzip.decompress`` kept the compressed and the decompressed copies in RAM
at once, which exceeded the Streamlit Community Cloud memory limit and took Production down on
the first search after a restart. This helper decompresses in fixed-size chunks straight into a
temporary file, hashes as it goes, and only then moves the file into place.

Reading the network body on the same thread as the inflate/hash/write loop added the network time
to the CPU time. A read-ahead thread now fetches the compressed body into a small bounded queue
while this thread inflates (Track B, 899 MB, local 45 MB/s link: 85.5 s -> 69.5 s; plan
docs/plans/2026-12-02-cold-start-index-download.md). ``PRICE_CHECK_PARALLEL_DOWNLOAD=0`` restores
the single-thread loop.
"""

from __future__ import annotations

import gzip
import hashlib
import os
import queue
import tempfile
import threading
import zlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import Any

from purchase_price.storage.r2 import R2IntegrityError

PARALLEL_ENV = "PRICE_CHECK_PARALLEL_DOWNLOAD"
# Format the index publishers write (plan docs/plans/2026-12-02-zstd-index-compression.md). Readers
# pick the format from the object key, so both formats stay readable whatever this says.
COMPRESSION_ENV = "PRICE_CHECK_INDEX_COMPRESSION"
COMPRESSIONS = ("gzip", "zstd")
ZSTD_LEVEL = 9
_SUFFIXES = {"gzip": ".gz", "zstd": ".zst"}
# Compressed chunks queued ahead of the inflater: at most 16 x CHUNK_BYTES extra memory.
READ_AHEAD_CHUNKS = 16
_CANCEL_POLL_SECONDS = 0.5
_JOIN_SECONDS = 10.0
CHUNK_BYTES = 1024 * 1024
# Streamlit Cloud counts the page cache of files the app writes against its ~2.7 GB memory limit.
# Writing the ~2.9 GB of indexes after each restart put the app over that limit (2026-10-09), so
# written data is flushed to disk and dropped from the cache every 64 MB.
DROP_CACHE_EVERY_BYTES = 64 * 1024 * 1024


def drop_file_cache(fileno: int) -> None:
    """Write dirty pages out and tell the kernel it may forget this file's cached pages.

    No-op where ``posix_fadvise`` does not exist (Windows, local development).
    """

    advise = getattr(os, "posix_fadvise", None)
    if advise is None:
        return
    try:
        os.fdatasync(fileno)
        advise(fileno, 0, 0, os.POSIX_FADV_DONTNEED)
    except OSError:
        pass


def forget_cached_pages(path: os.PathLike[str] | str) -> bool:
    """Ask the kernel to drop a read-only file's cached pages; True when the hint was given.

    The serving indexes are read through SQLite, and every page a search touches stays in the
    container's page cache, which Streamlit Cloud counts against the app's memory limit. No-op
    where ``posix_fadvise`` does not exist (Windows, local development).
    """

    advise = getattr(os, "posix_fadvise", None)
    if advise is None:
        return False
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return False
    try:
        advise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


# The start-up prefetch reads progress of downloads it starts without threading a callback
# through every loader: it registers one for its own thread (see report_progress_to).
_PROGRESS = threading.local()


@contextmanager
def report_progress_to(callback: Callable[[int, int | None], None]) -> Iterator[None]:
    """Send ``callback(compressed_bytes_read, total_bytes)`` for downloads on this thread."""

    previous = getattr(_PROGRESS, "callback", None)
    _PROGRESS.callback = callback
    try:
        yield
    finally:
        _PROGRESS.callback = previous


@contextmanager
def collect_download_stats() -> Iterator[list[dict[str, Any]]]:
    """Collect one stats dict per download finished on this thread (see write_verified_gzip_body)."""

    previous = getattr(_PROGRESS, "stats", None)
    collected: list[dict[str, Any]] = []
    _PROGRESS.stats = collected
    try:
        yield collected
    finally:
        _PROGRESS.stats = previous


def compression_for_key(key: str) -> str:
    """``.zst`` objects are zstd; every other index object is gzip (all objects before 2026-12)."""

    return "zstd" if key.endswith(_SUFFIXES["zstd"]) else "gzip"


def compression_suffix(compression: str) -> str:
    return _SUFFIXES[compression]


def index_compression_from_env() -> str:
    """The publish format; an unknown value fails instead of silently publishing gzip."""

    value = str(os.getenv(COMPRESSION_ENV, "")).strip().casefold() or "gzip"
    if value not in COMPRESSIONS:
        raise ValueError(f"{COMPRESSION_ENV} must be one of {', '.join(COMPRESSIONS)}, not {value!r}")
    return value


def parallel_download_enabled() -> bool:
    return str(os.getenv(PARALLEL_ENV, "")).strip().casefold() not in {"0", "false", "no", "off"}


class _TimedReader:
    """Single-thread path: counts the seconds spent waiting in ``body.read``."""

    def __init__(self, body: Any) -> None:
        self._body = body
        self.wait_seconds = 0.0

    def read(self, size: int = -1) -> bytes:
        started = monotonic()
        try:
            return self._body.read(size)
        finally:
            self.wait_seconds += monotonic() - started


_EOF = object()


class _ReadAhead:
    """Reads ``body`` on a daemon thread into a bounded queue and serves ``read(n)`` from it.

    The queue holds compressed chunks only, so the extra memory is bounded by
    ``max_chunks * chunk_bytes`` whatever the compression ratio. ``close()`` stops the thread even
    when it is blocked on a full queue (cancel flag, checked every 0.5 s); for a read blocked on the
    network it calls ``body.close()``, which does not interrupt a real botocore read already in
    progress: that one ends at the client's read timeout (the old single-thread loop waited the same).
    An exception raised by ``body.read`` is re-raised here, after the chunks read before it.
    """

    def __init__(self, body: Any, chunk_bytes: int, max_chunks: int = READ_AHEAD_CHUNKS) -> None:
        self._body = body
        self._queue: queue.Queue[Any] = queue.Queue(max_chunks)
        self._cancel = threading.Event()
        self._error: BaseException | None = None
        self._chunk = b""
        self._offset = 0
        self._eof = False
        self.wait_seconds = 0.0
        self._thread = threading.Thread(
            target=self._run, args=(chunk_bytes,), name="r2-read-ahead", daemon=True
        )
        self._thread.start()

    def _put(self, item: Any) -> bool:
        while not self._cancel.is_set():
            try:
                self._queue.put(item, timeout=_CANCEL_POLL_SECONDS)
                return True
            except queue.Full:
                continue
        return False

    def _run(self, chunk_bytes: int) -> None:
        try:
            while not self._cancel.is_set():
                data = self._body.read(chunk_bytes)
                if not data or not self._put(data):
                    break
        except BaseException as exc:  # handed to the reading thread, never lost
            self._error = exc
        finally:
            self._put(_EOF)

    def _next_chunk(self) -> bool:
        started = monotonic()
        item = self._queue.get()
        self.wait_seconds += monotonic() - started
        if item is _EOF:
            self._eof = True
            if self._error is not None:
                raise self._error
            return False
        self._chunk, self._offset = item, 0
        return True

    def read(self, size: int = -1) -> bytes:
        parts: list[bytes] = []
        wanted = None if size is None or size < 0 else size
        while wanted is None or wanted > 0:
            if self._offset >= len(self._chunk):
                if self._eof or not self._next_chunk():
                    break
            end = len(self._chunk) if wanted is None else self._offset + wanted
            piece = self._chunk[self._offset : end]
            self._offset += len(piece)
            if wanted is not None:
                wanted -= len(piece)
            parts.append(piece)
        return b"".join(parts)

    def close(self) -> None:
        self._cancel.set()
        if self._thread.is_alive():
            close = getattr(self._body, "close", None)
            if close is not None:
                try:
                    close()
                except Exception:
                    pass
            self._thread.join(timeout=_JOIN_SECONDS)


class _CountingReader:
    def __init__(self, body: Any, total: int | None, callback: Callable[[int, int | None], None]):
        self._body = body
        self._total = total
        self._callback = callback
        self._done = 0

    def read(self, size: int = -1) -> bytes:
        data = self._body.read(size)
        self._done += len(data)
        try:
            self._callback(self._done, self._total)
        except Exception:
            pass
        return data

    def close(self) -> None:
        # _ReadAhead.close() must reach the network body to unblock a reader stuck in read().
        close = getattr(self._body, "close", None)
        if close is not None:
            close()


def write_verified_gzip_body(
    body: Any,
    destination: Path,
    *,
    expected_sha256: str,
    invalid_gzip_message: str,
    hash_mismatch_prefix: str,
    chunk_bytes: int = CHUNK_BYTES,
    total_bytes: int | None = None,
    compression: str = "gzip",
) -> Path:
    """Stream-decompress ``body`` (anything with ``read(n)``) into ``destination``.

    ``compression`` is ``gzip`` or ``zstd``. Raises R2IntegrityError when the body is not valid in
    that format or the decompressed SHA-256 differs; the destination is never replaced by a
    partial or unverified file.
    """

    if compression not in COMPRESSIONS:
        raise ValueError(f"unknown index compression {compression!r}")

    destination.parent.mkdir(parents=True, exist_ok=True)
    started = monotonic()
    callback = getattr(_PROGRESS, "callback", None)
    if callback is not None:
        body = _CountingReader(body, total_bytes, callback)
    parallel = parallel_download_enabled()
    source: _ReadAhead | _TimedReader = (
        _ReadAhead(body, chunk_bytes) if parallel else _TimedReader(body)
    )
    digest = hashlib.sha256()
    temp_path: Path | None = None
    write_seconds = 0.0
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=destination.parent,
            prefix=f".{destination.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            try:
                written_since_drop = 0
                with _decompressing_reader(source, compression, chunk_bytes) as stream:
                    while True:
                        chunk = stream.read(chunk_bytes)
                        if not chunk:
                            break
                        write_started = monotonic()
                        digest.update(chunk)
                        handle.write(chunk)
                        written_since_drop += len(chunk)
                        if written_since_drop >= DROP_CACHE_EVERY_BYTES:
                            handle.flush()
                            drop_file_cache(handle.fileno())
                            written_since_drop = 0
                        write_seconds += monotonic() - write_started
            except (gzip.BadGzipFile, EOFError, zlib.error) as exc:
                raise R2IntegrityError(invalid_gzip_message) from exc
            except Exception as exc:
                if compression == "zstd" and _is_zstd_error(exc):
                    raise R2IntegrityError(invalid_gzip_message) from exc
                raise
            handle.flush()
            drop_file_cache(handle.fileno())
        actual = digest.hexdigest()
        if actual != expected_sha256:
            raise R2IntegrityError(
                f"{hash_mismatch_prefix}: expected {expected_sha256}, got {actual}"
            )
        os.replace(temp_path, destination)
        temp_path = None
    finally:
        if isinstance(source, _ReadAhead):
            source.close()
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    stats = getattr(_PROGRESS, "stats", None)
    if stats is not None:
        seconds = monotonic() - started
        stats.append(
            {
                "mode": "parallel" if parallel else "serial",
                "compression": compression,
                "seconds": round(seconds, 3),
                "network_wait": round(source.wait_seconds, 3),
                "hash_write": round(write_seconds, 3),
                # The rest is gzip inflate (and, on the single thread, nothing else).
                "inflate": round(max(seconds - source.wait_seconds - write_seconds, 0.0), 3),
                "sha12": expected_sha256[:12],
            }
        )
    return destination


def _decompressing_reader(source: Any, compression: str, chunk_bytes: int) -> Any:
    if compression == "gzip":
        return gzip.GzipFile(fileobj=source, mode="rb")
    import zstandard  # imported here: the gzip path must keep working without it

    # read_across_frames: like gzip members, a stream of several frames is read to the end.
    return zstandard.ZstdDecompressor().stream_reader(
        source, read_size=chunk_bytes, read_across_frames=True, closefd=False
    )


def _is_zstd_error(exc: BaseException) -> bool:
    try:
        import zstandard
    except ImportError:
        return False
    return isinstance(exc, zstandard.ZstdError)


@dataclass(frozen=True)
class GzipUpload:
    """A source file hashed and compressed (gzip or zstd) to a temporary file, ready to upload."""

    sha256: str
    uncompressed_bytes: int
    path: Path
    stored_bytes: int


@contextmanager
def gzip_file_for_upload(
    source: Path, *, chunk_bytes: int = CHUNK_BYTES, compression: str = "gzip"
) -> Iterator[GzipUpload]:
    """Hash and compress ``source`` in chunks; the temporary ``.gz`` is removed on exit.

    Publishing used to read the whole SQLite file and ``gzip.compress`` it, holding both copies in
    memory (61 MiB peak for a 16 MiB index; the Track B index is 4.6 GB). The deflate stream is
    the same as ``gzip.compress(raw, compresslevel=6, mtime=0)``'s: no file name, mtime 0. Only the
    header's OS byte may differ, which ``gzip.compress`` takes from the platform's zlib anyway.
    ``compression="zstd"`` writes one zstd frame (level 9, all cores, with a content checksum).
    """

    if compression not in COMPRESSIONS:
        raise ValueError(f"unknown index compression {compression!r}")

    digest = hashlib.sha256()
    raw_bytes = 0
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=source.parent,
            prefix=f".{source.name}.",
            suffix=f"{_SUFFIXES[compression]}.tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            with source.open("rb") as reader, _compressing_writer(handle, compression) as stream:
                for chunk in iter(lambda: reader.read(chunk_bytes), b""):
                    digest.update(chunk)
                    raw_bytes += len(chunk)
                    stream.write(chunk)
        yield GzipUpload(
            sha256=digest.hexdigest(),
            uncompressed_bytes=raw_bytes,
            path=temp_path,
            stored_bytes=temp_path.stat().st_size,
        )
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _compressing_writer(handle: Any, compression: str) -> Any:
    if compression == "gzip":
        return gzip.GzipFile(filename="", mode="wb", compresslevel=6, fileobj=handle, mtime=0)
    import zstandard

    compressor = zstandard.ZstdCompressor(level=ZSTD_LEVEL, threads=-1, write_checksum=True)
    return compressor.stream_writer(handle, closefd=False)
