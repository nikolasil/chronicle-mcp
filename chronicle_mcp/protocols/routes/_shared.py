import contextvars
import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from json import JSONDecodeError
from typing import Any

from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request
from starlette.responses import JSONResponse

from chronicle_mcp.core.exceptions import (
    BrowserNotFoundError,
    BrowserPathNotFoundError,
    DatabaseLockedError,
    InvalidDateRangeError,
    PermissionDeniedError,
    ServiceError,
    UnsupportedOperationError,
    ValidationError,
)

DEFAULT_BROWSER = "chrome"
limiter = Limiter(key_func=get_remote_address, default_limits=["100/minute"])

LATENCY_BUCKETS = (0.01, 0.05, 0.1, 0.5, 1.0)
MAX_LATENCY_SAMPLES = 1000

_correlation_id: contextvars.ContextVar[str] = contextvars.ContextVar("correlation_id", default="")


def generate_correlation_id() -> str:
    import uuid

    return str(uuid.uuid4())[:16]


def get_correlation_id() -> str:
    cid = _correlation_id.get()
    if not cid:
        cid = generate_correlation_id()
        _correlation_id.set(cid)
    return cid


class RequestMetrics:
    """Request counters for one application, safe to share between threads."""

    def __init__(self, default_browser: str = DEFAULT_BROWSER):
        self.default_browser = default_browser
        self._lock = threading.Lock()
        self._start_time = time.time()
        self._count = 0
        self._latency_total = 0.0
        operations = ("search", "recent", "count", "top_domains", "delete", "export", "other")
        self._histogram_buckets: dict[str, deque[float]] = {
            op: deque(maxlen=MAX_LATENCY_SAMPLES) for op in operations
        }
        # Running totals, so histogram counters never decrease when old samples are dropped
        self._bucket_counts = {op: [0] * len(LATENCY_BUCKETS) for op in operations}
        self._operation_sums = dict.fromkeys(operations, 0.0)
        self._operation_counts = dict.fromkeys(operations, 0)

    def increment(self, latency: float, operation: str = "other") -> None:
        with self._lock:
            self._count += 1
            self._latency_total += latency
            if operation in self._histogram_buckets:
                self._histogram_buckets[operation].append(latency)
                self._operation_sums[operation] += latency
                self._operation_counts[operation] += 1
                for i, bound in enumerate(LATENCY_BUCKETS):
                    if latency <= bound:
                        self._bucket_counts[operation][i] += 1

    @property
    def request_count(self) -> int:
        return self._count

    @property
    def total_latency(self) -> float:
        return self._latency_total

    @property
    def uptime(self) -> float:
        return time.time() - self._start_time

    def get_histogram_buckets(self) -> dict[str, list[float]]:
        """Most recent latency samples per operation."""
        with self._lock:
            return {op: list(values) for op, values in self._histogram_buckets.items()}

    def histogram(self, operation: str) -> tuple[list[int], float, int]:
        """Cumulative bucket counts (per LATENCY_BUCKETS), latency sum and count."""
        with self._lock:
            return (
                list(self._bucket_counts[operation]),
                self._operation_sums[operation],
                self._operation_counts[operation],
            )


_fallback_metrics = RequestMetrics()


def get_metrics(request: Request | None = None) -> RequestMetrics:
    if request is None:
        return _fallback_metrics
    metrics: RequestMetrics = request.app.state.metrics
    return metrics


def get_default_browser(request: Request | None = None) -> str:
    if request is None:
        return DEFAULT_BROWSER
    return str(getattr(request.app.state, "default_browser", DEFAULT_BROWSER))


async def read_json_object(request: Request, optional: bool = False) -> dict[str, Any]:
    """Read the request body as a JSON object. With optional, an empty body is {}."""
    if optional and not await request.body():
        return {}
    data = await request.json()
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object")
    return data


def get_format(data: dict[str, Any], default: str = "markdown") -> Any:
    """Read the output format from `format` or `format_type`, lowercased."""
    value = data["format"] if "format" in data else data.get("format_type", default)
    return value.lower() if isinstance(value, str) else value


def _classify_operation(path: str) -> str:
    if "/search" in path or path == "/api/search":
        return "search"
    elif "/recent" in path:
        return "recent"
    elif "/count" in path:
        return "count"
    elif "/top-domains" in path or "/top_domains" in path:
        return "top_domains"
    elif "/delete" in path:
        return "delete"
    elif "/export" in path:
        return "export"
    return "other"


def error_response(
    message: str, status_code: int = 400, correlation_id: str | None = None
) -> JSONResponse:
    error_id = correlation_id or get_correlation_id()
    return JSONResponse({"error": message, "correlation_id": error_id}, status_code=status_code)


_ERROR_STATUS: tuple[tuple[type[ServiceError], int], ...] = (
    (ValidationError, 400),
    (InvalidDateRangeError, 400),
    (BrowserNotFoundError, 404),
    (BrowserPathNotFoundError, 404),
    (DatabaseLockedError, 423),
    (PermissionDeniedError, 403),
    (UnsupportedOperationError, 501),
    (ServiceError, 500),
)


def handle_service_error(e: Exception) -> JSONResponse:
    """Map an exception raised while handling a request to an error response."""
    if isinstance(e, JSONDecodeError | UnicodeDecodeError):
        return error_response("Invalid JSON in request body", 422)
    if isinstance(e, ServiceError):
        for error_type, status_code in _ERROR_STATUS:
            if isinstance(e, error_type):
                return error_response(e.message, status_code)
    logging.getLogger(__name__).exception("Unexpected error in HTTP endpoint")
    return error_response("An unexpected error occurred", 500)


def handle_service_error_http(error: Exception) -> JSONResponse:
    """Deprecated: Use handle_service_error instead."""
    return handle_service_error(error)


def validate_request_data(
    data: dict[str, Any],
    field_validators: list[tuple[str, Callable[..., Any], dict[str, Any]]],
) -> tuple[dict[str, Any], JSONResponse | None]:
    """Validate request data using field validators.

    Args:
        data: Request data dictionary
        field_validators: List of (field_name, validator_func, validator_kwargs) tuples

    Returns:
        Tuple of (validated_data, error_response) where error_response is None if valid
    """
    from chronicle_mcp.core.validation import (
        validate_browser,
        validate_domain,
        validate_format_type,
        validate_fuzzy_threshold,
        validate_hours,
        validate_limit,
        validate_merge_strategy,
        validate_query,
        validate_sort_by,
    )

    validated: dict[str, Any] = {}

    for field_name, validator_func, kwargs in field_validators:
        value = data.get(field_name)
        if value is None:
            continue

        try:
            if validator_func is validate_query:
                validated[field_name] = validator_func(value, field_name=field_name)
            elif validator_func is validate_domain:
                validated[field_name] = validator_func(value)
            elif validator_func is validate_limit:
                validated[field_name] = validator_func(value, **kwargs)
            elif validator_func is validate_hours:
                validated[field_name] = validate_hours(value)
            elif validator_func is validate_browser:
                validated[field_name] = validate_browser(value)
            elif validator_func is validate_format_type:
                validated[field_name] = validator_func(value, **kwargs)
            elif validator_func is validate_sort_by:
                validated[field_name] = validate_sort_by(value)
            elif validator_func is validate_merge_strategy:
                validated[field_name] = validate_merge_strategy(value)
            elif validator_func is validate_fuzzy_threshold:
                validated[field_name] = validate_fuzzy_threshold(value)
            else:
                validated[field_name] = validator_func(value, **kwargs)
        except ValidationError as e:
            return {}, error_response(e.message, 400)

    return validated, None
