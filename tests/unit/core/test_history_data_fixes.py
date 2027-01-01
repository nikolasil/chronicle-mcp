"""Regression tests for search, sync, delete and duplicate handling."""

import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from chronicle_mcp.core import HistoryService, ValidationError
from chronicle_mcp.core.exceptions import DatabaseLockedError, UnsupportedOperationError
from chronicle_mcp.core.validation import validate_regex_pattern
from chronicle_mcp.database import (
    export_history,
    get_browser_stats,
    get_history_entries,
    get_most_visited_pages,
    insert_history_entries,
    search_by_date,
    search_by_domain,
    search_history_advanced,
    search_with_fuzzy,
    search_with_regex,
    sync_to_browser,
)
from chronicle_mcp.database import search_advanced as search_module


def chrome_time(*args: int) -> int:
    delta = datetime(*args, tzinfo=timezone.utc) - datetime(1601, 1, 1, tzinfo=timezone.utc)
    return int(delta.total_seconds()) * 1_000_000


def firefox_time(*args: int) -> int:
    return int(datetime(*args, tzinfo=timezone.utc).timestamp()) * 1_000_000


def make_chrome(path: Path, rows: list[tuple[str, str, int, int]]) -> str:
    """rows: (url, title, visit_count, last_visit_time); url is not UNIQUE."""
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT, title TEXT, "
        "visit_count INTEGER DEFAULT 0 NOT NULL, last_visit_time INTEGER NOT NULL)"
    )
    conn.executemany(
        "INSERT INTO urls (url, title, visit_count, last_visit_time) VALUES (?, ?, ?, ?)", rows
    )
    conn.commit()
    conn.close()
    return str(path)


def make_firefox(path: Path, rows: list[tuple[str, str | None, int, int | None]]) -> str:
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE moz_places (id INTEGER PRIMARY KEY, url TEXT, title TEXT, "
        "visit_count INTEGER DEFAULT 0, last_visit_date INTEGER)"
    )
    conn.executemany(
        "INSERT INTO moz_places (url, title, visit_count, last_visit_date) VALUES (?, ?, ?, ?)",
        rows,
    )
    conn.commit()
    conn.close()
    return str(path)


def read_urls(path: str) -> list[tuple[str, str, int, int]]:
    conn = sqlite3.connect(path)
    rows = conn.execute(
        "SELECT url, title, visit_count, last_visit_time FROM urls ORDER BY url, id"
    ).fetchall()
    conn.close()
    return rows


@pytest.fixture
def use_browsers(monkeypatch):
    def apply(**paths: str) -> None:
        from chronicle_mcp import connection
        from chronicle_mcp.core import history_service

        for module in (connection, history_service):
            monkeypatch.setattr(module, "get_browser_path", paths.get)

    return apply


@pytest.fixture
def db(tmp_path):
    connections = []

    def open_db(path: str) -> sqlite3.Connection:
        conn = sqlite3.connect(path)
        connections.append(conn)
        return conn

    yield open_db
    for conn in connections:
        conn.close()


@pytest.fixture
def chrome_conn(tmp_path, db):
    rows = [
        ("https://github.com/a/python", "Zeta", 1, chrome_time(2024, 6, 15, 14)),
        ("https://evil.com/python", "Evil python", 99, chrome_time(2024, 6, 15, 13)),
        ("https://github.com/b", "Alpha python", 5, chrome_time(2024, 6, 14, 9)),
    ]
    return db(make_chrome(tmp_path / "History", rows))


@pytest.fixture
def firefox_conn(tmp_path, db):
    rows = [
        ("https://mozilla.org/python", "Python docs", 4, firefox_time(2024, 6, 15, 14)),
        ("https://mozilla.org/other", None, 2, firefox_time(2024, 6, 14, 9)),
        ("https://mozilla.org/bookmark-python", "Python bookmark", 0, None),
        ("https://mozilla.org/zero-python", "Python zero", 0, 0),
    ]
    return db(make_firefox(tmp_path / "places.sqlite", rows))


def titles(results):
    return [row[0] for row in results]


class TestSearch:
    def test_domain_query_does_not_leak_other_domains(self, chrome_conn):
        results = search_by_domain(chrome_conn, "github.com", query="python")
        assert titles(results) == ["Zeta", "Alpha python"]

    def test_domain_exclusion_applies_to_title_matches(self, chrome_conn):
        results = search_by_domain(chrome_conn, "com", query="python", exclude_domains=["evil.com"])
        assert titles(results) == ["Zeta", "Alpha python"]

    def test_same_day_range_covers_the_whole_day(self, chrome_conn):
        results = search_by_date(chrome_conn, "python", "2024-06-15", "2024-06-15")
        assert titles(results) == ["Zeta", "Evil python"]

    def test_bad_date_raises(self, chrome_conn):
        with pytest.raises(ValueError):
            search_by_date(chrome_conn, "python", "nonsense", "2024-06-15")

    def test_regex_applies_exclusions_and_sort(self, chrome_conn):
        results = search_history_advanced(
            chrome_conn,
            "pyth.n",
            exclude_domains=["evil.com"],
            sort_by="title",
            use_regex=True,
        )
        assert titles(results) == ["Alpha python", "Zeta"]

    def test_fuzzy_applies_exclusions(self, chrome_conn):
        results = search_history_advanced(
            chrome_conn,
            "Evil pythxn",
            exclude_domains=["evil.com"],
            use_fuzzy=True,
            fuzzy_threshold=0.6,
        )
        assert titles(results) == ["Alpha python"]

    def test_fuzzy_matches_a_typo(self, chrome_conn):
        results = search_with_fuzzy(chrome_conn, "Evil pythxn", threshold=0.8)
        assert [(row[0], row[3]) for row in results] == [("Evil python", 0.909)]

    def test_regex_finds_matches_older_than_limit_times_three(self, tmp_path, db):
        rows = [(f"https://a.com/{i}", "noise", 1, chrome_time(2024, 6, 15)) for i in range(20)]
        rows.append(("https://a.com/needle", "needle", 1, chrome_time(2020, 1, 1)))
        conn = db(make_chrome(tmp_path / "History", rows))
        assert titles(search_with_regex(conn, "needle", limit=1)) == ["needle"]


class TestRegexSafety:
    @pytest.mark.parametrize(
        "pattern", [r"^([a-z]+)+$", r"(a|b+)*c", r"(?:\d*x)+", r"((ab)*c)+?", r"(x+x+){2,}"]
    )
    def test_nested_unbounded_quantifiers_are_rejected(self, pattern):
        with pytest.raises(ValidationError, match="nested quantifiers"):
            validate_regex_pattern(pattern)

    @pytest.mark.parametrize(
        "pattern", [r"github\.com/.*/issues/\d+", r"(ab){3}c+", r"(a+){2}", r"^https://(www\.)?x"]
    )
    def test_ordinary_patterns_pass(self, pattern):
        assert validate_regex_pattern(pattern) is None


class TestFirefox:
    def test_domain_search_skips_never_visited(self, firefox_conn):
        results = search_by_domain(firefox_conn, "mozilla.org")
        assert [(row[0], row[2]) for row in results] == [
            ("Python docs", "2024-06-15T14:00:00+00:00"),
            ("", "2024-06-14T09:00:00+00:00"),
        ]

    def test_stats(self, firefox_conn):
        assert get_browser_stats(firefox_conn) == {
            "total_entries": 2,
            "total_visits": 6,
            "unique_urls": 2,
            "first_visit": "2024-06-14T09:00:00+00:00",
            "last_visit": "2024-06-15T14:00:00+00:00",
        }

    def test_export_and_entries(self, firefox_conn):
        exported = json.loads(export_history(firefox_conn, "json", query="python"))
        assert [e["url"] for e in exported["entries"]] == ["https://mozilla.org/python"]
        assert [e["last_visit_time"] for e in get_history_entries(firefox_conn)] == [
            firefox_time(2024, 6, 15, 14),
            firefox_time(2024, 6, 14, 9),
        ]

    def test_regex_fuzzy_advanced_and_most_visited(self, firefox_conn):
        assert titles(search_with_regex(firefox_conn, "python")) == ["Python docs"]
        assert titles(search_with_fuzzy(firefox_conn, "Pythxn docs", 0.8)) == ["Python docs"]
        assert titles(search_history_advanced(firefox_conn, "python")) == ["Python docs"]
        assert titles(get_most_visited_pages(firefox_conn)) == ["Python docs"]


class TestSync:
    URL = "https://a.com/page"

    def entry(self, when: int, title: str = "New", count: int = 3):
        return {"url": self.URL, "title": title, "last_visit_time": when, "visit_count": count}

    def target(self, tmp_path, when=chrome_time(2024, 6, 15)):
        return make_chrome(tmp_path / "Target", [(self.URL, "Old", 10, when)])

    def test_syncing_twice_leaves_one_row_per_url(self, tmp_path):
        path = make_chrome(tmp_path / "Target", [])
        entries = [self.entry(chrome_time(2024, 6, 15))]
        assert sync_to_browser(path, entries) == 1
        assert sync_to_browser(path, entries) == 0
        assert read_urls(path) == [(self.URL, "New", 3, chrome_time(2024, 6, 15))]

    @pytest.mark.parametrize("strategy", ["latest", "dedupe"])
    def test_older_source_never_lowers_target(self, tmp_path, strategy):
        path = self.target(tmp_path)
        assert sync_to_browser(path, [self.entry(chrome_time(2020, 1, 1))], strategy) == 0
        assert read_urls(path) == [(self.URL, "Old", 10, chrome_time(2024, 6, 15))]

    def test_latest_takes_newer_title_and_time(self, tmp_path):
        path = self.target(tmp_path)
        assert sync_to_browser(path, [self.entry(chrome_time(2025, 1, 1))]) == 1
        assert read_urls(path) == [(self.URL, "New", 10, chrome_time(2025, 1, 1))]

    def test_combine_adds_counts_and_keeps_newer_time(self, tmp_path):
        path = self.target(tmp_path)
        entries = [self.entry(chrome_time(2020, 1, 1))]
        assert sync_to_browser(path, entries, "combine") == 1
        assert sync_to_browser(path, entries, "combine") == 1
        assert read_urls(path) == [(self.URL, "Old", 16, chrome_time(2024, 6, 15))]

    def test_entries_without_url_or_time_are_skipped(self, tmp_path):
        path = make_chrome(tmp_path / "Target", [])
        entries = [{"url": "", "last_visit_time": 1}, {"url": self.URL, "last_visit_time": 0}]
        assert sync_to_browser(path, entries) == 0
        assert read_urls(path) == []

    def test_firefox_to_chrome_keeps_the_date(self, tmp_path, use_browsers):
        source = make_firefox(
            tmp_path / "places.sqlite",
            [(self.URL, "New", 3, firefox_time(2024, 6, 15, 14))],
        )
        target = make_chrome(tmp_path / "History", [])
        use_browsers(firefox=source, chrome=target)
        result = HistoryService.sync_history("firefox", "chrome", dry_run=False)
        assert result["entries_count"] == 1
        assert read_urls(target) == [(self.URL, "New", 3, chrome_time(2024, 6, 15, 14))]

    @pytest.mark.parametrize("flag", [None, "false", 0])
    def test_non_bool_dry_run_writes_nothing(self, tmp_path, use_browsers, flag):
        source = make_firefox(
            tmp_path / "places.sqlite", [(self.URL, "New", 3, firefox_time(2025, 1, 1))]
        )
        target = self.target(tmp_path)
        use_browsers(firefox=source, chrome=target)
        before = Path(target).read_bytes()
        with pytest.raises(ValidationError, match="dry_run"):
            HistoryService.sync_history("firefox", "chrome", dry_run=flag)
        assert Path(target).read_bytes() == before

    def test_firefox_target_is_rejected_and_unchanged(self, tmp_path, use_browsers):
        source = make_chrome(tmp_path / "History", [(self.URL, "New", 1, chrome_time(2024, 1, 1))])
        target = make_firefox(tmp_path / "places.sqlite", [])
        use_browsers(chrome=source, firefox=target)
        before = Path(target).read_bytes()
        with pytest.raises(UnsupportedOperationError):
            HistoryService.sync_history("chrome", "firefox", dry_run=False)
        with pytest.raises(UnsupportedOperationError):
            sync_to_browser(target, [self.entry(chrome_time(2024, 1, 1))])
        assert Path(target).read_bytes() == before

    def test_missing_target_is_not_created(self, tmp_path):
        with pytest.raises(ValueError):
            sync_to_browser(str(tmp_path / "missing"), [self.entry(1)])
        assert not (tmp_path / "missing").exists()

    def test_failure_rolls_back_every_row(self, tmp_path, db):
        path = make_chrome(tmp_path / "Target", [])
        bad = {"url": "https://b.com/", "last_visit_time": "not a number"}
        with pytest.raises(TypeError):
            insert_history_entries(db(path), [self.entry(chrome_time(2024, 1, 1)), bad])
        assert read_urls(path) == []

    def test_locked_target(self, tmp_path, db, monkeypatch):
        path = self.target(tmp_path)
        monkeypatch.setattr(search_module, "SYNC_BUSY_TIMEOUT_SECONDS", 0.1)
        db(path).execute("BEGIN EXCLUSIVE")
        with pytest.raises(DatabaseLockedError):
            sync_to_browser(path, [self.entry(chrome_time(2025, 1, 1))])


class TestDeleteAndDuplicates:
    def chrome(self, tmp_path, use_browsers, rows):
        path = make_chrome(tmp_path / "History", rows)
        use_browsers(chrome=path)
        return path

    def test_confirmed_delete_raises_and_leaves_source(self, tmp_path, use_browsers):
        path = self.chrome(tmp_path, use_browsers, [("https://a.com/", "A", 1, 1)])
        before = Path(path).read_bytes()
        with pytest.raises(UnsupportedOperationError, match="Nothing was deleted"):
            HistoryService.delete_history("a.com", confirm=True)
        with pytest.raises(UnsupportedOperationError, match="Nothing was deleted"):
            HistoryService.delete_duplicates("chrome", confirm=True)
        assert Path(path).read_bytes() == before

    @pytest.mark.parametrize("flag", [None, "false"])
    def test_confirm_must_be_bool(self, flag):
        with pytest.raises(ValidationError, match="confirm"):
            HistoryService.delete_history("a", confirm=flag)
        with pytest.raises(ValidationError, match="confirm"):
            HistoryService.delete_duplicates("chrome", confirm=flag)

    @pytest.mark.parametrize(("query", "count"), [("%", 1), ("_", 1), ("\\", 0), ("a.com", 3)])
    def test_preview_treats_wildcards_literally(self, tmp_path, use_browsers, query, count):
        rows = [
            ("https://a.com/100%", "A", 1, 1),
            ("https://a.com/x_y", "B", 1, 2),
            ("https://a.com/plain", "C", 1, 3),
        ]
        self.chrome(tmp_path, use_browsers, rows)
        assert HistoryService.delete_history(query)["count"] == count

    def test_distinct_pages_are_not_duplicates(self, tmp_path, use_browsers):
        rows = [
            ("https://one.example/", "Home", 9, 1),
            ("https://unrelated.org/start", "Home", 8, 2),
            ("https://github.com/o/r/issues/123", "Issue", 7, 3),
            ("https://github.com/o/r/issues/124", "Issue", 6, 4),
            ("https://github.com/o/r/Issues/124", "Issue", 5, 5),
        ]
        self.chrome(tmp_path, use_browsers, rows)
        preview = HistoryService.delete_duplicates("chrome")
        assert preview["duplicate_groups"] == []
        found = HistoryService.find_duplicate_entries("chrome", similarity_threshold=1.0)
        assert [g["url"] for g in found["duplicate_groups"]] == [
            "https://github.com/o/r/Issues/124"
        ]

    def test_find_compares_urls_and_sanitizes_output(self, tmp_path, use_browsers):
        rows = [
            ("https://a.com/x?token=1", "One", 2, 1),
            ("https://a.com/x?token=2", "One", 1, 2),
        ]
        self.chrome(tmp_path, use_browsers, rows)
        assert (
            HistoryService.find_duplicate_entries("chrome", similarity_threshold=1.0)[
                "duplicate_groups"
            ]
            == []
        )
        groups = HistoryService.find_duplicate_entries("chrome")["duplicate_groups"]
        assert (groups[0]["url"], groups[0]["title"]) == ("https://a.com/x", "One")
        assert groups[0]["similar_to"][0]["url"] == "https://a.com/x"

    @pytest.mark.parametrize(
        ("strategy", "kept"),
        [
            ("most_visits", "http://www.a.com/p/"),
            ("most_recent", "https://a.com/p"),
            ("first", "https://www.a.com/p"),
        ],
    )
    def test_preview_keeps_the_chosen_row(self, tmp_path, use_browsers, strategy, kept):
        rows = [
            ("https://www.a.com/p", "First", 1, 10),
            ("http://www.a.com/p/", "Popular", 9, 20),
            ("https://a.com/p", "Recent", 2, 30),
        ]
        self.chrome(tmp_path, use_browsers, rows)
        preview = HistoryService.delete_duplicates("chrome", keep_strategy=strategy)
        group = preview["duplicate_groups"][0]
        assert group["url"] == kept
        assert sorted(e["url"] for e in group["similar_to"]) == sorted(
            {row[0] for row in rows} - {kept}
        )


def test_search_text_is_not_logged(monkeypatch, sample_chrome_db, caplog):
    from chronicle_mcp import connection

    monkeypatch.setattr(connection, "get_browser_path", lambda browser: sample_chrome_db)
    with caplog.at_level(logging.INFO):
        HistoryService.search_history("very-private-term")
    assert "very-private-term" not in caplog.text
    assert "query_length=17" in caplog.text
