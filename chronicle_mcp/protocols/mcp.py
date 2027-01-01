"""MCP protocol adapter for ChronicleMCP.

This module provides the MCP server interface using FastMCP.
All business logic is delegated to the HistoryService in the core layer.
"""

import functools
import json
import logging
import time
import uuid
from collections.abc import Callable
from typing import Annotated, Any, Literal, TypedDict, TypeVar, overload

from fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import BeforeValidator, Field

from chronicle_mcp.config import get_version, setup_logging
from chronicle_mcp.core import (
    BrowserNotFoundError,
    DatabaseError,
    DatabaseLockedError,
    HistoryService,
    PermissionDeniedError,
    ServiceError,
    ValidationError,
)
from chronicle_mcp.core.exceptions import UnsupportedOperationError
from chronicle_mcp.core.formatters import format_error_message  # noqa: F401
from chronicle_mcp.core.validation import validate_bool
from chronicle_mcp.paths import (
    get_available_bookmarks,
    get_available_browsers,
    get_available_downloads,
    get_bookmark_path,
    get_browser_path,
    get_download_path,
    get_profiles,
)

setup_logging()
logger = logging.getLogger(__name__)

mcp = FastMCP("Chronicle", version=get_version())

T = TypeVar("T", bound=Callable[..., str])


def _annotations(read_only: bool, destructive: bool) -> ToolAnnotations:
    # MCP SDK 2 renamed the Python fields; the wire names work with both versions
    return ToolAnnotations.model_validate(
        {"readOnlyHint": read_only, "destructiveHint": destructive, "openWorldHint": False}
    )


READ_ONLY = _annotations(read_only=True, destructive=False)
STATE_CHANGING = _annotations(read_only=False, destructive=False)
DESTRUCTIVE = _annotations(read_only=False, destructive=True)


def _lowercase(value: Any) -> Any:
    return value.lower() if isinstance(value, str) else value


BrowserType = Annotated[
    str,
    Field(
        pattern=r"^(chrome|edge|firefox|brave|safari|vivaldi|opera)(:.+)?$",
        description="chrome, edge, firefox, brave, safari, vivaldi or opera. Reads the default "
        "profile; for another one add it after a colon, e.g. 'chrome:Profile 2' "
        "(list_available_browsers shows the profiles).",
    ),
    BeforeValidator(_lowercase),
]
FormatType = Literal["markdown", "json"]
SortOrder = Literal["date", "visit_count", "title"]
MergeStrategy = Literal["latest", "combine", "dedupe"]
KeepStrategy = Literal["most_visits", "most_recent", "first"]
PeriodType = Literal["day", "week", "month"]
EventType = Literal[
    "history_added",
    "history_deleted",
    "history_updated",
    "bookmark_added",
    "bookmark_deleted",
    "download_added",
    "download_deleted",
]


class MCPMeta(TypedDict, total=False):
    tool: str
    correlation_id: str | None
    execution_ms: int | None
    browser: str | None
    result_count: int | None
    truncated: bool | None
    sanitized: bool | None
    sanitized_params: list[str] | None


class MCPError(TypedDict, total=False):
    code: str
    message: str
    field: str | None
    valid_options: list[str] | None
    suggestion: str | None
    correlation_id: str | None


class MCPResponse(TypedDict, total=False):
    success: bool
    data: dict | list | str | None
    meta: MCPMeta | None
    error: MCPError | None


class SearchHistoryResult(TypedDict):
    results: list[tuple[str, str, int]]
    count: int
    query: str
    message: str


class RecentHistoryResult(TypedDict):
    results: list[tuple[str, str, int]]
    count: int
    hours: int
    message: str


class CountVisitsResult(TypedDict):
    domain: str
    browser: str
    count: int
    message: str


class TopDomainsResult(TypedDict):
    domains: list[tuple[str, int]]
    count: int
    message: str


class MostVisitedPagesResult(TypedDict):
    pages: list[tuple[str, str, int]]
    count: int
    message: str


class SearchByDateResult(TypedDict):
    results: list[tuple[str, str, int]]
    count: int
    query: str
    start_date: str
    end_date: str
    message: str


class AdvancedSearchResult(TypedDict):
    results: list[tuple[str, str, int]]
    count: int
    query: str
    options: dict[str, Any]
    message: str


class BrowserStatsResult(TypedDict):
    stats: dict[str, Any]
    message: str


class BookmarksResult(TypedDict):
    results: list[tuple[str, str]]
    count: int
    browser: str
    message: str


class DownloadsResult(TypedDict):
    results: list[tuple[str, str, int]]
    count: int
    browser: str
    message: str


class DeleteHistoryResult(TypedDict):
    preview: bool | None
    deleted: int | None
    query: str
    count: int
    browser: str
    message: str


class ExportHistoryResult(TypedDict):
    format: str
    content: str


class SyncHistoryResult(TypedDict):
    dry_run: bool
    source: str
    target: str
    entries_count: int
    merge_strategy: str
    message: str


class BrowserListResult(TypedDict):
    browsers: list[str]
    message: str


def get_error_code(error: Exception) -> str:
    """Get the error code string for an exception."""
    if isinstance(error, ValidationError):
        return "VALIDATION_ERROR"
    elif isinstance(error, BrowserNotFoundError):
        return "BROWSER_NOT_FOUND"
    elif isinstance(error, DatabaseLockedError):
        return "DATABASE_LOCKED"
    elif isinstance(error, PermissionDeniedError):
        return "PERMISSION_DENIED"
    elif isinstance(error, DatabaseError):
        return "DATABASE_ERROR"
    elif isinstance(error, UnsupportedOperationError):
        return "UNSUPPORTED_OPERATION"
    elif isinstance(error, ServiceError):
        return "SERVICE_ERROR"
    else:
        return "INTERNAL_ERROR"


def get_error_suggestion(error: Exception) -> str | None:
    """Get a recovery suggestion for an error."""
    if isinstance(error, ValidationError):
        field = error.field or "input"
        suggestions = {
            "browser": "Use list_available_browsers() to see which browsers are available on this system.",
            "query": "Try a more specific search term. Avoid single characters as they match too many results.",
            "limit": "The limit must be between 1 and the maximum allowed for this operation.",
            "hours": "Hours must be a positive number up to 8760 (one year).",
            "start_date": "Use ISO format (YYYY-MM-DD) for dates.",
            "end_date": "Use ISO format (YYYY-MM-DD) for dates.",
            "fuzzy_threshold": "Threshold must be between 0.0 and 1.0.",
            "subscription_id": "Use get_subscription_status() without arguments to list active subscriptions.",
        }
        return suggestions.get(field)
    elif isinstance(error, BrowserNotFoundError):
        return "Use list_available_browsers() to see detected browsers. Make sure you've used the browser and visited some websites."
    elif isinstance(error, DatabaseLockedError):
        return "Close the browser or wait a moment and try again. Browser databases are locked when the browser is running."
    elif isinstance(error, PermissionDeniedError):
        return "Check that your user has permission to access browser data directories."
    elif isinstance(error, UnsupportedOperationError):
        return "Do not retry: this operation is not supported, so the same call will always fail."
    return None


def _available_alternatives(failed: str) -> list[str]:
    """List the browsers that do have the kind of data that was missing for one browser."""
    # The bookmark and download services pass e.g. "chrome (bookmarks not found)".
    if "bookmarks" in failed:
        available, find_path = get_available_bookmarks(), get_bookmark_path
    elif "downloads" in failed:
        available, find_path = get_available_downloads(), get_download_path
    else:
        available, find_path = get_available_browsers(), get_browser_path
    name, separator, _ = failed.split(" ")[0].lower().partition(":")
    if separator:
        profiles = [profile["browser"] for profile in get_profiles(name)]
        available = [p for p in profiles if find_path(p)] + available
    return [browser for browser in available if browser != name]


def handle_service_error(error: Exception, correlation_id: str | None = None) -> str:
    """Convert service exceptions to structured MCP error responses.

    Args:
        error: Exception from service layer
        correlation_id: Optional ID for debugging

    Returns:
        JSON string with structured error information
    """
    error_code = get_error_code(error)
    suggestion = get_error_suggestion(error)

    error_dict: MCPError = {
        "code": error_code,
        "message": error.message if hasattr(error, "message") else str(error),
        "suggestion": suggestion,
        "correlation_id": correlation_id,
    }

    if isinstance(error, ValidationError):
        error_dict["field"] = error.field
    elif isinstance(error, BrowserNotFoundError):
        error_dict["field"] = "browser"
        error_dict["valid_options"] = _available_alternatives(error.browser)

    return json.dumps(
        {
            "success": False,
            "data": None,
            "meta": {"correlation_id": correlation_id} if correlation_id else None,
            "error": error_dict,
        }
    )


@overload
def mcp_tool(func: T) -> T: ...


@overload
def mcp_tool(*, annotations: ToolAnnotations) -> Callable[[T], T]: ...


def mcp_tool(
    func: T | None = None, *, annotations: ToolAnnotations = READ_ONLY
) -> T | Callable[[T], T]:
    """Decorator to register MCP tools with standardized error handling and response wrapping.

    This decorator wraps MCP tools with:
    - Consistent error handling with structured error responses
    - Response metadata (correlation ID, execution time)
    - Standardized response envelope

    Used bare, the tool is annotated read-only; pass annotations for any other tool.
    """
    if func is None:

        def decorate(inner: T) -> T:
            return mcp_tool(inner, annotations=annotations)  # type: ignore[call-overload, no-any-return]

        return decorate

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> str:
        correlation_id = str(uuid.uuid4())[:8]
        start_time = time.monotonic()
        try:
            result = func(*args, **kwargs)
            execution_ms = int((time.monotonic() - start_time) * 1000)

            meta: MCPMeta = {
                "tool": func.__name__,
                "correlation_id": correlation_id,
                "execution_ms": execution_ms,
            }

            if isinstance(result, dict):
                response: MCPResponse = {
                    "success": True,
                    "data": result.get("results") or result.get("data") or result,
                    "meta": meta,
                    "error": None,
                }
                if "count" in result:
                    meta["result_count"] = result["count"]
                if "browser" in result:
                    meta["browser"] = result["browser"]
                if "query" in result:
                    meta["query"] = result["query"]
            else:
                response = {
                    "success": True,
                    "data": result,
                    "meta": meta,
                    "error": None,
                }

            return json.dumps(response, ensure_ascii=False)

        except Exception as e:
            return handle_service_error(e, correlation_id)

    mcp.tool(annotations=annotations)(wrapper)
    return wrapper  # type: ignore[return-value]


@mcp_tool
def list_available_browsers() -> str:
    """Returns a list of browsers with detected history databases on this system.

    Chromium-family browsers (chrome, edge, brave, vivaldi, opera) and firefox work.
    Safari may be detected but reading it is not reliable.

    Returns:
        JSON envelope with data.browsers (list of names), data.profiles (for browsers
        with several profiles, each with the value to pass as browser and its name)
        and data.message
    """
    result = HistoryService.list_available_browsers()
    return result  # type: ignore[return-value]


@mcp_tool
def search_history(
    query: str,
    limit: int = 5,
    browser: BrowserType = "chrome",
    format_type: FormatType = "markdown",
) -> str:
    """Search browser history by keyword to find specific pages visited.

    Use this tool when the user wants to find pages matching a specific topic,
    keyword in title, or substring in URL.

    Distinguishes from similar tools:
    - search_history_by_date: Use when date range is needed
    - search_history_advanced: Use when regex, fuzzy, or domain exclusion needed
    - search_by_domain: Use when searching within a specific domain
    - get_recent_history: Use when looking at recent activity without specific query

    Result: with matches, data is the list of rows, each [title, url, timestamp].
    With none, data is an object with results (empty), count and message.

    Query examples:
        - "python tutorial" -> pages with both words in title/URL
        - "github.com/api" -> pages from GitHub containing /api
        - "stackoverflow question" -> Stack Overflow pages

    Args:
        query: Keywords to search (case-insensitive partial match).
            Avoid single characters ("a") as they match too many results.
        limit: Maximum number of results to return (1-100, default: 5)
        browser: Browser to search - case insensitive
        format_type: Format of data.message, "markdown" or "json".
            Rows returned for matches are the same either way.

    Returns:
        JSON envelope with success, data, meta and error
    """
    result = HistoryService.search_history(
        query=query, limit=limit, browser=browser, format_type=format_type
    )
    return result  # type: ignore[return-value]


@mcp_tool
def get_recent_history(
    hours: int = 24,
    limit: int = 20,
    browser: BrowserType = "chrome",
    format_type: FormatType = "markdown",
) -> str:
    """Get recent browsing history from the last N hours.

    Use this tool to see what pages were visited recently without a specific search query.
    Good for "what have I been browsing lately" or checking recent activity.

    Distinguishes from similar tools:
    - search_history: Use when you have a specific keyword to search for
    - search_history_by_date: Use when you need a specific date range (not just "last N hours")
    - list_top_domains: Use when you want aggregated domain stats, not individual visits

    Result: with matches, data is the list of rows, each [title, url, timestamp].
    With none, data is an object with results (empty), count and message.

    Args:
        hours: Number of hours to look back (1-8760, default: 24). Use 1 for last hour, 168 for last week.
        limit: Maximum number of results (1-100, default: 20)
        browser: Browser to search - case insensitive
        format_type: Format of data.message, "markdown" or "json".
            Rows returned for matches are the same either way.

    Returns:
        JSON envelope with success, data, meta and error
    """
    result = HistoryService.get_recent_history(
        hours=hours, limit=limit, browser=browser, format_type=format_type
    )
    return result  # type: ignore[return-value]


@mcp_tool
def count_visits(domain: str, browser: BrowserType = "chrome") -> str:
    """Count total visits to a specific domain.

    Use this tool to get exact visit counts for a domain, useful for analytics
    on how often the user visits specific sites.

    Args:
        domain: Domain to count (e.g., 'github.com', 'stackoverflow.com').
            Do not include protocol (http/https) or path.
        browser: Browser to search - case insensitive

    Returns:
        JSON envelope with success status, data with domain visit count
    """
    result = HistoryService.count_visits(domain=domain, browser=browser)
    return result  # type: ignore[return-value]


@mcp_tool
def list_top_domains(
    limit: int = 10,
    browser: BrowserType = "chrome",
    format_type: FormatType = "markdown",
) -> str:
    """Get most visited domains from browser history.

    Use this tool for analytics - see which websites the user visits most.
    Good for productivity analysis and understanding browsing patterns.

    Distinguishes from similar tools:
    - get_most_visited_pages: Shows individual pages, not domains
    - search_history: Use when searching for specific pages
    - get_browser_stats: Shows overall database statistics

    Args:
        limit: Maximum number of domains to return (1-50, default: 10)
        browser: Browser to search - case insensitive
        format_type: "markdown" for readable text, "json" for structured data

    Returns:
        JSON envelope with success status, data.domains list, and metadata
    """
    result = HistoryService.list_top_domains(limit=limit, browser=browser, format_type=format_type)
    return result  # type: ignore[return-value]


@mcp_tool
def search_history_by_date(
    query: str,
    start_date: str,
    end_date: str,
    limit: int = 10,
    browser: BrowserType = "chrome",
    format_type: FormatType = "markdown",
) -> str:
    """Search browser history within a specific date range.

    Use this tool when the user wants to find pages visited between two dates.
    Dates are in local time and the range includes both the start and the end date.
    Good for "what did I browse last week" or researching past activity.

    Distinguishes from similar tools:
    - search_history: Use when you don't need date filtering
    - get_recent_history: Use for "last N hours" without specific dates
    - search_history_advanced: Use when you also need regex/fuzzy/domain exclusion

    Result: with matches, data is the list of rows, each [title, url, timestamp].
    With none, data is an object with results (empty), count and message.

    Args:
        query: Keywords to search in titles and URLs
        start_date: Start date in ISO format (YYYY-MM-DD), local time, inclusive
        end_date: End date in ISO format (YYYY-MM-DD), local time, inclusive
        limit: Maximum number of results (1-100, default: 10)
        browser: Browser to search - case insensitive
        format_type: Format of data.message, "markdown" or "json".
            Rows returned for matches are the same either way.

    Returns:
        JSON envelope with success, data, meta and error
    """
    result = HistoryService.search_history_by_date(
        query=query,
        start_date=start_date,
        end_date=end_date,
        limit=limit,
        browser=browser,
        format_type=format_type,
    )
    return result  # type: ignore[return-value]


@mcp_tool(annotations=DESTRUCTIVE)
def delete_history(
    query: str,
    limit: int = 100,
    browser: BrowserType = "chrome",
    confirm: bool = False,
) -> str:
    """Preview which history entries match a query. Nothing is ever deleted.

    Deletion is not supported. With confirm=False (default) this returns how many entries
    match. confirm=True returns an error; to delete history, the user must use the
    browser's own "clear browsing data".

    Args:
        query: Search term to match (case-insensitive)
        limit: Maximum number of matching entries to count (1-500, default: 100)
        browser: Browser to search - case insensitive
        confirm: Leave False. True always fails with an error.

    Returns:
        JSON envelope with data.preview, data.query, data.count and data.message
    """
    validate_bool(confirm, "confirm")
    result = HistoryService.delete_history(
        query=query, limit=limit, browser=browser, confirm=confirm
    )
    return result  # type: ignore[return-value]


@mcp_tool
def search_by_domain(
    domain: str,
    query: str | None = None,
    limit: int = 20,
    browser: BrowserType = "chrome",
    format_type: FormatType = "markdown",
    exclude_domains: list[str] | None = None,
) -> str:
    """Search browser history within a specific domain.

    Use this tool to find pages from a particular website. Good for researching
    activity on specific sites like GitHub, documentation sites, or news outlets.

    Distinguishes from similar tools:
    - search_history: Searches all domains
    - search_history_by_date: Use when you need date filtering too
    - search_history_advanced: Use when you also need regex/fuzzy/exclusion options

    Result: with matches, data is the list of rows, each [title, url, timestamp].
    With none, data is an object with results (empty), count and message.

    Args:
        domain: Domain to search within (e.g., 'github.com', 'docs.python.org').
            Do not include protocol or path.
        query: Optional search term to filter within the domain
        limit: Maximum number of results (1-100, default: 20)
        browser: Browser to search - case insensitive
        format_type: Format of data.message, "markdown" or "json".
            Rows returned for matches are the same either way.
        exclude_domains: List of domains to exclude from results

    Returns:
        JSON envelope with success, data, meta and error
    """
    result = HistoryService.search_by_domain(
        domain=domain,
        query=query,
        limit=limit,
        browser=browser,
        format_type=format_type,
        exclude_domains=exclude_domains,
    )
    return result  # type: ignore[return-value]


@mcp_tool
def get_browser_stats(browser: BrowserType = "chrome") -> str:
    """Get browsing statistics for a browser database.

    Use this tool to get an overview of the browser's history database:
    total entries, unique URLs, date range, and visit counts.

    Args:
        browser: Browser to get stats for - case insensitive

    Returns:
        JSON envelope with success status, data.stats object, and metadata
    """
    result = HistoryService.get_browser_stats(browser=browser)
    return result  # type: ignore[return-value]


@mcp_tool
def get_most_visited_pages(
    limit: int = 20,
    browser: BrowserType = "chrome",
    format_type: FormatType = "markdown",
) -> str:
    """Get most visited individual pages from browser history.

    Use this tool for analytics on which specific pages are visited most.
    Good for understanding favorite websites and frequently accessed resources.

    Distinguishes from similar tools:
    - list_top_domains: Shows domains, not individual pages
    - get_browser_stats: Shows overall database stats, not page-level data

    Args:
        limit: Maximum number of pages to return (1-100, default: 20)
        browser: Browser to search - case insensitive
        format_type: "markdown" for readable text, "json" for structured data

    Returns:
        JSON envelope with success status, data.pages list, and metadata
    """
    result = HistoryService.get_most_visited_pages(
        limit=limit, browser=browser, format_type=format_type
    )
    return result  # type: ignore[return-value]


@mcp_tool
def export_history(
    format_type: Literal["csv", "json"] = "csv",
    limit: int = 1000,
    query: str | None = None,
    browser: BrowserType = "chrome",
) -> str:
    """Export browser history to CSV or JSON format.

    Use this tool to export browsing history for backup, analysis, or
    importing into other tools. Exports can be filtered by query.

    Args:
        format_type: Export format - "csv" or "json" (default: csv)
        limit: Maximum entries to export (1-10000, default: 1000)
        query: Optional search filter to only export matching entries
        browser: Browser to export from - case insensitive

    Returns:
        JSON envelope with success status, data.content (exported data), data.format
    """
    result = HistoryService.export_history(
        format_type=format_type, limit=limit, query=query, browser=browser
    )
    return result  # type: ignore[return-value]


@mcp_tool
def search_history_advanced(
    query: str,
    limit: int = 20,
    browser: BrowserType = "chrome",
    format_type: FormatType = "markdown",
    exclude_domains: list[str] | None = None,
    sort_by: SortOrder = "date",
    use_regex: bool = False,
    use_fuzzy: bool = False,
    fuzzy_threshold: float = 0.7,
) -> str:
    """Advanced search with regex, fuzzy matching, and domain exclusion.

    Use this tool when simple keyword search isn't enough. Supports:
    - Regex patterns for complex matching
    - Fuzzy matching for typo tolerance
    - Domain exclusion to filter out unwanted sites
    - Sorting by date, visit count, or title

    Distinguishes from similar tools:
    - search_history: Simple keyword search only
    - search_history_by_date: Date range without regex/fuzzy options
    - search_by_domain: Only searches within specific domain(s)

    Note: Cannot use both use_regex and use_fuzzy simultaneously.

    Result: with matches, data is the list of rows, each [title, url, timestamp].
    With none, data is an object with results (empty), count and message.

    Args:
        query: Keywords to search, or regex pattern if use_regex=True
        limit: Maximum number of results (1-100, default: 20)
        browser: Browser to search - case insensitive
        format_type: Format of data.message, "markdown" or "json".
            Rows returned for matches are the same either way.
        exclude_domains: List of domains to exclude from results
        sort_by: How to sort results - "date" (default), "visit_count", or "title"
        use_regex: Treat query as regex pattern (default: False)
        use_fuzzy: Enable fuzzy matching for typo tolerance (default: False)
        fuzzy_threshold: Similarity threshold for fuzzy matching (0.0-1.0, default: 0.7)

    Returns:
        JSON envelope with success, data, meta and error
    """
    result = HistoryService.search_history_advanced(
        query=query,
        limit=limit,
        browser=browser,
        format_type=format_type,
        exclude_domains=exclude_domains,
        sort_by=sort_by,
        use_regex=use_regex,
        use_fuzzy=use_fuzzy,
        fuzzy_threshold=fuzzy_threshold,
    )
    return result  # type: ignore[return-value]


@mcp_tool(annotations=DESTRUCTIVE)
def sync_history(
    source_browser: BrowserType,
    target_browser: BrowserType,
    merge_strategy: MergeStrategy = "latest",
    dry_run: bool = True,
) -> str:
    """Copy history from one browser into another browser's live database.

    With dry_run=True (default), only reports how many entries would be copied.
    With dry_run=False, this writes to the target browser's real history database:
    the target browser must be closed first, and only Chromium-family targets
    (chrome, edge, brave, vivaldi, opera) are supported. Firefox can be a source.

    Distinguishes from similar tools:
    - export_history: Returns history as CSV/JSON, changes nothing

    Args:
        source_browser: Browser to copy history FROM
        target_browser: Browser to copy history TO
        merge_strategy: What to do with pages the target already has:
            - "latest": take the title and time of newer source entries (default)
            - "combine": add the source visit counts; running it again adds them again
            - "dedupe": leave them unchanged
        dry_run: If True, preview without writing (default: True)

    Returns:
        JSON envelope with data.dry_run, source, target, entries_count, merge_strategy, message
    """
    validate_bool(dry_run, "dry_run")
    result = HistoryService.sync_history(
        source_browser=source_browser,
        target_browser=target_browser,
        merge_strategy=merge_strategy,
        dry_run=dry_run,
    )
    return result  # type: ignore[return-value]


@mcp_tool
def list_available_bookmarks() -> str:
    """List browsers with detected bookmarks on this system.

    Use this to check which browsers have bookmark databases available.
    Not all browsers support bookmark retrieval.

    Returns:
        JSON envelope with success status, list of browsers with bookmarks
    """
    result = HistoryService.list_available_bookmarks()
    return result  # type: ignore[return-value]


@mcp_tool
def list_available_downloads() -> str:
    """List browsers with detected downloads history on this system.

    Use this to check which browsers have download records available.
    Not all browsers track downloads.

    Returns:
        JSON envelope with success status, list of browsers with downloads
    """
    result = HistoryService.list_available_downloads()
    return result  # type: ignore[return-value]


@mcp_tool
def get_bookmarks(
    query: str | None = None,
    limit: int = 50,
    browser: BrowserType = "chrome",
    format_type: FormatType = "markdown",
) -> str:
    """Get bookmarks from a browser.

    Use this tool to retrieve saved bookmarks, optionally filtered by search query.

    Distinguishes from similar tools:
    - get_downloads: Shows download history, not bookmarks
    - search_history: Searches visit history, not saved bookmarks

    Result: with matches, data is the list of rows, each [title, url].
    With none, data is an object with results (empty), count and message.

    Args:
        query: Optional search term to filter bookmarks by title or URL
        limit: Maximum number of results (1-100, default: 50)
        browser: Browser to get bookmarks from - case insensitive
        format_type: Format of data.message, "markdown" or "json".
            Rows returned for matches are the same either way.

    Returns:
        JSON envelope with success, data, meta and error
    """
    result = HistoryService.get_bookmarks(
        query=query,
        limit=limit,
        browser=browser,
        format_type=format_type,
    )
    return result  # type: ignore[return-value]


@mcp_tool
def get_downloads(
    query: str | None = None,
    limit: int = 50,
    browser: BrowserType = "chrome",
    format_type: FormatType = "markdown",
) -> str:
    """Get downloads history from a browser.

    Use this tool to retrieve browser download records, optionally filtered by query.

    Distinguishes from similar tools:
    - get_bookmarks: Shows saved bookmarks, not downloads
    - export_history: Export to file format, not real-time retrieval

    Result: with matches, data is the list of rows, each [title, url, timestamp].
    With none, data is an object with results (empty), count and message.

    Args:
        query: Optional search term to filter downloads by filename or URL
        limit: Maximum number of results (1-100, default: 50)
        browser: Browser to get downloads from - case insensitive
        format_type: Format of data.message, "markdown" or "json".
            Rows returned for matches are the same either way.

    Returns:
        JSON envelope with success, data, meta and error
    """
    result = HistoryService.get_downloads(
        query=query,
        limit=limit,
        browser=browser,
        format_type=format_type,
    )
    return result  # type: ignore[return-value]


@mcp_tool
def compare_time_periods(
    start_date1: str,
    end_date1: str,
    start_date2: str,
    end_date2: str,
    browser: BrowserType = "chrome",
) -> str:
    """Compare browsing statistics between two time periods.

    Use this tool for analytics to understand how browsing patterns changed over time.
    Dates are in local time and each period includes both its start and end date.
    Only visits made in a period are counted. Browsers keep a limited log of visits
    (Chrome about 90 days), so older periods show few or none.
    Shows changes in total visits, unique URLs, top domains gained/lost, and category breakdown.

    Distinguishes from similar tools:
    - analyze_productivity: Analyzes single period productivity
    - generate_insights_report: Comprehensive single-period report

    Args:
        start_date1: Start date of first period in ISO format (YYYY-MM-DD)
        end_date1: End date of first period in ISO format (YYYY-MM-DD)
        start_date2: Start date of second period in ISO format (YYYY-MM-DD)
        end_date2: End date of second period in ISO format (YYYY-MM-DD)
        browser: Browser to analyze - case insensitive

    Returns:
        JSON envelope with success status, data.period1/period2/changes, and metadata
    """
    result = HistoryService.compare_time_periods(
        start_date1=start_date1,
        end_date1=end_date1,
        start_date2=start_date2,
        end_date2=end_date2,
        browser=browser,
    )
    return result  # type: ignore[return-value]


@mcp_tool
def analyze_productivity(
    start_date: str | None = None,
    end_date: str | None = None,
    browser: BrowserType = "chrome",
) -> str:
    """Analyze browsing productivity and generate recommendations.

    Use this tool to understand how productively time is spent browsing.
    Returns a productivity score (0-100), grade (A-F), category breakdown,
    and actionable recommendations for improvement.
    Without start_date and end_date, all history is analyzed. Dates are in local time and inclusive.

    Distinguishes from similar tools:
    - get_browser_stats: Overview stats, not productivity analysis
    - compare_time_periods: Compares two periods, doesn't score productivity
    - generate_insights_report: Broader report including productivity

    Args:
        start_date: Optional start date (YYYY-MM-DD), local time, inclusive
        end_date: Optional end date (YYYY-MM-DD), local time, inclusive.
            Without start_date and end_date, all history is analyzed.
        browser: Browser to analyze - case insensitive

    Returns:
        JSON envelope with success status, data.productivity_score/grade/category_breakdown/recommendations, and metadata
    """
    result = HistoryService.analyze_productivity(
        start_date=start_date,
        end_date=end_date,
        browser=browser,
    )
    return result  # type: ignore[return-value]


@mcp_tool
def suggest_categories(
    browser: BrowserType = "chrome",
    limit: int = 20,
) -> str:
    """List the most visited pages that have no category.

    Use this tool to find pages the productivity categories (work, news, social,
    entertainment, etc.) do not cover. suggested_category is always null: decide on a
    fitting category yourself from the title and URL.

    Args:
        browser: Browser to analyze - case insensitive
        limit: Maximum number of pages (1-100, default: 20)

    Returns:
        JSON envelope with success status, data.uncategorized list, and metadata
    """
    result = HistoryService.suggest_categories(
        browser=browser,
        limit=limit,
    )
    return result  # type: ignore[return-value]


@mcp_tool
def export_visualization(
    format_type: Literal["chart_json", "csv"] = "chart_json",
    period: PeriodType = "month",
    browser: BrowserType = "chrome",
) -> str:
    """Export browsing data formatted for visualization (Chart.js compatible).

    Use this tool to get ready-to-chart data for dashboards or reports.
    Returns structured data suitable for bar charts, line charts, and pie charts.

    Distinguishes from similar tools:
    - export_history: Raw history export, not chart-ready
    - generate_insights_report: Text/markdown report, not chart data

    Args:
        format_type: "chart_json" for visualization data (default), "csv" for spreadsheet
        period: Time period - "day", "week", or "month" (default: "month")
        browser: Browser to export from - case insensitive

    Returns:
        JSON envelope with success status, data.charts/category_breakdown, and metadata
    """
    result = HistoryService.export_visualization(
        format_type=format_type,
        period=period,
        browser=browser,
    )
    return result  # type: ignore[return-value]


@mcp_tool
def generate_insights_report(
    period: PeriodType = "week",
    browser: BrowserType = "chrome",
    format_type: FormatType = "markdown",
) -> str:
    """Generate comprehensive browsing insights report.

    Use this tool for a complete overview of browsing activity including:
    - Statistics (total entries, visits, date range)
    - Productivity analysis and score
    - Top domains and pages
    - Category breakdown
    - Recommendations

    Distinguishes from similar tools:
    - get_browser_stats: Just database statistics, not insights
    - analyze_productivity: Just productivity analysis, not full report
    - export_visualization: Chart data, not comprehensive report

    Args:
        period: Time period - "day", "week", or "month" (default: "week")
        browser: Browser to analyze - case insensitive
        format_type: "markdown" for readable text (default), "json" for structured data

    Returns:
        JSON envelope with success status, data with comprehensive insights, and metadata
    """
    result = HistoryService.generate_insights_report(
        period=period,
        browser=browser,
        format_type=format_type,
    )
    return result  # type: ignore[return-value]


@mcp_tool(annotations=STATE_CHANGING)
def subscribe_to_history(
    browser: BrowserType = "chrome",
    event_types: list[EventType] | None = None,
) -> str:
    """Register a subscription for history changes of a browser.

    The subscription is recorded, but no events are delivered in this release.
    Do not wait for notifications; use get_recent_history to check for new visits.

    Args:
        browser: Browser to subscribe to - case insensitive
        event_types: Event types to register: history_added, history_deleted,
            history_updated, bookmark_added, bookmark_deleted, download_added,
            download_deleted. If None, registers history_added and history_deleted.

    Returns:
        JSON envelope with data.subscription_id, browser, event_types and counts
    """
    if event_types is None:
        event_types = ["history_added", "history_deleted"]

    result = HistoryService.subscribe_history_changes(
        browser=browser,
        event_types=list(event_types),  # type: ignore[arg-type]
        callback=None,
    )
    return result  # type: ignore[return-value]


@mcp_tool(annotations=STATE_CHANGING)
def unsubscribe_from_history(subscription_id: str) -> str:
    """Remove a subscription created by subscribe_to_history.

    Args:
        subscription_id: The subscription ID returned from subscribe_to_history

    Returns:
        JSON envelope with data about the removal; an error if the ID is unknown
    """
    result = HistoryService.unsubscribe_history_changes(subscription_id)
    if not result.get("success", True):
        raise ValidationError(f"Unknown subscription_id '{subscription_id}'", "subscription_id")
    return result  # type: ignore[return-value]


@mcp_tool
def get_subscription_status(subscription_id: str | None = None) -> str:
    """Get one subscription, or an overview of all registered subscriptions.

    No events are delivered in this release, so event counts stay at zero.

    Args:
        subscription_id: Specific subscription ID. If None, returns all subscriptions.

    Returns:
        JSON envelope with data about the subscription(s); an error if the ID is unknown
    """
    result = HistoryService.get_subscription_status(subscription_id)
    if subscription_id and "error" in result:
        raise ValidationError(f"Unknown subscription_id '{subscription_id}'", "subscription_id")
    return result  # type: ignore[return-value]


@mcp_tool
def find_duplicate_history(
    browser: BrowserType = "chrome",
    similarity_threshold: float = 0.9,
    limit: int = 100,
) -> str:
    """Find potential duplicate history entries based on URL similarity.

    Use this tool to identify duplicate or near-duplicate entries in browsing history,
    which shows where history is cluttered. Nothing is changed.

    Distinguishes from similar tools:
    - delete_duplicate_history: Preview of duplicate removal (deletion is not supported)
    - delete_history: Deletes based on search query, not similarity

    Args:
        browser: Browser to analyze - case insensitive
        similarity_threshold: URL similarity threshold (0.0-1.0, default: 0.9).
            Higher values = more strict matching (only very similar URLs).
            Lower values = more loose matching (catches more variations).
        limit: Maximum number of duplicate groups to return (1-1000, default: 100)

    Returns:
        JSON envelope with success status, data.duplicate_groups list, and metadata
    """
    result = HistoryService.find_duplicate_entries(
        browser=browser,
        similarity_threshold=similarity_threshold,
        limit=limit,
    )
    return result  # type: ignore[return-value]


@mcp_tool(annotations=DESTRUCTIVE)
def delete_duplicate_history(
    browser: BrowserType = "chrome",
    similarity_threshold: float = 0.9,
    keep_strategy: KeepStrategy = "most_visits",
    confirm: bool = False,
) -> str:
    """Preview duplicate history entries. Nothing is ever deleted.

    Deletion is not supported. With confirm=False (default) this returns the duplicate
    groups found. confirm=True returns an error; to delete history, the user must use
    the browser's own "clear browsing data".

    Args:
        browser: Browser to analyze - case insensitive
        similarity_threshold: URL similarity threshold (0.0-1.0, default: 0.9).
            Higher values = more strict matching.
        keep_strategy: "most_visits" (default), "most_recent", or "first"
        confirm: Leave False. True always fails with an error.

    Returns:
        JSON envelope with data.preview, data.duplicate_groups (first 10),
        data.total_duplicates and data.message
    """
    validate_bool(confirm, "confirm")
    result = HistoryService.delete_duplicates(
        browser=browser,
        similarity_threshold=similarity_threshold,
        keep_strategy=keep_strategy,
        confirm=confirm,
    )
    return result  # type: ignore[return-value]
