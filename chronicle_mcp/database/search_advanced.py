"""Advanced search operations for browser history.

This module provides advanced search capabilities including domain filtering,
regex search, fuzzy matching, and multi-option search.
"""

import os
import re
import sqlite3
import threading
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from chronicle_mcp.database.history_queries import detect_schema, get_schema_columns
from chronicle_mcp.database.sql_builder import build_search_query
from chronicle_mcp.database.timestamps import (
    BROWSER_EPOCHS,
    format_chrome_timestamp,
    format_firefox_timestamp,
    format_safari_timestamp,
)
from chronicle_mcp.database.utils import fuzzy_match_score, sanitize_url, url_in_domain

FUZZY_CANDIDATE_LIMIT = 5000
# Longer queries are only compared as a whole, which keeps the search fast
MAX_FUZZY_WORDS = 10
_WORD = re.compile(r"[^\W_]+")
SYNC_BUSY_TIMEOUT_SECONDS = 5.0

_sync_lock = threading.Lock()


def _history_source(
    conn: sqlite3.Connection,
) -> tuple[dict[str, str], Callable[[int], str], list[tuple[str, ...]]]:
    """Return the columns, timestamp formatter and base conditions for a database."""
    conn.create_function("url_in_domain", 2, url_in_domain, deterministic=True)
    schema = detect_schema(conn)
    cols = dict(get_schema_columns(schema))
    formatter = {
        "firefox": format_firefox_timestamp,
        "safari": format_safari_timestamp,
    }.get(schema, format_chrome_timestamp)
    conditions: list[tuple[str, ...]] = []
    cols["title_expr"] = cols["title_col"]
    if schema == "firefox":
        # moz_places also holds bookmarks and other pages that were never visited
        conditions.append((f"{cols['timestamp_col']} > 0",))
        cols["title_expr"] = f"COALESCE({cols['title_col']}, '')"
    return cols, formatter, conditions


def _order_for(cols: dict[str, str], sort_by: str) -> tuple[str, str]:
    """Return the ORDER BY column and direction for a sort option."""
    return {
        "date": (cols["timestamp_col"], "DESC"),
        "visit_count": (cols["visit_count_col"], "DESC"),
        "title": (cols["title_col"], "ASC"),
    }.get(sort_by, (cols["timestamp_col"], "DESC"))


def _exclusions(cols: dict[str, str], exclude_domains: list[str] | None) -> list[tuple[str, ...]]:
    return [
        (f"NOT url_in_domain({cols['url_col']}, ?)", domain) for domain in exclude_domains or []
    ]


def search_by_domain(
    conn: sqlite3.Connection,
    domain: str,
    query: str | None = None,
    limit: int = 20,
    exclude_domains: list[str] | None = None,
) -> list[tuple[str, str, str]]:
    """
    Searches history within specific domain(s).

    Args:
        conn: SQLite connection
        domain: Domain to search within (e.g., 'github.com')
        query: Optional search term within the domain
        limit: Maximum results
        exclude_domains: Domains to exclude from results

    Returns:
        List of (title, url, timestamp) tuples
    """
    cursor = conn.cursor()
    cols, format_ts, conditions = _history_source(conn)
    title_col, url_col = cols["title_col"], cols["url_col"]
    conditions.append((f"url_in_domain({url_col}, ?)", domain))

    if query:
        search_query = f"%{query}%"
        conditions.append((f"{title_col} LIKE ? OR {url_col} LIKE ?", search_query, search_query))

    conditions.extend(_exclusions(cols, exclude_domains))

    sql, params = build_search_query(
        table=cols["table"],
        columns=[cols["title_expr"], url_col, cols["timestamp_col"]],
        conditions=conditions,
        order_by=cols["timestamp_col"],
        order_dir="DESC",
        limit=limit,
    )

    cursor.execute(sql, params)
    return [(title, sanitize_url(url), format_ts(ts)) for title, url, ts in cursor.fetchall()]


def get_browser_stats(conn: sqlite3.Connection) -> dict[str, Any]:
    """
    Gets browsing statistics for the database.

    Args:
        conn: SQLite connection

    Returns:
        Dictionary with browsing statistics
    """
    cursor = conn.cursor()
    cols, format_ts, conditions = _history_source(conn)
    table, url_col, ts_col = cols["table"], cols["url_col"], cols["timestamp_col"]
    visited = f" WHERE {conditions[0][0]}" if conditions else ""
    and_visited = f" AND {conditions[0][0]}" if conditions else ""

    cursor.execute(f"SELECT COUNT(*) FROM {table}{visited}")
    total_entries = cursor.fetchone()[0]

    cursor.execute(f"SELECT SUM({cols['visit_count_col']}) FROM {table}{visited}")
    total_visits = cursor.fetchone()[0] or 0

    cursor.execute(f"SELECT MAX({ts_col}) FROM {table}{visited}")
    last_visit_timestamp = cursor.fetchone()[0]
    last_visit = format_ts(last_visit_timestamp) if last_visit_timestamp else None

    cursor.execute(f"SELECT MIN({ts_col}) FROM {table}{visited}")
    first_visit_timestamp = cursor.fetchone()[0]
    first_visit = format_ts(first_visit_timestamp) if first_visit_timestamp else None

    cursor.execute(
        f"SELECT DISTINCT COUNT(*) FROM {table} WHERE {url_col} LIKE 'http%'{and_visited}"
    )
    unique_urls = cursor.fetchone()[0]

    return {
        "total_entries": total_entries,
        "total_visits": total_visits,
        "unique_urls": unique_urls,
        "first_visit": first_visit,
        "last_visit": last_visit,
    }


def get_most_visited_pages(conn: sqlite3.Connection, limit: int = 20) -> list[tuple[str, str, int]]:
    """
    Gets most visited individual pages (not just domains).

    Args:
        conn: SQLite connection
        limit: Maximum number of pages to return

    Returns:
        List of (title, url, visit_count) tuples
    """
    schema = detect_schema(conn)
    if schema not in ("chrome", "firefox", "safari"):
        return []

    cols = get_schema_columns(schema)
    table = cols["table"]
    title_col = cols["title_col"]
    url_col = cols["url_col"]
    visit_count_col = cols["visit_count_col"]
    visited = f" AND {cols['timestamp_col']} > 0" if schema == "firefox" else ""

    cursor = conn.cursor()
    cursor.execute(
        f"SELECT {title_col}, {url_col}, {visit_count_col} FROM {table} WHERE {title_col} IS NOT NULL AND {url_col} LIKE 'http%'{visited} ORDER BY {visit_count_col} DESC LIMIT ?",
        (limit,),
    )
    return [(row[0], sanitize_url(row[1]), row[2]) for row in cursor.fetchall()]


def export_history(
    conn: sqlite3.Connection,
    format_type: str = "csv",
    limit: int = 1000,
    query: str | None = None,
) -> str:
    """
    Exports history to CSV or JSON format.

    Args:
        conn: SQLite connection
        format_type: 'csv' or 'json'
        limit: Maximum entries to export
        query: Optional search filter

    Returns:
        Formatted export string
    """
    import csv
    import json
    from io import StringIO

    from chronicle_mcp.core.formatters import escape_csv_cell

    cols, format_ts, conditions = _history_source(conn)

    if query:
        search_query = f"%{query}%"
        conditions.append(
            (
                f"{cols['title_col']} LIKE ? OR {cols['url_col']} LIKE ?",
                search_query,
                search_query,
            )
        )

    sql, params = build_search_query(
        table=cols["table"],
        columns=[cols["title_expr"], cols["url_col"], cols["timestamp_col"]],
        conditions=conditions,
        order_by=cols["timestamp_col"],
        order_dir="DESC",
        limit=limit,
    )

    cursor = conn.cursor()
    cursor.execute(sql, params)
    rows = [
        {"title": title, "url": sanitize_url(url), "timestamp": format_ts(ts)}
        for title, url, ts in cursor.fetchall()
    ]

    if format_type == "csv":
        output = StringIO()
        if rows:
            writer = csv.DictWriter(output, fieldnames=["title", "url", "timestamp"])
            writer.writeheader()
            for row in rows:
                row["title"] = escape_csv_cell(row["title"] or "")
                row["url"] = escape_csv_cell(row["url"])
                writer.writerow(row)
        return output.getvalue()
    elif format_type == "json":
        return json.dumps({"exported_entries": len(rows), "entries": rows}, indent=2)
    else:
        raise ValueError(f"Unsupported export format: {format_type}")


def get_history_entries(conn: sqlite3.Connection, limit: int = 10000) -> list[dict[str, Any]]:
    """
    Gets all history entries from a browser database.

    Args:
        conn: SQLite connection
        limit: Maximum entries to retrieve

    Returns:
        List of dicts with 'title', 'url', 'last_visit_time' and 'visit_count' keys.
        Timestamps are microseconds since the source browser's epoch.
    """
    schema = detect_schema(conn)
    cursor = conn.cursor()

    if schema == "firefox":
        cursor.execute(
            "SELECT title, url, last_visit_date, visit_count FROM moz_places WHERE url IS NOT NULL AND last_visit_date > 0 ORDER BY last_visit_date DESC LIMIT ?",
            (limit,),
        )
    elif schema == "safari":
        cursor.execute(
            "SELECT title, url, visit_time, visit_count FROM history_items ORDER BY visit_time DESC LIMIT ?",
            (limit,),
        )
    else:
        cursor.execute(
            "SELECT title, url, last_visit_time, visit_count FROM urls ORDER BY last_visit_time DESC LIMIT ?",
            (limit,),
        )
    scale = 1000000 if schema == "safari" else 1
    return [
        {
            "title": title or "",
            "url": url,
            "last_visit_time": int((timestamp or 0) * scale),
            "visit_count": visit_count or 0,
        }
        for title, url, timestamp, visit_count in cursor.fetchall()
    ]


def insert_history_entries(
    conn: sqlite3.Connection,
    entries: list[dict[str, Any]],
    merge_strategy: str = "latest",
    source_schema: str | None = None,
    target_browser: str = "target",
) -> int:
    """
    Merges history entries into a Chromium-family database in one transaction.

    Args:
        conn: SQLite connection
        entries: List of dicts with 'title', 'url', 'last_visit_time' and
            optionally 'visit_count' keys
        merge_strategy: What to do with a URL that is already present:
            'latest' takes the title and time of a newer entry,
            'combine' adds the entry's visit count and keeps the newer time
            (not idempotent: running it again adds the counts again),
            'dedupe' leaves it alone
        source_schema: Schema the timestamps come from (None means Chrome)
        target_browser: Browser name used in error messages

    Returns:
        Number of rows inserted or changed. Entries without a URL or timestamp
        are skipped.

    Raises:
        UnsupportedOperationError: If the database is not a Chromium-family one
        DatabaseLockedError: If the database is locked
    """
    from chronicle_mcp.core.exceptions import DatabaseLockedError, UnsupportedOperationError

    if not entries:
        return 0

    changed = 0
    try:
        schema = detect_schema(conn)
        if schema != "chrome":
            raise UnsupportedOperationError(
                f"Writing history into a {schema} database is not supported. Nothing was written."
            )

        source_epoch = BROWSER_EPOCHS.get(source_schema or schema, BROWSER_EPOCHS[schema])
        offset = (source_epoch - BROWSER_EPOCHS[schema]) // timedelta(microseconds=1)

        cursor = conn.cursor()
        if not conn.in_transaction:
            cursor.execute("BEGIN IMMEDIATE")

        for entry in entries:
            url = entry.get("url")
            source_time = entry.get("last_visit_time")
            if not url or not source_time:
                continue
            timestamp = source_time + offset
            title = entry.get("title") or ""
            visit_count = entry.get("visit_count") or 0

            # url is not UNIQUE, so INSERT OR REPLACE would add a second row
            cursor.execute(
                "SELECT rowid, title, visit_count, last_visit_time FROM urls WHERE url = ? "
                "ORDER BY last_visit_time DESC LIMIT 1",
                (url,),
            )
            row = cursor.fetchone()

            if row is None:
                cursor.execute(
                    "INSERT INTO urls (url, title, visit_count, last_visit_time) "
                    "VALUES (?, ?, ?, ?)",
                    (url, title, max(visit_count, 1), timestamp),
                )
            else:
                rowid, old_title, old_count, old_time = row
                newer = timestamp > (old_time or 0)
                if merge_strategy == "latest" and newer:
                    cursor.execute(
                        "UPDATE urls SET title = ?, last_visit_time = ? WHERE rowid = ?",
                        (title or old_title, timestamp, rowid),
                    )
                elif merge_strategy == "combine" and (newer or visit_count):
                    cursor.execute(
                        "UPDATE urls SET visit_count = ?, last_visit_time = ? WHERE rowid = ?",
                        ((old_count or 0) + visit_count, max(timestamp, old_time or 0), rowid),
                    )
                else:
                    continue
            changed += 1

        conn.commit()
    except sqlite3.OperationalError as e:
        conn.rollback()
        if "locked" in str(e).lower() or "busy" in str(e).lower():
            raise DatabaseLockedError(target_browser) from e
        raise
    except BaseException:
        conn.rollback()
        raise

    return changed


def sync_to_browser(
    target_db_path: str,
    entries: list[dict[str, Any]],
    merge_strategy: str = "latest",
    source_schema: str | None = None,
    target_browser: str = "target",
) -> int:
    """
    Syncs history entries directly to a browser database file.

    This function writes entries directly to the browser database without using
    temporary files, which is the appropriate approach for sync operations.

    Args:
        target_db_path: Path to the target browser database
        entries: List of dicts as returned by get_history_entries
        merge_strategy: 'latest', 'combine' or 'dedupe' (see insert_history_entries)
        source_schema: Schema the timestamps come from (None means Chrome)
        target_browser: Browser name used in error messages

    Returns:
        Number of rows inserted or changed

    Raises:
        ValueError: If target database is not a valid SQLite database with history table
        UnsupportedOperationError: If the target is not a Chromium-family database
        DatabaseLockedError: If the database is locked
    """
    from chronicle_mcp.core.exceptions import DatabaseLockedError

    if not entries:
        return 0

    # sqlite3.connect would silently create a missing file
    if not os.path.isfile(target_db_path):
        raise ValueError(f"Target database at {target_db_path} does not exist")

    with _sync_lock:
        conn = sqlite3.connect(target_db_path, timeout=SYNC_BUSY_TIMEOUT_SECONDS)
        try:
            try:
                cursor = conn.cursor()
                cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
                tables = [row[0] for row in cursor.fetchall()]
            except sqlite3.OperationalError as e:
                if "locked" in str(e).lower():
                    raise DatabaseLockedError(target_browser, target_db_path) from e
                raise

            has_history_table = any(t in tables for t in ["urls", "moz_places", "history_items"])
            if not has_history_table:
                raise ValueError(
                    f"Target database at {target_db_path} does not contain a recognized history table. "
                    f"Found tables: {tables}"
                )

            return insert_history_entries(
                conn, entries, merge_strategy, source_schema, target_browser
            )
        finally:
            conn.close()


def search_with_regex(
    conn: sqlite3.Connection,
    pattern: str,
    limit: int = 20,
    timeout_seconds: float = 1.0,
    exclude_domains: list[str] | None = None,
    sort_by: str = "date",
) -> list[tuple[str, str, str]]:
    """
    Searches history using regex patterns.

    Args:
        conn: SQLite connection
        pattern: Python regex pattern
        limit: Maximum results
        timeout_seconds: Maximum time to spend on regex matching
        exclude_domains: Domains to exclude from results
        sort_by: 'date', 'visit_count', 'title'

    Returns:
        List of (title, url, timestamp) tuples

    Raises:
        ValueError: If regex pattern is invalid
        TimeoutError: If regex matching exceeds timeout
    """
    cursor = conn.cursor()
    try:
        compiled = re.compile(pattern, re.IGNORECASE)
        cols, format_ts, conditions = _history_source(conn)
        conditions.extend(_exclusions(cols, exclude_domains))
        order_column, order_dir = _order_for(cols, sort_by)
        sql, params = build_search_query(
            table=cols["table"],
            columns=[cols["title_expr"], cols["url_col"], cols["timestamp_col"]],
            conditions=conditions,
            order_by=order_column,
            order_dir=order_dir,
        )
        cursor.execute(sql, params)
        matches: list[tuple[str, str, str]] = []
        timeout_flag = threading.Event()

        def timeout_handler() -> None:
            timeout_flag.set()

        timer = threading.Timer(timeout_seconds, timeout_handler)
        timer.start()

        try:
            for title, url, ts in cursor:
                if len(matches) >= limit:
                    break
                if timeout_flag.is_set():
                    raise TimeoutError("Regex matching exceeded time limit")
                if compiled.search(title or "") or compiled.search(url or ""):
                    matches.append((title, sanitize_url(url), format_ts(ts)))
        finally:
            timer.cancel()
            timer.join()

        return matches
    except re.error as e:
        raise ValueError(f"Invalid regex pattern: {e}")


def search_with_fuzzy(
    conn: sqlite3.Connection,
    query: str,
    threshold: float = 0.7,
    limit: int = 20,
    exclude_domains: list[str] | None = None,
) -> list[tuple[str, str, str, float]]:
    """
    Searches history with fuzzy matching for typos.

    Every word of the query must resemble a word of the title or of the URL's host and
    path. An entry scores as high as its worst matching word, or as the whole title or URL
    compared with the whole query if that is higher.

    Only the most recently visited FUZZY_CANDIDATE_LIMIT entries are scored.

    Args:
        conn: SQLite connection
        query: Search term to match
        threshold: Minimum similarity score (0-1)
        limit: Maximum results
        exclude_domains: Domains to exclude from results

    Returns:
        List of (title, url, timestamp, score) tuples, best score first
    """
    cursor = conn.cursor()
    cols, format_ts, conditions = _history_source(conn)
    conditions.extend(_exclusions(cols, exclude_domains))
    sql, params = build_search_query(
        table=cols["table"],
        columns=[cols["title_expr"], cols["url_col"], cols["timestamp_col"]],
        conditions=conditions,
        order_by=cols["timestamp_col"],
        order_dir="DESC",
        limit=FUZZY_CANDIDATE_LIMIT,
    )
    cursor.execute(sql, params)

    def score_of(text: str, wanted: str = query) -> float:
        # The length ratio bounds the similarity, so hopeless strings are not compared
        if not text or 2 * min(len(wanted), len(text)) < threshold * (len(wanted) + len(text)):
            return 0.0
        return fuzzy_match_score(wanted, text)

    # Pages share many words, so each pair is compared once
    word_scores: dict[tuple[str, str], float] = {}

    def word_score(wanted: str, word: str) -> float:
        pair = (wanted, word)
        if pair not in word_scores:
            word_scores[pair] = score_of(word, wanted)
        return word_scores[pair]

    query_words = set(_WORD.findall(query.lower()))
    if len(query_words) > MAX_FUZZY_WORDS:
        query_words = set()

    def words_score(title: str, url: str) -> float:
        words = set(_WORD.findall(f"{title} {url.partition('://')[2].partition('?')[0]}".lower()))
        if not query_words or not words:
            return 0.0
        lowest = 1.0
        for wanted in query_words:
            lowest = min(lowest, max(word_score(wanted, word) for word in words))
            if lowest < threshold:
                break
        return lowest

    matches = []
    for title, url, ts in cursor.fetchall():
        if not url:
            continue
        score = max(score_of(title or ""), score_of(url), words_score(title or "", url))
        if score >= threshold:
            matches.append((title, sanitize_url(url), format_ts(ts), round(score, 3)))

    matches.sort(key=lambda x: x[3], reverse=True)
    return matches[:limit]


def search_history_advanced(
    conn: sqlite3.Connection,
    query: str,
    limit: int = 20,
    exclude_domains: list[str] | None = None,
    sort_by: str = "date",
    use_regex: bool = False,
    use_fuzzy: bool = False,
    fuzzy_threshold: float = 0.7,
) -> list[tuple[str, str, str]]:
    """
    Advanced search with multiple options.

    Args:
        conn: SQLite connection
        query: Search term
        limit: Maximum results
        exclude_domains: Domains to exclude
        sort_by: 'date', 'visit_count', 'title'
        use_regex: Use regex matching
        use_fuzzy: Use fuzzy matching
        fuzzy_threshold: Minimum similarity for fuzzy matching

    Returns:
        List of (title, url, timestamp) tuples
    """
    if use_regex:
        return search_with_regex(
            conn, query, limit, exclude_domains=exclude_domains, sort_by=sort_by
        )

    if use_fuzzy:
        results = search_with_fuzzy(conn, query, fuzzy_threshold, limit, exclude_domains)
        return [(title, url, ts) for title, url, ts, _ in results]

    cursor = conn.cursor()
    cols, format_ts, conditions = _history_source(conn)
    conditions.append(
        (f"{cols['title_col']} LIKE ? OR {cols['url_col']} LIKE ?", f"%{query}%", f"%{query}%")
    )
    conditions.extend(_exclusions(cols, exclude_domains))
    order_column, order_dir = _order_for(cols, sort_by)

    sql, params = build_search_query(
        table=cols["table"],
        columns=[cols["title_expr"], cols["url_col"], cols["timestamp_col"]],
        conditions=conditions,
        order_by=order_column,
        order_dir=order_dir,
        limit=limit,
    )

    cursor.execute(sql, params)
    return [(title, sanitize_url(url), format_ts(ts)) for title, url, ts in cursor.fetchall()]


def query_history_universal(
    conn: sqlite3.Connection,
    query: str,
    limit: int = 10,
    schema: str | None = None,
) -> list[tuple[str, str, str]]:
    """
    Universal history query that works with any browser schema.

    Args:
        conn: SQLite connection
        query: Search term
        limit: Maximum results
        schema: Browser schema type (auto-detected if None)

    Returns:
        List of (title, url, timestamp) tuples
    """
    if schema is None:
        schema = detect_schema(conn)

    cursor = conn.cursor()
    search_query = f"%{query}%"

    if schema == "chrome":
        cursor.execute(
            "SELECT title, url, last_visit_time FROM urls WHERE title LIKE ? OR url LIKE ? ORDER BY last_visit_time DESC LIMIT ?",
            (search_query, search_query, limit),
        )
        return [
            (title, sanitize_url(url), format_chrome_timestamp(ts))
            for title, url, ts in cursor.fetchall()
        ]

    elif schema == "firefox":
        cursor.execute(
            "SELECT p.title, p.url, v.visit_date FROM moz_places p JOIN moz_visits v ON p.id = v.place_id WHERE p.title LIKE ? OR p.url LIKE ? ORDER BY v.visit_date DESC LIMIT ?",
            (search_query, search_query, limit),
        )
        return [
            (title, sanitize_url(url), format_firefox_timestamp(ts))
            for title, url, ts in cursor.fetchall()
        ]

    elif schema == "safari":
        cursor.execute(
            "SELECT hi.title, hi.url, hv.visit_time FROM history_items hi JOIN history_visits hv ON hi.id = hv.history_item_id WHERE hi.title LIKE ? OR hi.url LIKE ? ORDER BY hv.visit_time DESC LIMIT ?",
            (search_query, search_query, limit),
        )
        return [
            (title, sanitize_url(url), format_safari_timestamp(ts))
            for title, url, ts in cursor.fetchall()
        ]

    else:
        raise ValueError(f"Unsupported browser schema: {schema}")
