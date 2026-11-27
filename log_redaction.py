"""Redact credentials from diagnostic log messages and tracebacks."""
from __future__ import annotations

import logging
import os
import re

# Telegram Bot API tokens have the form: numeric bot id + colon + secret.
_TELEGRAM_TOKEN = re.compile(r"(?i)(?:bot)?\d{6,12}:[a-z0-9_-]{20,}")
_TELEGRAM_URL_TOKEN = re.compile(r"(?i)(https?://api\.telegram\.org/bot)\d{6,12}:[a-z0-9_-]{20,}")


def redact_text(value: object) -> str:
    text = str(value)
    text = _TELEGRAM_URL_TOKEN.sub(r"\1[REDACTED]", text)
    text = _TELEGRAM_TOKEN.sub("[REDACTED]", text)
    for name in ("TG_TOKEN", "STEAM_PASSWORD", "PLAYEROK_TOKEN", "SUPPLIER_TOKEN"):
        secret = os.getenv(name, "")
        if secret and len(secret) >= 8:
            text = text.replace(secret, "[REDACTED]")
    return text


class RedactingFormatter(logging.Formatter):
    """Sanitize the complete formatted record, including exception text."""

    def format(self, record: logging.LogRecord) -> str:
        return redact_text(super().format(record))
