"""Access to the browsers' visit logs, which hold one row per visit.

The page tables only know a page's lifetime visit count and its last visit, which
says nothing about a period. Chrome keeps about 90 days of visits.
"""

import sqlite3
from collections.abc import Sequence
from datetime import datetime, timedelta

from chronicle_mcp.database.timestamps import BROWSER_EPOCHS

Period = tuple[datetime | None, datetime | None]

# Per schema: tables with the page as p, time column, type column
_VISIT_LOGS = {
    "chrome": ("visits v JOIN urls p ON p.id = v.url", "v.visit_time", "(v.transition & 255)"),
    "firefox": (
        "moz_historyvisits v JOIN moz_places p ON p.id = v.place_id",
        "v.visit_date",
        "v.visit_type",
    ),
}
_VISIT_TABLES = {"chrome": "visits", "firefox": "moz_historyvisits"}

# Visits the browsers leave out of a page's visit count: embedded frames (and downloads
# in Firefox), and reloads
_EMBEDDED = {"chrome": (3, 4), "firefox": (0, 4, 7, 8)}
_RELOAD = {"chrome": 8, "firefox": 9}


def has_visit_log(conn: sqlite3.Connection, schema: str) -> bool:
    """Whether the database has the visit log of its schema."""
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (_VISIT_TABLES.get(schema),),
    ).fetchone()
    return row is not None


def period_condition(
    column: str, schema: str, periods: Sequence[Period]
) -> tuple[str, list[int | str]]:
    """Builds the SQL condition for a time column being in any of the inclusive periods."""
    ranges = []
    params: list[int | str] = []
    for start, end in periods:
        bounds = [f"{column} > 0"]
        for operator, value in ((">=", start), ("<=", end)):
            if value is not None:
                bounds.append(f"{column} {operator} ?")
                params.append((value - BROWSER_EPOCHS[schema]) // timedelta(microseconds=1))
        ranges.append(f"({' AND '.join(bounds)})")
    return f"({' OR '.join(ranges)})", params


def visit_source(
    schema: str, periods: Sequence[Period] | None = None, reloads: bool = False
) -> tuple[str, str, list[int | str]]:
    """
    Builds the FROM and WHERE clauses that select visits, with the page as p.

    Args:
        schema: 'chrome' or 'firefox'
        periods: Inclusive (start, end) ranges; None means all visits
        reloads: Include reloads, which the browsers do not count as visits

    Returns:
        Tuple of (SQL, time column, parameters)
    """
    tables, time_column, type_column = _VISIT_LOGS[schema]
    skipped = _EMBEDDED[schema] if reloads else (*_EMBEDDED[schema], _RELOAD[schema])
    sql = f"FROM {tables} WHERE {type_column} NOT IN ({', '.join(map(str, skipped))})"
    if not periods:
        return sql, time_column, []
    condition, params = period_condition(time_column, schema, periods)
    return f"{sql} AND {condition}", time_column, params
