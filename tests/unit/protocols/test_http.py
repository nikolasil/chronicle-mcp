"""Tests for HTTP protocol endpoints.

These tests verify the HTTP REST API endpoints.
"""

import json
import logging
import signal
import threading
import time
from contextlib import contextmanager

import httpx
import pytest
import uvicorn
from starlette.testclient import TestClient

from chronicle_mcp.core import HistoryService
from chronicle_mcp.core.exceptions import (
    BrowserNotFoundError,
    BrowserPathNotFoundError,
    DatabaseError,
    DatabaseLockedError,
    InvalidDateRangeError,
    PermissionDeniedError,
    UnsupportedOperationError,
    ValidationError,
)
from chronicle_mcp.protocols.http import app, create_app, run_http_server, warn_if_exposed
from chronicle_mcp.protocols.routes._shared import RequestMetrics, limiter


@pytest.fixture(autouse=True)
def reset_rate_limits():
    limiter.reset()
    yield
    limiter.reset()


def make_client(**kwargs):
    return TestClient(create_app(**kwargs), base_url="http://localhost")


@contextmanager
def live_server(application):
    """Serve the application with a real uvicorn on a free port."""
    server = uvicorn.Server(
        uvicorn.Config(application, host="127.0.0.1", port=0, log_config=None, lifespan="on")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            assert thread.is_alive() and time.monotonic() < deadline
            time.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(10)


@pytest.fixture
def http_client(mock_chrome_path):
    """Provides a synchronous HTTP client for testing with mocked browser."""
    with TestClient(app=app, base_url="http://localhost") as client:
        yield client


class TestHealthEndpoints:
    """Tests for health check endpoints."""

    def test_health_check(self, http_client):
        """Test health check endpoint returns healthy status."""
        response = http_client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert data["service"] == "chronicle-mcp"
        assert "version" in data
        assert "timestamp" in data

    def test_ready_check(self, http_client):
        """Test readiness check endpoint."""
        response = http_client.get("/ready")
        assert response.status_code == 200
        data = response.json()
        assert "status" in data
        assert data["service"] == "chronicle-mcp"
        assert "browsers" in data
        assert "timestamp" in data


class TestMetricsEndpoints:
    """Tests for metrics endpoints."""

    def test_metrics_endpoint(self, http_client):
        """Test metrics endpoint returns statistics."""
        response = http_client.get("/metrics")
        assert response.status_code == 200
        data = response.json()
        assert "uptime_seconds" in data
        assert "requests_total" in data
        assert "requests_per_second" in data
        assert "average_latency_seconds" in data
        assert "browsers_available" in data

    def test_prometheus_metrics(self, http_client):
        """Test Prometheus metrics endpoint."""
        response = http_client.get("/metrics/prometheus")
        assert response.status_code == 200
        assert "text/plain" in response.headers["content-type"]
        content = response.text
        assert "chronicle_uptime_seconds" in content
        assert "chronicle_requests_total" in content


class TestBrowserEndpoints:
    """Tests for browser API endpoints."""

    def test_list_browsers(self, http_client):
        """Test listing available browsers."""
        response = http_client.get("/api/browsers")
        assert response.status_code == 200
        data = response.json()
        assert "browsers" in data


class TestSearchEndpoints:
    """Tests for search API endpoints."""

    def test_search_endpoint(self, http_client):
        """Test search endpoint."""
        response = http_client.post("/api/search", json={"query": "test", "limit": 5})
        assert response.status_code == 200
        data = response.json()
        assert "results" in data

    def test_search_with_format_json(self, http_client):
        """Test search with JSON format."""
        response = http_client.post(
            "/api/search", json={"query": "test", "limit": 5, "format": "json"}
        )
        assert response.status_code == 200
        data = response.json()
        assert "results" in data
        assert "count" in data

    def test_recent_endpoint(self, http_client):
        """Test recent history endpoint."""
        response = http_client.post("/api/recent", json={"hours": 24, "limit": 10})
        assert response.status_code == 200
        data = response.json()
        assert "results" in data

    def test_count_endpoint(self, http_client):
        """Test count visits endpoint."""
        response = http_client.post("/api/count", json={"domain": "github.com"})
        assert response.status_code == 200
        data = response.json()
        assert "domain" in data
        assert "browser" in data
        assert "count" in data

    def test_top_domains_endpoint(self, http_client):
        """Test top domains endpoint."""
        response = http_client.post("/api/top-domains", json={"limit": 10})
        assert response.status_code == 200
        data = response.json()
        assert "domains" in data


class TestAdvancedSearchEndpoints:
    """Tests for advanced search endpoints."""

    def test_domain_search(self, http_client):
        """Test domain search endpoint."""
        response = http_client.post(
            "/api/domain-search", json={"domain": "github.com", "limit": 10}
        )
        assert response.status_code == 200

    def test_advanced_search(self, http_client):
        """Test advanced search endpoint."""
        response = http_client.post("/api/advanced-search", json={"query": "test", "limit": 10})
        assert response.status_code == 200
        data = response.json()
        assert "results" in data

    def test_advanced_search_with_options(self, http_client):
        """Test advanced search with regex and fuzzy options."""
        response = http_client.post(
            "/api/advanced-search",
            json={
                "query": "test",
                "limit": 10,
                "use_regex": True,
                "use_fuzzy": False,
                "sort_by": "date",
            },
        )
        assert response.status_code == 200


class TestExportEndpoints:
    """Tests for export endpoints."""

    def test_export_csv(self, http_client):
        """Test CSV export."""
        response = http_client.post("/api/export", json={"format_type": "csv", "limit": 10})
        assert response.status_code == 200
        assert "text/csv" in response.headers["content-type"]

    def test_export_json(self, http_client):
        """Test JSON export."""
        response = http_client.post("/api/export", json={"format_type": "json", "limit": 10})
        assert response.status_code == 200
        assert "application/json" in response.headers["content-type"]


class TestDeleteEndpoints:
    """Tests for delete endpoints."""

    def test_delete_preview(self, http_client):
        """Test delete preview mode."""
        response = http_client.post(
            "/api/delete", json={"query": "test", "limit": 10, "confirm": False}
        )
        assert response.status_code == 200
        data = response.json()
        assert "preview" in data or "message" in data


class TestSyncEndpoints:
    """Tests for sync endpoints."""

    def test_sync_dry_run(self, http_client):
        """Test sync in dry-run mode."""
        response = http_client.post(
            "/api/sync",
            json={"source_browser": "chrome", "target_browser": "firefox", "dry_run": True},
        )
        assert response.status_code in (200, 404)
        data = response.json()
        if response.status_code == 200:
            assert "dry_run" in data
            assert data["dry_run"] is True


class TestErrorHandling:
    """Tests for error handling."""

    def test_invalid_endpoint(self, http_client):
        """Test 404 for invalid endpoint."""
        response = http_client.get("/api/invalid")
        assert response.status_code == 404

    def test_search_invalid_browser(self, http_client):
        """Test error handling for invalid browser."""
        response = http_client.post(
            "/api/search", json={"query": "test", "browser": "invalid_browser_xyz"}
        )
        assert response.status_code == 400


class TestBookmarksEndpoints:
    """Tests for bookmarks endpoints."""

    def test_list_bookmarks_endpoint(self, http_client, monkeypatch):
        """Test list bookmarks endpoint."""
        from chronicle_mcp import paths

        def mock_get_bookmark_path(browser):
            return None

        def mock_get_available_bookmarks():
            return ["chrome", "firefox"]

        monkeypatch.setattr(paths, "get_bookmark_path", mock_get_bookmark_path)
        monkeypatch.setattr(paths, "get_available_bookmarks", mock_get_available_bookmarks)

        response = http_client.get("/api/bookmarks")
        assert response.status_code == 200
        data = response.json()
        assert "browsers" in data

    def test_bookmarks_query_endpoint(self, http_client, monkeypatch):
        """Test bookmarks query endpoint."""
        from chronicle_mcp import paths

        def mock_get_bookmark_path(browser):
            return None

        monkeypatch.setattr(paths, "get_bookmark_path", mock_get_bookmark_path)

        response = http_client.post("/api/bookmarks/query", json={"browser": "chrome"})
        assert response.status_code in (200, 404)

    def test_bookmarks_with_format_json(self, http_client, monkeypatch):
        """Test bookmarks query with JSON format."""
        from chronicle_mcp import paths

        def mock_get_bookmark_path(browser):
            return None

        monkeypatch.setattr(paths, "get_bookmark_path", mock_get_bookmark_path)

        response = http_client.post(
            "/api/bookmarks/query", json={"browser": "chrome", "format": "json"}
        )
        assert response.status_code in (200, 404)


class TestDownloadsEndpoints:
    """Tests for downloads endpoints."""

    def test_list_downloads_endpoint(self, http_client, monkeypatch):
        """Test list downloads endpoint."""
        from chronicle_mcp import paths

        def mock_get_download_path(browser):
            return None

        def mock_get_available_downloads():
            return ["chrome", "firefox"]

        monkeypatch.setattr(paths, "get_download_path", mock_get_download_path)
        monkeypatch.setattr(paths, "get_available_downloads", mock_get_available_downloads)

        response = http_client.get("/api/downloads")
        assert response.status_code == 200
        data = response.json()
        assert "browsers" in data

    def test_downloads_query_endpoint(self, http_client, monkeypatch):
        """Test downloads query endpoint."""
        from chronicle_mcp import paths

        def mock_get_download_path(browser):
            return None

        monkeypatch.setattr(paths, "get_download_path", mock_get_download_path)

        response = http_client.post("/api/downloads/query", json={"browser": "chrome"})
        assert response.status_code in (200, 404)

    def test_downloads_with_format_json(self, http_client, monkeypatch):
        """Test downloads query with JSON format."""
        from chronicle_mcp import paths

        def mock_get_download_path(browser):
            return None

        monkeypatch.setattr(paths, "get_download_path", mock_get_download_path)

        response = http_client.post(
            "/api/downloads/query", json={"browser": "chrome", "format": "json"}
        )
        assert response.status_code in (200, 404)


class TestBookmarksErrorHandling:
    """Tests for bookmarks endpoint error handling."""

    def test_bookmarks_endpoint_error(self, http_client, monkeypatch):
        """Test bookmarks endpoint error handling."""
        from chronicle_mcp.core import services

        def mock_get_bookmarks(*args, **kwargs):
            raise Exception("Test error")

        monkeypatch.setattr(services.HistoryService, "get_bookmarks", mock_get_bookmarks)

        response = http_client.post("/api/bookmarks/query", json={"browser": "chrome"})
        assert response.status_code == 500
        data = response.json()
        assert "error" in data

    def test_list_bookmarks_endpoint_error(self, http_client, monkeypatch):
        """Test list bookmarks endpoint error handling."""
        from chronicle_mcp.core import services

        def mock_list_available_bookmarks(*args, **kwargs):
            raise Exception("Test error")

        monkeypatch.setattr(
            services.HistoryService, "list_available_bookmarks", mock_list_available_bookmarks
        )

        response = http_client.get("/api/bookmarks")
        assert response.status_code == 500
        data = response.json()
        assert "error" in data


class TestDownloadsErrorHandling:
    """Tests for downloads endpoint error handling."""

    def test_downloads_endpoint_error(self, http_client, monkeypatch):
        """Test downloads endpoint error handling."""
        from chronicle_mcp.core import services

        def mock_get_downloads(*args, **kwargs):
            raise Exception("Test error")

        monkeypatch.setattr(services.HistoryService, "get_downloads", mock_get_downloads)

        response = http_client.post("/api/downloads/query", json={"browser": "chrome"})
        assert response.status_code == 500
        data = response.json()
        assert "error" in data

    def test_list_downloads_endpoint_error(self, http_client, monkeypatch):
        """Test list downloads endpoint error handling."""
        from chronicle_mcp.core import services

        def mock_list_available_downloads(*args, **kwargs):
            raise Exception("Test error")

        monkeypatch.setattr(
            services.HistoryService, "list_available_downloads", mock_list_available_downloads
        )

        response = http_client.get("/api/downloads")
        assert response.status_code == 500
        data = response.json()
        assert "error" in data


class TestRequestGuard:
    """DNS rebinding and cross-site request protection."""

    @pytest.mark.parametrize(
        "host",
        [
            "evil.example",
            "127.0.0.1.evil.example",
            "localhost.evil.example",
            "evil.example@localhost",
            "",
        ],
    )
    def test_foreign_host_is_rejected(self, http_client, host):
        response = http_client.get("/health", headers={"host": host})
        assert response.status_code == 421
        assert response.json()["error"] == "Host not allowed"

    @pytest.mark.parametrize(
        "host", ["localhost:8080", "127.0.0.1:8080", "[::1]:8080", "192.168.1.20:8080"]
    )
    def test_local_names_and_ip_literals_are_accepted(self, http_client, host):
        assert http_client.get("/health", headers={"host": host}).status_code == 200

    @pytest.mark.parametrize(
        "origin",
        ["http://evil.example", "null", "http://localhost:3000", "http://localhost.evil.example"],
    )
    def test_foreign_origin_is_rejected(self, http_client, origin):
        response = http_client.post("/api/count", json={"domain": "a"}, headers={"origin": origin})
        assert response.status_code == 403
        assert response.json()["error"] == "Origin not allowed"

    def test_same_origin_is_accepted(self, http_client):
        response = http_client.post(
            "/api/count",
            json={"domain": "github.com"},
            headers={"host": "192.168.1.20:8080", "origin": "http://192.168.1.20:8080"},
        )
        assert response.status_code == 200

    def test_configured_host_and_origin_from_toml(self, monkeypatch, tmp_path):
        config_file = tmp_path / "config.toml"
        config_file.write_text(
            '[security]\nallowed_hosts = ["My.Host"]\nallowed_origins = ["http://app.example/"]\n'
        )
        monkeypatch.setenv("CHRONICLE_CONFIG", str(config_file))
        response = make_client().get(
            "/health", headers={"host": "my.host:8080", "origin": "http://app.example"}
        )
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == "http://app.example"

    def test_hosts_from_environment(self, monkeypatch):
        monkeypatch.setenv("CHRONICLE_ALLOWED_HOSTS", "a.example, b.example")
        client = make_client()
        assert client.get("/health", headers={"host": "b.example"}).status_code == 200
        assert client.get("/health", headers={"host": "c.example"}).status_code == 421

    def test_wildcards_do_not_disable_the_check(self, monkeypatch, caplog):
        monkeypatch.setenv("CHRONICLE_ALLOWED_ORIGINS", "*")
        monkeypatch.setenv("CHRONICLE_ALLOWED_HOSTS", "*")
        with caplog.at_level(logging.WARNING):
            client = make_client()
        assert "Ignoring wildcard entries in security.allowed_origins" in caplog.text
        assert "Ignoring wildcard entries in security.allowed_hosts" in caplog.text
        origin = {"origin": "http://evil.example"}
        assert client.get("/health", headers=origin).status_code == 403
        assert client.get("/health", headers={"host": "evil.example"}).status_code == 421

    @pytest.mark.parametrize(
        "content_type", ["text/plain", "application/x-www-form-urlencoded", None]
    )
    def test_non_json_post_body_is_rejected(self, http_client, monkeypatch, content_type):
        calls = []
        monkeypatch.setattr(
            HistoryService, "subscribe_history_changes", lambda **kw: calls.append(kw)
        )
        headers = {"content-type": content_type} if content_type else {}
        response = http_client.post("/api/subscribe", content=b"{}", headers=headers)
        assert response.status_code == 415
        assert calls == []

    def test_json_content_type_with_charset_is_accepted(self, http_client):
        response = http_client.post(
            "/api/count",
            content=b'{"domain": "github.com"}',
            headers={"content-type": "Application/JSON; charset=utf-8"},
        )
        assert response.status_code == 200

    @pytest.mark.parametrize(
        ("host", "warns"),
        [("127.0.0.1", False), ("localhost", False), ("::1", False), ("0.0.0.0", True)],
    )
    def test_warns_about_non_loopback_bind(self, caplog, host, warns):
        with caplog.at_level(logging.WARNING):
            warn_if_exposed(host)
        assert ("no authentication" in caplog.text) is warns


class TestServedApplication:
    """The application run_http_server builds."""

    def test_rate_limits_and_exemptions(self, monkeypatch, mock_chrome_path):
        served = []
        monkeypatch.setattr(uvicorn.Server, "run", lambda self: served.append(self.config.app))
        monkeypatch.setattr(signal, "signal", lambda *args: None)
        run_http_server(default_browser_="firefox")

        with TestClient(served[0], base_url="http://localhost") as client:
            body = {"query": "test"}
            statuses = [client.post("/api/delete", json=body).status_code for _ in range(10)]
            limited = client.post("/api/delete", json=body)
            for path in ("/health", "/ready", "/metrics", "/metrics/prometheus"):
                assert {client.get(path).status_code for _ in range(105)} == {200}, path

        assert served[0].state.default_browser == "firefox"
        assert 429 not in statuses
        assert limited.status_code == 429
        assert limited.json() == {"error": "Rate limit exceeded", "detail": "10 per 1 minute"}

    def test_default_browser_and_metrics_under_uvicorn(self, mock_all_browsers):
        with live_server(create_app("firefox")) as url:
            count = httpx.post(f"{url}/api/count", json={"domain": "moz.org"}, trust_env=False)
            metrics = httpx.get(f"{url}/metrics", trust_env=False)
            prometheus = httpx.get(f"{url}/metrics/prometheus", trust_env=False)

        assert count.json()["browser"] == "firefox"
        assert metrics.json()["requests_total"] == 1
        assert "chronicle_requests_total 2\n" in prometheus.text

    def test_health_is_not_blocked_by_a_slow_service_call(self, monkeypatch):
        entered, release = threading.Event(), threading.Event()

        def slow_stats(**kwargs):
            entered.set()
            release.wait(10)
            return {"stats": {}}

        monkeypatch.setattr(HistoryService, "get_browser_stats", slow_stats)
        responses = []
        with live_server(create_app()) as url:
            worker = threading.Thread(
                target=lambda: responses.append(
                    httpx.post(f"{url}/api/stats", json={}, trust_env=False, timeout=20)
                )
            )
            worker.start()
            try:
                assert entered.wait(5)
                health = httpx.get(f"{url}/health", trust_env=False, timeout=3)
                assert health.status_code == 200
                assert responses == []
            finally:
                release.set()
                worker.join(20)
        assert responses[0].status_code == 200

    def test_access_log_records_the_status(self, caplog):
        client = make_client()
        with caplog.at_level(logging.INFO, logger="chronicle_mcp.protocols.http"):
            client.post("/api/count", json=[])
        entries = [r.extra_data for r in caplog.records if r.message == "Request completed"]
        assert [e["status_code"] for e in entries] == [400]

    def test_latency_storage_is_bounded(self):
        metrics = RequestMetrics()
        for _ in range(1500):
            metrics.increment(0.02, "search")
        assert len(metrics.get_histogram_buckets()["search"]) == 1000
        buckets, total, count = metrics.histogram("search")
        assert buckets == [0, 1500, 1500, 1500, 1500]
        assert count == 1500
        assert total == pytest.approx(30.0)


class TestSafetyFlags:
    """confirm and dry_run must be real booleans."""

    CASES = [
        ("/api/delete", "delete_history", "confirm", {"query": "x"}, False),
        ("/api/delete-duplicates", "delete_duplicates", "confirm", {}, False),
        (
            "/api/sync",
            "sync_history",
            "dry_run",
            {"source_browser": "chrome", "target_browser": "edge"},
            True,
        ),
    ]

    @pytest.mark.parametrize(("path", "method", "flag", "body", "default"), CASES)
    def test_flag_validation(self, http_client, monkeypatch, path, method, flag, body, default):
        calls = []

        def fake(**kwargs):
            calls.append(kwargs)
            raise UnsupportedOperationError("stop")

        monkeypatch.setattr(HistoryService, method, fake)

        for bad in (None, "false", 0):
            response = http_client.post(path, json={**body, flag: bad})
            assert response.status_code == 400
            assert response.json()["error"] == f"{flag} must be true or false"
        assert calls == []

        assert http_client.post(path, json=body).status_code == 501
        assert calls[0][flag] is default


class TestErrorMapping:
    """One mapping from exceptions to status codes."""

    @pytest.mark.parametrize(
        ("error", "status"),
        [
            (ValidationError("bad"), 400),
            (InvalidDateRangeError("b", "a", "reversed"), 400),
            (BrowserNotFoundError("chrome"), 404),
            (BrowserPathNotFoundError("chrome", "/nowhere"), 404),
            (PermissionDeniedError("chrome", "/nowhere"), 403),
            (DatabaseLockedError("chrome"), 423),
            (UnsupportedOperationError("no"), 501),
            (DatabaseError("broken"), 500),
            (ValueError("internal"), 500),
        ],
    )
    def test_status_codes(self, http_client, monkeypatch, error, status):
        def fail(**kwargs):
            raise error

        monkeypatch.setattr(HistoryService, "get_browser_stats", fail)
        assert http_client.post("/api/stats", json={}).status_code == status

    @pytest.mark.parametrize(
        "path",
        ["/api/search", "/api/stats", "/api/export", "/api/subscribe", "/api/insights"],
    )
    @pytest.mark.parametrize(
        ("content", "status"),
        [(b"[1]", 400), (b"null", 400), (b'"x"', 400), (b"{oops", 422), (b'{"a": "\xff"}', 422)],
    )
    def test_bad_bodies(self, http_client, path, content, status):
        response = http_client.post(
            path, content=content, headers={"content-type": "application/json"}
        )
        assert response.status_code == status

    @pytest.mark.parametrize("path", ["/api/unsubscribe", "/api/subscription-status"])
    def test_unknown_subscription(self, http_client, path):
        response = http_client.post(path, json={"subscription_id": "missing"})
        assert response.status_code == 404
        assert response.json()["error"] == "Subscription not found"


class TestFormatParameter:
    """`format` and `format_type` are both accepted, in any case."""

    @pytest.mark.parametrize("body", [{"format": "JSON"}, {"format_type": "Json"}])
    @pytest.mark.parametrize(
        ("path", "method", "key"),
        [
            ("/api/search", "search_history", "results"),
            ("/api/recent", "get_recent_history", "results"),
            ("/api/bookmarks/query", "get_bookmarks", "bookmarks"),
            ("/api/downloads/query", "get_downloads", "downloads"),
        ],
    )
    def test_format_aliases(self, http_client, monkeypatch, path, method, key, body):
        seen = []

        def fake(**kwargs):
            seen.append(kwargs["format_type"])
            return {"results": [], "count": 0, "browser": "chrome", "message": "text"}

        monkeypatch.setattr(HistoryService, method, fake)
        response = http_client.post(path, json={"query": "x", **body})
        assert seen == ["json"]
        assert response.json()[key] == []

    def test_spec_documents_format(self, http_client):
        paths = http_client.get("/api-docs/openapi.json").json()["paths"]
        for path in ("/api/search", "/api/recent", "/api/bookmarks/query", "/api/downloads/query"):
            schema = paths[path]["post"]["requestBody"]["content"]["application/json"]["schema"]
            assert schema["properties"]["format"]["enum"] == ["json", "markdown"], path
            assert "format_type" not in json.dumps(list(schema["properties"])), path
