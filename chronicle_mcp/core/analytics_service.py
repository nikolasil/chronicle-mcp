"""Analytics service layer for ChronicleMCP.

This module provides analytics and insights operations for browser history.
It handles productivity analysis, category suggestions, and visualization exports.
"""

import csv
import logging
from datetime import datetime, timedelta, timezone
from io import StringIO
from typing import Any

from chronicle_mcp.core._connection import with_connection
from chronicle_mcp.core.categories import (
    CATEGORY_DESCRIPTIONS,
    CATEGORY_PATTERNS,
    calculate_productivity_score,
    generate_recommendations,
    get_category_breakdown,
)
from chronicle_mcp.core.validation import (
    validate_browser,
    validate_date_range,
    validate_format_type,
    validate_limit,
)
from chronicle_mcp.database import (
    get_browser_stats as db_get_browser_stats,
)
from chronicle_mcp.database import (
    get_category_stats,
    get_hourly_stats_for_period,
    get_uncategorized_urls,
    get_visit_patterns_by_hour,
)
from chronicle_mcp.database.analytics_helpers import (
    get_stats_for_period,
    get_top_domains_for_period,
)
from chronicle_mcp.database.timestamps import parse_date_bounds

logger = logging.getLogger(__name__)

PERIOD_DAYS = {"day": 1, "week": 7, "month": 30}


def _period_start(period: str, default: str) -> datetime:
    """Start of the rolling window for a period name; unknown names use default."""
    days = PERIOD_DAYS.get(str(period).lower(), PERIOD_DAYS[default])
    return datetime.now(timezone.utc) - timedelta(days=days)


def _optional_bounds(
    start_date: str | None, end_date: str | None
) -> tuple[datetime | None, datetime | None]:
    """Validate and parse a date range of which either side may be omitted."""
    # An empty string counts as omitted
    first = None if start_date == "" else start_date
    last = None if end_date == "" else end_date
    if first is None and last is None:
        return None, None

    low = first if first is not None else last
    high = last if last is not None else first
    assert low is not None and high is not None
    start, end = parse_date_bounds(*validate_date_range(low, high))
    return (start if first is not None else None), (end if last is not None else None)


def get_browser_stats(
    browser: str = "chrome",
    format_type: str = "markdown",
) -> dict[str, Any]:
    """Get browser statistics.

    Args:
        browser: Browser to analyze
        format_type: 'markdown' or 'json'

    Returns:
        Dictionary with statistics and formatted message
    """
    from chronicle_mcp.core.formatters import format_browser_stats

    browser_lower = validate_browser(browser)
    format_clean = validate_format_type(format_type)

    stats = with_connection(browser_lower, db_get_browser_stats)

    return {"stats": stats, "message": format_browser_stats(stats, format_clean)}


def compare_time_periods(
    start_date1: str,
    end_date1: str,
    start_date2: str,
    end_date2: str,
    browser: str = "chrome",
) -> dict[str, Any]:
    """Compare browsing statistics between two time periods.

    Visit counts are lifetime visits of pages last visited in a period.

    Args:
        start_date1: Start date of first period (ISO format)
        end_date1: End date of first period (ISO format)
        start_date2: Start date of second period (ISO format)
        end_date2: End date of second period (ISO format)
        browser: Browser to analyze

    Returns:
        Dictionary with comparison data for both periods. The top-level
        category_breakdown covers pages in either period.
    """
    browser_lower = validate_browser(browser)
    bounds1 = parse_date_bounds(*validate_date_range(start_date1, end_date1))
    bounds2 = parse_date_bounds(*validate_date_range(start_date2, end_date2))

    period1_stats = with_connection(
        browser_lower,
        lambda conn: get_hourly_stats_for_period(conn, start_date1, end_date1),
    )

    period2_stats = with_connection(
        browser_lower,
        lambda conn: get_hourly_stats_for_period(conn, start_date2, end_date2),
    )

    category_stats1, category_stats2, category_stats = (
        with_connection(
            browser_lower,
            lambda conn: get_category_stats(conn, CATEGORY_PATTERNS, periods),
        )
        for periods in ([bounds1], [bounds2], [bounds1, bounds2])
    )

    total_delta = period2_stats["total_visits"] - period1_stats["total_visits"]
    unique_delta = period2_stats["unique_urls"] - period1_stats["unique_urls"]

    top_domains_period1 = set(d for d, _ in period1_stats.get("top_domains", []))
    top_domains_period2 = set(d for d, _ in period2_stats.get("top_domains", []))
    domains_gained = list(top_domains_period2 - top_domains_period1)[:5]
    domains_lost = list(top_domains_period1 - top_domains_period2)[:5]

    return {
        "period1": {
            "start": start_date1,
            "end": end_date1,
            "total_visits": period1_stats["total_visits"],
            "unique_urls": period1_stats["unique_urls"],
            "top_domains": period1_stats.get("top_domains", []),
            "category_breakdown": category_stats1,
        },
        "period2": {
            "start": start_date2,
            "end": end_date2,
            "total_visits": period2_stats["total_visits"],
            "unique_urls": period2_stats["unique_urls"],
            "top_domains": period2_stats.get("top_domains", []),
            "category_breakdown": category_stats2,
        },
        "changes": {
            "total_visits_delta": total_delta,
            "unique_urls_delta": unique_delta,
            "top_domains_gained": domains_gained,
            "top_domains_lost": domains_lost,
        },
        "category_breakdown": category_stats,
    }


def analyze_productivity(
    start_date: str | None = None,
    end_date: str | None = None,
    browser: str = "chrome",
) -> dict[str, Any]:
    """Analyze browsing productivity.

    Without dates all history is analyzed. With dates, visit counts are
    lifetime visits of pages last visited in the range.

    Args:
        start_date: Optional start date (ISO format)
        end_date: Optional end date (ISO format); a date covers the whole day
        browser: Browser to analyze

    Returns:
        Dictionary with productivity score, breakdown, and recommendations
    """
    browser_lower = validate_browser(browser)
    start, end = _optional_bounds(start_date, end_date)
    periods = None if start is None and end is None else [(start, end)]

    category_stats = with_connection(
        browser_lower,
        lambda conn: get_category_stats(conn, CATEGORY_PATTERNS, periods),
    )

    breakdown = get_category_breakdown(category_stats)
    score, grade = calculate_productivity_score(category_stats)

    top_domains = with_connection(
        browser_lower, lambda conn: get_top_domains_for_period(conn, 10, start, end)
    )

    recommendations = generate_recommendations(category_stats, top_domains)

    return {
        "productivity_score": score,
        "grade": grade,
        "category_breakdown": breakdown,
        "recommendations": recommendations,
        "browser": browser_lower,
        "period": {
            "start": start_date,
            "end": end_date,
        },
    }


def suggest_categories(
    browser: str = "chrome",
    limit: int = 20,
) -> dict[str, Any]:
    """List the most visited web pages that have no category.

    No category is guessed: suggested_category is always None, leaving the
    choice to the caller.

    Args:
        browser: Browser to analyze
        limit: Maximum number of pages

    Returns:
        Dictionary with uncategorized URLs, most visited first
    """
    browser_lower = validate_browser(browser)
    limit_val = validate_limit(limit, 1, 100)

    uncategorized = with_connection(
        browser_lower,
        lambda conn: get_uncategorized_urls(conn, CATEGORY_PATTERNS, limit_val),
    )

    suggestions = [
        {
            "title": title,
            "url": url,
            "visit_count": visit_count,
            "suggested_category": None,
        }
        for title, url, visit_count in uncategorized
    ]

    return {
        "uncategorized": suggestions,
        "count": len(suggestions),
        "browser": browser_lower,
    }


def export_visualization(
    format_type: str = "chart_json",
    period: str = "month",
    browser: str = "chrome",
) -> dict[str, Any]:
    """Export data formatted for visualization.

    Covers pages last visited in the period, counting their lifetime visits.

    Args:
        format_type: 'chart_json' for Chart.js or 'csv'
        period: 'day', 'week', or 'month' (last 1, 7 or 30 days); other values
            mean 'month'
        browser: Browser to export from

    Returns:
        Dictionary with visualization-ready data
    """
    browser_lower = validate_browser(browser)
    start = _period_start(period, "month")

    category_stats = with_connection(
        browser_lower,
        lambda conn: get_category_stats(conn, CATEGORY_PATTERNS, [(start, None)]),
    )

    breakdown = get_category_breakdown(category_stats)

    visit_patterns = with_connection(
        browser_lower, lambda conn: get_visit_patterns_by_hour(conn, start)
    )

    top_domains = with_connection(
        browser_lower, lambda conn: get_top_domains_for_period(conn, 10, start)
    )

    if format_type == "csv":
        output = StringIO()
        writer = csv.writer(output)
        writer.writerow(["Category", "Count", "Percentage", "Weight"])

        for cat, data in breakdown.items():
            writer.writerow(
                [
                    cat,
                    data.get("count", 0),
                    data.get("percentage", 0),
                    data.get("weight", 0),
                ]
            )

        return {
            "content": output.getvalue(),
            "format": "csv",
            "period": period,
        }

    chart_data = {
        "charts": [
            {
                "type": "doughnut",
                "title": "Time by Category",
                "data": {
                    "labels": list(breakdown.keys()),
                    "datasets": [
                        {
                            "data": [breakdown[c].get("count", 0) for c in breakdown],
                            "backgroundColor": [
                                "#4CAF50",
                                "#2196F3",
                                "#FF9800",
                                "#E91E63",
                                "#9C27B0",
                                "#00BCD4",
                                "#795548",
                            ],
                        }
                    ],
                },
            },
            {
                "type": "bar",
                "title": "Top 10 Domains",
                "data": {
                    "labels": [d for d, _ in top_domains],
                    "datasets": [
                        {
                            "label": "Visits",
                            "data": [c for _, c in top_domains],
                            "backgroundColor": "#2196F3",
                        }
                    ],
                },
            },
            {
                "type": "bar",
                "title": "Activity by Hour",
                "data": {
                    "labels": list(range(24)),
                    "datasets": [
                        {
                            "label": "Visits",
                            "data": [visit_patterns.get(h, 0) for h in range(24)],
                            "backgroundColor": "#4CAF50",
                        }
                    ],
                },
            },
        ],
        "period": period,
        "category_breakdown": breakdown,
    }

    return {
        "charts": chart_data["charts"],
        "period": period,
        "category_breakdown": breakdown,
    }


def generate_insights_report(
    period: str = "week",
    browser: str = "chrome",
    format_type: str = "markdown",
) -> dict[str, Any]:
    """Generate comprehensive browsing insights report.

    Covers pages last visited in the period, counting their lifetime visits.

    Args:
        period: 'day', 'week', or 'month' (last 1, 7 or 30 days); other values
            mean 'week'
        browser: Browser to analyze
        format_type: 'markdown' for text or 'json' for data

    Returns:
        Dictionary with summary markdown and detailed data
    """
    browser_lower = validate_browser(browser)

    start = _period_start(period, "week")

    stats = with_connection(browser_lower, lambda conn: get_stats_for_period(conn, start))
    productivity = analyze_productivity(start_date=start.isoformat(), browser=browser_lower)
    top_domains = with_connection(
        browser_lower, lambda conn: get_top_domains_for_period(conn, 5, start)
    )

    insights_parts = [
        f"# Browsing Insights Report ({period})",
        f"\n**Browser:** {browser_lower}",
        f"\n**Total Visits:** {stats.get('total_visits', 0)}",
        f"\n**Unique URLs:** {stats.get('unique_urls', 0)}",
        "\n## Productivity",
        f"\n**Score:** {productivity['productivity_score']}/100 ({productivity['grade']})",
    ]

    for category, data in productivity.get("category_breakdown", {}).items():
        desc = CATEGORY_DESCRIPTIONS.get(category, category)
        insights_parts.append(
            f"- **{category.title()}** ({desc}): "
            f"{data.get('count', 0)} visits ({data.get('percentage', 0)}%)"
        )

    insights_parts.append("\n## Top Domains")
    for domain, count in top_domains:
        insights_parts.append(f"- {domain}: {count} visits")

    insights_parts.append("\n## Recommendations")
    for rec in productivity.get("recommendations", []):
        insights_parts.append(f"- {rec}")

    summary_markdown = "\n".join(insights_parts)

    if format_type == "json":
        return {
            "summary_markdown": summary_markdown,
            "data": {
                "stats": stats,
                "productivity": productivity,
                "top_domains": top_domains,
            },
        }

    return {
        "summary_markdown": summary_markdown,
        "browser": browser_lower,
        "period": period,
    }
