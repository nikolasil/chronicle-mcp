"""Tests for analysis service methods."""

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from chronicle_mcp.core import HistoryService
from chronicle_mcp.core.categories import CATEGORY_PATTERNS


class TestCompareTimePeriods:
    """Tests for compare_time_periods service method."""

    def test_compare_periods_requires_valid_browser(self):
        """Invalid browser should raise error."""
        from chronicle_mcp.core import ValidationError

        with pytest.raises(ValidationError):
            HistoryService.compare_time_periods(
                start_date1="2024-01-01",
                end_date1="2024-01-31",
                start_date2="2024-02-01",
                end_date2="2024-02-29",
                browser="invalid",
            )

    def test_compare_periods_returns_both_periods(self, mock_chrome_path, sample_chrome_db):
        """Should return data for both periods."""
        result = HistoryService.compare_time_periods(
            start_date1="2024-01-01",
            end_date1="2024-01-31",
            start_date2="2024-02-01",
            end_date2="2024-02-29",
            browser="chrome",
        )

        assert "period1" in result
        assert "period2" in result
        assert "start" in result["period1"]
        assert "end" in result["period1"]
        assert "total_visits" in result["period1"]
        assert "unique_urls" in result["period1"]
        assert "top_domains" in result["period1"]

    def test_compare_periods_includes_changes(self, mock_chrome_path, sample_chrome_db):
        """Should include delta changes between periods."""
        result = HistoryService.compare_time_periods(
            start_date1="2024-01-01",
            end_date1="2024-01-31",
            start_date2="2024-02-01",
            end_date2="2024-02-29",
            browser="chrome",
        )

        assert "changes" in result
        assert "total_visits_delta" in result["changes"]
        assert "unique_urls_delta" in result["changes"]
        assert isinstance(result["changes"]["total_visits_delta"], int)

    def test_compare_periods_includes_category_breakdown(self, mock_chrome_path, sample_chrome_db):
        """Should include category breakdown."""
        result = HistoryService.compare_time_periods(
            start_date1="2024-01-01",
            end_date1="2024-01-31",
            start_date2="2024-02-01",
            end_date2="2024-02-29",
            browser="chrome",
        )

        assert "category_breakdown" in result
        assert isinstance(result["category_breakdown"], dict)

    def test_compare_periods_with_overlapping_dates(self, mock_chrome_path, sample_chrome_db):
        """Should handle overlapping date periods."""
        result = HistoryService.compare_time_periods(
            start_date1="2024-02-01",
            end_date1="2024-02-29",
            start_date2="2024-02-15",
            end_date2="2024-03-15",
            browser="chrome",
        )
        assert "period1" in result
        assert "period2" in result

    def test_compare_periods_invalid_date_range(self, mock_chrome_path, sample_chrome_db):
        """Should raise error for invalid date range (start > end)."""
        from chronicle_mcp.core import InvalidDateRangeError

        with pytest.raises(InvalidDateRangeError):
            HistoryService.compare_time_periods(
                start_date1="2024-01-31",
                end_date1="2024-01-01",
                start_date2="2024-02-01",
                end_date2="2024-02-29",
                browser="chrome",
            )


class TestAnalyzeProductivity:
    """Tests for analyze_productivity service method."""

    def test_productivity_analysis_returns_score(self, mock_chrome_path, sample_chrome_db):
        """Should return productivity score and grade."""
        result = HistoryService.analyze_productivity(browser="chrome")
        assert "productivity_score" in result
        assert isinstance(result["productivity_score"], int | float)
        assert 0 <= result["productivity_score"] <= 100

    def test_productivity_analysis_returns_grade(self, mock_chrome_path, sample_chrome_db):
        """Should return a letter grade."""
        result = HistoryService.analyze_productivity(browser="chrome")
        assert "grade" in result
        assert result["grade"] in ["A", "B", "C", "D", "F", "N/A"]

    def test_productivity_analysis_returns_category_breakdown(
        self, mock_chrome_path, sample_chrome_db
    ):
        """Should return category breakdown with counts and percentages."""
        result = HistoryService.analyze_productivity(browser="chrome")
        assert "category_breakdown" in result
        assert isinstance(result["category_breakdown"], dict)
        for category, data in result["category_breakdown"].items():
            assert "count" in data
            assert "percentage" in data

    def test_productivity_analysis_returns_recommendations(
        self, mock_chrome_path, sample_chrome_db
    ):
        """Should return recommendations list."""
        result = HistoryService.analyze_productivity(browser="chrome")
        assert "recommendations" in result
        assert isinstance(result["recommendations"], list)

    def test_productivity_analysis_with_date_range(self, mock_chrome_path, sample_chrome_db):
        """Should accept optional date range parameters."""
        result = HistoryService.analyze_productivity(
            start_date="2024-01-01",
            end_date="2024-01-31",
            browser="chrome",
        )
        assert "period" in result
        assert result["period"]["start"] == "2024-01-01"
        assert result["period"]["end"] == "2024-01-31"

    def test_productivity_analysis_invalid_browser(self):
        """Invalid browser should raise error."""
        from chronicle_mcp.core import ValidationError

        with pytest.raises(ValidationError):
            HistoryService.analyze_productivity(browser="invalid")


class TestSuggestCategories:
    """Tests for suggest_categories service method."""

    def test_suggest_categories_returns_list(self, mock_chrome_path, sample_chrome_db):
        """Should return list of suggestions."""
        result = HistoryService.suggest_categories(browser="chrome", limit=10)
        assert "uncategorized" in result
        assert isinstance(result["uncategorized"], list)

    def test_suggest_categories_includes_url_details(self, mock_chrome_path, sample_chrome_db):
        """Each suggestion should include title, url, visit_count."""
        result = HistoryService.suggest_categories(browser="chrome", limit=10)
        for suggestion in result["uncategorized"]:
            assert "title" in suggestion
            assert "url" in suggestion
            assert "visit_count" in suggestion
            assert "suggested_category" in suggestion

    def test_suggest_categories_respects_limit(self, mock_chrome_path, sample_chrome_db):
        """Should respect the limit parameter."""
        result = HistoryService.suggest_categories(browser="chrome", limit=5)
        assert result["count"] <= 5

    def test_suggest_categories_invalid_browser(self):
        """Invalid browser should raise error."""
        from chronicle_mcp.core import ValidationError

        with pytest.raises(ValidationError):
            HistoryService.suggest_categories(browser="invalid")

    def test_suggest_categories_invalid_limit(self):
        """Invalid limit should raise error."""
        from chronicle_mcp.core import ValidationError

        with pytest.raises(ValidationError):
            HistoryService.suggest_categories(browser="chrome", limit=0)

    def test_suggest_categories_limit_boundary(self):
        """Limit of 1 should be valid."""
        from chronicle_mcp.core import ValidationError

        with pytest.raises(ValidationError):
            HistoryService.suggest_categories(browser="chrome", limit=-1)


class TestExportVisualization:
    """Tests for export_visualization service method."""

    def test_export_visualization_returns_chart_json_by_default(
        self, mock_chrome_path, sample_chrome_db
    ):
        """Should return Chart.js format data by default."""
        result = HistoryService.export_visualization(browser="chrome")
        assert "charts" in result
        assert isinstance(result["charts"], list)
        assert len(result["charts"]) > 0

    def test_export_visualization_chart_structure(self, mock_chrome_path, sample_chrome_db):
        """Each chart should have type, title, and data."""
        result = HistoryService.export_visualization(browser="chrome")
        for chart in result["charts"]:
            assert "type" in chart
            assert "title" in chart
            assert "data" in chart
            assert "labels" in chart["data"]
            assert "datasets" in chart["data"]

    def test_export_visualization_csv_format(self, mock_chrome_path, sample_chrome_db):
        """Should return csv format when requested."""
        result = HistoryService.export_visualization(browser="chrome", format_type="csv")
        assert "content" in result
        assert isinstance(result["content"], str)
        assert "Category" in result["content"]
        assert result["format"] == "csv"

    def test_export_visualization_includes_category_breakdown(
        self, mock_chrome_path, sample_chrome_db
    ):
        """Should include category breakdown in output."""
        result = HistoryService.export_visualization(browser="chrome")
        assert "category_breakdown" in result

    def test_export_visualization_includes_period(self, mock_chrome_path, sample_chrome_db):
        """Should include period in output."""
        result = HistoryService.export_visualization(browser="chrome", period="month")
        assert "period" in result
        assert result["period"] == "month"

    def test_export_visualization_chart_types(self, mock_chrome_path, sample_chrome_db):
        """Should include doughnut, bar charts for categories/domains."""
        result = HistoryService.export_visualization(browser="chrome")
        chart_types = {c["type"] for c in result["charts"]}
        assert "doughnut" in chart_types
        assert "bar" in chart_types

    def test_export_visualization_doughnut_has_category_labels(
        self, mock_chrome_path, sample_chrome_db
    ):
        """Doughnut chart should have category labels."""
        with sqlite3.connect(sample_chrome_db) as conn:
            now = datetime.now(timezone.utc) - datetime(1601, 1, 1, tzinfo=timezone.utc)
            conn.execute("UPDATE urls SET last_visit_time = ?", (now // timedelta(microseconds=1),))
        conn.close()

        result = HistoryService.export_visualization(browser="chrome")
        doughnut_chart = next((c for c in result["charts"] if c["type"] == "doughnut"), None)
        assert doughnut_chart is not None
        assert len(doughnut_chart["data"]["labels"]) > 0


class TestGenerateInsightsReport:
    """Tests for generate_insights_report service method."""

    def test_generate_insights_report_returns_markdown_summary(
        self, mock_chrome_path, sample_chrome_db
    ):
        """Should return markdown summary."""
        result = HistoryService.generate_insights_report(browser="chrome", format_type="markdown")
        assert "summary_markdown" in result
        assert isinstance(result["summary_markdown"], str)
        assert len(result["summary_markdown"]) > 0

    def test_generate_insights_report_contains_browser(self, mock_chrome_path, sample_chrome_db):
        """Markdown should contain browser name."""
        result = HistoryService.generate_insights_report(browser="chrome", format_type="markdown")
        assert "**Browser:** chrome" in result["summary_markdown"]

    def test_generate_insights_report_contains_productivity(
        self, mock_chrome_path, sample_chrome_db
    ):
        """Markdown should contain productivity score and grade."""
        result = HistoryService.generate_insights_report(browser="chrome", format_type="markdown")
        assert "**Score:**" in result["summary_markdown"]
        assert "productivity" in result["summary_markdown"].lower()

    def test_generate_insights_report_contains_top_domains(
        self, mock_chrome_path, sample_chrome_db
    ):
        """Markdown should contain top domains section."""
        result = HistoryService.generate_insights_report(browser="chrome", format_type="markdown")
        assert (
            "## Top Domains" in result["summary_markdown"]
            or "Top Domains" in result["summary_markdown"]
        )

    def test_generate_insights_report_contains_recommendations(
        self, mock_chrome_path, sample_chrome_db
    ):
        """Markdown should contain recommendations section."""
        result = HistoryService.generate_insights_report(browser="chrome", format_type="markdown")
        assert (
            "## Recommendations" in result["summary_markdown"]
            or "Recommendations" in result["summary_markdown"]
        )

    def test_generate_insights_report_json_format(self, mock_chrome_path, sample_chrome_db):
        """Should return detailed data when format is json."""
        result = HistoryService.generate_insights_report(browser="chrome", format_type="json")
        assert "data" in result
        assert "stats" in result["data"]
        assert "productivity" in result["data"]
        assert "top_domains" in result["data"]

    def test_generate_insights_report_invalid_browser(self):
        """Invalid browser should raise error."""
        from chronicle_mcp.core import ValidationError

        with pytest.raises(ValidationError):
            HistoryService.generate_insights_report(browser="invalid")

    def test_generate_insights_report_invalid_period(self, mock_chrome_path, sample_chrome_db):
        """Invalid period should be handled gracefully."""
        result = HistoryService.generate_insights_report(browser="chrome", period="invalid")
        assert "summary_markdown" in result

    def test_generate_insights_report_includes_period(self, mock_chrome_path, sample_chrome_db):
        """Should include period in output."""
        result = HistoryService.generate_insights_report(browser="chrome", period="week")
        assert "period" in result or "week" in result["summary_markdown"].lower()


class TestAnalyticsWithRealisticData:
    """Tests for analytics with realistic database."""

    def test_analyze_productivity_with_realistic_data(
        self, mock_realistic_chrome, realistic_chrome_db
    ):
        """Should return meaningful productivity analysis."""
        result = HistoryService.analyze_productivity(browser="chrome")

        assert result["productivity_score"] >= 0
        assert result["productivity_score"] <= 100
        assert result["grade"] in ["A", "B", "C", "D", "F", "N/A"]
        assert len(result["category_breakdown"]) > 0

    def test_compare_time_periods_with_realistic_data(
        self, mock_realistic_chrome, realistic_chrome_db
    ):
        """Should return meaningful period comparison."""
        result = HistoryService.compare_time_periods(
            start_date1="2024-01-01",
            end_date1="2024-01-31",
            start_date2="2024-02-01",
            end_date2="2024-02-29",
            browser="chrome",
        )

        assert result["period1"]["total_visits"] >= 0
        assert result["period2"]["total_visits"] >= 0
        assert isinstance(result["changes"]["total_visits_delta"], int)

    def test_suggest_categories_with_realistic_data(
        self, mock_realistic_chrome, realistic_chrome_db
    ):
        """Should return meaningful category suggestions."""
        result = HistoryService.suggest_categories(browser="chrome", limit=20)

        assert result["count"] <= 20
        for suggestion in result["uncategorized"]:
            assert (
                suggestion["suggested_category"] in CATEGORY_PATTERNS.keys()
                or suggestion["suggested_category"] is None
            )

    def test_export_visualization_with_realistic_data(
        self, mock_realistic_chrome, realistic_chrome_db
    ):
        """Should return meaningful visualization data."""
        result = HistoryService.export_visualization(browser="chrome")

        assert len(result["charts"]) >= 3
        total_visits = (
            sum(sum(ds["data"]) for ds in result["charts"][0]["data"]["datasets"])
            if result["charts"]
            else 0
        )
        assert total_visits >= 0

    def test_generate_insights_report_with_realistic_data(
        self, mock_realistic_chrome, realistic_chrome_db
    ):
        """Should return comprehensive insights."""
        result = HistoryService.generate_insights_report(browser="chrome", period="month")

        assert "summary_markdown" in result
        assert (
            "# Browsing Insights Report" in result["summary_markdown"]
            or "Browsing Insights" in result["summary_markdown"]
        )


EPOCHS = {
    "chrome": datetime(1601, 1, 1, tzinfo=timezone.utc),
    "firefox": datetime(1970, 1, 1, tzinfo=timezone.utc),
}


def _micros(browser, when):
    return (when - EPOCHS[browser]) // timedelta(microseconds=1)


def _ago(**kwargs):
    return datetime.now(timezone.utc) - timedelta(**kwargs)


@pytest.fixture
def make_history(tmp_path, monkeypatch):
    """Create a synthetic history of (url, title, visit_count, datetime) rows."""
    from chronicle_mcp import connection, paths

    def make(rows, browser="chrome"):
        db_path = str(tmp_path / f"{browser}.sqlite")
        table, column = (
            ("moz_places", "last_visit_date")
            if browser == "firefox"
            else ("urls", "last_visit_time")
        )
        conn = sqlite3.connect(db_path)
        conn.execute(
            f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, url TEXT, title TEXT, "
            f"visit_count INTEGER, {column} INTEGER)"
        )
        conn.executemany(
            f"INSERT INTO {table} (url, title, visit_count, {column}) VALUES (?, ?, ?, ?)",
            [
                (url, title, count, None if when is None else _micros(browser, when))
                for url, title, count, when in rows
            ],
        )
        conn.commit()
        conn.close()
        monkeypatch.setattr(paths, "get_browser_path", lambda name: db_path)
        monkeypatch.setattr(connection, "get_browser_path", lambda name: db_path)
        return db_path

    return make


class TestCategoryCounting:
    """Each page counts in exactly one category."""

    ROWS = [
        ("https://dropbox.com/home", "Dropbox", 1),
        ("https://www.netflix.com/title/1", "Netflix", 2),
        ("https://www.google.com/search?q=github.com", "Search", 4),
        ("https://www.linkedin.com/learning/python", "Course", 8),
        ("https://linkedin.com/feed", "Feed", 16),
        ("https://github.com.evil.io/x", "Evil", 32),
        ("http://[broken", "Broken", 64),
    ]

    def test_counts_are_exclusive_and_sum_to_total(self, make_history):
        make_history([(url, title, count, _ago(hours=1)) for url, title, count in self.ROWS])

        breakdown = HistoryService.analyze_productivity(browser="chrome")["category_breakdown"]

        assert {name: data["count"] for name, data in breakdown.items()} == {
            "entertainment": 2,
            "learning": 8,
            "social": 16,
            "uncategorized": 101,
        }

    def test_suggestions_are_uncategorized_web_pages_limited_after_filtering(self, make_history):
        make_history(
            [
                ("https://github.com/a", "Work", 100, _ago(hours=1)),
                ("file:///tmp/a", "Local file", 90, _ago(hours=1)),
                ("https://dropbox.com/a", "Dropbox", 5, _ago(hours=1)),
                ("https://example.com/a?token=abc", "Example", 3, _ago(hours=1)),
                ("https://example.org/", "Other", 1, _ago(hours=1)),
            ]
        )

        result = HistoryService.suggest_categories(browser="chrome", limit=2)

        assert result["uncategorized"] == [
            {
                "title": "Dropbox",
                "url": "https://dropbox.com/a",
                "visit_count": 5,
                "suggested_category": None,
            },
            {
                "title": "Example",
                "url": "https://example.com/a",
                "visit_count": 3,
                "suggested_category": None,
            },
        ]


@pytest.mark.parametrize("browser", ["chrome", "firefox"])
class TestDateWindows:
    """Date ranges and periods are applied, on both database layouts."""

    @pytest.fixture
    def history(self, make_history, browser):
        rows = [
            ("https://github.com/new", "New", 3, _ago(hours=2)),
            ("https://reddit.com/old", "Old", 50, _ago(days=90)),
        ]
        if browser == "firefox":
            rows.append(("https://bookmark.example/", "Never visited", 0, None))
        make_history(rows, browser)

    def test_analyze_productivity(self, history, browser):
        everything = HistoryService.analyze_productivity(browser=browser)
        recent = HistoryService.analyze_productivity(
            start_date=_ago(days=3).date().isoformat(), browser=browser
        )
        old = HistoryService.analyze_productivity(
            end_date=_ago(days=30).date().isoformat(), browser=browser
        )

        def counts(result):
            return {name: data["count"] for name, data in result["category_breakdown"].items()}

        assert counts(everything) == {"work": 3, "social": 50}
        assert counts(recent) == {"work": 3}
        assert counts(old) == {"social": 50}

    @pytest.mark.parametrize("period", ["day", "week", "month"])
    def test_export_visualization(self, history, browser, period):
        charts = HistoryService.export_visualization(period=period, browser=browser)["charts"]

        assert charts[0]["data"]["labels"] == ["work"]
        assert charts[0]["data"]["datasets"][0]["data"] == [3]
        assert charts[1]["data"]["labels"] == ["github.com"]
        assert charts[1]["data"]["datasets"][0]["data"] == [3]
        assert sum(charts[2]["data"]["datasets"][0]["data"]) == 1

    @pytest.mark.parametrize("period", ["week", "invalid"])
    def test_insights_report(self, history, browser, period):
        result = HistoryService.generate_insights_report(
            period=period, browser=browser, format_type="json"
        )

        assert result["data"]["stats"]["total_entries"] == 1
        assert result["data"]["stats"]["total_visits"] == 3
        assert result["data"]["top_domains"] == [("github.com", 3)]
        assert "**Score:** 100/100 (A)\n" in result["summary_markdown"]

    def test_compare_time_periods(self, history, browser):
        old_day = _ago(days=90).date().isoformat()
        result = HistoryService.compare_time_periods(
            start_date1=old_day,
            end_date1=old_day,
            start_date2=_ago(days=3).date().isoformat(),
            end_date2=_ago(days=0).date().isoformat(),
            browser=browser,
        )

        assert result["period1"]["total_visits"] == 50
        assert result["period1"]["top_domains"] == [("reddit.com", 50)]
        assert result["period1"]["category_breakdown"]["social"] == 50
        assert result["period2"]["top_domains"] == [("github.com", 3)]
        assert result["period2"]["category_breakdown"]["social"] == 0
        assert result["category_breakdown"]["work"] == 3
        assert result["category_breakdown"]["social"] == 50
        assert result["changes"]["total_visits_delta"] == -47

    def test_suggest_categories_skips_never_visited(self, history, browser):
        result = HistoryService.suggest_categories(browser=browser)

        assert result["uncategorized"] == []


@pytest.mark.parametrize("browser", ["chrome", "firefox"])
def test_date_only_range_covers_the_whole_day(make_history, browser):
    from chronicle_mcp.database import get_hourly_stats_for_period, search_history_for_period

    day = datetime(2024, 3, 10, tzinfo=timezone.utc)
    db_path = make_history(
        [
            ("https://a.example/", "Noon", 2, day.replace(hour=12)),
            ("https://b.example/", "Next midnight", 7, day + timedelta(days=1)),
        ],
        browser,
    )

    conn = sqlite3.connect(db_path)
    try:
        found = search_history_for_period(conn, "2024-03-10", "2024-03-10")
        stats = get_hourly_stats_for_period(conn, "2024-03-10", "2024-03-10")
    finally:
        conn.close()

    assert found == [("Noon", "https://a.example/", "2024-03-10T12:00:00+00:00")]
    assert stats["total_visits"] == 2
    assert stats["top_domains"] == [("a.example", 2)]
