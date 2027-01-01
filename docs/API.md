# ChronicleMCP HTTP API Reference

This document is the reference for the ChronicleMCP HTTP API, started with `chronicle-mcp http`.
`chronicle-mcp mcp --sse` is a different server: it speaks the MCP protocol at `/sse`, not this API.

## Base URL

```
http://localhost:8080
```

## Access and Security

**There is no authentication.** Anyone who can reach the port can read your browser history, so keep
the default `127.0.0.1` binding.

| Check | Rejection |
|-------|-----------|
| The `Host` header must be `localhost`, an IP address or a name in `allowed_hosts` | 421 |
| An `Origin` header must be the server's own origin or one in `allowed_origins` | 403 |
| A `POST` with a body must send `Content-Type: application/json` | 415 |

Set the lists in the config file or with `CHRONICLE_ALLOWED_HOSTS` and `CHRONICLE_ALLOWED_ORIGINS`
(comma separated). Wildcards are ignored. Docker and Kubernetes service names must be listed.

```toml
[security]
allowed_hosts = ["chronicle.internal"]
allowed_origins = ["http://localhost:3000"]
```

## Rate Limiting

Limits apply per client IP address. Exceeding one returns 429.

| Endpoints | Limit |
|-----------|-------|
| `/api/search`, `/api/recent`, `/api/count` | 30 per minute |
| `/api/delete` | 10 per minute |
| `/health`, `/ready`, `/metrics`, `/metrics/prometheus` | none |
| everything else | 100 per minute |

## Common Parameters

- `browser`: `chrome`, `edge`, `firefox`, `brave`, `vivaldi`, `opera` or `safari` (not reliable).
  Defaults to the server's `--browser` (chrome).
- `format`: `markdown` (default) or `json`; `format_type` is accepted as an alias.
  `/api/export` uses only `format_type`.

With `markdown`, search-like endpoints return `{"results": "<markdown text>"}`. The response examples
below show `json`.

Sensitive query and fragment parameters are removed from returned URLs.

---

## System Endpoints

| Method | Path | Response |
|--------|------|----------|
| GET | `/health` | `{"status": "healthy", "service": "chronicle-mcp", "version": "1.6.2", "timestamp": "..."}` |
| GET | `/ready` | `status` (`ready`, or `degraded` without browsers), `service`, `browsers`, `timestamp` |
| GET | `/metrics` | `uptime_seconds`, `requests_total`, `requests_per_second`, `average_latency_seconds`, `browsers_available` |
| GET | `/metrics/prometheus` | Prometheus text format |
| GET | `/docs` | Swagger UI (loads scripts from a public CDN) |
| GET | `/api-docs/openapi.json` | OpenAPI description of part of the API |

## Browsers

| Method | Path | Response |
|--------|------|----------|
| GET | `/api/browsers` | `{"browsers": ["chrome"], "profiles": {"chrome": [{"browser": "chrome:Profile 2", "name": "Work"}, ...]}}` |
| GET | `/api/bookmarks` | `{"browsers": [...]}` with bookmarks |
| GET | `/api/downloads` | `{"browsers": [...]}` with downloads |

---

## Search Endpoints

All are `POST` with a JSON object.

### `/api/search`

| Parameter | Required | Default | Description |
|-----------|----------|---------|-------------|
| `query` | Yes | - | Search term |
| `limit` | No | 5 | 1-100 |
| `browser`, `format` | No | | See common parameters |

```bash
curl -X POST http://localhost:8080/api/search \
  -H "Content-Type: application/json" \
  -d '{"query": "python", "limit": 10, "format": "json"}'
```

Each result is an array of title, URL and timestamp:

```json
{
  "results": [
    ["Python Tutorial", "https://docs.python.org/3/tutorial/", "2026-01-15T10:30:00+00:00"]
  ],
  "count": 1
}
```

### `/api/recent`

| Parameter | Required | Default | Description |
|-----------|----------|---------|-------------|
| `hours` | No | 24 | 1-8760 |
| `limit` | No | 20 | 1-100 |

Response as for `/api/search`.

### `/api/search-date`

| Parameter | Required | Default | Description |
|-----------|----------|---------|-------------|
| `query` | Yes | - | Search term |
| `start_date` | Yes | - | `YYYY-MM-DD`, local time, inclusive |
| `end_date` | Yes | - | `YYYY-MM-DD`, local time, inclusive (whole day) |
| `limit` | No | 10 | 1-100 |

Response as for `/api/search`.

### `/api/count`

Parameters: `domain` (required), `browser`.

```json
{"domain": "github.com", "browser": "chrome", "count": 42}
```

### `/api/top-domains`

Parameters: `limit` (default 10, 1-50), `browser`.

```json
{"domains": [{"domain": "github.com", "visits": 150}]}
```

### `/api/most-visited`

Parameters: `limit` (default 20, 1-100), `browser`.

```json
{"pages": [{"title": "Home", "url": "https://example.com/", "visits": 150}]}
```

### `/api/domain-search`

| Parameter | Required | Default | Description |
|-----------|----------|---------|-------------|
| `domain` | Yes | - | Matches the host and its subdomains |
| `query` | No | - | Term within the domain |
| `limit` | No | 20 | 1-100 |
| `exclude_domains` | No | - | Domains to exclude |

```json
{
  "domain": "github.com",
  "results": [
    {"title": "Issue #123", "url": "https://github.com/user/repo/issues/123", "timestamp": "2026-01-15T10:30:00+00:00"}
  ],
  "count": 1
}
```

### `/api/advanced-search`

| Parameter | Required | Default | Description |
|-----------|----------|---------|-------------|
| `query` | Yes | - | Search term or pattern |
| `limit` | No | 20 | 1-100 |
| `exclude_domains` | No | - | Domains to exclude |
| `sort_by` | No | `date` | `date`, `visit_count` or `title` |
| `use_regex` | No | false | Regular expression search |
| `use_fuzzy` | No | false | Typo-tolerant search; not together with `use_regex` |
| `fuzzy_threshold` | No | 0.7 | 0.0-1.0 |

The `json` response has `query`, `results` (objects as for `/api/domain-search`), `count` and `options`.

---

## History Management

### `/api/delete`

**Deletion is not supported.** This endpoint only previews the matches.

| Parameter | Required | Default | Description |
|-----------|----------|---------|-------------|
| `query` | Yes | - | Search term |
| `limit` | No | 100 | 1-500 |
| `confirm` | No | false | Must be a boolean; `true` returns 501 |

```json
{"preview": true, "query": "spam.com", "count": 5, "message": "..."}
```

### `/api/sync`

Copy history between browsers (**experimental**).

| Parameter | Required | Default | Description |
|-----------|----------|---------|-------------|
| `source_browser` | Yes | - | Browser to copy from |
| `target_browser` | Yes | - | Browser to copy to |
| `merge_strategy` | No | `latest` | `latest`, `combine` (not idempotent) or `dedupe` |
| `dry_run` | No | true | Must be a boolean |

A real sync writes only to Chromium-family targets (chrome, edge, brave, vivaldi, opera); other
targets return 501. Close the target browser first. Page entries are written, but no visit records.

```json
{"dry_run": true, "source": "firefox", "target": "chrome", "entries_count": 150, "merge_strategy": "latest", "message": "..."}
```

### `/api/export`

| Parameter | Required | Default | Description |
|-----------|----------|---------|-------------|
| `format_type` | No | `csv` | `csv` or `json` |
| `limit` | No | 1000 | 1-5000 |
| `query` | No | - | Filter |

Returns the CSV or JSON document itself.

### `/api/stats`

Parameters: `browser`.

```json
{"total_entries": 8000, "total_visits": 15000, "unique_urls": 7900, "first_visit": "...", "last_visit": "..."}
```

---

## Bookmarks and Downloads

`POST /api/bookmarks/query` and `POST /api/downloads/query` take `query` (optional), `limit`
(default 50, 1-100), `browser` and `format`.

```json
{"bookmarks": [{"title": "Docs", "url": "https://docs.python.org/"}], "count": 1, "browser": "chrome"}
```

```json
{"downloads": [{"filename": "file.pdf", "url": "https://example.com/file.pdf", "timestamp": "..."}], "count": 1, "browser": "chrome"}
```

---

## Analytics

All are `POST`. See [Analytics](ANALYTICS.md) for the meaning of the results.

| Path | Parameters |
|------|------------|
| `/api/compare-periods` | `start_date1`, `end_date1`, `start_date2`, `end_date2` (required), `browser` |
| `/api/productivity` | `start_date`, `end_date` (optional), `browser` |
| `/api/suggest-categories` | `limit` (default 20, 1-50), `browser` |
| `/api/visualization` | `format_type` (`chart_json` or `csv`), `period` (`day`, `week`, `month`), `browser` |
| `/api/insights` | `period` (default `week`), `format`, `browser` |

---

## Deduplication

| Path | Parameters |
|------|------------|
| `/api/find-duplicates` | `browser`, `similarity_threshold` (default 0.9), `limit` (default 100, 1-1000) |
| `/api/delete-duplicates` | `browser`, `similarity_threshold`, `keep_strategy` (`most_visits`, `most_recent`, `first`), `confirm` |

`/api/delete-duplicates` only previews. `confirm: true` returns 501 and nothing is deleted.

---

## Subscriptions

Subscriptions are recorded in memory, but **the server publishes no events**, so there is nothing to
receive. See [Real-time Subscriptions](REALTIME.md).

| Path | Parameters |
|------|------------|
| `/api/subscribe` | `browser`, `event_types` |
| `/api/unsubscribe` | `subscription_id` (404 if unknown) |
| `/api/subscription-status` | `subscription_id` (optional; 404 if unknown) |

---

## Errors

```json
{"error": "Query cannot be empty", "correlation_id": "3afafa30-453d-4a"}
```

| Status | Meaning |
|--------|---------|
| 400 | Invalid parameters |
| 403 | Origin not allowed, or permission denied reading the database |
| 404 | Browser data or subscription not found |
| 415 | Body is not `application/json` |
| 421 | Host not allowed |
| 422 | Body is not valid JSON |
| 423 | Database locked |
| 429 | Rate limit exceeded (`{"error": "Rate limit exceeded", "detail": "..."}`) |
| 500 | Server or database error |
| 501 | Operation not supported |

---

## See Also

- [CLI Reference](CLI.md)
- [Installation Guide](INSTALL.md)
- [Architecture](ARCHITECTURE.md)
