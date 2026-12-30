"""Разбор Retry-After без выполнения запросов."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime


def retry_after_seconds(value, default=60):
    if not isinstance(value, str) or len(value) > 128:
        return default
    value = value.strip()
    if value.isascii() and value.isdigit() and len(value) <= 10:
        return max(1, int(value))
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            return default
        return max(1, int((date - datetime.now(timezone.utc)).total_seconds()) + 1)
    except (TypeError, ValueError, OverflowError):
        return default
