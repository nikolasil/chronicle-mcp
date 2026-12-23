from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from chronicle_mcp.core import HistoryService
from chronicle_mcp.core.validation import validate_bool

from ._shared import (
    error_response,
    get_default_browser,
    handle_service_error,
    read_json_object,
)


async def subscribe_endpoint(request: Request) -> JSONResponse:
    try:
        data = await read_json_object(request, optional=True)
        result = await run_in_threadpool(
            HistoryService.subscribe_history_changes,
            browser=data.get("browser", get_default_browser(request)),
            event_types=data.get("event_types", ["history_added", "history_deleted"]),
            callback=None,
        )
        return JSONResponse(result)
    except Exception as e:
        return handle_service_error(e)


async def unsubscribe_endpoint(request: Request) -> JSONResponse:
    try:
        data = await read_json_object(request, optional=True)
        result = await run_in_threadpool(
            HistoryService.unsubscribe_history_changes,
            subscription_id=data.get("subscription_id", ""),
        )
        if not result["success"]:
            return error_response("Subscription not found", 404)
        return JSONResponse(result)
    except Exception as e:
        return handle_service_error(e)


async def subscription_status_endpoint(request: Request) -> JSONResponse:
    try:
        data = await read_json_object(request, optional=True)
        result = await run_in_threadpool(
            HistoryService.get_subscription_status, subscription_id=data.get("subscription_id")
        )
        if "error" in result:
            return error_response(result["error"], 404)
        return JSONResponse(result)
    except Exception as e:
        return handle_service_error(e)


async def find_duplicates_endpoint(request: Request) -> JSONResponse:
    try:
        data = await read_json_object(request, optional=True)
        result = await run_in_threadpool(
            HistoryService.find_duplicate_entries,
            browser=data.get("browser", get_default_browser(request)),
            similarity_threshold=data.get("similarity_threshold", 0.9),
            limit=data.get("limit", 100),
        )
        return JSONResponse(result)
    except Exception as e:
        return handle_service_error(e)


async def delete_duplicates_endpoint(request: Request) -> JSONResponse:
    try:
        data = await read_json_object(request, optional=True)
        result = await run_in_threadpool(
            HistoryService.delete_duplicates,
            browser=data.get("browser", get_default_browser(request)),
            similarity_threshold=data.get("similarity_threshold", 0.9),
            keep_strategy=data.get("keep_strategy", "most_visits"),
            confirm=validate_bool(data.get("confirm", False), "confirm"),
        )
        return JSONResponse(result)
    except Exception as e:
        return handle_service_error(e)


def get_routes() -> list[Route]:
    return [
        Route("/api/subscribe", subscribe_endpoint, methods=["POST"]),
        Route("/api/unsubscribe", unsubscribe_endpoint, methods=["POST"]),
        Route("/api/subscription-status", subscription_status_endpoint, methods=["POST"]),
        Route("/api/find-duplicates", find_duplicates_endpoint, methods=["POST"]),
        Route("/api/delete-duplicates", delete_duplicates_endpoint, methods=["POST"]),
    ]
