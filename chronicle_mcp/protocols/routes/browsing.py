from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from chronicle_mcp.core import HistoryService
from chronicle_mcp.core.validation import validate_browser, validate_limit

from ._shared import (
    get_default_browser,
    get_format,
    handle_service_error,
    read_json_object,
    validate_request_data,
)


async def list_browsers_endpoint(request: Request) -> JSONResponse:
    try:
        result = await run_in_threadpool(HistoryService.list_available_browsers)
        return JSONResponse({"browsers": result["browsers"], "profiles": result["profiles"]})
    except Exception as e:
        return handle_service_error(e)


async def list_bookmarks_endpoint(request: Request) -> JSONResponse:
    try:
        result = await run_in_threadpool(HistoryService.list_available_bookmarks)
        return JSONResponse({"browsers": result["browsers"]})
    except Exception as e:
        return handle_service_error(e)


async def list_downloads_endpoint(request: Request) -> JSONResponse:
    try:
        result = await run_in_threadpool(HistoryService.list_available_downloads)
        return JSONResponse({"browsers": result["browsers"]})
    except Exception as e:
        return handle_service_error(e)


async def bookmarks_endpoint(request: Request) -> JSONResponse:
    try:
        data = await read_json_object(request, optional=True)
        validated, err = validate_request_data(
            data,
            [
                ("query", lambda v, **k: v, {}),
                ("limit", validate_limit, {"min_val": 1, "max_val": 100, "field_name": "limit"}),
                ("browser", validate_browser, {}),
            ],
        )
        if err:
            return err

        result = await run_in_threadpool(
            HistoryService.get_bookmarks,
            query=validated.get("query", data.get("query")),
            limit=validated.get("limit", data.get("limit", 50)),
            browser=validated.get("browser", data.get("browser", get_default_browser(request))),
            format_type=get_format(data),
        )

        if get_format(data) == "json":
            return JSONResponse(
                {
                    "bookmarks": [{"title": title, "url": url} for title, url in result["results"]],
                    "count": result["count"],
                    "browser": result["browser"],
                }
            )
        return JSONResponse({"results": result["message"]})
    except Exception as e:
        return handle_service_error(e)


async def downloads_endpoint(request: Request) -> JSONResponse:
    try:
        data = await read_json_object(request, optional=True)
        validated, err = validate_request_data(
            data,
            [
                ("query", lambda v, **k: v, {}),
                ("limit", validate_limit, {"min_val": 1, "max_val": 100, "field_name": "limit"}),
                ("browser", validate_browser, {}),
            ],
        )
        if err:
            return err

        result = await run_in_threadpool(
            HistoryService.get_downloads,
            query=validated.get("query", data.get("query")),
            limit=validated.get("limit", data.get("limit", 50)),
            browser=validated.get("browser", data.get("browser", get_default_browser(request))),
            format_type=get_format(data),
        )

        if get_format(data) == "json":
            return JSONResponse(
                {
                    "downloads": [
                        {"filename": fn, "url": url, "timestamp": ts}
                        for fn, url, ts in result["results"]
                    ],
                    "count": result["count"],
                    "browser": result["browser"],
                }
            )
        return JSONResponse({"results": result["message"]})
    except Exception as e:
        return handle_service_error(e)


def get_routes() -> list[Route]:
    return [
        Route("/api/browsers", list_browsers_endpoint),
        Route("/api/bookmarks", list_bookmarks_endpoint),
        Route("/api/bookmarks/query", bookmarks_endpoint, methods=["POST"]),
        Route("/api/downloads", list_downloads_endpoint),
        Route("/api/downloads/query", downloads_endpoint, methods=["POST"]),
    ]
