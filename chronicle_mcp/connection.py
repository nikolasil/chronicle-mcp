"""Database connection management for ChronicleMCP.

This module provides a centralized way to connect to browser history databases
while avoiding 'Database Locked' errors by using temporary copies.
"""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import tempfile
import time
import uuid
import weakref
from collections.abc import Callable, Generator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from chronicle_mcp.core.exceptions import (
        BrowserNotFoundError,
        BrowserPathNotFoundError,
        DatabaseLockedError,
        PermissionDeniedError,
    )

from chronicle_mcp.paths import get_browser_path, split_browser

logger = logging.getLogger(__name__)


class ConnectionError(Exception):
    """Base exception for connection errors."""

    def __init__(self, message: str, browser: str, details: str | None = None):
        self.message = message
        self.browser = browser
        self.details = details
        super().__init__(self.message)


class _TrackingConnection(sqlite3.Connection):
    """Connection that closes its cursors on close().

    On Windows a cursor with unread rows keeps the database file open after the
    connection is closed, so the temporary copy could not be removed.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._cursors: weakref.WeakSet[sqlite3.Cursor] = weakref.WeakSet()

    def cursor(self, factory: Any = sqlite3.Cursor) -> Any:
        cursor = super().cursor(factory)
        self._cursors.add(cursor)
        return cursor

    # The C implementations of these shortcuts do not go through cursor().
    def execute(self, sql: str, parameters: Any = (), /) -> sqlite3.Cursor:
        cursor: sqlite3.Cursor = self.cursor()
        return cursor.execute(sql, parameters)

    def executemany(self, sql: str, parameters: Any, /) -> sqlite3.Cursor:
        cursor: sqlite3.Cursor = self.cursor()
        return cursor.executemany(sql, parameters)

    def executescript(self, sql_script: str, /) -> sqlite3.Cursor:
        cursor: sqlite3.Cursor = self.cursor()
        return cursor.executescript(sql_script)

    def close(self) -> None:
        for cursor in list(self._cursors):
            cursor.close()
        super().close()


def _copy_database(source: str, target: str) -> None:
    """Copy a SQLite database and its write-ahead log, readable by the owner only."""
    # copyfile, not copy2: the source's permission bits must not be carried over.
    shutil.copyfile(source, target)
    os.chmod(target, 0o600)

    # Rows committed only to the WAL are not in the main file yet.
    wal_path = f"{source}-wal"
    if os.path.exists(wal_path):
        try:
            shutil.copyfile(wal_path, f"{target}-wal")
            os.chmod(f"{target}-wal", 0o600)
        except FileNotFoundError:
            logger.debug(f"WAL file disappeared before it could be copied: {wal_path}")


def _remove_temp_dir(temp_dir: str) -> None:
    try:
        shutil.rmtree(temp_dir)
    except OSError as e:
        logger.warning(f"Failed to clean up temp directory {temp_dir}: {e}")


def get_temp_filename(browser: str) -> str:
    """Generate a unique temporary filename for the database copy.

    Args:
        browser: Browser name for identification

    Returns:
        Path string for the temporary file
    """
    temp_dir = tempfile.gettempdir()
    return os.path.join(
        temp_dir,
        f"chronicle_{browser}_temp_{os.getpid()}_{uuid.uuid4().hex}.db",
    )


def cleanup_temp_file(temp_path: str) -> None:
    """Safely remove a temporary database file.

    Args:
        temp_path: Path to the temporary file to remove
    """
    try:
        if os.path.exists(temp_path):
            os.remove(temp_path)
            logger.debug(f"Cleaned up temp file: {temp_path}")
    except OSError as e:
        logger.warning(f"Failed to clean up temp file {temp_path}: {e}")


@contextmanager
def get_history_connection(
    browser: str = "chrome",
    max_retries: int = 3,
    retry_delay: float = 0.1,
    path: str | None = None,
) -> Generator[sqlite3.Connection, None, None]:
    """Creates a temporary copy of the history database to avoid 'Database Locked' errors.

    This function copies the browser's history database to a temporary file,
    opens it, and ensures cleanup after the context exits. This prevents
    database locking issues when the browser is running.

    Args:
        browser: Browser name, optionally with a profile ("chrome:Profile 2") - case insensitive
        max_retries: Maximum number of retries on lock errors
        retry_delay: Initial delay between retries (exponential backoff)
        path: Database to copy instead of the browser's history path

    Yields:
        SQLite connection to the history database

    Raises:
        BrowserNotFoundError: If the browser is not recognized
        BrowserPathNotFoundError: If the history path doesn't exist
        PermissionDeniedError: If the file cannot be read
        DatabaseLockedError: If the database is locked after retries
    """
    from chronicle_mcp.core.exceptions import (
        BrowserNotFoundError,
        BrowserPathNotFoundError,
        DatabaseLockedError,
        PermissionDeniedError,
    )

    browser_lower = browser.lower()
    browser_name = split_browser(browser)[0]

    history_path = path or get_browser_path(browser_lower)

    if not history_path:
        raise BrowserNotFoundError(browser_lower)

    if not os.path.exists(history_path):
        raise BrowserPathNotFoundError(browser_lower, history_path)

    temp_dir = tempfile.mkdtemp(prefix=f"chronicle_{browser_name}_")
    try:
        temp_path = os.path.join(temp_dir, os.path.basename(get_temp_filename(browser_name)))

        # Only the copy/open step is retried. The body must be yielded to exactly once.
        for attempt in range(max_retries):
            try:
                logger.debug(f"Copying {browser} history to temp file: {temp_path}")
                _copy_database(history_path, temp_path)
                conn = sqlite3.connect(temp_path, factory=_TrackingConnection)
                break
            except OSError as e:
                cleanup_temp_file(temp_path)
                cleanup_temp_file(f"{temp_path}-wal")
                if "permission" in str(e).lower():
                    raise PermissionDeniedError(browser_lower, history_path) from e
                if attempt == max_retries - 1:
                    raise ConnectionError(
                        f"Failed to access {browser} history: {e}",
                        browser=browser_lower,
                        details=str(e),
                    ) from e
                time.sleep(retry_delay * (2**attempt))

        try:
            yield conn
        except sqlite3.OperationalError as e:
            if "locked" in str(e).lower():
                raise DatabaseLockedError(browser_lower, history_path) from e
            raise
        finally:
            conn.close()
    finally:
        _remove_temp_dir(temp_dir)


def execute_with_connection(browser: str, func: Callable[[sqlite3.Connection], Any]) -> Any:
    """Execute a function with a database connection.

    This is a convenience function for synchronous operations that need
    a database connection without using the context manager pattern.

    Args:
        browser: Browser name
        func: Function to execute with the connection

    Returns:
        Result of the function execution

    Raises:
        ConnectionError: Any connection-related error
    """
    with get_history_connection(browser) as conn:
        return func(conn)


# Re-export exceptions from core.exceptions for backward compatibility
from chronicle_mcp.core.exceptions import (
    BrowserNotFoundError,
    BrowserPathNotFoundError,
    DatabaseLockedError,
    PermissionDeniedError,
)

__all__ = [
    "BrowserNotFoundError",
    "BrowserPathNotFoundError",
    "DatabaseLockedError",
    "PermissionDeniedError",
    "ConnectionError",
    "get_history_connection",
    "execute_with_connection",
    "get_temp_filename",
    "cleanup_temp_file",
]
