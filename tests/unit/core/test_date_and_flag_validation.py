"""Tests for the shared date range parser and boolean flag validation."""

from datetime import datetime, timezone

import pytest

from chronicle_mcp.core.exceptions import InvalidDateRangeError, ValidationError
from chronicle_mcp.core.validation import validate_bool, validate_date_range
from chronicle_mcp.database.timestamps import parse_date_bounds


def test_date_only_end_covers_the_whole_day():
    start, end = parse_date_bounds("2024-06-15", "2024-06-15")
    assert start == datetime(2024, 6, 15, tzinfo=timezone.utc)
    assert end == datetime(2024, 6, 15, 23, 59, 59, 999999, tzinfo=timezone.utc)


def test_explicit_end_time_is_used_exactly():
    _, end = parse_date_bounds("2024-06-15", "2024-06-15T10:00:00Z")
    assert end == datetime(2024, 6, 15, 10, tzinfo=timezone.utc)


def test_mixed_naive_and_aware_range_is_valid():
    assert validate_date_range("2024-06-15", "2024-06-16T00:00:00Z")


@pytest.mark.parametrize("dates", [("garbage", "2024-01-01"), ("2024-02-01", "2024-01-01")])
def test_bad_ranges_are_rejected(dates):
    with pytest.raises(InvalidDateRangeError):
        validate_date_range(*dates)


@pytest.mark.parametrize("value", [None, 0, 1, "false", "true"])
def test_validate_bool_rejects_non_booleans(value):
    with pytest.raises(ValidationError):
        validate_bool(value, "confirm")


def test_validate_bool_accepts_booleans():
    assert validate_bool(True, "confirm") is True
    assert validate_bool(False, "confirm") is False
