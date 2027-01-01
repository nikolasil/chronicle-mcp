"""Tests for what an MCP client sees: annotations, schemas, server info and errors."""

import asyncio
import importlib
import json
import re
from typing import Any

import pytest
from fastmcp import Client

import chronicle_mcp
from chronicle_mcp.core.exceptions import BrowserNotFoundError, UnsupportedOperationError
from chronicle_mcp.core.services import HistoryService

# The package re-exports the FastMCP instance as "mcp", which shadows the module.
adapter = importlib.import_module("chronicle_mcp.protocols.mcp")

BROWSERS = ["chrome", "edge", "firefox", "brave", "safari", "vivaldi", "opera"]
DESTRUCTIVE = {"delete_history", "delete_duplicate_history", "sync_history"}
STATE_CHANGING = {"subscribe_to_history", "unsubscribe_from_history"}


def _run(action):
    async def main():
        async with Client(adapter.mcp) as client:
            return await action(client)

    return asyncio.run(main())


def _tools() -> dict[str, Any]:
    return {tool.name: tool for tool in _run(lambda client: client.list_tools())}


def _call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    result = _run(lambda client: client.call_tool(name, arguments))
    return json.loads(result.content[0].text)


def test_tool_annotations():
    tools = _tools()

    assert len(tools) == 27
    assert {n for n, t in tools.items() if t.annotations.destructiveHint} == DESTRUCTIVE
    assert {n for n, t in tools.items() if not t.annotations.readOnlyHint} == (
        DESTRUCTIVE | STATE_CHANGING
    )
    assert {t.annotations.openWorldHint for t in tools.values()} == {False}


def test_browser_schema_names_every_browser():
    tools = _tools()

    browser = tools["search_history"].inputSchema["properties"]["browser"]
    properties = tools["sync_history"].inputSchema["properties"]
    for schema in (browser, properties["source_browser"], properties["target_browser"]):
        for name in BROWSERS:
            assert name in schema["description"]
            assert re.search(schema["pattern"], name)
            assert re.search(schema["pattern"], f"{name}:Profile 2")
        assert not re.search(schema["pattern"], "netscape")


def test_browser_name_is_case_insensitive(mock_chrome_path):
    response = _call("count_visits", {"domain": "github.com", "browser": "Chrome"})

    assert response["success"] is True
    assert response["data"]["count"] == 18
    assert response["data"]["browser"] == "chrome"


def test_server_reports_package_version():
    async def server_version(client):
        # fastmcp 4 has server_info; older versions only have the initialize result
        info = getattr(client, "server_info", None) or client.initialize_result.serverInfo
        return info.version

    assert _run(server_version) == chronicle_mcp.__version__


def test_descriptions_do_not_promise_deletion_or_events():
    tools = _tools()

    for name in ("delete_history", "delete_duplicate_history"):
        assert "Nothing is ever deleted." in tools[name].description
    assert "no events are delivered" in tools["subscribe_to_history"].description
    assert "each [title, url, timestamp]" in tools["search_history"].description


@pytest.mark.parametrize("name", ["unsubscribe_from_history", "get_subscription_status"])
def test_unknown_subscription_id_is_an_error(name):
    response = _call(name, {"subscription_id": "no-such-id"})

    assert response["success"] is False
    assert response["data"] is None
    assert response["error"]["code"] == "VALIDATION_ERROR"
    assert response["error"]["field"] == "subscription_id"
    assert response["error"]["message"] == "Unknown subscription_id 'no-such-id'"


def test_unsupported_operation_has_its_own_envelope(monkeypatch):
    def refuse(*args, **kwargs):
        raise UnsupportedOperationError("Deletion is not supported")

    monkeypatch.setattr(HistoryService, "delete_history", refuse)

    response = _call("delete_history", {"query": "x", "confirm": True})

    assert response["success"] is False
    assert response["error"]["code"] == "UNSUPPORTED_OPERATION"
    assert response["error"]["message"] == "Deletion is not supported"
    assert response["error"]["suggestion"].startswith("Do not retry")


@pytest.mark.parametrize(
    ("tool", "kwargs", "service", "field"),
    [
        ("delete_history", {"query": "x", "confirm": "false"}, "delete_history", "confirm"),
        ("delete_duplicate_history", {"confirm": None}, "delete_duplicates", "confirm"),
        (
            "sync_history",
            {"source_browser": "chrome", "target_browser": "edge", "dry_run": None},
            "sync_history",
            "dry_run",
        ),
    ],
)
def test_safety_flags_must_be_booleans(monkeypatch, tool, kwargs, service, field):
    calls: list[Any] = []
    monkeypatch.setattr(HistoryService, service, lambda **kw: calls.append(kw) or {})

    response = json.loads(getattr(adapter, tool)(**kwargs))

    assert response["error"]["code"] == "VALIDATION_ERROR"
    assert response["error"]["field"] == field
    assert calls == []


@pytest.mark.parametrize(
    ("failed", "lister"),
    [
        ("chrome", "get_available_browsers"),
        ("chrome (bookmarks not found)", "get_available_bookmarks"),
        ("chrome (downloads not found)", "get_available_downloads"),
    ],
)
def test_browser_not_found_lists_the_other_available_browsers(monkeypatch, failed, lister):
    monkeypatch.setattr(adapter, lister, lambda: ["chrome", "firefox"])

    response = json.loads(adapter.handle_service_error(BrowserNotFoundError(failed)))

    assert response["error"]["valid_options"] == ["firefox"]
