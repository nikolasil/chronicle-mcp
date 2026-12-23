"""Bookmark and download query operations.

This module provides functions for querying bookmarks and downloads
from various browser databases (Chrome, Firefox, Safari).
"""

import re
import sqlite3
from typing import Any
from urllib.parse import unquote

from chronicle_mcp.core.exceptions import DatabaseError, DatabaseLockedError
from chronicle_mcp.database.timestamps import format_chrome_timestamp, format_firefox_timestamp
from chronicle_mcp.database.utils import sanitize_url


def query_bookmarks_chrome(
    bookmark_path: str, query: str | None = None, limit: int = 50
) -> list[tuple[str, str]]:
    """
    Queries Chrome-based browser bookmarks from JSON file.

    Args:
        bookmark_path: Path to Bookmarks JSON file
        query: Optional search term to filter bookmarks
        limit: Maximum number of results

    Returns:
        List of (title, url) tuples
    """
    import json

    bookmarks = []
    try:
        with open(bookmark_path, encoding="utf-8") as f:
            data = json.load(f)

        def extract_bookmarks(node: dict[str, Any]) -> None:
            if node.get("type") == "url":
                title = node.get("name", "")
                url = node.get("url", "")
                if title or url:
                    bookmarks.append((title, url))
            elif node.get("type") == "folder":
                for child in node.get("children", []):
                    extract_bookmarks(child)

        for root in data.get("roots", {}).values():
            if isinstance(root, dict):
                extract_bookmarks(root)

    except (OSError, json.JSONDecodeError):
        return []

    if query:
        query_lower = query.lower()
        bookmarks = [
            (title, url)
            for title, url in bookmarks
            if query_lower in (title or "").lower() or query_lower in (url or "").lower()
        ]

    return [(title, sanitize_url(url) if url else url) for title, url in bookmarks[:limit]]


def query_bookmarks_firefox(
    conn: sqlite3.Connection, query: str | None = None, limit: int = 50
) -> list[tuple[str, str]]:
    """
    Queries Firefox bookmarks from places.sqlite.

    Args:
        conn: SQLite connection to places.sqlite
        query: Optional search term to filter bookmarks
        limit: Maximum number of results

    Returns:
        List of (title, url) tuples
    """
    cursor = conn.cursor()

    if query:
        search_query = f"%{query}%"
        cursor.execute(
            "SELECT p.title, p.url FROM moz_bookmarks b JOIN moz_places p ON b.fk = p.id WHERE p.title LIKE ? OR p.url LIKE ? LIMIT ?",
            (search_query, search_query, limit),
        )
    else:
        cursor.execute(
            "SELECT p.title, p.url FROM moz_bookmarks b JOIN moz_places p ON b.fk = p.id LIMIT ?",
            (limit,),
        )

    return [(title, sanitize_url(url)) for title, url in cursor.fetchall() if url]


def _basename(path: str | None) -> str:
    # The database may come from another OS, so split on both separators.
    return re.split(r"[\\/]", path or "")[-1]


def _file_uri_basename(uri: str | None) -> str:
    return _basename(unquote(uri or ""))


def _redact_url(url: str | None) -> str | None:
    return sanitize_url(url) if url else url


def _select_downloads(
    conn: sqlite3.Connection, source: str, query: str | None, limit: int
) -> list[tuple[str, str, int]]:
    """Filter, order and limit a SELECT that yields filename, url and started."""
    conn.create_function("redact_url", 1, _redact_url)
    sql = f"SELECT filename, redact_url(url), started FROM ({source}) WHERE filename != ''"
    params: list[Any] = []
    if query:
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        sql += " AND (filename LIKE ? ESCAPE '\\' OR redact_url(url) LIKE ? ESCAPE '\\')"
        params += [f"%{escaped}%"] * 2
    sql += " ORDER BY started DESC LIMIT ?"
    return conn.execute(sql, [*params, limit]).fetchall()


def query_downloads_chrome(
    conn: sqlite3.Connection, query: str | None = None, limit: int = 50
) -> list[tuple[str, str, str]]:
    """
    Queries downloads from Chrome-based browser history database.

    Args:
        conn: SQLite connection to History database
        query: Optional search term to filter downloads
        limit: Maximum number of results

    Returns:
        List of (filename, url, timestamp) tuples
    """
    conn.create_function("download_name", 1, _basename)
    # The last entry of the redirect chain is where the file actually came from.
    source = """
        SELECT download_name(COALESCE(NULLIF(d.target_path, ''), d.current_path)) AS filename,
               COALESCE(
                   (SELECT NULLIF(c.url, '') FROM downloads_url_chains c
                    WHERE c.id = d.id ORDER BY c.chain_index DESC LIMIT 1),
                   d.tab_url
               ) AS url,
               d.start_time AS started
        FROM downloads d
    """
    return [
        (filename, url, format_chrome_timestamp(started))
        for filename, url, started in _select_downloads(conn, source, query, limit)
    ]


def query_downloads_firefox(
    conn: sqlite3.Connection, query: str | None = None, limit: int = 50
) -> list[tuple[str, str, str]]:
    """
    Queries downloads from Firefox places.sqlite.

    Args:
        conn: SQLite connection to places.sqlite
        query: Optional search term to filter downloads
        limit: Maximum number of results

    Returns:
        List of (filename, url, timestamp) tuples
    """
    conn.create_function("download_name", 1, _file_uri_basename)
    source = """
        SELECT download_name(a.content) AS filename,
               p.url AS url,
               COALESCE(
                   (SELECT MAX(v.visit_date) FROM moz_historyvisits v WHERE v.place_id = p.id),
                   a.dateAdded
               ) AS started
        FROM moz_annos a
        JOIN moz_anno_attributes n ON n.id = a.anno_attribute_id
        JOIN moz_places p ON p.id = a.place_id
        WHERE n.name = 'downloads/destinationFileURI'
    """
    return [
        (filename, url, format_firefox_timestamp(started))
        for filename, url, started in _select_downloads(conn, source, query, limit)
    ]


def query_bookmarks(
    bookmark_path: str | None,
    schema: str = "chrome",
    query: str | None = None,
    limit: int = 50,
) -> list[tuple[str, str]]:
    """
    Universal bookmark query that works with any browser.

    Args:
        bookmark_path: Path to bookmarks file/database
        schema: Browser schema type (chrome, firefox, safari)
        query: Optional search term
        limit: Maximum results

    Returns:
        List of (title, url) tuples
    """
    if not bookmark_path:
        return []

    if schema == "firefox":
        import glob as g
        import os

        expanded = os.path.expanduser(os.path.expandvars(bookmark_path))
        if "*" in expanded:
            matches = g.glob(expanded)
            if not matches:
                return []
            bookmark_path = matches[0]

        conn = sqlite3.connect(bookmark_path)
        try:
            return query_bookmarks_firefox(conn, query, limit)
        finally:
            conn.close()
    else:
        return query_bookmarks_chrome(bookmark_path, query, limit)


def query_downloads(
    download_path: str | None,
    schema: str = "chrome",
    query: str | None = None,
    limit: int = 50,
) -> list[tuple[str, str, str]]:
    """
    Universal downloads query that works with any browser.

    Args:
        download_path: Path to downloads database
        schema: Browser schema type (chrome, firefox, safari)
        query: Optional search term
        limit: Maximum results

    Returns:
        List of (filename, url, timestamp) tuples

    Raises:
        DatabaseLockedError: If the database is locked
        DatabaseError: For other SQL errors
    """
    from chronicle_mcp.database.query import detect_schema

    if not download_path:
        return []

    import glob as g
    import os

    expanded = os.path.expanduser(os.path.expandvars(download_path))
    if "*" in expanded:
        matches = g.glob(expanded)
        if not matches:
            return []
        download_path = matches[0]

    # connect() would create an empty file at a missing path.
    if not os.path.exists(download_path):
        return []

    try:
        conn = sqlite3.connect(download_path)
        try:
            detected_schema = detect_schema(conn)
            if detected_schema == "firefox" or schema == "firefox":
                return query_downloads_firefox(conn, query, limit)
            else:
                return query_downloads_chrome(conn, query, limit)
        finally:
            conn.close()
    except sqlite3.OperationalError as e:
        message = str(e).lower()
        if "locked" in message or "busy" in message:
            raise DatabaseLockedError(schema, download_path) from e
        raise DatabaseError(f"Failed to read downloads: {e}") from e
