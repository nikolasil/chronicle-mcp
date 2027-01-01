"""Tests that numbers for a period count the visits made in it."""

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from chronicle_mcp.database import analytics_helpers as analytics
from chronicle_mcp.database import timestamps
from chronicle_mcp.database.history_queries import search_by_date

# A page opened often in December and once in January, and one opened only in December
VISITS = {
    "https://often.example/a": ["2026-12-05 10:00", "2026-12-20 11:00", "2026-12-20 12:00"]
    + ["2027-01-01 09:00"],
    "https://once.example/b": ["2026-12-31 23:30"],
}


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def _database(schema: str) -> sqlite3.Connection:
    epoch = timestamps.BROWSER_EPOCHS[schema]
    conn = sqlite3.connect(":memory:")
    if schema == "chrome":
        pages, visits, link, embed, reload = "urls", "visits", 0, 3, 8
        conn.execute(
            "CREATE TABLE urls (id INTEGER PRIMARY KEY, url, title, visit_count, last_visit_time)"
        )
        conn.execute("CREATE TABLE visits (id INTEGER PRIMARY KEY, url, visit_time, transition)")
        # Chrome stores flags above the lowest byte
        link, reload = link | 0x30000000, reload | 0x30000000
    else:
        pages, visits, link, embed, reload = "moz_places", "moz_historyvisits", 1, 4, 9
        conn.execute(
            "CREATE TABLE moz_places (id INTEGER PRIMARY KEY, url, title, visit_count, last_visit_date)"
        )
        conn.execute(
            "CREATE TABLE moz_historyvisits (id INTEGER PRIMARY KEY, place_id, visit_date, visit_type)"
        )
    for page, (url, times) in enumerate(VISITS.items(), 1):
        stamps = [(_utc(t) - epoch) // timedelta(microseconds=1) for t in times]
        conn.execute(
            f"INSERT INTO {pages} VALUES (?, ?, ?, ?, ?)",
            (page, url, f"Page {page}", 500, max(stamps)),
        )
        rows = [(page, stamp, link) for stamp in stamps]
        rows += [(page, stamps[0] + 1, embed), (page, stamps[0] + 2, reload)]
        conn.executemany(f"INSERT INTO {visits} VALUES (NULL, ?, ?, ?)", rows)
    return conn


@pytest.fixture(params=["chrome", "firefox"])
def conn(request):
    connection = _database(request.param)
    yield connection
    connection.close()


def test_counts_only_the_visits_in_the_period(conn):
    december = analytics.get_hourly_stats_for_period(conn, "2026-12-01", "2026-12-31")
    january = analytics.get_hourly_stats_for_period(conn, "2027-01-01", "2027-01-01")

    assert (december["total_visits"], december["unique_urls"]) == (4, 2)
    assert december["top_domains"] == [("often.example", 3), ("once.example", 1)]
    assert january["top_domains"] == [("often.example", 1)]


def test_overlapping_periods_count_a_visit_once(conn):
    bounds = timestamps.parse_date_bounds("2026-12-01", "2027-01-01")
    counts = analytics.get_category_stats(conn, {"x": ["often.example"]}, [bounds, bounds])
    assert counts == {"x": 4, "uncategorized": 1}


def test_stats_have_the_first_and_last_visit_in_the_period(conn):
    stats = analytics.get_stats_for_period(
        conn, *timestamps.parse_date_bounds("2026-12-01", "2026-12-20")
    )
    assert stats["total_visits"] == 3
    assert stats["first_visit"] == "2026-12-05T10:00:00+00:00"
    assert stats["last_visit"] == "2026-12-20T12:00:00+00:00"


def test_all_history_keeps_the_lifetime_count(conn):
    assert analytics.get_stats_for_period(conn)["total_visits"] == 1000


def test_date_search_finds_a_page_opened_again_later(conn):
    rows = search_by_date(conn, "often", "2026-12-01", "2026-12-31")
    assert rows == [("Page 1", "https://often.example/a", "2026-12-20T12:00:00+00:00")]


def test_days_and_hours_are_local(conn, monkeypatch):
    # 23:30 UTC on December 31 is already January 1 in a zone two hours ahead
    monkeypatch.setattr(timestamps, "LOCAL_TIMEZONE", timezone(timedelta(hours=2)))

    january = analytics.get_hourly_stats_for_period(conn, "2027-01-01", "2027-01-01")
    assert january["top_domains"] == [("often.example", 1), ("once.example", 1)]

    hours = analytics.get_visit_patterns_by_hour(conn)
    assert {hour: n for hour, n in hours.items() if n} == {1: 1, 11: 1, 12: 1, 13: 1, 14: 1}


def test_system_timezone_is_used(monkeypatch):
    monkeypatch.setattr(timestamps, "LOCAL_TIMEZONE", None)
    start, end = timestamps.parse_date_bounds("2026-07-01", "2026-07-01")
    assert start == datetime(2026, 7, 1).astimezone()
    assert end == datetime(2026, 7, 1, 23, 59, 59, 999999).astimezone()
    # An explicit timezone is kept, and very old dates do not fail
    assert timestamps.parse_date_bounds("2026-07-01T00:00Z", "2026-07-02")[0] == _utc("2026-07-01")
    assert timestamps.parse_date_bounds("0001-01-01", "2026-07-02")[0].tzinfo is not None
