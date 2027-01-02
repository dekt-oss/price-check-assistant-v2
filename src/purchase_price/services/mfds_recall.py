from __future__ import annotations

from collections.abc import Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from purchase_price.clients.data_go_kr import (
    PublicDataClientError,
    PublicDataPortalClient,
)
from purchase_price.config import Settings
from purchase_price.services.matching import exact_model_match, normalize_text
from purchase_price.services.mfds_device_intelligence import MfdsPage, unwrap_mfds_page

MFDS_RECALL_BASE_URL = (
    "https://apis.data.go.kr/1471000/MdlpRtrvlSleStpgeInfoService04"
)
MFDS_RECALL_MODEL_OPERATION = "getTypeNameList04"
MFDS_RECALL_PRODUCT_OPERATION = "getItemNameList04"
MFDS_RECALL_SOURCE_URL = "https://www.data.go.kr/data/15056785/openapi.do"


class _JsonClient(Protocol):
    def get_json(self, base_url: str, endpoint: str, **params: Any) -> dict[str, Any]: ...


@dataclass(frozen=True)
class MfdsRecallRecord:
    recall_item_seq: str | None
    model_name: str | None
    product_name: str | None
    classification_no: str | None
    classification_name: str | None
    grade: str | None
    manufacturer_name: str | None
    report_state_code: str | None
    report_state_name: str | None
    report_submit_date: str | None
    report_kind_code: str | None
    report_kind_name: str | None
    reason: str | None
    pack_unit: str | None
    valid_term: str | None


@dataclass(frozen=True)
class MfdsRecallLookupResult:
    status: str
    query_type: str
    query: str
    records: tuple[MfdsRecallRecord, ...] = ()
    error_type: str | None = None
    error_message: str | None = None
    source_url: str = MFDS_RECALL_SOURCE_URL
    checked_at: str | None = None
    # Set only when the search-time budget ran out: the call still running, for its late answer.
    late: Future[MfdsRecallLookupResult] | None = field(default=None, compare=False, repr=False)

    @property
    def checked(self) -> bool:
        return self.status in {"success", "success_0"}


def _checked_at() -> str:
    return datetime.now(ZoneInfo("Asia/Seoul")).isoformat()


def _text(value: Any) -> str | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    return text or None


def _report_date(value: Any) -> str | None:
    """The live service sends 20261224121949: keep the day as 2026-12-24."""

    text = _text(value)
    if text and len(text) in (8, 14) and text.isdigit():
        return f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    return text


def _safe_setting(settings: object, name: str, default: Any = None) -> Any:
    """Read a settings attribute across Streamlit/Pydantic hot-reload class versions.

    Streamlit can retain an instance created from the previous Settings class after a code reload.
    Missing newly-added fields must therefore behave like absent optional configuration instead of
    crashing the whole search path.
    """

    try:
        return getattr(settings, name)
    except (AttributeError, TypeError):
        return default


def parse_model_recall_record(record: Mapping[str, Any]) -> MfdsRecallRecord:
    return MfdsRecallRecord(
        recall_item_seq=_text(record.get("RECALL_ITEM_SEQ")),
        model_name=_text(record.get("TYPE_NAME")),
        product_name=None,
        classification_no=_text(record.get("MEA_CLASS_NO")),
        classification_name=_text(record.get("MEA_CLASS_NAME")),
        grade=_text(record.get("GRADE")),
        manufacturer_name=_text(record.get("MANUF_NAME")),
        report_state_code=_text(record.get("REPORT_STATE_CODE")),
        report_state_name=_text(record.get("REPORT_STATE_NAME")),
        report_submit_date=_report_date(record.get("REPORT_SUBMIT_DATE")),
        report_kind_code=_text(record.get("REPORT_KIND_CODE")),
        report_kind_name=_text(record.get("REPORT_KIND_NAME")),
        reason=_text(record.get("RTRVL_RESN_CN")),
        pack_unit=_text(record.get("PACK_UNIT")),
        valid_term=_text(record.get("VALID_TERM")),
    )


def parse_product_recall_record(record: Mapping[str, Any]) -> MfdsRecallRecord:
    return MfdsRecallRecord(
        recall_item_seq=_text(record.get("RECALL_ITEM_SEQ")),
        model_name=None,
        product_name=_text(record.get("ITEM_NAME")),
        classification_no=_text(record.get("MEA_CLASS_NO")),
        classification_name=_text(record.get("MEA_CLASS_NAME")),
        grade=_text(record.get("GRADE")),
        manufacturer_name=None,
        report_state_code=_text(record.get("REPORT_STATE_CODE")),
        report_state_name=_text(record.get("REPORT_STATE_NAME")),
        report_submit_date=_report_date(record.get("REPORT_SUBMIT_DATE")),
        report_kind_code=_text(record.get("REPORT_KIND_CODE")),
        report_kind_name=_text(record.get("REPORT_KIND_NAME")),
        reason=_text(record.get("RTRVL_RESN_CN")),
        pack_unit=_text(record.get("PACK_UNIT")),
        valid_term=_text(record.get("VALID_TERM")),
    )


# Runtime marker: an answer whose rows cannot be read is a failure, never 0건.
MFDS_RECALL_REPORT_DATE_V4 = True
_MAX_FIELD_NAMES = 20


class MfdsRecallUnreadableError(PublicDataClientError):
    """The service answered, but no row had a field this adapter knows."""


def _unreadable_error(page: MfdsPage, row: Mapping[str, Any] | None = None) -> MfdsRecallUnreadableError:
    if row is None and page.items:
        row = page.items[0]
    if row is not None:  # field names only: values never reach the screen or logs
        names = ", ".join(str(name)[:40] for name in list(row)[:_MAX_FIELD_NAMES])
        detail = f"받은 항목: {names or '없음'}"
    else:
        detail = f"전체 건수: {'미기재' if page.total_count is None else page.total_count}, 받은 줄 0개"
    return MfdsRecallUnreadableError(f"식약처 회수 응답의 항목을 읽지 못했습니다. {detail}")


def _is_real_zero(page: MfdsPage) -> bool:
    return not page.items and page.total_count == 0


def _matches_or_error(
    first_page: MfdsPage | None,
    rows: list[Mapping[str, Any]],
    name_field: str,
    matches: tuple[MfdsRecallRecord, ...],
) -> tuple[MfdsRecallRecord, ...]:
    """A found recall is always returned; "none" only when all rows were read and named."""

    if matches or first_page is None or _is_real_zero(first_page):
        return matches
    unread = next((row for row in rows if not _text(row.get(name_field))), None)
    if unread is not None or not rows:
        raise _unreadable_error(first_page, unread)
    if first_page.total_count is not None and first_page.total_count > len(rows):
        raise PublicDataClientError(
            f"전체 {first_page.total_count:,}건 중 {len(rows):,}건만 확인해 해당 여부를 알 수 없습니다."
        )
    return ()


def _has_content(record: MfdsRecallRecord) -> bool:
    """True when the list has something to show: date, product, model or company."""

    return bool(
        record.report_submit_date
        or record.product_name
        or record.classification_name
        or record.model_name
        or record.manufacturer_name
    )


def is_mfds_recall_authorization_error(exc: Exception) -> bool:
    text = str(exc).upper()
    return any(
        marker in text
        for marker in (
            "SERVICE_KEY_IS_NOT_REGISTERED_ERROR",
            "SERVICE_ACCESS_DENIED_ERROR",
            "PERMISSION_DENIED",
            "CODE=30",
        )
    )


class MfdsRecallClient:
    """Official MFDS medical-device recall/sale-stop adapter.

    The current Service04 contract exposes model-name and product-name operations but does not
    expose an exact MFDS permit-number field in those response schemas. Positive model/product
    matches therefore remain related official safety evidence rather than being promoted to an
    exact RED product match by this adapter alone.
    """

    def __init__(
        self,
        service_key: str,
        *,
        base_url: str = MFDS_RECALL_BASE_URL,
        client: _JsonClient | None = None,
        timeout_seconds: float = 20.0,
        max_retries: int = 3,
    ) -> None:
        self.base_url = base_url
        self.client = client or PublicDataPortalClient(
            service_key,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
        )

    def search_model(
        self,
        model_name: str,
        *,
        max_pages: int = 3,
        num_of_rows: int = 100,
    ) -> tuple[MfdsRecallRecord, ...]:
        query = model_name.strip()
        if not query:
            raise ValueError("model_name is required for MFDS recall model lookup")

        rows: list[Mapping[str, Any]] = []
        first_page: MfdsPage | None = None
        for page_no in range(1, max_pages + 1):
            payload = self.client.get_json(
                self.base_url,
                MFDS_RECALL_MODEL_OPERATION,
                type_name=query,
                pageNo=page_no,
                numOfRows=num_of_rows,
            )
            page = unwrap_mfds_page(payload)
            first_page = first_page or page
            rows.extend(page.items)
            if not page.items:
                break
            if page.total_count is not None and page_no * num_of_rows >= page.total_count:
                break
            if len(page.items) < num_of_rows:
                break

        matches = tuple(
            record
            for record in map(parse_model_recall_record, rows)
            if exact_model_match(query, record.model_name)
        )
        return _matches_or_error(first_page, rows, "TYPE_NAME", matches)

    def search_product(
        self,
        product_name: str,
        *,
        max_pages: int = 3,
        num_of_rows: int = 100,
    ) -> tuple[MfdsRecallRecord, ...]:
        query = product_name.strip()
        if not query:
            raise ValueError("product_name is required for MFDS recall product lookup")

        query_key = normalize_text(query)
        rows: list[Mapping[str, Any]] = []
        first_page: MfdsPage | None = None
        for page_no in range(1, max_pages + 1):
            payload = self.client.get_json(
                self.base_url,
                MFDS_RECALL_PRODUCT_OPERATION,
                item_name=query,
                pageNo=page_no,
                numOfRows=num_of_rows,
            )
            page = unwrap_mfds_page(payload)
            first_page = first_page or page
            rows.extend(page.items)
            if not page.items:
                break
            if page.total_count is not None and page_no * num_of_rows >= page.total_count:
                break
            if len(page.items) < num_of_rows:
                break

        matches = tuple(
            record
            for record in map(parse_product_recall_record, rows)
            if normalize_text(record.product_name) == query_key
        )
        return _matches_or_error(first_page, rows, "ITEM_NAME", matches)


def lookup_mfds_recall(
    *,
    model_name: str = "",
    product_name: str = "",
    settings: Settings | None = None,
    client: MfdsRecallClient | None = None,
) -> MfdsRecallLookupResult:
    model = model_name.strip()
    product = product_name.strip()
    if not model and not product:
        return MfdsRecallLookupResult(status="not_run", query_type="", query="")

    query_type = "model" if model else "product"
    query = model or product
    settings = settings or Settings()
    service_key = str(
        _safe_setting(settings, "mfds_recall_service_key")
        or _safe_setting(settings, "mfds_service_key")
        or _safe_setting(settings, "data_go_kr_market_service_key")
        or _safe_setting(settings, "data_go_kr_service_key")
        or ""
    ).strip()
    if client is None and not service_key:
        return MfdsRecallLookupResult(
            status="not_configured",
            query_type=query_type,
            query=query,
        )

    client = client or MfdsRecallClient(
        service_key,
        base_url=_safe_setting(settings, "mfds_recall_base_url") or MFDS_RECALL_BASE_URL,
        timeout_seconds=float(
            _safe_setting(settings, "mfds_request_timeout_seconds", 20.0) or 20.0
        ),
        max_retries=int(_safe_setting(settings, "mfds_max_retries", 3) or 3),
    )
    try:
        records = (
            client.search_model(model)
            if model
            else client.search_product(product)
        )
    except PublicDataClientError as exc:
        return MfdsRecallLookupResult(
            status=(
                "not_authorized"
                if is_mfds_recall_authorization_error(exc)
                else "failure"
            ),
            query_type=query_type,
            query=query,
            error_type=type(exc).__name__,
            error_message=str(exc),
            checked_at=_checked_at(),
        )
    except ValueError as exc:
        return MfdsRecallLookupResult(
            status="failure",
            query_type=query_type,
            query=query,
            error_type=type(exc).__name__,
            error_message=str(exc),
            checked_at=_checked_at(),
        )

    return MfdsRecallLookupResult(
        status="success" if records else "success_0",
        query_type=query_type,
        query=query,
        records=records,
        checked_at=_checked_at(),
    )


# ── Search-time budget (UX v1.1 P2b) ──

# Runtime marker: the price search waits at most RECALL_SEARCH_BUDGET_SECONDS for the recall check.
MFDS_RECALL_BUDGET_V1 = True
# Runtime marker: a timed-out result carries the running call in ``late``.
MFDS_RECALL_LATE_V1 = True
# The client allows 20 s per request, 3 retries and 3 pages, so a slow MFDS API could hold the whole
# price search for minutes (Production, 2026-10-13: searches stuck at "4/4 회수·판매중지 확인 중").
RECALL_SEARCH_BUDGET_SECONDS = 8.0
TIMEOUT_ERROR_TYPE = "MfdsRecallTimeout"
_BUDGET_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="mfds-recall")


def lookup_mfds_recall_within(
    *,
    model_name: str = "",
    product_name: str = "",
    budget_seconds: float = RECALL_SEARCH_BUDGET_SECONDS,
    settings: Settings | None = None,
    client: MfdsRecallClient | None = None,
) -> MfdsRecallLookupResult:
    """``lookup_mfds_recall`` that gives up after ``budget_seconds`` with a ``failure`` result, so
    the price result shows "확인 못 함" instead of waiting. The call goes on in its worker, and the
    result's ``late`` gives the page its answer."""

    future = _BUDGET_EXECUTOR.submit(
        lookup_mfds_recall,
        model_name=model_name,
        product_name=product_name,
        settings=settings,
        client=client,
    )
    try:
        return future.result(timeout=budget_seconds)
    except FutureTimeout:
        model = model_name.strip()
        return MfdsRecallLookupResult(
            status="failure",
            query_type="model" if model else "product",
            query=model or product_name.strip(),
            error_type=TIMEOUT_ERROR_TYPE,
            error_message=f"식약처 회수·판매중지 조회가 {budget_seconds:g}초 안에 끝나지 않았습니다.",
            checked_at=_checked_at(),
            late=future,
        )


# ── Recent recall / sale-stop feed (getTypeNameList04 without type_name) ──

MFDS_RECALL_LIST_RECENT_V1 = True
# Runtime marker: an old first page is not used when the last page fails; the newest pages are read.
MFDS_RECALL_TAIL_RETRY_V1 = True
RECENT_RECALLS_PAGE_SIZE = 100
RECENT_RECALLS_MAX_PAGES = 60
RECENT_RECALLS_MAX_WORKERS = 4
RECENT_RECALLS_BUDGET_SECONDS = 25.0


@dataclass(frozen=True)
class MfdsRecentRecallsResult:
    """Result of listing MFDS recall / sale-stop entries without a name filter.

    ``status`` is one of:
    - ``success`` / ``success_0``: every page up to ``total_count`` was fetched and sorted;
    - ``partial``: stopped before receiving all ``total_count`` records (capped, timed out, or
      some page failed); callers must label this 「일부만 확인」 and never call it 「최근」;
    - ``not_configured`` / ``not_authorized`` / ``failure``: no usable list was obtained.
    """

    status: str
    records: tuple[MfdsRecallRecord, ...] = ()
    total_count: int | None = None
    fetched_pages: int = 0
    expected_pages: int | None = None
    error_type: str | None = None
    error_message: str | None = None
    source_url: str = MFDS_RECALL_SOURCE_URL
    checked_at: str | None = None

    @property
    def complete(self) -> bool:
        return self.status in {"success", "success_0"}

    @property
    def partial(self) -> bool:
        return self.status == "partial"

    @property
    def status_label(self) -> str:
        return {
            "success": "확인 완료",
            "success_0": "확인 완료",
            "partial": "일부만 확인",
            "not_authorized": "권한 없음",
            "not_configured": "연결 안 됨",
        }.get(self.status, "확인하지 못함")


def _safe_recall_error_message(
    exc: BaseException,
    *,
    secret_keys: tuple[str, ...] = (),
) -> str:
    """Short error text with URLs and service keys stripped."""

    import re

    text = " ".join(str(exc or "").split())
    for key in secret_keys:
        if key:
            text = text.replace(key, "")
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"(?i)(service[_-]?key|api[_-]?key|key)=\S+", "", text)
    return " ".join(text.split())[:160]


def _recall_date_sort_key(record: MfdsRecallRecord) -> tuple[str, str, str]:
    digits = "".join(ch for ch in str(record.report_submit_date or "") if ch.isdigit())
    date_key = digits[:8] if len(digits) >= 8 else ""
    return (date_key, str(record.recall_item_seq or ""), str(record.model_name or ""))


def _newest_date(records: list[MfdsRecallRecord]) -> str:
    return max((_recall_date_sort_key(record)[0] for record in records), default="")


def _resolve_recent_recall_client(
    *,
    settings: Settings | None,
    client: _JsonClient | MfdsRecallClient | None,
    base_url: str | None,
    budget_seconds: float,
) -> tuple[_JsonClient | None, str, tuple[str, ...]]:
    resolved_base = base_url or MFDS_RECALL_BASE_URL
    if isinstance(client, MfdsRecallClient):
        return client.client, base_url or client.base_url, ()
    if client is not None:
        if settings is not None and not base_url:
            resolved_base = _safe_setting(settings, "mfds_recall_base_url") or MFDS_RECALL_BASE_URL
        return client, resolved_base, ()

    resolved_settings = settings or Settings()
    resolved_base = (
        base_url
        or _safe_setting(resolved_settings, "mfds_recall_base_url")
        or MFDS_RECALL_BASE_URL
    )
    keys = tuple(
        dict.fromkeys(
            str(value).strip()
            for value in (
                _safe_setting(resolved_settings, "mfds_recall_service_key"),
                _safe_setting(resolved_settings, "mfds_service_key"),
                _safe_setting(resolved_settings, "data_go_kr_market_service_key"),
                _safe_setting(resolved_settings, "data_go_kr_service_key"),
                _safe_setting(resolved_settings, "g2b_research_service_key"),
            )
            if value and str(value).strip()
        )
    )
    if not keys:
        return None, resolved_base, ()

    configured_timeout = float(
        _safe_setting(resolved_settings, "mfds_request_timeout_seconds", 20.0) or 20.0
    )
    req_timeout = min(configured_timeout, max(1.0, float(budget_seconds)))
    if len(keys) == 1:
        return (
            PublicDataPortalClient(keys[0], timeout_seconds=req_timeout, max_retries=1),
            resolved_base,
            keys,
        )
    from purchase_price.services.mfds_api_keys import KeyFallbackJsonClient

    return (
        KeyFallbackJsonClient(keys, timeout_seconds=req_timeout, max_retries=1),
        resolved_base,
        keys,
    )


def list_recent_recalls(
    *,
    settings: Settings | None = None,
    client: _JsonClient | MfdsRecallClient | None = None,
    base_url: str | None = None,
    num_of_rows: int = RECENT_RECALLS_PAGE_SIZE,
    max_pages: int = RECENT_RECALLS_MAX_PAGES,
    max_workers: int = RECENT_RECALLS_MAX_WORKERS,
    budget_seconds: float = RECENT_RECALLS_BUDGET_SECONDS,
) -> MfdsRecentRecallsResult:
    """Fetch all pages of getTypeNameList04 without type_name and sort by report_submit_date.

    Because data.go.kr does not document a server-side sort order for unfiltered responses, every
    page up to ``total_count`` must be fetched before calling the top rows "recent". When the
    budget, page cap, or a page error prevents reading all ``total_count`` rows, the status is
    ``partial`` (일부만 확인).
    """

    from concurrent.futures import as_completed
    from time import monotonic

    json_client, resolved_base, secret_keys = _resolve_recent_recall_client(
        settings=settings,
        client=client,
        base_url=base_url,
        budget_seconds=budget_seconds,
    )
    if json_client is None:
        return MfdsRecentRecallsResult(status="not_configured")

    page_size = max(1, int(num_of_rows))
    page_cap = max(1, int(max_pages))
    workers = max(1, int(max_workers))
    deadline = monotonic() + max(0.01, float(budget_seconds))

    def _fetch_page(page_no: int):
        payload = json_client.get_json(
            resolved_base,
            MFDS_RECALL_MODEL_OPERATION,
            pageNo=page_no,
            numOfRows=page_size,
        )
        return unwrap_mfds_page(payload)

    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="mfds-recall-list")
    try:
        first_future = pool.submit(_fetch_page, 1)
        remaining = max(0.01, deadline - monotonic())
        try:
            first_page = first_future.result(timeout=remaining)
        except FutureTimeout:
            return MfdsRecentRecallsResult(
                status="failure",
                error_type=TIMEOUT_ERROR_TYPE,
                error_message=f"회수·판매중지 목록 조회가 {budget_seconds:g}초 안에 끝나지 않았습니다.",
                checked_at=_checked_at(),
            )
        except Exception as exc:  # noqa: BLE001 - caller receives explicit failure state
            status = "not_authorized" if is_mfds_recall_authorization_error(exc) else "failure"
            return MfdsRecentRecallsResult(
                status=status,
                error_type=type(exc).__name__,
                error_message=_safe_recall_error_message(exc, secret_keys=secret_keys),
                checked_at=_checked_at(),
            )

        total_count = first_page.total_count
        pages_records: dict[int, list[MfdsRecallRecord]] = {
            1: [parse_model_recall_record(item) for item in first_page.items]
        }

        if _is_real_zero(first_page):
            return MfdsRecentRecallsResult(
                status="success_0",
                records=(),
                total_count=0,
                fetched_pages=1,
                expected_pages=0,
                checked_at=_checked_at(),
            )

        if not any(_has_content(record) for record in pages_records[1]):
            unreadable = _unreadable_error(first_page)
            return MfdsRecentRecallsResult(
                status="failure",
                error_type=type(unreadable).__name__,
                error_message=str(unreadable),
                checked_at=_checked_at(),
            )

        expected_pages: int | None = None
        remaining_pages: list[int] = []
        truncated_by_cap = False

        if total_count is not None:
            expected_pages = (total_count + page_size - 1) // page_size
            truncated_by_cap = expected_pages > page_cap
            last_page = min(expected_pages, page_cap)
            remaining_pages = list(range(2, last_page + 1))
            if truncated_by_cap:
                # The sort order is undocumented: read the capped pages from the newer end.
                try:
                    tail = pool.submit(_fetch_page, expected_pages).result(
                        # a quarter of the time left, so a slow last page cannot starve the rest
                        timeout=max(0.01, (deadline - monotonic()) / 4)
                    )
                    tail_records = [parse_model_recall_record(item) for item in tail.items]
                except Exception:  # noqa: BLE001 - order unknown; keep reading from the front
                    tail_records = None
                year_ago = f"{datetime.now(ZoneInfo('Asia/Seoul')) - timedelta(days=365):%Y%m%d}"
                if tail_records is None:
                    # Page 1 over a year old means oldest-first: reading from the front finds nothing recent.
                    if "" < _newest_date(pages_records[1]) < year_ago:
                        pages_records = {}
                        remaining_pages = list(range(expected_pages, expected_pages - page_cap, -1))
                elif _newest_date(tail_records) > _newest_date(pages_records[1]):
                    pages_records = {expected_pages: tail_records}
                    remaining_pages = list(range(expected_pages - 1, expected_pages - page_cap, -1))
        elif len(first_page.items) >= page_size:
            remaining_pages = list(range(2, page_cap + 1))

        timed_out = False
        failed_pages = 0
        last_error: BaseException | None = None

        if remaining_pages and total_count is not None:
            left = deadline - monotonic()
            if left <= 0:
                timed_out = True
            else:
                futures = {pool.submit(_fetch_page, page_no): page_no for page_no in remaining_pages}
                try:
                    for future in as_completed(futures, timeout=left):
                        page_no = futures[future]
                        try:
                            page = future.result()
                        except Exception as exc:  # noqa: BLE001 - keep already fetched pages as partial
                            failed_pages += 1
                            last_error = exc
                            continue
                        pages_records[page_no] = [
                            parse_model_recall_record(item) for item in page.items
                        ]
                except FutureTimeout:
                    timed_out = True
        elif remaining_pages:
            # Without total_count, walk pages in small batches until a short/empty page arrives.
            idx = 0
            saw_end = False
            while idx < len(remaining_pages) and not saw_end:
                left = deadline - monotonic()
                if left <= 0:
                    timed_out = True
                    break
                batch = remaining_pages[idx : idx + workers]
                idx += workers
                futures = {pool.submit(_fetch_page, page_no): page_no for page_no in batch}
                try:
                    for future in as_completed(futures, timeout=left):
                        page_no = futures[future]
                        try:
                            page = future.result()
                        except Exception as exc:  # noqa: BLE001
                            failed_pages += 1
                            last_error = exc
                            continue
                        parsed = [parse_model_recall_record(item) for item in page.items]
                        pages_records[page_no] = parsed
                        if len(parsed) < page_size:
                            saw_end = True
                except FutureTimeout:
                    timed_out = True
                    break
            if not saw_end and not timed_out and failed_pages == 0:
                truncated_by_cap = True
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    all_records = [
        record
        for page_no in sorted(pages_records)
        for record in pages_records[page_no]
    ]
    readable = [record for record in all_records if _has_content(record)]
    incomplete = (
        timed_out
        or len(readable) < len(all_records)
        or failed_pages > 0
        or truncated_by_cap
        or (total_count is not None and len(all_records) < total_count)
    )
    all_records = readable
    all_records.sort(key=_recall_date_sort_key, reverse=True)
    if incomplete:
        error_type = TIMEOUT_ERROR_TYPE if timed_out else (type(last_error).__name__ if last_error else None)
        error_message = (
            f"조회 제한 시간({budget_seconds:g}초) 안에 전체 목록을 다 받지 못했습니다."
            if timed_out
            else (_safe_recall_error_message(last_error, secret_keys=secret_keys) if last_error else None)
        )
        return MfdsRecentRecallsResult(
            status="partial",
            records=tuple(all_records),
            total_count=total_count,
            fetched_pages=len(pages_records),
            expected_pages=expected_pages,
            error_type=error_type,
            error_message=error_message,
            checked_at=_checked_at(),
        )

    return MfdsRecentRecallsResult(
        status="success" if all_records else "success_0",
        records=tuple(all_records),
        total_count=total_count if total_count is not None else len(all_records),
        fetched_pages=len(pages_records),
        expected_pages=expected_pages if expected_pages is not None else len(pages_records),
        checked_at=_checked_at(),
    )


