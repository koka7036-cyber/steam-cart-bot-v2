"""Разбор Retry-After без сетевых запросов и автоматических повторов."""

from datetime import timezone
from email.utils import parsedate_to_datetime
import math
import re
import time
from typing import Any

MAX_RETRY_AFTER_SECONDS = 2_147_483_647
FALLBACK_RETRY_AFTER_SECONDS = 60

_HTTP_DATE = re.compile(
    r"(?:[A-Z][a-z]{2}, [0-9]{2} [A-Z][a-z]{2} [0-9]{4} [0-9]{2}:[0-9]{2}:[0-9]{2} GMT"
    r"|[A-Z][a-z]+, [0-9]{2}-[A-Z][a-z]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2} GMT"
    r"|[A-Z][a-z]{2} [A-Z][a-z]{2} [ 0-9][0-9] [0-9]{2}:[0-9]{2}:[0-9]{2} [0-9]{4})",
    re.ASCII,
)


def retry_after_seconds(headers: Any, *, now: float | None = None) -> int:
    """Вернуть задержку в секундах из числа или HTTP-даты по RFC 9110."""
    value = None
    if hasattr(headers, "items"):
        value = next(
            (v for k, v in headers.items() if isinstance(k, str) and k.casefold() == "retry-after"),
            None,
        )
    if isinstance(value, int) and not isinstance(value, bool):
        return min(value, MAX_RETRY_AFTER_SECONDS) if value >= 0 else FALLBACK_RETRY_AFTER_SECONDS
    if not isinstance(value, str) or len(value) > 128:
        return FALLBACK_RETRY_AFTER_SECONDS
    value = value.strip()
    if re.fullmatch(r"[0-9]+", value, re.ASCII):
        return min(int(value), MAX_RETRY_AFTER_SECONDS)
    if not _HTTP_DATE.fullmatch(value):
        return FALLBACK_RETRY_AFTER_SECONDS
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        delay = date.timestamp() - (time.time() if now is None else now)
        return max(0, min(math.ceil(delay), MAX_RETRY_AFTER_SECONDS))
    except (ValueError, TypeError, OverflowError, OSError):
        return FALLBACK_RETRY_AFTER_SECONDS
