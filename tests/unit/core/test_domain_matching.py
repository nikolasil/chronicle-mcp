"""Tests for matching URLs to domains in searches and exclusions."""

import sqlite3

import pytest

from chronicle_mcp.database import export_history
from chronicle_mcp.database.search_advanced import search_by_domain, search_history_advanced
from chronicle_mcp.database.utils import url_in_domain


@pytest.mark.parametrize(
    ("url", "domain", "expected"),
    [
        ("https://github.com/a", "github.com", True),
        ("https://gist.github.com/a", "GitHub.com", True),
        ("https://github.com:443/a", "github.com", True),
        ("https://github.com/org/repo", "github.com/org", True),
        ("https://github.com/organic", "github.com/org", False),
        ("https://www.google.com/search?q=github.com", "github.com", False),
        ("https://github.com.evil.io/", "github.com", False),
        ("https://www.netflix.com/", "x.com", False),
        ("https://github.com/a", "github", True),
        ("http://localhost:3000/a", "localhost:3000", True),
        ("http://localhost:3000/a", "localhost:8080", False),
        ("https://github.com/a", "https://github.com/", True),
        ("http://[broken", "github.com", False),
        (None, "github.com", False),
    ],
)
def test_url_in_domain(url, domain, expected):
    assert url_in_domain(url, domain) is expected


@pytest.fixture
def conn():
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT, title TEXT, "
        "visit_count INTEGER, last_visit_time INTEGER)"
    )
    connection.executemany(
        "INSERT INTO urls (url, title, visit_count, last_visit_time) VALUES (?, ?, 1, ?)",
        [
            ("https://x.com/post", "Post", 13350000000000003),
            ("https://www.netflix.com/post", "Post", 13350000000000002),
            ("https://example.com/?ref=x.com", "=1+1 Post", 13350000000000001),
        ],
    )
    yield connection
    connection.close()


def test_domain_search_ignores_text_elsewhere_in_the_url(conn):
    assert [row[1] for row in search_by_domain(conn, "x.com")] == ["https://x.com/post"]


@pytest.mark.parametrize("options", [{}, {"use_regex": True}])
def test_exclusion_only_removes_that_domain(conn, options):
    rows = search_history_advanced(conn, "Post", exclude_domains=["x.com"], **options)
    assert [row[1] for row in rows] == [
        "https://www.netflix.com/post",
        "https://example.com/?ref=x.com",
    ]


def test_csv_export_neutralises_formulas(conn):
    assert "\n'=1+1 Post," in export_history(conn, "csv").replace("\r\n", "\n")
