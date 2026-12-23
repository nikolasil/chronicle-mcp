"""Deduplication service for browser history.

Provides duplicate detection and deletion functionality.
"""

from difflib import SequenceMatcher
from typing import Any
from urllib.parse import urlsplit

from chronicle_mcp.core._connection import with_connection
from chronicle_mcp.core.exceptions import UnsupportedOperationError, ValidationError
from chronicle_mcp.core.validation import (
    validate_bool,
    validate_browser,
    validate_fuzzy_threshold,
    validate_limit,
)
from chronicle_mcp.database import detect_schema
from chronicle_mcp.database.utils import sanitize_url

# Per schema: (title, url, visit_count, last visit, rowid)
_ENTRY_QUERIES = {
    "chrome": "SELECT title, url, visit_count, last_visit_time, rowid FROM urls",
    "firefox": "SELECT COALESCE(title, ''), url, visit_count, last_visit_date, rowid FROM moz_places",
    "safari": "SELECT title, url, visit_count, 0, rowid FROM history_items",
}


def _fetch_entries(browser: str) -> list[Any]:
    """Get the most visited history entries for comparison."""

    def get_entries(conn: Any) -> list[Any]:
        query = _ENTRY_QUERIES.get(detect_schema(conn))
        if query is None:
            return []
        cursor = conn.cursor()
        cursor.execute(f"{query} WHERE visit_count > 0 ORDER BY visit_count DESC LIMIT 500")
        return cursor.fetchall()  # type: ignore[no-any-return]

    return with_connection(browser, get_entries)  # type: ignore[no-any-return]


def _page_key(url: str) -> str:
    """Key under which two URLs are the same page.

    Only the scheme (http/https), a leading "www." and a trailing slash are
    ignored. Path, query and fragment keep their case.
    """
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url
    scheme = "" if parts.scheme in ("http", "https") else f"{parts.scheme}:"
    host = parts.netloc.lower().removeprefix("www.")
    return f"{scheme}{host}{parts.path.rstrip('/')}?{parts.query}#{parts.fragment}"


class DedupService:
    """Service for finding and removing duplicate history entries."""

    @classmethod
    def find_duplicate_entries(
        cls,
        browser: str,
        similarity_threshold: float = 0.9,
        limit: int = 100,
    ) -> dict[str, Any]:
        """Find potential duplicate history entries.

        Args:
            browser: Browser to analyze
            similarity_threshold: URL similarity threshold (0.0-1.0)
            limit: Maximum number of duplicate groups to return

        Returns:
            Dictionary with duplicate groups and statistics
        """
        browser_lower = validate_browser(browser)
        validate_limit(limit, 1, 1000)
        validate_fuzzy_threshold(similarity_threshold)

        def normalize_url_for_comparison(url: str) -> str:
            """Normalize URL for comparison (strip http/https, www, trailing slashes)."""
            url_clean = url.strip().lower()
            if url_clean.startswith("http://"):
                url_clean = url_clean[7:]
            elif url_clean.startswith("https://"):
                url_clean = url_clean[8:]
            if url_clean.startswith("www."):
                url_clean = url_clean[4:]
            url_clean = url_clean.rstrip("/")
            return url_clean

        def url_similarity(url1: str, url2: str) -> float:
            """Calculate similarity between two URLs."""
            url1_clean = normalize_url_for_comparison(url1)
            url2_clean = normalize_url_for_comparison(url2)
            if url1_clean == url2_clean:
                return 1.0
            return SequenceMatcher(None, url1_clean, url2_clean).ratio()

        duplicates: list[dict[str, Any]] = []
        seen_urls: list[tuple[str, str, int]] = []

        entries = _fetch_entries(browser_lower)

        for title, url, visit_count, *_ in entries:
            if not url:
                continue
            url_duplicates: list[dict[str, Any]] = []
            for existing_url, existing_title, existing_count in seen_urls:
                sim = url_similarity(url, existing_url)
                if sim >= similarity_threshold:
                    url_duplicates.append(
                        {
                            "url": sanitize_url(existing_url),
                            "title": existing_title,
                            "visit_count": existing_count,
                            "similarity": round(sim, 3),
                        }
                    )
            if url_duplicates:
                duplicates.append(
                    {
                        "url": sanitize_url(url),
                        "title": title,
                        "visit_count": visit_count,
                        "similar_to": url_duplicates[:5],
                    }
                )
            seen_urls.append((url, title, visit_count))
            if len(duplicates) >= limit:
                break

        return {
            "browser": browser_lower,
            "similarity_threshold": similarity_threshold,
            "duplicate_groups": duplicates,
            "total_duplicates": len(duplicates),
            "total_entries_analyzed": len(entries),
        }

    @classmethod
    def delete_duplicates(
        cls,
        browser: str,
        similarity_threshold: float = 0.9,
        keep_strategy: str = "most_visits",
        confirm: bool = False,
        _preview_result: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Preview which duplicate history entries could be removed.

        Entries are proposed for removal only when their normalized URLs are equal;
        fuzzy similarity is only used by find_duplicate_entries. Deletion itself is
        not supported.

        Args:
            browser: Browser to analyze
            similarity_threshold: Validated but not used to choose removals
            keep_strategy: Which entry to keep ('most_visits', 'most_recent', 'first')
            confirm: Must be False; True raises UnsupportedOperationError
            _preview_result: Unused, kept for backwards compatibility

        Returns:
            Dictionary with the preview. In each group "url" is the entry to keep
            and "similar_to" lists the entries proposed for removal.

        Raises:
            ValidationError: If an argument is invalid
            UnsupportedOperationError: If confirm is True
        """
        browser_lower = validate_browser(browser)
        valid_strategies = ["most_visits", "most_recent", "first"]
        if keep_strategy not in valid_strategies:
            raise ValidationError(
                f"Invalid keep_strategy. Must be one of: {valid_strategies}",
                field="keep_strategy",
            )
        validate_fuzzy_threshold(similarity_threshold)

        if validate_bool(confirm, "confirm"):
            raise UnsupportedOperationError(
                "Deleting duplicates is not supported. Nothing was deleted. "
                'Use the browser\'s own "clear browsing data" instead.'
            )

        pages: dict[str, list[Any]] = {}
        for entry in _fetch_entries(browser_lower):
            if entry[1]:
                pages.setdefault(_page_key(entry[1]), []).append(entry)

        rank = {
            "most_visits": lambda e: (e[2] or 0, e[3] or 0),
            "most_recent": lambda e: (e[3] or 0, e[2] or 0),
            "first": lambda e: -e[4],
        }[keep_strategy]

        def describe(entry: Any) -> dict[str, Any]:
            title, url, visit_count = entry[:3]
            return {"url": sanitize_url(url), "title": title, "visit_count": visit_count}

        groups: list[dict[str, Any]] = []
        for rows in pages.values():
            if len(rows) < 2:
                continue
            keep, *remove = sorted(rows, key=rank, reverse=True)
            groups.append(
                {
                    **describe(keep),
                    "similar_to": [{**describe(e), "similarity": 1.0} for e in remove],
                }
            )

        return {
            "preview": True,
            "message": f"Found {len(groups)} duplicate groups",
            "duplicate_groups": groups[:10],
            "total_duplicates": len(groups),
        }
