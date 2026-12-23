"""Browser path detection for ChronicleMCP.

This module provides functions for locating browser history, bookmarks, and
download databases across different platforms (Windows, macOS, Linux).
"""

import glob
import os
import platform

BROWSER_PATHS: dict[str, dict[str, str]] = {
    "chrome": {
        "Windows": r"%LocalAppData%\Google\Chrome\User Data\Default\History",
        "Darwin": "~/Library/Application Support/Google/Chrome/Default/History",
        "Linux": "~/.config/google-chrome/Default/History",
    },
    "edge": {
        "Windows": r"%LocalAppData%\Microsoft\Edge\User Data\Default\History",
        "Darwin": "~/Library/Application Support/Microsoft Edge/Default/History",
        "Linux": "~/.config/microsoft-edge/Default/History",
    },
    "firefox": {
        "Windows": r"%AppData%\Mozilla\Firefox\Profiles\*.default*\places.sqlite",
        "Darwin": "~/Library/Application Support/Firefox/Profiles/*.default*/places.sqlite",
        "Linux": "~/.mozilla/firefox/*.default*/places.sqlite",
    },
    "brave": {
        "Windows": r"%LocalAppData%\BraveSoftware\Brave-Browser\User Data\Default\History",
        "Darwin": "~/Library/Application Support/BraveSoftware/Brave-Browser/Default/History",
        "Linux": "~/.config/BraveSoftware/Brave-Browser/Default/History",
    },
    "safari": {
        "Darwin": "~/Library/Safari/History.db",
        "Windows": r"%LocalAppData%\Apple\Safari\User Data\Default\History.db",
    },
    "vivaldi": {
        "Windows": r"%LocalAppData%\Vivaldi\User Data\Default\History",
        "Darwin": "~/Library/Application Support/Vivaldi/Default/History",
        "Linux": "~/.config/vivaldi/Default/History",
    },
    "opera": {
        "Windows": r"%AppData%\Opera Software\Opera Stable\Default\History",
        "Darwin": "~/Library/Application Support/com.operasoftware.Opera/History",
        "Linux": "~/.config/opera/History",
    },
}

# Older locations, tried when the current one does not exist. Keyed by the current pattern.
_FALLBACK_PATHS: dict[str, str] = {
    r"%AppData%\Opera Software\Opera Stable\Default\History": (
        r"%AppData%\Opera Software\Opera Stable\History"
    ),
    r"%AppData%\Opera Software\Opera Stable\Default\Bookmarks": (
        r"%AppData%\Opera Software\Opera Stable\Bookmarks"
    ),
}

BROWSER_SCHEMAS: dict[str, str] = {
    "chrome": "chrome",
    "edge": "chrome",
    "brave": "chrome",
    "vivaldi": "chrome",
    "opera": "chrome",
    "firefox": "firefox",
    "safari": "safari",
}

BOOKMARK_PATHS: dict[str, dict[str, str]] = {
    "chrome": {
        "Windows": r"%LocalAppData%\Google\Chrome\User Data\Default\Bookmarks",
        "Darwin": "~/Library/Application Support/Google/Chrome/Default/Bookmarks",
        "Linux": "~/.config/google-chrome/Default/Bookmarks",
    },
    "edge": {
        "Windows": r"%LocalAppData%\Microsoft\Edge\User Data\Default\Bookmarks",
        "Darwin": "~/Library/Application Support/Microsoft Edge/Default/Bookmarks",
        "Linux": "~/.config/microsoft-edge/Default/Bookmarks",
    },
    "firefox": {
        "Windows": r"%AppData%\Mozilla\Firefox\Profiles\*.default*\places.sqlite",
        "Darwin": "~/Library/Application Support/Firefox/Profiles/*.default*/places.sqlite",
        "Linux": "~/.mozilla/firefox/*.default*/places.sqlite",
    },
    "brave": {
        "Windows": r"%LocalAppData%\BraveSoftware\Brave-Browser\User Data\Default\Bookmarks",
        "Darwin": "~/Library/Application Support/BraveSoftware/Brave-Browser/Default/Bookmarks",
        "Linux": "~/.config/BraveSoftware/Brave-Browser/Default/Bookmarks",
    },
    "safari": {
        "Darwin": "~/Library/Safari/Bookmarks.plist",
        "Windows": r"%LocalAppData%\Apple\Safari\User Data\Default\Bookmarks.plist",
    },
    "vivaldi": {
        "Windows": r"%LocalAppData%\Vivaldi\User Data\Default\Bookmarks",
        "Darwin": "~/Library/Application Support/Vivaldi/Default/Bookmarks",
        "Linux": "~/.config/vivaldi/Default/Bookmarks",
    },
    "opera": {
        "Windows": r"%AppData%\Opera Software\Opera Stable\Default\Bookmarks",
        "Darwin": "~/Library/Application Support/com.operasoftware.Opera/Bookmarks",
        "Linux": "~/.config/opera/Bookmarks",
    },
}

DOWNLOAD_PATHS: dict[str, dict[str, str]] = {
    "chrome": {
        "Windows": r"%LocalAppData%\Google\Chrome\User Data\Default\History",
        "Darwin": "~/Library/Application Support/Google/Chrome/Default/History",
        "Linux": "~/.config/google-chrome/Default/History",
    },
    "edge": {
        "Windows": r"%LocalAppData%\Microsoft\Edge\User Data\Default\History",
        "Darwin": "~/Library/Application Support/Microsoft Edge/Default/History",
        "Linux": "~/.config/microsoft-edge/Default/History",
    },
    "firefox": {
        "Windows": r"%AppData%\Mozilla\Firefox\Profiles\*.default*\places.sqlite",
        "Darwin": "~/Library/Application Support/Firefox/Profiles/*.default*/places.sqlite",
        "Linux": "~/.mozilla/firefox/*.default*/places.sqlite",
    },
    "brave": {
        "Windows": r"%LocalAppData%\BraveSoftware\Brave-Browser\User Data\Default\History",
        "Darwin": "~/Library/Application Support/BraveSoftware/Brave-Browser/Default/History",
        "Linux": "~/.config/BraveSoftware/Brave-Browser/Default/History",
    },
    "safari": {
        "Darwin": "~/Library/Safari/History.db",
        "Windows": r"%LocalAppData%\Apple\Safari\User Data\Default\History.db",
    },
    "vivaldi": {
        "Windows": r"%LocalAppData%\Vivaldi\User Data\Default\History",
        "Darwin": "~/Library/Application Support/Vivaldi/Default/History",
        "Linux": "~/.config/vivaldi/Default/History",
    },
    "opera": {
        "Windows": r"%AppData%\Opera Software\Opera Stable\Default\History",
        "Darwin": "~/Library/Application Support/com.operasoftware.Opera/History",
        "Linux": "~/.config/opera/History",
    },
}


def get_browser_schema(browser: str) -> str:
    """
    Returns the schema type for the specified browser.

    Args:
        browser: Browser name (case insensitive)

    Returns:
        Schema type: 'chrome', 'firefox', or 'safari'
    """
    return BROWSER_SCHEMAS.get(browser.lower(), "chrome")


def get_os_name() -> str:
    """Returns the current operating system name."""
    return platform.system()


def expand_path(path: str) -> str:
    """Expands environment variables and home directory in path."""
    return os.path.expandvars(os.path.expanduser(path))


def find_glob_path(pattern: str) -> str | None:
    """Finds the most recently modified file matching the glob pattern, or None."""
    newest: str | None = None
    newest_mtime = 0.0
    for match in glob.glob(expand_path(pattern)):
        try:
            mtime = os.path.getmtime(match)
        except OSError:
            continue
        if newest is None or mtime > newest_mtime:
            newest, newest_mtime = match, mtime
    return newest


def _resolve_path(pattern: str) -> str | None:
    """Returns the existing file for a path pattern or its fallback, or None."""
    for candidate in (pattern, _FALLBACK_PATHS.get(pattern)):
        if candidate is None:
            continue
        if "*" in candidate:
            found = find_glob_path(candidate)
            if found:
                return found
        else:
            expanded = expand_path(candidate)
            if os.path.exists(expanded):
                return expanded
    return None


def get_browser_path(browser: str) -> str | None:
    """
    Gets the history database path for the specified browser.

    Args:
        browser: Browser name (chrome, edge, firefox) - case insensitive

    Returns:
        Path to history database or None if not found
    """
    browser_lower = browser.lower()

    if browser_lower not in BROWSER_PATHS:
        return None

    os_name = get_os_name()
    path_pattern = BROWSER_PATHS[browser_lower].get(os_name)

    if not path_pattern:
        return None

    return _resolve_path(path_pattern)


def get_available_browsers() -> list[str]:
    """
    Returns a list of browsers with detected history databases.
    """
    available = []
    for browser in BROWSER_PATHS:
        if get_browser_path(browser):
            available.append(browser)
    return available


def get_all_browser_paths() -> dict[str, str | None]:
    """
    Returns a dictionary of all browser paths (found or not found).
    Useful for debugging.
    """
    result = {}
    for browser in BROWSER_PATHS:
        path = get_browser_path(browser)
        result[browser] = path
    return result


def get_bookmark_path(browser: str) -> str | None:
    """
    Gets the bookmarks file path for the specified browser.

    Args:
        browser: Browser name (case insensitive)

    Returns:
        Path to bookmarks file or None if not found
    """
    browser_lower = browser.lower()

    if browser_lower not in BOOKMARK_PATHS:
        return None

    os_name = get_os_name()
    path_pattern = BOOKMARK_PATHS[browser_lower].get(os_name)

    if not path_pattern:
        return None

    return _resolve_path(path_pattern)


def get_available_bookmarks() -> list[str]:
    """
    Returns a list of browsers with detected bookmarks.
    """
    available = []
    for browser in BOOKMARK_PATHS:
        if get_bookmark_path(browser):
            available.append(browser)
    return available


def get_download_path(browser: str) -> str | None:
    """
    Gets the downloads database path for the specified browser.

    Args:
        browser: Browser name (case insensitive)

    Returns:
        Path to downloads database or None if not found
    """
    browser_lower = browser.lower()

    if browser_lower not in DOWNLOAD_PATHS:
        return None

    os_name = get_os_name()
    path_pattern = DOWNLOAD_PATHS[browser_lower].get(os_name)

    if not path_pattern:
        return None

    return _resolve_path(path_pattern)


def get_available_downloads() -> list[str]:
    """
    Returns a list of browsers with detected downloads history.
    """
    available = []
    for browser in DOWNLOAD_PATHS:
        if get_download_path(browser):
            available.append(browser)
    return available
