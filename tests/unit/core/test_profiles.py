"""Tests for reading browser profiles other than the default one."""

import importlib
import json
import sqlite3
from pathlib import Path

import pytest
from click.testing import CliRunner
from starlette.testclient import TestClient

from chronicle_mcp import paths
from chronicle_mcp.cli import cli
from chronicle_mcp.core import HistoryService
from chronicle_mcp.core.exceptions import BrowserNotFoundError, ValidationError
from chronicle_mcp.core.validation import validate_browser
from chronicle_mcp.protocols.http import app


def _history(path: Path, title: str) -> None:
    path.parent.mkdir(parents=True)
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT, title TEXT, "
        "visit_count INTEGER, last_visit_time INTEGER)"
    )
    conn.execute(
        "INSERT INTO urls (url, title, visit_count, last_visit_time) VALUES (?, ?, 1, ?)",
        (f"https://example.com/{title[:4]}", title, 13350000000000000),
    )
    conn.commit()
    conn.close()


@pytest.fixture
def chrome(tmp_path, monkeypatch):
    """A Chrome folder with three profiles, one of them internal."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setattr(paths, "get_os_name", lambda: "Linux")
    root = tmp_path / ".config" / "google-chrome"
    _history(root / "Default" / "History", "Default page")
    _history(root / "Profile 2" / "History", "Work page")
    _history(root / "System Profile" / "History", "Internal page")
    (root / "Local State").write_text(
        json.dumps({"profile": {"info_cache": {"Profile 2": {"name": "Work"}}}}), encoding="utf-8"
    )
    return root


def _titles(browser: str) -> list[str]:
    return [row[0] for row in HistoryService.search_history("page", browser=browser)["results"]]


@pytest.mark.parametrize(
    ("browser", "expected"),
    [
        ("chrome", "Default page"),
        ("chrome:Default", "Default page"),
        ("chrome:Profile 2", "Work page"),
        ("Chrome:profile 2", "Work page"),
        ("chrome:work", "Work page"),
    ],
)
def test_reads_the_chosen_profile(chrome, browser, expected):
    assert _titles(browser) == [expected]


@pytest.mark.parametrize(
    "profile", ["Profile 9", "../google-chrome/Default", "*", "System Profile"]
)
def test_unknown_profile_is_not_found(chrome, profile):
    with pytest.raises(BrowserNotFoundError):
        _titles(f"chrome:{profile}")


def test_ambiguous_name_is_not_guessed(chrome):
    (chrome / "Local State").write_text(
        json.dumps(
            {"profile": {"info_cache": {"Default": {"name": "Me"}, "Profile 2": {"name": "Me"}}}}
        ),
        encoding="utf-8",
    )
    with pytest.raises(BrowserNotFoundError):
        _titles("chrome:me")


@pytest.mark.parametrize("content", ["", "[]", '{"profile": {"info_cache": {"Profile 2": null}}}'])
def test_unreadable_names_fall_back_to_directories(chrome, content):
    (chrome / "Local State").write_text(content, encoding="utf-8")
    assert [p["name"] for p in paths.get_profiles("chrome")] == ["Default", "Profile 2"]


def test_profiles_are_listed(chrome):
    expected = [
        {"browser": "chrome:Default", "name": "Default"},
        {"browser": "chrome:Profile 2", "name": "Work"},
    ]
    result = HistoryService.list_available_browsers()
    assert result["browsers"] == ["chrome"]
    assert result["profiles"] == {"chrome": expected}
    assert "chrome:Profile 2 (Work)" in result["message"]

    response = TestClient(app, base_url="http://localhost").get("/api/browsers").json()
    assert response["profiles"] == {"chrome": expected}
    assert "chrome:Profile 2 (Work)" in CliRunner().invoke(cli, ["list-browsers"]).output


def test_bookmarks_come_from_the_profile(chrome):
    (chrome / "Profile 2" / "Bookmarks").write_text(
        json.dumps({"roots": {"bar": {"type": "url", "name": "B", "url": "https://b.com"}}}),
        encoding="utf-8",
    )
    assert HistoryService.get_bookmarks(browser="chrome:Profile 2")["count"] == 1
    with pytest.raises(BrowserNotFoundError):
        HistoryService.get_bookmarks(browser="chrome")


def test_firefox_profiles(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setattr(paths, "get_os_name", lambda: "Linux")
    work = tmp_path / ".mozilla" / "firefox" / "abc.work" / "places.sqlite"
    _history(work, "x")
    _history(tmp_path / ".mozilla" / "firefox" / "xyz.default-release" / "places.sqlite", "x")

    assert paths.get_profiles("firefox") == [
        {"browser": "firefox:abc.work", "name": "work"},
        {"browser": "firefox:xyz.default-release", "name": "default-release"},
    ]
    assert Path(paths.get_browser_path("firefox:work") or "") == work
    assert paths.get_browser_schema("firefox:work") == "firefox"


def test_sync_between_profiles(chrome):
    result = HistoryService.sync_history("chrome", "chrome:Profile 2", dry_run=False)
    assert result["entries_count"] == 1
    assert _titles("chrome") == ["Default page"]

    with pytest.raises(ValidationError):
        HistoryService.sync_history("chrome", "chrome:Default", dry_run=False)


@pytest.mark.parametrize("browser", ["chrome:", "chrome: ", "chrome:a\nb", "chrome:" + "a" * 201])
def test_malformed_profile_is_rejected(browser):
    with pytest.raises(ValidationError):
        validate_browser(browser)


def test_error_suggests_the_profiles_that_have_the_data(chrome):
    adapter = importlib.import_module("chronicle_mcp.protocols.mcp")

    def options(failed):
        response = json.loads(adapter.handle_service_error(BrowserNotFoundError(failed)))
        return response["error"]["valid_options"]

    assert options("chrome:nope") == ["chrome:Default", "chrome:Profile 2"]
    assert options("chrome:default (bookmarks not found)") == []
    (chrome / "Profile 2" / "Bookmarks").write_text("{}", encoding="utf-8")
    assert options("chrome:default (bookmarks not found)") == ["chrome:Profile 2"]
