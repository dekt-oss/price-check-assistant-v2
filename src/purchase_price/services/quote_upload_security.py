from __future__ import annotations

import hashlib
import io
import tempfile
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class UploadedQuoteFile(Protocol):
    name: str

    def getvalue(self) -> bytes: ...


@dataclass(frozen=True)
class QuoteUploadSecurityPolicy:
    """Current public-PoC handling contract for uploaded quotation originals."""

    allowed_suffixes: frozenset[str]
    raw_retention: str
    raw_content_logging: bool
    external_ai_transfer: bool
    external_ai_retention: str


CURRENT_QUOTE_UPLOAD_SECURITY_POLICY = QuoteUploadSecurityPolicy(
    allowed_suffixes=frozenset({".pdf", ".xlsx", ".xls", ".png", ".jpg", ".jpeg"}),
    raw_retention="temporary_file_only_deleted_after_parsing",
    raw_content_logging=False,
    external_ai_transfer=False,
    external_ai_retention="not_applicable",
)

QUOTE_UPLOAD_IMAGES_V1 = True
QUOTE_UPLOAD_LIMITS_V1 = True

MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # .streamlit/config.toml maxUploadSize 와 같은 값
MAX_PDF_PAGES = 50
MAX_XLSX_UNZIPPED_BYTES = 100 * 1024 * 1024
MAX_XLSX_ENTRIES = 5_000
MAX_IMAGE_PIXELS = 40_000_000
IMAGE_TOO_LARGE_MESSAGE = "사진이 너무 큽니다(최대 4,000만 화소). 크기를 줄여 다시 올려 주세요."


class QuoteUploadTooLarge(ValueError):
    """The message is a Korean sentence that screens show to the reader as it is."""

_ALLOWED_SUFFIXES = set(CURRENT_QUOTE_UPLOAD_SECURITY_POLICY.allowed_suffixes)


def upload_fingerprint(uploaded_file: UploadedQuoteFile) -> str:
    """SHA-256 of the uploaded bytes: a revised quote sent under the same file name is a new file."""

    return hashlib.sha256(uploaded_file.getvalue()).hexdigest()


def check_quote_upload_limits(data: bytes, suffix: str) -> None:
    """Reject an oversized upload from its headers, before anything parses it.

    A damaged file passes here: the parser reports it as unreadable.
    """

    if len(data) > MAX_UPLOAD_BYTES:
        raise QuoteUploadTooLarge("파일이 너무 큽니다(최대 20 MB).")
    if suffix == ".pdf":
        from pypdf import PdfReader

        try:
            pages = len(PdfReader(io.BytesIO(data)).pages)
        except Exception:  # noqa: BLE001
            return
        if pages > MAX_PDF_PAGES:
            raise QuoteUploadTooLarge(
                f"PDF 쪽수가 너무 많습니다(최대 {MAX_PDF_PAGES}쪽). 견적 쪽만 나눠서 올려 주세요."
            )
    elif suffix == ".xlsx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                entries = archive.infolist()
        except Exception:  # noqa: BLE001
            return
        if (
            len(entries) > MAX_XLSX_ENTRIES
            or sum(entry.file_size for entry in entries) > MAX_XLSX_UNZIPPED_BYTES
        ):
            raise QuoteUploadTooLarge(
                "엑셀 파일의 내용이 너무 큽니다. 견적 시트만 남겨 다시 저장해 올려 주세요."
            )
    elif suffix in {".png", ".jpg", ".jpeg"}:
        from PIL import Image

        try:
            with Image.open(io.BytesIO(data)) as image:
                pixels = image.width * image.height
        except Image.DecompressionBombError as exc:
            raise QuoteUploadTooLarge(IMAGE_TOO_LARGE_MESSAGE) from exc
        except Exception:  # noqa: BLE001
            return
        if pixels > MAX_IMAGE_PIXELS:
            raise QuoteUploadTooLarge(IMAGE_TOO_LARGE_MESSAGE)


@contextmanager
def temporary_quote_upload(uploaded_file: UploadedQuoteFile) -> Iterator[Path]:
    """Materialize an upload only for parsing and always delete the raw bytes afterward."""

    suffix = Path(uploaded_file.name).suffix.casefold()
    if suffix not in _ALLOWED_SUFFIXES:
        raise ValueError(f"unsupported quote upload suffix: {suffix or '<none>'}")
    data = uploaded_file.getvalue()
    check_quote_upload_limits(data, suffix)

    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as handle:
            handle.write(data)
            temp_path = Path(handle.name)
        yield temp_path
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
