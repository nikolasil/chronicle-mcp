"""History service for delete, sync, and export operations."""

import os
import sqlite3
from typing import Any

from chronicle_mcp.core._connection import with_connection
from chronicle_mcp.core.exceptions import (
    BrowserNotFoundError,
    DatabaseError,
    UnsupportedOperationError,
    ValidationError,
)
from chronicle_mcp.core.formatters import (
    format_delete_preview,
    format_sync_preview,
    format_sync_result,
)
from chronicle_mcp.core.validation import (
    validate_bool,
    validate_browser,
    validate_browsers_different,
    validate_format_type,
    validate_limit,
    validate_merge_strategy,
    validate_query,
)
from chronicle_mcp.database import (
    detect_schema,
    get_history_entries,
    query_history,
    sync_to_browser,
)
from chronicle_mcp.database import (
    export_history as db_export_history,
)
from chronicle_mcp.paths import get_browser_path, split_browser

# Only these can be written to safely; Firefox and Safari keep visits in separate tables
CHROMIUM_BROWSERS = ("chrome", "edge", "brave", "vivaldi", "opera")


def delete_history(
    query: str, limit: int = 100, browser: str = "chrome", confirm: bool = False
) -> dict[str, Any]:
    """Preview history entries matching a query.

    Deletion is not supported: only a temporary copy of the database is ever read.

    Args:
        query: Search term to match literally
        limit: Maximum entries to count (1-500)
        browser: Browser to search
        confirm: Must be False; True raises UnsupportedOperationError

    Returns:
        Dictionary with preview info and formatted message

    Raises:
        ValidationError: If an argument is invalid
        UnsupportedOperationError: If confirm is True
    """
    browser_lower = validate_browser(browser)
    query_clean = validate_query(query)
    limit_val = validate_limit(limit, 1, 500)

    if validate_bool(confirm, "confirm"):
        raise UnsupportedOperationError(
            "Deleting history is not supported. Nothing was deleted. "
            'Use the browser\'s own "clear browsing data" instead.'
        )

    rows = with_connection(
        browser_lower,
        lambda conn: query_history(conn, query_clean, limit_val, literal=True),
    )
    count = len(rows)

    return {
        "preview": True,
        "query": query_clean,
        "count": count,
        "message": format_delete_preview(query_clean, count),
    }


def sync_history(
    source_browser: str,
    target_browser: str,
    merge_strategy: str = "latest",
    dry_run: bool = True,
) -> dict[str, Any]:
    """Sync history between browsers.

    Args:
        source_browser: Source browser name
        target_browser: Target browser name (Chromium-based unless dry_run)
        merge_strategy: How to treat URLs the target already has: 'latest' takes the
            title and time of a newer source entry, 'combine' adds the source visit
            count (running it again adds the counts again), 'dedupe' leaves them alone
        dry_run: If True, preview only

    Returns:
        Dictionary with sync info and formatted message. For a real sync,
        entries_count is the number of rows actually changed.

    Raises:
        ValidationError: If an argument is invalid
        UnsupportedOperationError: If a real sync targets Firefox or Safari
    """
    validate_bool(dry_run, "dry_run")
    source = validate_browser(source_browser)
    target = validate_browser(target_browser)
    validate_browsers_different(source, target)
    strategy = validate_merge_strategy(merge_strategy)

    if not dry_run and split_browser(target)[0] not in CHROMIUM_BROWSERS:
        raise UnsupportedOperationError(
            f"Syncing into {target} is not supported. Nothing was written. "
            f"Valid targets: {', '.join(CHROMIUM_BROWSERS)}"
        )

    source_path = get_browser_path(source)
    target_path = get_browser_path(target)

    if not source_path:
        raise BrowserNotFoundError(source)

    if not target_path:
        raise BrowserNotFoundError(target)

    # "chrome" and "chrome:Default" are the same database
    if os.path.samefile(source_path, target_path):
        raise ValidationError("Source and target browsers must be different", field="browsers")

    source_schema, entries = with_connection(
        source, lambda conn: (detect_schema(conn), get_history_entries(conn, 10000))
    )
    entries_count = len(entries)

    if dry_run:
        return {
            "dry_run": True,
            "source": source,
            "target": target,
            "entries_count": entries_count,
            "merge_strategy": strategy,
            "message": format_sync_preview(source, target, entries_count, strategy),
        }

    try:
        synced_count = sync_to_browser(
            target_path,
            entries,
            strategy,
            source_schema=source_schema,
            target_browser=split_browser(target)[0],
        )
    except sqlite3.Error as e:
        raise DatabaseError(f"Failed to write {target} history: {e}") from e

    return {
        "dry_run": False,
        "source": source,
        "target": target,
        "entries_count": synced_count,
        "merge_strategy": strategy,
        "message": format_sync_result(source, target, synced_count, strategy),
    }


def export_history(
    format_type: str = "csv",
    limit: int = 1000,
    query: str | None = None,
    browser: str = "chrome",
) -> dict[str, Any]:
    """Export history to CSV or JSON.

    Args:
        format_type: 'csv' or 'json'
        limit: Maximum entries (1-10000)
        query: Optional search filter
        browser: Browser to export

    Returns:
        Dictionary with exported data and formatted content
    """
    browser_lower = validate_browser(browser)
    format_clean = validate_format_type(format_type, export=True)
    limit_val = validate_limit(limit, 1, 10000)

    content = with_connection(
        browser_lower, lambda conn: db_export_history(conn, format_clean, limit_val, query)
    )

    return {"content": content, "format": format_clean, "browser": browser_lower}
