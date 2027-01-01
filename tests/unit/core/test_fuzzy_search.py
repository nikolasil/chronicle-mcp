"""Tests for fuzzy search on realistic titles and URLs."""

import sqlite3

import pytest

from chronicle_mcp.database.search_advanced import search_with_fuzzy

PAGES = [
    ("Pull requests · someone/project", "https://github.com/someone/project/pulls"),
    ("The Python Tutorial — Python 3.14 documentation", "https://docs.python.org/3/tutorial/"),
    ("A tutorial about baking sourdough bread at home", "https://bread.example/tutorial"),
    ("Τα νέα της ημέρας από όλη την Ελλάδα", "https://news.example/gr"),
    ("Inbox", "https://mail.example/?next=github"),
]


@pytest.fixture
def conn():
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT, title TEXT, "
        "visit_count INTEGER, last_visit_time INTEGER)"
    )
    connection.executemany(
        "INSERT INTO urls (title, url, visit_count, last_visit_time) VALUES (?, ?, 1, 1)", PAGES
    )
    yield connection
    connection.close()


@pytest.mark.parametrize(
    ("query", "page"),
    [("githb", 0), ("githxb", 0), ("pythom tutorial", 1), ("sourdogh", 2), ("Ελλαδα", 3)],
)
def test_typo_is_found_in_a_long_title_or_url(conn, query, page):
    assert [row[0] for row in search_with_fuzzy(conn, query, 0.7)] == [PAGES[page][0]]


def test_every_word_must_match(conn):
    assert search_with_fuzzy(conn, "github sourdough", 0.7) == []


def test_exact_word_ranks_before_a_similar_one(conn):
    conn.execute(
        "INSERT INTO urls (title, url, visit_count, last_visit_time) "
        "VALUES ('All about pythons and other snakes', 'https://zoo.example/', 1, 9)"
    )
    rows = search_with_fuzzy(conn, "python")
    assert [row[3] for row in rows] == [1.0, 0.923]


def test_long_query_is_compared_as_a_whole(conn):
    title = PAGES[2][0]
    assert search_with_fuzzy(conn, f"{title} x y z", 0.8)[0][0] == title
