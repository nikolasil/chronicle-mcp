"""Timestamp formatters for different browser databases."""

from datetime import datetime, timedelta, timezone, tzinfo

BROWSER_EPOCHS = {
    "chrome": datetime(1601, 1, 1, tzinfo=timezone.utc),
    "firefox": datetime(1970, 1, 1, tzinfo=timezone.utc),
    "safari": datetime(2001, 1, 1, tzinfo=timezone.utc),
}

# None means the timezone of this computer
LOCAL_TIMEZONE: tzinfo | None = None


def to_local(value: datetime) -> datetime:
    """Convert to local time. A value without a timezone is taken as local time."""
    if LOCAL_TIMEZONE is not None:
        if value.tzinfo is None:
            return value.replace(tzinfo=LOCAL_TIMEZONE)
        return value.astimezone(LOCAL_TIMEZONE)
    try:
        return value.astimezone()
    except (OSError, OverflowError, ValueError):
        # Windows cannot convert dates before 1970
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def parse_date_bounds(start_date: str, end_date: str) -> tuple[datetime, datetime]:
    """Parse an ISO date range into inclusive, timezone-aware bounds.

    Values without a timezone are in local time. A date-only end covers that
    whole day; an end with an explicit time is used exactly.

    Args:
        start_date: Start in ISO format
        end_date: End in ISO format

    Returns:
        Tuple of (start, end), both timezone-aware and inclusive

    Raises:
        ValueError: If either value is not a valid ISO date
    """

    def parse(value: str) -> datetime:
        text = value.strip()
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        return datetime.fromisoformat(text)

    start = parse(start_date)
    end = parse(end_date)
    if len(end_date.strip()) == 10:
        end += timedelta(days=1) - timedelta(microseconds=1)
    return (
        start if start.tzinfo else to_local(start),
        end if end.tzinfo else to_local(end),
    )


def format_timestamp(value: int, browser: str, unit: str = "microseconds") -> str:
    """
    Generic timestamp formatter for browser history databases.

    Args:
        value: Timestamp value from the browser database
        browser: Browser type ('chrome', 'firefox', 'safari')
        unit: Time unit ('microseconds' or 'seconds')

    Returns:
        ISO 8601 formatted datetime string
    """
    epoch = BROWSER_EPOCHS.get(browser.lower())
    if not epoch:
        return f"value={value}"

    try:
        if unit == "seconds":
            delta = timedelta(seconds=value)
        else:
            delta = timedelta(microseconds=value)
        dt = epoch + delta
        return dt.isoformat()
    except Exception:
        return f"value={value}"


def format_chrome_timestamp(microseconds: int) -> str:
    """
    Converts Chrome's microseconds-since-1601-01-01 to ISO 8601 string.

    Args:
        microseconds: Chrome's last_visit_time value

    Returns:
        ISO 8601 formatted datetime string
    """
    return format_timestamp(microseconds, "chrome", "microseconds")


def format_firefox_timestamp(microseconds: int) -> str:
    """
    Converts Firefox's microseconds-since-1970-01-01 to ISO 8601 string.

    Args:
        microseconds: Firefox's visit_date value

    Returns:
        ISO 8601 formatted datetime string
    """
    return format_timestamp(microseconds, "firefox", "microseconds")


def format_safari_timestamp(seconds: int) -> str:
    """
    Converts Apple's CFAbsoluteTime (seconds since 2001-01-01) to ISO 8601 string.

    Args:
        seconds: Safari's timestamp value

    Returns:
        ISO 8601 formatted datetime string
    """
    return format_timestamp(seconds, "safari", "seconds")
