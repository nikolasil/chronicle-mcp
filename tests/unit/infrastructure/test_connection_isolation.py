"""Tests for the private temporary copy used to read history databases."""

import os
import shutil
import sqlite3
import stat
import tempfile
import threading

import pytest

from chronicle_mcp import connection
from chronicle_mcp.core import exceptions
from chronicle_mcp.core._connection import with_connection


@pytest.fixture
def private_tmp(tmp_path, monkeypatch):
    """A temp root used only by the code under test, so leftovers can be listed."""
    root = tmp_path / "tmp"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


@pytest.fixture
def copy_calls(monkeypatch):
    calls = []
    real = shutil.copyfile

    def spy(src, dst, *args, **kwargs):
        calls.append(src)
        return real(src, dst, *args, **kwargs)

    monkeypatch.setattr(shutil, "copyfile", spy)
    return calls


@pytest.mark.parametrize(
    "error",
    [
        exceptions.ValidationError("bad", "field"),
        exceptions.UnsupportedOperationError("no"),
        exceptions.InvalidDateRangeError("a", "b", "c"),
    ],
)
def test_service_error_from_operation_is_unchanged(
    mock_chrome_path, private_tmp, copy_calls, error
):
    def operation(conn):
        raise error

    with pytest.raises(exceptions.ServiceError) as info:
        with_connection("chrome", operation)

    assert info.value is error
    assert len(copy_calls) == 1
    assert os.listdir(private_tmp) == []


@pytest.mark.parametrize("message", ["database is locked", "database is busy"])
def test_locked_or_busy_becomes_database_locked(mock_chrome_path, message):
    def operation(conn):
        raise sqlite3.OperationalError(message)

    with pytest.raises(exceptions.DatabaseLockedError):
        with_connection("chrome", operation)


def test_concurrent_connections(mock_chrome_path, private_tmp):
    errors = []
    counts = []

    def worker():
        for _ in range(20):
            try:
                with connection.get_history_connection("chrome") as conn:
                    counts.append(conn.execute("SELECT COUNT(*) FROM urls").fetchone()[0])
            except Exception as e:
                errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert counts == [5] * 160
    assert os.listdir(private_tmp) == []


def test_temp_filenames_unique_without_delay():
    names = {connection.get_temp_filename("chrome") for _ in range(1000)}
    assert len(names) == 1000


def test_row_only_in_wal_is_visible(tmp_path, monkeypatch, private_tmp):
    db_path = tmp_path / "History"
    writer = sqlite3.connect(db_path)
    try:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("CREATE TABLE urls (url TEXT)")
        writer.commit()
        writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        writer.execute("INSERT INTO urls VALUES ('https://wal.example.com')")
        writer.commit()
        monkeypatch.setattr(connection, "get_browser_path", lambda browser: str(db_path))

        with connection.get_history_connection("chrome") as conn:
            rows = conn.execute("SELECT url FROM urls").fetchall()
    finally:
        writer.close()

    assert rows == [("https://wal.example.com",)]
    assert os.listdir(private_tmp) == []


def test_wal_vanishing_before_copy_is_tolerated(mock_chrome_path, sample_chrome_db, monkeypatch):
    real_exists = os.path.exists
    monkeypatch.setattr(
        os.path, "exists", lambda p: True if str(p).endswith("-wal") else real_exists(p)
    )

    with connection.get_history_connection("chrome") as conn:
        assert conn.execute("SELECT COUNT(*) FROM urls").fetchone() == (5,)


@pytest.mark.parametrize(
    "run",
    [
        lambda conn: conn.cursor().execute("SELECT * FROM urls"),
        lambda conn: conn.execute("SELECT * FROM urls"),
        lambda conn: conn.executemany("UPDATE urls SET title = ? WHERE id = ?", [("t", 1)]),
        lambda conn: conn.executescript("SELECT * FROM urls;"),
    ],
    ids=["cursor", "execute", "executemany", "executescript"],
)
def test_unread_cursor_leaves_no_files(mock_chrome_path, private_tmp, run):
    with connection.get_history_connection("chrome") as conn:
        cursor = run(conn)

    assert os.listdir(private_tmp) == []
    with pytest.raises(sqlite3.ProgrammingError):
        cursor.fetchone()


def test_failed_copy_leaves_no_files(mock_chrome_path, private_tmp, monkeypatch):
    attempts = []

    def fail(src, dst, *args, **kwargs):
        attempts.append(dst)
        with open(dst, "wb") as f:
            f.write(b"partial")
        raise OSError("disk full")

    monkeypatch.setattr(shutil, "copyfile", fail)

    with pytest.raises(connection.ConnectionError):
        with connection.get_history_connection("chrome", retry_delay=0):
            pass

    assert len(attempts) == 3
    assert os.listdir(private_tmp) == []


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
def test_copy_is_private(mock_chrome_path, sample_chrome_db, private_tmp):
    os.chmod(sample_chrome_db, 0o644)

    with connection.get_history_connection("chrome") as conn:
        path = conn.execute("PRAGMA database_list").fetchone()[2]
        assert stat.S_IMODE(os.stat(path).st_mode) & 0o077 == 0
        assert stat.S_IMODE(os.stat(os.path.dirname(path)).st_mode) == 0o700
