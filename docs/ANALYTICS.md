# Analytics Guide

ChronicleMCP provides advanced analytics features for understanding browsing patterns, productivity, and generating insights reports.

## Table of Contents

1. [Productivity Analysis](#productivity-analysis)
2. [Time Period Comparison](#time-period-comparison)
3. [Category Suggestions](#category-suggestions)
4. [Visualization Export](#visualization-export)
5. [Insights Report](#insights-report)
6. [Duplicate Detection](#duplicate-detection)

---

## Date Ranges and Visit Counts

Numbers for a period count the visits made in it, taken from the browser's visit log. As in the
browsers' own counts, reloads and embedded frames are left out.

Browsers keep that log for a limited time, about 90 days in Chrome, so older periods show few or no
visits. Numbers without dates use each page's **lifetime** visit count instead.

- `day`, `week` and `month` are the last 1, 7 and 30 days.
- A date without a time (`2024-01-31`) as an end date covers that whole day.
- Values without a timezone are in the local time of the computer running ChronicleMCP. In Docker
  that is UTC unless the `TZ` variable is set.
- Timestamps in results are UTC, marked with `+00:00`.
- On Firefox, pages that were never visited (such as bookmarks) are ignored.

---

## Productivity Analysis

Analyze your browsing productivity with a calculated score and category breakdown.

```python
def analyze_productivity(
    start_date: str | None = None,
    end_date: str | None = None,
    browser: str = "chrome",
) -> dict[str, Any]
```

Without dates, all history is analyzed. Either date may be given on its own.

**Example:**

```python
result = HistoryService.analyze_productivity(browser="chrome")
# Returns: {
#     "productivity_score": 72,
#     "grade": "C",
#     "category_breakdown": {...},
#     "recommendations": [...],
#     "browser": "chrome",
#     "period": {"start": None, "end": None}
# }
```

### Productivity Grades

| Score | Grade |
|-------|-------|
| 90-100 | A |
| 80-89 | B |
| 70-79 | C |
| 60-69 | D |
| 0-59 | F |

The grade is `N/A` when there are no visits.

### Categories

| Category | Examples | Weight |
|----------|----------|--------|
| `work` | github.com, stackoverflow.com, slack.com | 1.0 |
| `learning` | docs.python.org, coursera.org, linkedin.com/learning | 0.8 |
| `health` | nih.gov, strava.com | 0.7 |
| `news` | bbc.com, news.ycombinator.com | 0.0 |
| `shopping` | amazon.com, ebay.com | -0.2 |
| `entertainment` | youtube.com, netflix.com, imdb.com | -0.3 |
| `social` | reddit.com, x.com, linkedin.com | -0.5 |
| `uncategorized` | Everything else | 0.0 |

A pattern matches `http`/`https` URLs on that host or its subdomains
(`x.com` matches `www.x.com`, not `dropbox.com`). A pattern with a path also
requires that path or one below it. The longest matching pattern wins, and each
page counts in exactly one category.

---

## Time Period Comparison

Compare browsing statistics between two time periods.

```python
def compare_time_periods(
    start_date1: str,
    end_date1: str,
    start_date2: str,
    end_date2: str,
    browser: str = "chrome",
) -> dict[str, Any]
```

**Example:**

```python
result = HistoryService.compare_time_periods(
    start_date1="2024-01-01",
    end_date1="2024-01-31",
    start_date2="2024-02-01",
    end_date2="2024-02-29",
    browser="chrome"
)
```

**Returns:**

```python
{
    "period1": {
        "start": "2024-01-01",
        "end": "2024-01-31",
        "total_visits": 1500,
        "unique_urls": 400,
        "top_domains": [["github.com", 200], ...],
        "category_breakdown": {"work": 900, "uncategorized": 600, ...}
    },
    "period2": {
        "start": "2024-02-01",
        "end": "2024-02-29",
        "total_visits": 1800,
        "unique_urls": 450,
        "top_domains": [["github.com", 250], ...],
        "category_breakdown": {"work": 1100, "uncategorized": 700, ...}
    },
    "changes": {
        "total_visits_delta": 300,
        "unique_urls_delta": 50,
        "top_domains_gained": ["newsite.com"],
        "top_domains_lost": ["oldsite.com"]
    },
    "category_breakdown": {...}  # visits in either period
}
```

`top_domains` counts visits, not URLs.

---

## Category Suggestions

List the most visited web pages that have no category, so they can be
categorized. No category is guessed: `suggested_category` is always `None`.

```python
def suggest_categories(
    browser: str = "chrome",
    limit: int = 20,
) -> dict[str, Any]
```

**Example:**

```python
result = HistoryService.suggest_categories(browser="chrome", limit=20)
# Returns: {
#     "uncategorized": [
#         {
#             "title": "Example Page",
#             "url": "https://example.com/page",
#             "visit_count": 15,
#             "suggested_category": None
#         }
#     ],
#     "count": 1,
#     "browser": "chrome"
# }
```

---

## Visualization Export

Export browsing data formatted for Chart.js visualization.

```python
def export_visualization(
    format_type: str = "chart_json",
    period: str = "month",
    browser: str = "chrome",
) -> dict[str, Any]
```

**Parameters:**

| Parameter | Values | Description |
|-----------|--------|-------------|
| `format_type` | `chart_json`, `csv` | Output format |
| `period` | `day`, `week`, `month` | Time period (other values mean `month`) |
| `browser` | Browser name | Browser to analyze |

**Example:**

```python
result = HistoryService.export_visualization(
    format_type="chart_json",
    period="month",
    browser="chrome"
)
# Returns Chart.js compatible data:
# {
#     "charts": [
#         {
#             "type": "doughnut",
#             "title": "Time by Category",
#             "data": {
#                 "labels": ["work", "social", ...],
#                 "datasets": [{
#                     "data": [45, 20, ...],
#                     "backgroundColor": ["#4CAF50", "#2196F3", ...]
#                 }]
#             }
#         },
#         {
#             "type": "bar",
#             "title": "Top 10 Domains",
#             "data": {...}
#         },
#         {
#             "type": "bar",
#             "title": "Activity by Hour",
#             "data": {...}
#         }
#     ],
#     "period": "month",
#     "category_breakdown": {...}
# }
```

### CSV Export

```python
result = HistoryService.export_visualization(
    format_type="csv",
    period="week",
    browser="firefox"
)
# Returns: {
#     "content": "Category,Count,Percentage,Weight\nwork,150,45.0,1.0\n...",
#     "format": "csv",
#     "period": "week"
# }
```

---

## Insights Report

Generate a comprehensive browsing insights report.

```python
def generate_insights_report(
    period: str = "week",
    browser: str = "chrome",
    format_type: str = "markdown",
) -> dict[str, Any]
```

**Parameters:**

| Parameter | Values | Description |
|-----------|--------|-------------|
| `period` | `day`, `week`, `month` | Time period (other values mean `week`) |
| `browser` | Browser name | Browser to analyze |
| `format_type` | `markdown`, `json` | Output format |

**Example:**

```python
result = HistoryService.generate_insights_report(
    period="week",
    browser="chrome",
    format_type="markdown"
)
# Returns:
# {
#     "summary_markdown": "# Browsing Insights Report (week)\n\n**Browser:** chrome\n...",
#     "browser": "chrome",
#     "period": "week"
# }
```

### Markdown Report Format

```markdown
# Browsing Insights Report (week)

**Browser:** chrome

**Total Visits:** 1500

**Unique URLs:** 400

## Productivity

**Score:** 72/100 (C)

- **Work** (Software development, documentation, project management): 450 visits (30.0%)
- **Social** (Social media platforms and networking): 300 visits (20.0%)
...

## Top Domains
- github.com: 200 visits
- stackoverflow.com: 150 visits
...

## Recommendations
- Consider limiting time on social media
- Great focus on work-related sites! Keep up the productive browsing
```

---

## Duplicate Detection

Find duplicate history entries based on URL similarity.

```python
def find_duplicate_entries(
    browser: str,
    similarity_threshold: float = 0.9,
    limit: int = 100,
) -> dict[str, Any]
```

**Parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `browser` | String | Required | Browser to analyze |
| `similarity_threshold` | Float | 0.9 | URL similarity threshold (0.0-1.0) |
| `limit` | Integer | 100 | Maximum groups to return |

**Example:**

```python
result = HistoryService.find_duplicate_entries(
    browser="chrome",
    similarity_threshold=0.9,
    limit=50
)
# Returns:
# {
#     "browser": "chrome",
#     "similarity_threshold": 0.9,
#     "duplicate_groups": [
#         {
#             "url": "https://example.com/page",
#             "title": "Example Page",
#             "visit_count": 10,
#             "similar_to": [
#                 {
#                     "url": "https://example.com/page/",
#                     "title": "Example Page",
#                     "visit_count": 5,
#                     "similarity": 0.96
#                 }
#             ]
#         }
#     ],
#     "total_duplicates": 5,
#     "total_entries_analyzed": 500
# }
```

### Deleting Duplicates

Deletion is not supported in this release: ChronicleMCP reads a temporary copy
of the history database, so nothing can be removed from the browser.
`delete_duplicates(confirm=False)` returns a preview. `confirm=True` raises an
unsupported operation error. To remove history, use the browser's own
"clear browsing data".

```python
def delete_duplicates(
    browser: str,
    similarity_threshold: float = 0.9,
    keep_strategy: str = "most_visits",
    confirm: bool = False,
) -> dict[str, Any]
```

**Example:**

```python
result = HistoryService.delete_duplicates(browser="chrome", confirm=False)
# Returns a preview
```

---

## MCP Tools

These features are available as MCP tools:

| Tool | Description |
|------|-------------|
| `analyze_productivity` | Get productivity score and recommendations |
| `compare_time_periods` | Compare browsing between two date ranges |
| `suggest_categories` | List pages that have no category |
| `export_visualization` | Export Chart.js compatible data |
| `generate_insights_report` | Create comprehensive browsing report |
| `find_duplicate_history` | Find potential duplicate URLs |
| `delete_duplicate_history` | Preview duplicate removal (deletion is not supported) |

---

## See Also

- [Advanced Search](ADVANCED_SEARCH.md)
- [Architecture](ARCHITECTURE.md)
- [CLI Reference](CLI.md)
