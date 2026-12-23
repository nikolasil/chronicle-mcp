"""HTTP/SSE protocol adapter for ChronicleMCP.

This module provides HTTP endpoints using Starlette.
All business logic is delegated to the HistoryService in the core layer.
"""

import contextlib
import inspect
import ipaddress
import logging
import re
import time
from collections.abc import Iterable
from typing import Any

from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from chronicle_mcp.config import apply_env_overrides, load_config, setup_logging
from chronicle_mcp.protocols.routes import all_routes
from chronicle_mcp.protocols.routes._shared import (
    DEFAULT_BROWSER,
    RequestMetrics,
    _classify_operation,
    _correlation_id,
    error_response,
    generate_correlation_id,
    limiter,
)

setup_logging()
logger = logging.getLogger(__name__)

routes = all_routes

# A Host header is a name or a bracketed IPv6 address with an optional port
_HOST_PATTERN = re.compile(r"(\[[^\[\]]+\]|[^\[\]:@/\\?#\s]+)(?::\d*)?")


def _host_name(host: str) -> str:
    match = _HOST_PATTERN.fullmatch(host)
    if match is None:
        return ""
    return match.group(1).strip("[]").rstrip(".").lower()


def _is_ip(name: str) -> bool:
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


class LocalRequestGuard:
    """Block DNS rebinding (Host) and cross-site browser requests (Origin).

    A rebinding attack needs a DNS name, so IP literals are always accepted.
    """

    def __init__(
        self,
        app: Any,
        allowed_hosts: Iterable[str] = (),
        allowed_origins: Iterable[str] = (),
    ):
        self.app = app
        self.hosts = {"localhost", *(_host_name(h) for h in allowed_hosts)} - {""}
        self.origins = {o.rstrip("/").lower() for o in allowed_origins} - {"null"}

    def _rejection(self, scope: Any) -> tuple[int, str] | None:
        headers = Headers(scope=scope)

        host_headers = headers.getlist("host")
        host = host_headers[0].lower() if len(host_headers) == 1 else ""
        name = _host_name(host)
        if not name or not (name in self.hosts or _is_ip(name)):
            return 421, "Host not allowed"

        for origin in headers.getlist("origin"):
            origin = origin.lower()
            scheme, _, authority = origin.partition("://")
            same_origin = scheme in ("http", "https") and authority == host
            if not same_origin and origin not in self.origins:
                return 403, "Origin not allowed"

        # Browsers can send text/plain and form bodies cross-site without a preflight
        if scope.get("method") == "POST":
            has_body = "transfer-encoding" in headers or headers.get("content-length", "0") != "0"
            media_type = headers.get("content-type", "").split(";")[0].strip().lower()
            if has_body and media_type != "application/json":
                return 415, "Content-Type must be application/json"
        return None

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] in ("http", "websocket"):
            rejection = self._rejection(scope)
            if rejection is not None:
                status_code, message = rejection
                logger.warning(f"Rejected request to {scope.get('path')!r}: {message}")
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                else:
                    await error_response(message, status_code)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _security_lists() -> tuple[list[str], list[str]]:
    """Configured allowed hosts and origins, without wildcard entries."""
    security = apply_env_overrides(load_config()).security
    lists = []
    for key, values in (
        ("allowed_hosts", security.allowed_hosts),
        ("allowed_origins", security.allowed_origins),
    ):
        wildcards = [v for v in values if "*" in v]
        if wildcards:
            logger.warning(
                f"Ignoring wildcard entries in security.{key}: {', '.join(wildcards)}. "
                "List each value explicitly."
            )
        lists.append([v.rstrip("/").lower() for v in values if "*" not in v])
    return lists[0], lists[1]


def warn_if_exposed(host: str) -> None:
    """Warn when the server is reachable from other machines."""
    if host.lower() == "localhost":
        return
    try:
        if ipaddress.ip_address(host).is_loopback:
            return
    except ValueError:
        pass
    logger.warning(
        f"Listening on non-loopback address {host!r}. There is no authentication: "
        "anyone who can reach this port can read your browser history."
    )


def _rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    return JSONResponse(
        {"error": "Rate limit exceeded", "detail": str(exc.detail)},
        status_code=429,
    )


class MetricsMiddleware:
    def __init__(self, app: Any):
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = time.time()
        cid = generate_correlation_id()
        _correlation_id.set(cid)

        scope["correlation_id"] = cid
        status_code = 0

        async def send_wrapper(message: Any) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            elif message["type"] == "http.response.body" and not message.get("more_body"):
                latency = time.time() - start
                path = scope.get("path", "")
                operation = _classify_operation(path)
                scope["app"].state.metrics.increment(latency, operation)
                logger.info(
                    "Request completed",
                    extra={
                        "extra_data": {
                            "correlation_id": cid,
                            "method": scope.get("method"),
                            "path": path,
                            "status_code": status_code,
                            "latency_ms": round(latency * 1000, 2),
                            "operation": operation,
                        }
                    },
                )
            await send(message)

        await self.app(scope, receive, send_wrapper)


def create_middleware(default_browser: str = DEFAULT_BROWSER) -> list[Middleware]:
    allowed_hosts, allowed_origins = _security_lists()
    return [
        # Must stay outermost
        Middleware(LocalRequestGuard, allowed_hosts=allowed_hosts, allowed_origins=allowed_origins),
        Middleware(
            CORSMiddleware,
            allow_origins=allowed_origins,
            allow_methods=["*"],
            allow_headers=["*"],
        ),
        Middleware(MetricsMiddleware),
        Middleware(SlowAPIMiddleware),
    ]


@contextlib.asynccontextmanager
async def lifespan(app: Starlette) -> Any:
    logger.info("ChronicleMCP HTTP server starting...")
    yield
    logger.info("ChronicleMCP HTTP server shutting down...")


def create_app(default_browser: str = DEFAULT_BROWSER) -> Starlette:
    application = Starlette(
        routes=routes,
        middleware=create_middleware(default_browser),
        lifespan=lifespan,
    )
    application.state.default_browser = default_browser
    application.state.limiter = limiter
    application.state.metrics = RequestMetrics(default_browser)
    application.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # type: ignore[arg-type]
    return application


app = create_app()


def run_http_server(
    host: str = "127.0.0.1",
    port: int = 8080,
    default_browser_: str = DEFAULT_BROWSER,
) -> None:
    import signal
    import sys

    import uvicorn

    def signal_handler(sig: int, frame: object) -> None:
        logger.info(f"Received signal {sig}, shutting down...")
        sys.exit(0)

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    warn_if_exposed(host)
    application = create_app(default_browser_)

    config = uvicorn.Config(application, host=host, port=port, log_level="info")
    server = uvicorn.Server(config)
    server.run()


def run_mcp_sse_server(host: str = "127.0.0.1", port: int = 8080) -> None:
    """Run the MCP server over SSE, behind the same request guard as the REST API."""
    from chronicle_mcp.protocols.mcp import mcp

    warn_if_exposed(host)
    allowed_hosts, allowed_origins = _security_lists()
    options: dict[str, Any] = {
        "middleware": [
            Middleware(
                LocalRequestGuard, allowed_hosts=allowed_hosts, allowed_origins=allowed_origins
            )
        ]
    }
    # Newer FastMCP has its own Host check, which does not know our configuration
    if "host_origin_protection" in inspect.signature(mcp.run_http_async).parameters:
        options["host_origin_protection"] = False
    mcp.run(transport="sse", host=host, port=port, **options)


if __name__ == "__main__":
    import sys

    host = "127.0.0.1"
    port = 8080

    if len(sys.argv) > 1:
        try:
            port = int(sys.argv[1])
        except ValueError:
            pass

    print(f"Starting ChronicleMCP HTTP server on {host}:{port}")
    run_http_server(host=host, port=port)
