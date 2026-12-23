"""Tests for the browser listing MCP tool that run in CI."""

import json

from chronicle_mcp.core.services import HistoryService
from chronicle_mcp.protocols.mcp import list_available_browsers


def test_list_available_browsers_returns_service_result(monkeypatch):
    """The tool wraps the service result in a successful response."""
    monkeypatch.setattr(
        HistoryService,
        "list_available_browsers",
        lambda: {"browsers": ["chrome", "firefox"], "message": "Found 2 browsers"},
    )

    response = json.loads(list_available_browsers())

    assert response["success"] is True
    assert "chrome" in json.dumps(response)
    assert "firefox" in json.dumps(response)
