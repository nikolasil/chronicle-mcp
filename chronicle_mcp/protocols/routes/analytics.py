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


async def compare_periods_endpoint(request: Request) -> JSONResponse:
    try:
        data = await read_json_object(request, optional=True)
        validated, err = validate_request_data(
            data,
            [
                ("browser", validate_browser, {}),
            ],
        )
        if err:
            return err

        result = await run_in_threadpool(
            HistoryService.compare_time_periods,
            start_date1=data.get("start_date1", ""),
            end_date1=data.get("end_date1", ""),
            start_date2=data.get("start_date2", ""),
            end_date2=data.get("end_date2", ""),
            browser=validated.get("browser", data.get("browser", get_default_browser(request))),
        )
        return JSONResponse(result)
    except Exception as e:
        return handle_service_error(e)


async def productivity_endpoint(request: Request) -> JSONResponse:
    try:
        data = await read_json_object(request, optional=True)
        validated, err = validate_request_data(
            data,
            [
                ("browser", validate_browser, {}),
            ],
        )
        if err:
            return err

        result = await run_in_threadpool(
            HistoryService.analyze_productivity,
            start_date=data.get("start_date"),
            end_date=data.get("end_date"),
            browser=validated.get("browser", data.get("browser", get_default_browser(request))),
        )
        return JSONResponse(result)
    except Exception as e:
        return handle_service_error(e)


async def suggest_categories_endpoint(request: Request) -> JSONResponse:
    try:
        data = await read_json_object(request, optional=True)
        validated, err = validate_request_data(
            data,
            [
                ("browser", validate_browser, {}),
                ("limit", validate_limit, {"min_val": 1, "max_val": 50, "field_name": "limit"}),
            ],
        )
        if err:
            return err

        result = await run_in_threadpool(
            HistoryService.suggest_categories,
            browser=validated.get("browser", data.get("browser", get_default_browser(request))),
            limit=validated.get("limit", data.get("limit", 20)),
        )
        return JSONResponse(result)
    except Exception as e:
        return handle_service_error(e)


async def visualization_endpoint(request: Request) -> JSONResponse:
    try:
        data = await read_json_object(request, optional=True)
        validated, err = validate_request_data(
            data,
            [
                ("browser", validate_browser, {}),
            ],
        )
        if err:
            return err

        result = await run_in_threadpool(
            HistoryService.export_visualization,
            format_type=data.get("format_type", "chart_json"),
            period=data.get("period", "month"),
            browser=validated.get("browser", data.get("browser", get_default_browser(request))),
        )
        return JSONResponse(result)
    except Exception as e:
        return handle_service_error(e)


async def insights_endpoint(request: Request) -> JSONResponse:
    try:
        data = await read_json_object(request, optional=True)
        validated, err = validate_request_data(
            data,
            [
                ("browser", validate_browser, {}),
            ],
        )
        if err:
            return err

        result = await run_in_threadpool(
            HistoryService.generate_insights_report,
            period=data.get("period", "week"),
            browser=validated.get("browser", data.get("browser", get_default_browser(request))),
            format_type=get_format(data),
        )
        if get_format(data) == "json":
            return JSONResponse(result)
        return JSONResponse({"report": result["summary_markdown"]})
    except Exception as e:
        return handle_service_error(e)


def get_routes() -> list[Route]:
    return [
        Route("/api/compare-periods", compare_periods_endpoint, methods=["POST"]),
        Route("/api/productivity", productivity_endpoint, methods=["POST"]),
        Route("/api/suggest-categories", suggest_categories_endpoint, methods=["POST"]),
        Route("/api/visualization", visualization_endpoint, methods=["POST"]),
        Route("/api/insights", insights_endpoint, methods=["POST"]),
    ]
