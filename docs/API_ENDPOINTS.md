# HTTP API Endpoints

There is no authentication. Parameters, responses, limits and error codes are described in the
[API reference](API.md).

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/health` | Health check |
| GET | `/ready` | Readiness check |
| GET | `/metrics` | Basic metrics |
| GET | `/metrics/prometheus` | Prometheus metrics |
| GET | `/api/browsers` | Browsers with history |
| POST | `/api/search` | Search history |
| POST | `/api/recent` | Recent history |
| POST | `/api/count` | Count visits to a domain |
| POST | `/api/top-domains` | Most visited domains |
| POST | `/api/most-visited` | Most visited pages |
| POST | `/api/search-date` | Search within a date range |
| POST | `/api/domain-search` | Search within a domain |
| POST | `/api/advanced-search` | Regex, fuzzy and filtered search |
| POST | `/api/stats` | Browser statistics |
| POST | `/api/export` | Export history |
| POST | `/api/delete` | Preview matching entries (deletion is not supported) |
| POST | `/api/sync` | Copy history between browsers (experimental) |
| GET | `/api/bookmarks` | Browsers with bookmarks |
| POST | `/api/bookmarks/query` | Query bookmarks |
| GET | `/api/downloads` | Browsers with downloads |
| POST | `/api/downloads/query` | Query downloads |
| POST | `/api/compare-periods` | Compare two periods |
| POST | `/api/productivity` | Productivity analysis |
| POST | `/api/suggest-categories` | Uncategorized pages |
| POST | `/api/visualization` | Chart data |
| POST | `/api/insights` | Insights report |
| POST | `/api/find-duplicates` | Find duplicate entries |
| POST | `/api/delete-duplicates` | Preview duplicate removal (deletion is not supported) |
| POST | `/api/subscribe` | Register a subscription (no events are published) |
| POST | `/api/unsubscribe` | Remove a subscription |
| POST | `/api/subscription-status` | Subscription status |
