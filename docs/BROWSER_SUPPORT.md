# Browser Support Guide

## Table of Contents

1. [Supported Browsers](#supported-browsers)
2. [Chrome](#chrome)
3. [Firefox](#firefox)
4. [Edge](#edge)
5. [Brave](#brave)
6. [Safari](#safari)
7. [Vivaldi](#vivaldi)
8. [Opera](#opera)
9. [Platform Availability](#platform-availability)

---

## Supported Browsers

| Browser | Status | Schema |
|---------|--------|--------|
| Chrome | ✅ Supported | Chrome |
| Firefox | ✅ Supported | Firefox |
| Edge | ✅ Supported | Chrome |
| Brave | ✅ Supported | Chrome |
| Safari | ⚠️ Not reliable | Safari |
| Vivaldi | ✅ Supported | Chrome |
| Opera | ✅ Supported | Chrome |

---

## Chrome

### Paths

| Platform | Path |
|----------|------|
| Windows | `%LocalAppData%\Google\Chrome\User Data\Default\History` |
| macOS | `~/Library/Application Support/Google/Chrome/Default/History` |
| Linux | `~/.config/google-chrome/Default/History` |

### Database Schema

- **Table**: `urls`
- **Columns**: `title`, `url`, `last_visit_time` (microseconds since 1601-01-01)
- **Visit Count**: `visit_count`

### Example

```python
search_history("python", browser="chrome")
```

---

## Firefox

### Paths

| Platform | Path |
|----------|------|
| Windows | `%AppData%\Mozilla\Firefox\Profiles\*.default*\places.sqlite` |
| macOS | `~/Library/Application Support/Firefox/Profiles/*.default*/places.sqlite` |
| Linux | `~/.mozilla/firefox/*.default*/places.sqlite` |

### Database Schema

- **Tables**: `moz_places`, `moz_historyvisits`
- **Columns**: `title`, `url` (from moz_places), `visit_date` (microseconds since 1970-01-01)

### Example

```python
search_history("documentation", browser="firefox")
```

---

## Edge

### Paths

| Platform | Path |
|----------|------|
| Windows | `%LocalAppData%\Microsoft\Edge\User Data\Default\History` |
| macOS | `~/Library/Application Support/Microsoft Edge/Default/History` |
| Linux | `~/.config/microsoft-edge/Default/History` |

### Database Schema

Chrome-based schema (same as Chrome).

### Example

```python
search_history("microsoft docs", browser="edge")
```

---

## Brave

### Paths

| Platform | Path |
|----------|------|
| Windows | `%LocalAppData%\BraveSoftware\Brave-Browser\User Data\Default\History` |
| macOS | `~/Library/Application Support/BraveSoftware/Brave-Browser/Default/History` |
| Linux | `~/.config/BraveSoftware/Brave-Browser/Default/History` |

### Database Schema

Chrome-based schema (same as Chrome).

### Example

```python
search_history("privacy", browser="brave")
```

---

## Safari

### Paths

| Platform | Path |
|----------|------|
| macOS | `~/Library/Safari/History.db` |

### Database Schema

- **Tables**: `history_items`, `history_visits`
- **Columns**: `title`, `url` (from history_items), `visit_time` (seconds since 2001-01-01)

### Limitations

- **Not reliable**: it may be detected but reading it can fail
- Only available on macOS
- Browser must be closed to access the database

### Example

```python
search_history("apple", browser="safari")
```

---

## Vivaldi

### Paths

| Platform | Path |
|----------|------|
| Windows | `%LocalAppData%\Vivaldi\User Data\Default\History` |
| macOS | `~/Library/Application Support/Vivaldi/Default/History` |
| Linux | `~/.config/vivaldi/Default/History` |

### Database Schema

Chrome-based schema (same as Chrome).

### Example

```python
search_history("vivaldi", browser="vivaldi")
```

---

## Opera

### Paths

| Platform | Path |
|----------|------|
| Windows | `%AppData%\Opera Software\Opera Stable\Default\History` |
| macOS | `~/Library/Application Support/com.operasoftware.Opera/History` |
| Linux | `~/.config/opera/History` |

### Database Schema

Chrome-based schema (same as Chrome).

### Example

```python
search_history("opera", browser="opera")
```

---

## Platform Availability

| Browser | Windows | macOS | Linux |
|---------|---------|-------|-------|
| Chrome | ✅ | ✅ | ✅ |
| Firefox | ✅ | ✅ | ✅ |
| Edge | ✅ | ✅ | ✅ |
| Brave | ✅ | ✅ | ✅ |
| Safari | ❌ | ⚠️ | ❌ |
| Vivaldi | ✅ | ✅ | ✅ |
| Opera | ✅ | ✅ | ✅ |

---

## Troubleshooting

### Browser Not Found

```bash
# List available browsers
chronicle-mcp list-browsers
```

### Database Locked

```bash
# Close the browser before querying
# On Windows, ensure browser process is not running
```

### Permission Denied

```bash
# Check file permissions
ls -la ~/.config/google-chrome/Default/History

```

### Multiple Profiles

ChronicleMCP reads the default profile unless you choose another one. Add the profile after a colon
wherever a browser name is accepted (MCP tools, HTTP API, `--browser`, `CHRONICLE_BROWSER`):

```text
chrome:Profile 2    the profile's folder
chrome:Work         the name the browser shows, if only one profile has it
```

`chronicle-mcp list-browsers`, the `list_available_browsers` tool and `GET /api/browsers` list the
profiles. This works for Chrome, Edge, Brave, Vivaldi and Firefox, and for Opera on Windows.

From Python, any other database file can be opened like this:

```python
# Using direct path for non-default profile
from chronicle_mcp.connection import get_history_connection
from chronicle_mcp.database import query_history

with get_history_connection("chrome", path="/path/to/profile/History") as conn:
    results = query_history(conn, "query", 10)
```
