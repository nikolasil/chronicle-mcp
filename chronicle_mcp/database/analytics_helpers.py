"""Analytics helper functions for browser history analysis.

This module provides functions for analyzing browsing patterns,
category statistics, and time-based analytics.

Numbers for a date range count the visits in the browser's visit log. A database
without that log only allows counting the lifetime visits of pages last visited in
the range.
"""

import sqlite3
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from chronicle_mcp.database.timestamps import (
    BROWSER_EPOCHS,
    format_timestamp,
    parse_date_bounds,
    to_local,
)
from chronicle_mcp.database.utils import sanitize_url
from chronicle_mcp.database.visits import Period, has_visit_log, period_condition, visit_source


def build_category_matcher(
    category_domains: dict[str, list[str]],
) -> Callable[[str], str | None]:
    """
    Builds a function that assigns a URL to at most one category.

    A pattern is a host, optionally followed by a path. It matches http(s) URLs
    on that host or its subdomains, at or below that path. The longest matching
    pattern wins.

    Args:
        category_domains: Dict mapping category to list of domain patterns

    Returns:
        Function returning the category of a URL, or None
    """
    index: dict[str, list[tuple[str, str, int]]] = {}
    for category, patterns in category_domains.items():
        for pattern in patterns:
            host, _, path = pattern.partition("/")
            path = f"/{path.rstrip('/')}" if path else ""
            index.setdefault(host.lower(), []).append((path, category, len(pattern)))

    def match(url: str) -> str | None:
        parts = _split_web_url(url)
        if parts is None:
            return None
        _, host, url_path = parts

        best: str | None = None
        best_length = 0
        labels = host.split(".")
        for i in range(len(labels)):
            for path, category, length in index.get(".".join(labels[i:]), []):
                if path and url_path != path and not url_path.startswith(f"{path}/"):
                    continue
                if length > best_length:
                    best, best_length = category, length
        return best

    return match


def _split_web_url(url: str) -> tuple[str, str, str] | None:
    """Return (domain, hostname, path) of an http(s) URL, else None."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host:
        return None
    # The domain keeps the port but never any user:password@ prefix.
    return parts.netloc.rsplit("@", 1)[-1], host.rstrip("."), parts.path


def _schema_of(conn: sqlite3.Connection) -> str:
    from chronicle_mcp.database.query import detect_schema

    # Only Firefox differs here; other schemas keep using the Chrome layout.
    return "firefox" if detect_schema(conn) == "firefox" else "chrome"


def _select_history(
    conn: sqlite3.Connection,
    periods: Sequence[Period] | None = None,
    order_by_visits: bool = False,
) -> Iterator[tuple[Any, str, int, int | None]]:
    """
    Yields (title, url, visit_count, raw_timestamp) rows of visited pages.

    With periods, these are the number of visits and the last visit within them.

    Args:
        conn: SQLite connection
        periods: Inclusive (start, end) ranges; a visit in any of them is
            counted once. None means all history.
        order_by_visits: Sort by visit count, highest first
    """
    from chronicle_mcp.database.query import get_schema_columns

    schema = _schema_of(conn)
    cols = get_schema_columns(schema)
    timestamp_col = cols["timestamp_col"]
    visit_count_col = cols["visit_count_col"]

    if periods and has_visit_log(conn, schema):
        source, time_col, visit_params = visit_source(schema, periods)
        yield from conn.execute(
            f"SELECT p.title, p.url, COUNT(*), MAX({time_col}) {source} GROUP BY p.id",
            visit_params,
        )
        return

    conditions: list[str] = []
    params: list[int | str] = []

    if schema == "firefox":
        # moz_places also holds bookmarks and other pages that were never visited
        conditions.append(f"{timestamp_col} IS NOT NULL AND {visit_count_col} > 0")

    if periods:
        condition, period_params = period_condition(timestamp_col, schema, periods)
        conditions.append(condition)
        params.extend(period_params)

    sql = (
        f"SELECT {cols['title_col']}, {cols['url_col']}, "
        f"COALESCE({visit_count_col}, 0), {timestamp_col} FROM {cols['table']}"
    )
    if conditions:
        sql += f" WHERE {' AND '.join(conditions)}"
    if order_by_visits:
        sql += f" ORDER BY {visit_count_col} DESC"

    cursor = conn.cursor()
    cursor.execute(sql, params)
    yield from cursor


def get_category_stats(
    conn: sqlite3.Connection,
    category_domains: dict[str, list[str]],
    periods: Sequence[Period] | None = None,
) -> dict[str, int]:
    """
    Gets visit counts per category based on host matching.

    Every page is counted in exactly one category or in "uncategorized".

    Args:
        conn: SQLite connection
        category_domains: Dict mapping category to list of domain patterns
        periods: Optional (start, end) ranges. Only visits in any of them are counted.

    Returns:
        Dict mapping category to visit count
    """
    match = build_category_matcher(category_domains)
    category_counts = dict.fromkeys([*category_domains, "uncategorized"], 0)

    for _, url, visit_count, _ in _select_history(conn, periods):
        category_counts[match(url) or "uncategorized"] += visit_count

    return category_counts


def get_top_domains_for_period(
    conn: sqlite3.Connection,
    limit: int = 10,
    start: datetime | None = None,
    end: datetime | None = None,
) -> list[tuple[str, int]]:
    """
    Gets the most visited domains.

    Args:
        conn: SQLite connection
        limit: Maximum number of domains to return
        start: Optional inclusive start of the period
        end: Optional inclusive end of the period

    Returns:
        List of (domain, visit_count) tuples, counting the visits in the period
    """
    periods = None if start is None and end is None else [(start, end)]
    domains: Counter[str] = Counter()

    for _, url, visit_count, _ in _select_history(conn, periods):
        parts = _split_web_url(url)
        if parts:
            domains[parts[0]] += visit_count

    return sorted(domains.items(), key=lambda item: (-item[1], item[0]))[:limit]


def get_stats_for_period(
    conn: sqlite3.Connection,
    start: datetime | None = None,
    end: datetime | None = None,
) -> dict[str, Any]:
    """
    Gets browsing statistics for a period.

    Args:
        conn: SQLite connection
        start: Optional inclusive start of the period
        end: Optional inclusive end of the period

    Returns:
        Dictionary with the same keys as get_browser_stats, counting the
        visits in the period.
    """
    periods = None if start is None and end is None else [(start, end)]
    total_entries = total_visits = unique_urls = 0
    timestamps: list[int] = []

    for _, url, visit_count, timestamp in _select_history(conn, periods):
        total_entries += 1
        total_visits += visit_count
        unique_urls += url.lower().startswith("http")
        if timestamp:
            timestamps.append(timestamp)

    schema = _schema_of(conn)
    if periods and timestamps and has_visit_log(conn, schema):
        source, time_col, params = visit_source(schema, periods)
        timestamps.append(conn.execute(f"SELECT MIN({time_col}) {source}", params).fetchone()[0])
    return {
        "total_entries": total_entries,
        "total_visits": total_visits,
        "unique_urls": unique_urls,
        "first_visit": format_timestamp(min(timestamps), schema) if timestamps else None,
        "last_visit": format_timestamp(max(timestamps), schema) if timestamps else None,
    }


def get_visit_patterns_by_hour(
    conn: sqlite3.Connection,
    start: datetime | None = None,
    end: datetime | None = None,
) -> dict[int, int]:
    """
    Gets the number of visits per hour of the day, in local time.

    Args:
        conn: SQLite connection
        start: Optional inclusive start of the period
        end: Optional inclusive end of the period

    Returns:
        Dict mapping hour (0-23) to number of visits
    """
    periods = None if start is None and end is None else [(start, end)]
    schema = _schema_of(conn)
    epoch = BROWSER_EPOCHS[schema]
    hour_counts: dict[int, int] = {h: 0 for h in range(24)}

    timestamps: Iterator[int | None]
    if has_visit_log(conn, schema):
        source, time_col, params = visit_source(schema, periods)
        timestamps = (row[0] for row in conn.execute(f"SELECT {time_col} {source}", params))
    else:
        timestamps = (row[3] for row in _select_history(conn, periods))

    for timestamp in timestamps:
        if not timestamp or timestamp < 0:
            continue
        try:
            hour_counts[to_local(epoch + timedelta(microseconds=timestamp)).hour] += 1
        except (ValueError, OverflowError):
            continue

    return hour_counts


def search_history_for_period(
    conn: sqlite3.Connection,
    start_date: str,
    end_date: str,
) -> list[tuple[str, str, str]]:
    """
    Gets history entries within a date range.

    Args:
        conn: SQLite connection
        start_date: Start date ISO format
        end_date: End date ISO format; a date without a time covers that day

    Returns:
        List of (title, url, timestamp) tuples, newest first
    """
    try:
        bounds = parse_date_bounds(start_date, end_date)
    except ValueError:
        return []

    schema = _schema_of(conn)
    rows = sorted(_select_history(conn, [bounds]), key=lambda row: row[3] or 0, reverse=True)

    return [
        (title, sanitize_url(url), format_timestamp(timestamp or 0, schema))
        for title, url, _, timestamp in rows
    ]


def get_hourly_stats_for_period(
    conn: sqlite3.Connection,
    start_date: str,
    end_date: str,
) -> dict[str, Any]:
    """
    Gets statistics for a specific time period.

    Args:
        conn: SQLite connection
        start_date: Start date ISO format
        end_date: End date ISO format; a date without a time covers that day

    Returns:
        Dict with total_entries, total_visits, unique_urls and top_domains as
        (domain, visit_count) tuples, counting the visits in the period
    """
    try:
        start, end = parse_date_bounds(start_date, end_date)
    except ValueError:
        return {"total_visits": 0, "unique_urls": 0, "top_domains": []}

    total_entries = total_visits = 0
    urls: set[str] = set()

    for _, url, visit_count, _ in _select_history(conn, [(start, end)]):
        total_entries += 1
        total_visits += visit_count
        urls.add(url)

    return {
        "total_entries": total_entries,
        "total_visits": total_visits,
        "unique_urls": len(urls),
        "top_domains": get_top_domains_for_period(conn, 10, start, end),
    }


def get_uncategorized_urls(
    conn: sqlite3.Connection,
    category_domains: dict[str, list[str]],
    limit: int = 20,
) -> list[tuple[str, str, int]]:
    """
    Gets web pages that don't match any known category.

    Args:
        conn: SQLite connection
        category_domains: Dict mapping category to list of domain patterns
        limit: Maximum results, applied after filtering

    Returns:
        List of (title, url, visit_count) tuples, most visited first
    """
    match = build_category_matcher(category_domains)
    results: list[tuple[str, str, int]] = []

    for title, url, visit_count, _ in _select_history(conn, order_by_visits=True):
        if len(results) >= limit:
            break
        if title is None or _split_web_url(url) is None or match(url):
            continue
        results.append((title, sanitize_url(url), visit_count))

    return results
