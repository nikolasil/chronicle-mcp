import os
from pathlib import Path

import pytest

from chronicle_mcp.paths import (
    BOOKMARK_PATHS,
    BROWSER_PATHS,
    DOWNLOAD_PATHS,
    expand_path,
    find_glob_path,
    get_all_browser_paths,
    get_available_bookmarks,
    get_available_browsers,
    get_available_downloads,
    get_bookmark_path,
    get_browser_path,
    get_download_path,
)


class TestPathDetection:
    """Tests for browser path detection functionality."""

    def test_expand_path_home_directory(self):
        """Test that home directory expansion works."""
        result = expand_path("~/test/path")
        assert result.endswith("/test/path") or result.endswith("\\test\\path")
        assert not result.startswith("~")

    def test_expand_path_environment_variables(self, monkeypatch):
        """Test that environment variable expansion works."""
        monkeypatch.setenv("TEST_VAR", "expanded_value")
        result = expand_path("$TEST_VAR/path")
        assert "expanded_value" in result

    def test_find_glob_path_single_match(self, temp_dir):
        """Test glob pattern matching with single result."""
        test_file = os.path.join(temp_dir, "test.db")
        Path(test_file).touch()

        result = find_glob_path(os.path.join(temp_dir, "*.db"))
        assert result == test_file

    def test_find_glob_path_no_match(self, temp_dir):
        """Test glob pattern with no matches returns None."""
        result = find_glob_path(os.path.join(temp_dir, "nonexistent/*.db"))
        assert result is None

    def test_get_browser_path_invalid_browser(self):
        """Test that invalid browser returns None."""
        result = get_browser_path("invalid_browser")
        assert result is None

    def test_get_browser_path_case_insensitive(self):
        """Test that browser names are case insensitive."""
        result_lower = get_browser_path("chrome")
        result_upper = get_browser_path("CHROME")
        result_mixed = get_browser_path("Chrome")

        assert result_lower == result_upper == result_mixed

    def test_get_available_browsers_none_found(self, monkeypatch):
        """Test get_available_browsers when no browsers are found."""
        import chronicle_mcp.paths as paths

        monkeypatch.setattr(paths, "get_browser_path", lambda b: None)

        result = get_available_browsers()
        assert result == []

    def test_get_all_browser_paths_structure(self):
        """Test that get_all_browser_paths returns correct structure."""
        result = get_all_browser_paths()

        assert isinstance(result, dict)
        for browser in BROWSER_PATHS:
            assert browser in result
            assert result[browser] is None or isinstance(result[browser], str)


class TestBookmarkPathDetection:
    """Tests for bookmark path detection."""

    def test_get_bookmark_path_invalid_browser(self):
        """Test that invalid browser returns None for bookmarks."""
        result = get_bookmark_path("invalid_browser")
        assert result is None

    def test_get_bookmark_path_case_insensitive(self):
        """Test that bookmark path is case insensitive."""
        result_lower = get_bookmark_path("chrome")
        result_upper = get_bookmark_path("CHROME")
        assert result_lower == result_upper

    def test_get_available_bookmarks_none_found(self, monkeypatch):
        """Test get_available_bookmarks when no browsers found."""
        import chronicle_mcp.paths as paths

        monkeypatch.setattr(paths, "get_bookmark_path", lambda b: None)

        result = get_available_bookmarks()
        assert result == []

    def test_bookmark_paths_all_browsers(self):
        """Test that all browsers have bookmark paths defined."""
        for browser in BOOKMARK_PATHS:
            assert browser in BOOKMARK_PATHS
            assert isinstance(BOOKMARK_PATHS[browser], dict)


class TestDownloadPathDetection:
    """Tests for download path detection."""

    def test_get_download_path_invalid_browser(self):
        """Test that invalid browser returns None for downloads."""
        result = get_download_path("invalid_browser")
        assert result is None

    def test_get_download_path_case_insensitive(self):
        """Test that download path is case insensitive."""
        result_lower = get_download_path("chrome")
        result_upper = get_download_path("CHROME")
        assert result_lower == result_upper

    def test_get_available_downloads_none_found(self, monkeypatch):
        """Test get_available_downloads when no browsers found."""
        import chronicle_mcp.paths as paths

        monkeypatch.setattr(paths, "get_download_path", lambda b: None)

        result = get_available_downloads()
        assert result == []

    def test_download_paths_all_browsers(self):
        """Test that all browsers have download paths defined."""
        for browser in DOWNLOAD_PATHS:
            assert browser in DOWNLOAD_PATHS
            assert isinstance(DOWNLOAD_PATHS[browser], dict)


_CHROMIUM_LOCATIONS = [
    ("chrome", "Windows", "local/Google/Chrome/User Data/Default"),
    ("chrome", "Darwin", "home/Library/Application Support/Google/Chrome/Default"),
    ("chrome", "Linux", "home/.config/google-chrome/Default"),
    ("edge", "Windows", "local/Microsoft/Edge/User Data/Default"),
    ("edge", "Darwin", "home/Library/Application Support/Microsoft Edge/Default"),
    ("edge", "Linux", "home/.config/microsoft-edge/Default"),
    ("brave", "Windows", "local/BraveSoftware/Brave-Browser/User Data/Default"),
    ("brave", "Darwin", "home/Library/Application Support/BraveSoftware/Brave-Browser/Default"),
    ("brave", "Linux", "home/.config/BraveSoftware/Brave-Browser/Default"),
    ("vivaldi", "Windows", "local/Vivaldi/User Data/Default"),
    ("vivaldi", "Darwin", "home/Library/Application Support/Vivaldi/Default"),
    ("vivaldi", "Linux", "home/.config/vivaldi/Default"),
    ("opera", "Windows", "roaming/Opera Software/Opera Stable/Default"),
    ("opera", "Windows", "roaming/Opera Software/Opera Stable"),
    ("opera", "Darwin", "home/Library/Application Support/com.operasoftware.Opera"),
    ("opera", "Linux", "home/.config/opera"),
]

_FIREFOX_PROFILES = [
    ("Windows", "roaming/Mozilla/Firefox/Profiles"),
    ("Darwin", "home/Library/Application Support/Firefox/Profiles"),
    ("Linux", "home/.mozilla/firefox"),
]


def _fake_os(monkeypatch, root, os_name):
    """Resolve path patterns for any OS inside a fake home, on any host."""
    import chronicle_mcp.paths as paths

    def expand(pattern):
        return (
            pattern.replace("\\", "/")
            .replace("%LocalAppData%", f"{root.as_posix()}/local")
            .replace("%AppData%", f"{root.as_posix()}/roaming")
            .replace("~", f"{root.as_posix()}/home")
        )

    monkeypatch.setattr(paths, "get_os_name", lambda: os_name)
    monkeypatch.setattr(paths, "expand_path", expand)


def _make_file(path, mtime=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    if mtime is not None:
        os.utime(path, (mtime, mtime))


@pytest.mark.parametrize("browser,os_name,profile", _CHROMIUM_LOCATIONS)
def test_chromium_paths(monkeypatch, tmp_path, browser, os_name, profile):
    _fake_os(monkeypatch, tmp_path, os_name)
    history = tmp_path / profile / "History"
    bookmarks = tmp_path / profile / "Bookmarks"
    _make_file(history)
    _make_file(bookmarks)

    assert Path(get_browser_path(browser)) == history
    assert Path(get_download_path(browser)) == history
    assert Path(get_bookmark_path(browser)) == bookmarks


def test_opera_prefers_default_profile(monkeypatch, tmp_path):
    _fake_os(monkeypatch, tmp_path, "Windows")
    stable = tmp_path / "roaming/Opera Software/Opera Stable"
    _make_file(stable / "History")
    _make_file(stable / "Default" / "History")

    assert Path(get_browser_path("opera")) == stable / "Default" / "History"


@pytest.mark.parametrize("os_name,profiles", _FIREFOX_PROFILES)
@pytest.mark.parametrize("newer", ["aaaa.default", "bbbb.default-release"])
def test_firefox_newest_profile_wins(monkeypatch, tmp_path, os_name, profiles, newer):
    _fake_os(monkeypatch, tmp_path, os_name)
    for name in ("aaaa.default", "bbbb.default-release"):
        _make_file(
            tmp_path / profiles / name / "places.sqlite", 2_000_000 if name == newer else 1_000_000
        )
    expected = tmp_path / profiles / newer / "places.sqlite"

    for getter in (get_browser_path, get_bookmark_path, get_download_path):
        assert Path(getter("firefox")) == expected


def test_find_glob_path_skips_vanished_match(monkeypatch, tmp_path):
    kept = tmp_path / "a.db"
    _make_file(kept)
    monkeypatch.setattr("glob.glob", lambda pattern: [str(tmp_path / "gone.db"), str(kept)])

    assert find_glob_path(str(tmp_path / "*.db")) == str(kept)
