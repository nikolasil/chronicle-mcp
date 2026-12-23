"""Download and bookmark listing against the real browser schemas."""

import os
import sqlite3
import tempfile

import pytest

from chronicle_mcp import connection
from chronicle_mcp.core import bookmarks_service
from chronicle_mcp.core.exceptions import DatabaseError, DatabaseLockedError
from chronicle_mcp.database import query_downloads
from tests.conftest import add_chrome_downloads, add_firefox_downloads

CHROME_TIME = 13316000000000000
FIREFOX_TIME = 1700000000000000


def _build(path, add, rows):
    conn = sqlite3.connect(path)
    add(conn, rows)
    conn.close()
    return str(path)


@pytest.fixture
def chrome_db(tmp_path):
    return _build(
        tmp_path / "History",
        add_chrome_downloads,
        [
            (
                r"C:\Users\x\Downloads\a_b.zip",
                ["https://start.example.com/", "https://cdn.example.com/a?sig=LEAK&v=1"],
                "https://page.example.com/",
                CHROME_TIME + 1_000_000,
            ),
            ("/home/x/Downloads/axb.pdf", [], "https://tab.example.com/", CHROME_TIME),
        ],
    )


@pytest.fixture
def firefox_db(tmp_path):
    return _build(
        tmp_path / "places.sqlite",
        add_firefox_downloads,
        [
            ("https://e.com/1", "file:///C:/Users/x/My%20File%20%C3%A9.pdf", FIREFOX_TIME),
            (
                "https://e.com/2?code=LEAK",
                "file:///home/x/100%25.txt",
                FIREFOX_TIME + 1_000_000,
            ),
        ],
    )


CHROME_ROWS = [
    ("a_b.zip", "https://cdn.example.com/a?v=1", "2022-12-20T03:33:21+00:00"),
    ("axb.pdf", "https://tab.example.com/", "2022-12-20T03:33:20+00:00"),
]
FIREFOX_ROWS = [
    ("100%.txt", "https://e.com/2", "2023-11-14T22:13:21+00:00"),
    ("My File é.pdf", "https://e.com/1", "2023-11-14T22:13:20+00:00"),
]


def _service_downloads(monkeypatch, path, browser, query=None):
    monkeypatch.setattr(connection, "get_browser_path", lambda b: path)
    monkeypatch.setattr(bookmarks_service, "get_download_path", lambda b: path)
    return bookmarks_service.get_downloads(query=query, browser=browser)["results"]


def test_chrome_downloads(monkeypatch, chrome_db):
    expected = [(name, url) for name, url, _ in CHROME_ROWS]
    rows = _service_downloads(monkeypatch, chrome_db, "chrome")

    assert [row[:2] for row in rows] == expected
    assert [row[2][:4] for row in rows] == ["2022", "2022"]
    assert query_downloads(chrome_db, "chrome") == rows


def test_firefox_downloads(monkeypatch, firefox_db):
    assert _service_downloads(monkeypatch, firefox_db, "firefox") == FIREFOX_ROWS
    assert query_downloads(firefox_db, "firefox") == FIREFOX_ROWS


@pytest.mark.parametrize(
    "query,names",
    [
        ("a_b", ["a_b.zip"]),
        ("%", []),
        ("cdn.example", ["a_b.zip"]),
        ("Downloads", []),
        ("LEAK", []),
    ],
)
def test_chrome_search(monkeypatch, chrome_db, query, names):
    rows = _service_downloads(monkeypatch, chrome_db, "chrome", query)
    assert [row[0] for row in rows] == names


@pytest.mark.parametrize("query,names", [("%", ["100%.txt"]), ("file é", ["My File é.pdf"])])
def test_firefox_search(monkeypatch, firefox_db, query, names):
    rows = _service_downloads(monkeypatch, firefox_db, "firefox", query)
    assert [row[0] for row in rows] == names


def test_downloads_read_a_temporary_copy(monkeypatch, chrome_db):
    """A writer holding an exclusive lock on the live file does not block reading."""
    writer = sqlite3.connect(chrome_db)
    writer.execute("BEGIN EXCLUSIVE")
    try:
        assert len(_service_downloads(monkeypatch, chrome_db, "chrome")) == 2
    finally:
        writer.rollback()
        writer.close()


def test_firefox_bookmarks_read_a_temporary_copy(monkeypatch, firefox_db):
    writer = sqlite3.connect(firefox_db)
    writer.execute("CREATE TABLE moz_bookmarks (id INTEGER PRIMARY KEY, fk INTEGER)")
    writer.execute("UPDATE moz_places SET title = 'One' WHERE id = 1")
    writer.execute("INSERT INTO moz_bookmarks (fk) VALUES (1)")
    writer.commit()
    writer.execute("BEGIN EXCLUSIVE")
    monkeypatch.setattr(bookmarks_service, "get_bookmark_path", lambda b: firefox_db)
    before = set(os.listdir(tempfile.gettempdir()))
    try:
        result = bookmarks_service.get_bookmarks(browser="firefox")
    finally:
        writer.rollback()
        writer.close()

    assert result["results"] == [("One", "https://e.com/1")]
    leftovers = set(os.listdir(tempfile.gettempdir())) - before
    assert [name for name in leftovers if name.startswith("chronicle_firefox_")] == []


def test_locked_database_is_reported(chrome_db):
    writer = sqlite3.connect(chrome_db)
    writer.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(DatabaseLockedError):
            query_downloads(chrome_db, "chrome")
    finally:
        writer.rollback()
        writer.close()


def test_sql_error_is_reported(monkeypatch, tmp_path):
    path = tmp_path / "History"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE urls (id INTEGER)")
    conn.close()

    with pytest.raises(DatabaseError, match="no such table"):
        query_downloads(str(path), "chrome")
    with pytest.raises(DatabaseError, match="no such table"):
        _service_downloads(monkeypatch, str(path), "chrome")
