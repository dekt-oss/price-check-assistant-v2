import io
import zipfile

import pytest

from purchase_price.services import quote_upload_security as security
from purchase_price.services.pdf_ocr import render_scale


def _zip_bytes(declared_size: int) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/workbook.xml", b"0" * declared_size)
    return buffer.getvalue()


def test_normal_files_pass() -> None:
    security.check_quote_upload_limits(_zip_bytes(1000), ".xlsx")
    security.check_quote_upload_limits(b"not a pdf", ".pdf")


def test_oversized_file_is_rejected(monkeypatch) -> None:
    monkeypatch.setattr(security, "MAX_UPLOAD_BYTES", 10)
    with pytest.raises(security.QuoteUploadTooLarge, match="20 MB"):
        security.check_quote_upload_limits(b"x" * 11, ".xls")


def test_xlsx_with_large_unpacked_size_is_rejected(monkeypatch) -> None:
    monkeypatch.setattr(security, "MAX_XLSX_UNZIPPED_BYTES", 999)
    with pytest.raises(security.QuoteUploadTooLarge):
        security.check_quote_upload_limits(_zip_bytes(1000), ".xlsx")


def test_pdf_with_too_many_pages_is_rejected(monkeypatch) -> None:
    class Reader:
        def __init__(self, _stream) -> None:
            self.pages = [None] * (security.MAX_PDF_PAGES + 1)

    monkeypatch.setattr("pypdf.PdfReader", Reader)
    with pytest.raises(security.QuoteUploadTooLarge):
        security.check_quote_upload_limits(b"%PDF", ".pdf")


def test_image_with_too_many_pixels_is_rejected(monkeypatch) -> None:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("1", (20, 10)).save(buffer, "PNG")
    security.check_quote_upload_limits(buffer.getvalue(), ".png")
    monkeypatch.setattr(security, "MAX_IMAGE_PIXELS", 199)
    with pytest.raises(security.QuoteUploadTooLarge):
        security.check_quote_upload_limits(buffer.getvalue(), ".png")


def test_render_scale_is_lowered_only_for_large_pages() -> None:
    class Page:
        def __init__(self, width: float, height: float) -> None:
            self.size = (width, height)

        def get_size(self) -> tuple[float, float]:
            return self.size

    assert render_scale(Page(595, 842), 220) == 220 / 72
    assert render_scale(Page(2000, 8000), 220) == 0.5


def test_excel_reading_stops_at_the_row_limit_and_says_so(monkeypatch, tmp_path) -> None:
    from openpyxl import Workbook

    from purchase_price.services import quote_extraction_core as core

    workbook = Workbook()
    for index in range(5):
        workbook.active.append([f"row {index}"])
    workbook.save(tmp_path / "quote.xlsx")
    monkeypatch.setattr(core, "_MAX_SHEET_ROWS", 3)

    result = core.extract_excel_quote(tmp_path / "quote.xlsx")

    assert any("3행까지만" in warning for warning in result.warnings)


def test_reader_is_told_why_a_large_file_was_refused(monkeypatch) -> None:
    from purchase_price.ui import quote_review_steps
    from purchase_price.ui.quote_review_state import QuoteReviewState

    class Upload:
        name = "quote.pdf"

        def getvalue(self) -> bytes:
            return b"x" * 11

    shown: list[str] = []
    monkeypatch.setattr(security, "MAX_UPLOAD_BYTES", 10)
    monkeypatch.setattr(quote_review_steps.st, "error", shown.append)

    quote_review_steps._store_extraction(Upload(), QuoteReviewState())

    assert shown == ["파일이 너무 큽니다(최대 20 MB)."]
