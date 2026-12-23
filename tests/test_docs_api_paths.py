"""Every REST path mentioned in the documentation must exist in the application."""

import re
from pathlib import Path

from chronicle_mcp.protocols.routes import all_routes

ROOT = Path(__file__).resolve().parent.parent
# Matches /api/... including {placeholders}, so invented parameterised paths are caught too
API_PATH = re.compile(r"/api/[A-Za-z0-9_{}/-]*[A-Za-z0-9_}]")


def test_documented_api_paths_exist():
    routes = {route.path for route in all_routes}
    documents = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]

    documented = {
        (document.relative_to(ROOT).as_posix(), path)
        for document in documents
        for path in API_PATH.findall(document.read_text(encoding="utf-8"))
    }

    assert ("docs/API.md", "/api/search") in documented
    assert sorted(item for item in documented if item[1] not in routes) == []
