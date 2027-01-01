import os
import sqlite3
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

CHROME_EPOCH_OFFSET = 11644473600000000

# Fixed reference timestamp for time-independent test data
CREATED_TIMESTAMP = datetime(2024, 6, 15, 12, 0, 0, tzinfo=timezone.utc)


def _cleanup_on_windows(path: Path, retries: int = 3, delay: float = 0.1):
    """Retry cleanup on Windows when files are locked."""
    for attempt in range(retries):
        try:
            import shutil

            shutil.rmtree(path, ignore_errors=True)
            return
        except Exception:
            if attempt < retries - 1:
                time.sleep(delay)
            pass


@pytest.fixture(scope="session", autouse=True)
def cleanup_session_temp_dir():
    """Clean up session temp directory after all tests."""
    yield
    # Session temp dir cleanup is handled by TemporaryDirectory context manager
    # This fixture ensures the cleanup happens even if tests fail


@pytest.fixture(scope="session", autouse=True)
def cleanup_default_cache():
    """Clean up default cache after all tests complete."""
    yield
    try:
        from chronicle_mcp.cache import default_cache

        default_cache.invalidate()
        default_cache._cache.clear()
    except Exception:
        pass


@pytest.fixture(scope="session", autouse=True)
def cleanup_webhook_manager():
    """Clean up webhook manager after all tests complete."""
    yield
    try:
        from chronicle_mcp.webhooks import webhook_manager

        webhook_manager.webhooks.clear()
    except Exception:
        pass


@pytest.fixture(autouse=True)
def cleanup_config_cache():
    """Clear config cache before each test to ensure isolation."""
    try:
        from chronicle_mcp import config

        config._config_cache.clear()
    except Exception:
        pass
    yield


@pytest.fixture(autouse=True)
def use_utc(monkeypatch):
    """Dates in tests must not depend on the timezone of the computer."""
    monkeypatch.setattr("chronicle_mcp.database.timestamps.LOCAL_TIMEZONE", timezone.utc)


@pytest.fixture(autouse=True)
def isolate_user_profile(monkeypatch, tmp_path_factory):
    """Point every home/profile variable at an empty directory.

    Tests must never read the developer's real browser data.
    """
    home = str(tmp_path_factory.mktemp("home"))
    for var in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA"):
        monkeypatch.setenv(var, home)


def generate_chrome_timestamp(days_ago: int = 0, hours_ago: int = 0) -> int:
    """Generate a Chrome-style timestamp (microseconds since 1601-01-01).

    Uses CREATED_TIMESTAMP as reference to ensure time-independent test data.
    """
    cutoff = CREATED_TIMESTAMP - timedelta(days=days_ago, hours=hours_ago)
    chrome_epoch = datetime(1601, 1, 1, tzinfo=timezone.utc)
    return int((cutoff - chrome_epoch).total_seconds() * 1_000_000)


@pytest.fixture
def temp_dir():
    """Provides a temporary directory for test artifacts."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        yield Path(tmpdir)
    if os.name == "nt":
        _cleanup_on_windows(Path(tmpdir))


@pytest.fixture
def sample_chrome_db(temp_dir):
    """Creates a synthetic Chrome history database with 5 entries."""
    db_path = os.path.join(temp_dir, "History")
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE urls (
            id INTEGER PRIMARY KEY,
            url TEXT NOT NULL,
            title TEXT,
            visit_count INTEGER DEFAULT 0,
            last_visit_time INTEGER
        )
    """)

    cursor.execute("""
        CREATE INDEX idx_url_search ON urls(title, url, last_visit_time)
    """)

    test_data = [
        (
            "https://github.com/anthropics/claude",
            "Claude - Anthropic",
            10,
            generate_chrome_timestamp(hours_ago=1),
        ),
        (
            "https://stackoverflow.com/questions/123",
            "Python SQLite Tutorial",
            5,
            generate_chrome_timestamp(hours_ago=2),
        ),
        (
            "https://docs.python.org/3/tutorial/",
            "Python Tutorial",
            3,
            generate_chrome_timestamp(hours_ago=3),
        ),
        (
            "https://github.com/microsoft/vscode",
            "VS Code - Microsoft",
            8,
            generate_chrome_timestamp(hours_ago=4),
        ),
        (
            "https://example.com/test?token=secret123",
            "Test Site with Token",
            2,
            generate_chrome_timestamp(hours_ago=5),
        ),
    ]

    cursor.executemany(
        "INSERT INTO urls (url, title, visit_count, last_visit_time) VALUES (?, ?, ?, ?)", test_data
    )

    conn.commit()
    conn.close()

    return db_path


@pytest.fixture
def session_temp_dir(tmp_path):
    """Provides a function-scoped temporary directory for test artifacts."""
    temp_dir = tmp_path / "chronicle_test"
    temp_dir.mkdir(exist_ok=True)
    return temp_dir


@pytest.fixture(scope="session")
def realistic_chrome_db(tmp_path_factory):
    """Creates a realistic Chrome history database with 50 entries (session-scoped).

    Data distribution:
    - GitHub: 10 entries
    - Stack Overflow: 8 entries
    - Documentation: 6 entries
    - News: 8 entries
    - Social: 6 entries
    - Other: 12 entries

    Uses tmp_path_factory to create session-scoped temp directory.
    """
    session_dir = tmp_path_factory.mktemp("realistic_chrome")
    db_path = str(session_dir / "History_realistic")
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE urls (
            id INTEGER PRIMARY KEY,
            url TEXT NOT NULL,
            title TEXT,
            visit_count INTEGER DEFAULT 0,
            last_visit_time INTEGER
        )
    """)

    cursor.execute("""
        CREATE INDEX idx_url_search ON urls(title, url, last_visit_time)
    """)

    test_data = []

    github_entries = [
        ("https://github.com/anthropics/claude", "Claude - Anthropic", 10),
        ("https://github.com/anthropics/claude-code", "Claude Code", 8),
        ("https://github.com/microsoft/vscode", "VS Code - Microsoft", 12),
        ("https://github.com/microsoft/TypeScript", "TypeScript", 7),
        ("https://github.com/facebook/react", "React", 9),
        ("https://github.com/torvalds/linux", "Linux Kernel", 5),
        ("https://github.com/docker/docker-ce", "Docker", 6),
        ("https://github.com/kubernetes/kubernetes", "Kubernetes", 4),
        ("https://github.com/python/cpython", "CPython", 11),
        ("https://github.com/pallets/flask", "Flask", 3),
    ]

    stackoverflow_entries = [
        ("https://stackoverflow.com/questions/123", "Python SQLite Tutorial", 15),
        ("https://stackoverflow.com/questions/456", "JavaScript Closures", 8),
        ("https://stackoverflow.com/questions/789", "React Hooks Guide", 6),
        ("https://stackoverflow.com/questions/321", "TypeScript Generics", 5),
        ("https://stackoverflow.com/questions/654", "Dockerfile Best Practices", 4),
        ("https://stackoverflow.com/questions/987", "Git Merge vs Rebase", 7),
        ("https://stackoverflow.com/questions/234", "Python Async Await", 9),
        ("https://stackoverflow.com/questions/567", "CSS Grid Layout", 3),
    ]

    docs_entries = [
        ("https://docs.python.org/3/tutorial/", "Python Tutorial", 20),
        ("https://docs.python.org/3/library/sqlite3.html", "Python SQLite3", 8),
        ("https://developer.mozilla.org/en-US/docs/Web/JavaScript", "MDN JavaScript", 15),
        ("https://docs.docker.com/get-started/", "Docker Get Started", 5),
        ("https://docs.github.com/en", "GitHub Docs", 7),
        ("https://docs.fastapi.tiangolo.com/", "FastAPI Docs", 6),
    ]

    news_entries = [
        ("https://news.ycombinator.com/", "Hacker News", 25),
        ("https://reddit.com/r/programming", "Reddit Programming", 18),
        ("https://techcrunch.com/", "TechCrunch", 7),
        ("https://www.theverge.com/", "The Verge", 4),
        ("https://wired.com/", "Wired", 3),
        ("https://arstechnica.com/", "Ars Technica", 5),
        ("https://www.infoq.com/", "InfoQ", 4),
        ("https://dev.to/", "Dev.to", 12),
    ]

    social_entries = [
        ("https://twitter.com/", "Twitter / X", 30),
        ("https://linkedin.com/feed", "LinkedIn Feed", 12),
        ("https://discord.com/", "Discord", 15),
        ("https://slack.com/", "Slack", 8),
        ("https://youtube.com/", "YouTube", 20),
        ("https://twitch.tv/", "Twitch", 5),
    ]

    other_entries = [
        ("https://wikipedia.org/", "Wikipedia", 25),
        ("https://chatgpt.com/", "ChatGPT", 15),
        ("https://claude.ai/", "Claude", 10),
        ("https://stackoverflow.com/", "Stack Overflow", 30),
        ("https://github.com/", "GitHub", 40),
        ("https://gitlab.com/", "GitLab", 5),
        ("https://bitbucket.org/", "Bitbucket", 3),
        ("https://codepen.io/", "CodePen", 8),
        ("https://jsfiddle.net/", "JSFiddle", 4),
        ("https://replit.com/", "Replit", 6),
        ("https://codesandbox.io/", "CodeSandbox", 5),
        ("https://glitch.com/", "Glitch", 2),
    ]

    all_entries = (
        github_entries
        + stackoverflow_entries
        + docs_entries
        + news_entries
        + social_entries
        + other_entries
    )

    for i, (url, title, visit_count) in enumerate(all_entries):
        days_ago = (i % 30) + 1
        hours_ago = i % 24
        timestamp = generate_chrome_timestamp(days_ago=days_ago, hours_ago=hours_ago)
        test_data.append((url, title, visit_count, timestamp))

    cursor.executemany(
        "INSERT INTO urls (url, title, visit_count, last_visit_time) VALUES (?, ?, ?, ?)", test_data
    )

    conn.commit()
    conn.close()

    return db_path


@pytest.fixture
def sample_firefox_db(temp_dir):
    """Creates a synthetic Firefox places database."""
    db_path = os.path.join(temp_dir, "places.sqlite")
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE moz_places (
            id INTEGER PRIMARY KEY,
            url TEXT NOT NULL,
            title TEXT,
            visit_count INTEGER DEFAULT 0,
            last_visit_date INTEGER
        )
    """)

    firefox_data = [
        ("https://firefox.com/", "Firefox Browser", 15, 1700000000000000),
        ("https://moz.org/", "Mozilla", 5, 1699900000000000),
    ]

    cursor.executemany(
        "INSERT INTO moz_places (url, title, visit_count, last_visit_date) VALUES (?, ?, ?, ?)",
        firefox_data,
    )

    conn.commit()
    conn.close()

    return db_path


def _make_mock_get_browser_path(sample_chrome_db, sample_firefox_db=None):
    """Factory for mock_get_browser_path functions."""

    def mock_get_browser_path(browser):
        browser_lower = browser.lower()
        if browser_lower == "chrome":
            return sample_chrome_db
        elif browser_lower == "firefox" and sample_firefox_db:
            return sample_firefox_db
        elif browser_lower == "edge":
            return None
        return None

    return mock_get_browser_path


@pytest.fixture
def mock_chrome_path(monkeypatch, sample_chrome_db):
    """Mocks get_browser_path to return our sample database."""
    from chronicle_mcp import connection, paths

    mock_fn = _make_mock_get_browser_path(sample_chrome_db)
    monkeypatch.setattr(paths, "get_browser_path", mock_fn)
    monkeypatch.setattr(connection, "get_browser_path", mock_fn)


@pytest.fixture
def mock_all_browsers(monkeypatch, sample_chrome_db, sample_firefox_db):
    """Mocks multiple browser paths."""
    from chronicle_mcp import connection, paths

    mock_fn = _make_mock_get_browser_path(sample_chrome_db, sample_firefox_db)
    monkeypatch.setattr(paths, "get_browser_path", mock_fn)
    monkeypatch.setattr(connection, "get_browser_path", mock_fn)


@pytest.fixture
def mock_realistic_chrome(monkeypatch, realistic_chrome_db):
    """Mocks get_browser_path with a realistic database."""
    from chronicle_mcp import connection, paths

    def mock_fn(browser):
        if browser.lower() == "chrome":
            return realistic_chrome_db
        return None

    monkeypatch.setattr(paths, "get_browser_path", mock_fn)
    monkeypatch.setattr(connection, "get_browser_path", mock_fn)


def add_chrome_downloads(conn, rows):
    """Add Chromium's download tables; rows are (target_path, url_chain, tab_url, start_time).

    Column subset of components/history/core/browser/download_database.cc.
    """
    conn.execute(
        "CREATE TABLE downloads (id INTEGER PRIMARY KEY, current_path LONGVARCHAR NOT NULL,"
        " target_path LONGVARCHAR NOT NULL, start_time INTEGER NOT NULL, tab_url VARCHAR NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE downloads_url_chains (id INTEGER NOT NULL, chain_index INTEGER NOT NULL,"
        " url LONGVARCHAR NOT NULL, PRIMARY KEY (id, chain_index))"
    )
    for download_id, (path, chain, tab_url, started) in enumerate(rows, 1):
        conn.execute(
            "INSERT INTO downloads VALUES (?, ?, ?, ?, ?)",
            (download_id, path, path, started, tab_url),
        )
        conn.executemany(
            "INSERT INTO downloads_url_chains VALUES (?, ?, ?)",
            [(download_id, index, url) for index, url in enumerate(chain)],
        )
    conn.commit()


def add_firefox_downloads(conn, rows):
    """Add Firefox download annotations; rows are (url, file_uri, visit_date).

    Column subset of toolkit/components/places/nsPlacesTables.h. Creates moz_places if needed.
    """
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS moz_places (id INTEGER PRIMARY KEY, url TEXT, title TEXT);
        CREATE TABLE moz_historyvisits (id INTEGER PRIMARY KEY, place_id INTEGER, visit_date INTEGER);
        CREATE TABLE moz_anno_attributes (id INTEGER PRIMARY KEY, name VARCHAR(32) UNIQUE NOT NULL);
        CREATE TABLE moz_annos (id INTEGER PRIMARY KEY, place_id INTEGER NOT NULL,
            anno_attribute_id INTEGER, content TEXT, dateAdded INTEGER DEFAULT 0);
        INSERT INTO moz_anno_attributes VALUES (1, 'downloads/destinationFileURI');
        INSERT INTO moz_anno_attributes VALUES (2, 'downloads/metaData');
        """
    )
    for url, file_uri, visit_date in rows:
        place_id = conn.execute("INSERT INTO moz_places (url) VALUES (?)", (url,)).lastrowid
        conn.execute(
            "INSERT INTO moz_historyvisits (place_id, visit_date) VALUES (?, ?)",
            (place_id, visit_date),
        )
        conn.executemany(
            "INSERT INTO moz_annos (place_id, anno_attribute_id, content) VALUES (?, ?, ?)",
            [(place_id, 1, file_uri), (place_id, 2, '{"state":1}')],
        )
    conn.commit()
