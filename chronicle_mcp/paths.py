"""Browser path detection for ChronicleMCP.

This module provides functions for locating browser history, bookmarks, and
download databases across different platforms (Windows, macOS, Linux).
"""

import glob
import json
import os
import platform
import re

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


# Chromium's internal profiles, which hold no browsing history of the user
_INTERNAL_PROFILES = {"System Profile", "Guest Profile"}


def split_browser(browser: str) -> tuple[str, str | None]:
    """Splits "chrome:Profile 2" into the lowercase browser name and the profile, if any."""
    name, _, profile = browser.partition(":")
    return name.strip().lower(), profile.strip() or None


def get_browser_schema(browser: str) -> str:
    """
    Returns the schema type for the specified browser.

    Args:
        browser: Browser name (case insensitive)

    Returns:
        Schema type: 'chrome', 'firefox', or 'safari'
    """
    return BROWSER_SCHEMAS.get(split_browser(browser)[0], "chrome")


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


def _profile_files(pattern: str) -> dict[str, str]:
    """Maps each profile directory next to the default one to its file."""
    match = re.fullmatch(r"(.+)[\\/](?:Default|\*\.default\*)[\\/]([^\\/]+)", pattern)
    if match is None:
        return {}
    root, filename = match.groups()
    files = glob.glob(os.path.join(glob.escape(expand_path(root)), "*", filename))
    found = {os.path.basename(os.path.dirname(file)): file for file in files}
    return {name: found[name] for name in sorted(found) if name not in _INTERNAL_PROFILES}


def _profile_names(files: dict[str, str]) -> dict[str, str]:
    """Maps profile directories to the names the browser shows for them."""
    names = {directory: directory for directory in files}
    for directory, file in files.items():
        if os.path.basename(file) == "places.sqlite":
            # Firefox directories are "<random>.<name>"
            names[directory] = directory.partition(".")[2] or directory
    if files:
        root = os.path.dirname(os.path.dirname(next(iter(files.values()))))
        try:
            with open(os.path.join(root, "Local State"), encoding="utf-8") as f:
                cache = json.load(f)["profile"]["info_cache"]
            for directory in files:
                name = cache.get(directory, {}).get("name")
                if isinstance(name, str) and name.strip():
                    names[directory] = name.strip()
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
    return names


def _find_path(paths: dict[str, dict[str, str]], browser: str) -> str | None:
    name, profile = split_browser(browser)
    pattern = paths.get(name, {}).get(get_os_name())
    if not pattern:
        return None
    if profile is None:
        return _resolve_path(pattern)

    # Compared with the directories that exist, so a profile can never lead to another path
    files = _profile_files(pattern)
    wanted = profile.casefold()
    matches = [file for directory, file in files.items() if directory.casefold() == wanted]
    if not matches:
        names = _profile_names(files)
        matches = [files[d] for d, shown in names.items() if shown.casefold() == wanted]
    return matches[0] if len(matches) == 1 else None


def get_profiles(browser: str) -> list[dict[str, str]]:
    """
    Lists the profiles of a browser that have a history database.

    Args:
        browser: Browser name (case insensitive)

    Returns:
        List of {"browser": value to pass as browser, "name": name shown by the browser}
    """
    name = split_browser(browser)[0]
    files = _profile_files(BROWSER_PATHS.get(name, {}).get(get_os_name(), ""))
    return [
        {"browser": f"{name}:{directory}", "name": shown}
        for directory, shown in _profile_names(files).items()
    ]


def get_browser_path(browser: str) -> str | None:
    """
    Gets the history database path for the specified browser.

    Args:
        browser: Browser name, optionally with a profile ("chrome:Profile 2") - case insensitive

    Returns:
        Path to history database or None if not found
    """
    return _find_path(BROWSER_PATHS, browser)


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
    return _find_path(BOOKMARK_PATHS, browser)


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
    return _find_path(DOWNLOAD_PATHS, browser)


def get_available_downloads() -> list[str]:
    """
    Returns a list of browsers with detected downloads history.
    """
    available = []
    for browser in DOWNLOAD_PATHS:
        if get_download_path(browser):
            available.append(browser)
    return available
