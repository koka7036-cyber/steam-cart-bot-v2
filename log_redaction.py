"""Redact credentials from diagnostic log messages and tracebacks."""
from __future__ import annotations

import logging
import os
import re
import threading

# Telegram Bot API tokens have the form: numeric bot id + colon + secret.
_TELEGRAM_TOKEN = re.compile(r"(?i)(?:bot)?\d{6,12}:[a-z0-9_-]{20,}")
_TELEGRAM_URL_TOKEN = re.compile(r"(?i)(https?://api\.telegram\.org/bot)\d{6,12}:[a-z0-9_-]{20,}")
_STEAM_TRADE_URL = re.compile(r"(?i)(https?://steamcommunity\.com/tradeoffer/new/\?[^\s\"'<>]+)")
_STEAM_TRADE_TOKEN = re.compile(r"(?i)([?&](?:amp;)?token=)[a-z0-9_-]+")
_REGISTERED_SECRETS: dict[str, str] = {}
_REGISTERED_SECRETS_LOCK = threading.Lock()


def register_secret(name: str, value: object) -> None:
    """Track one loaded credential; replacing it drops the previous value."""
    if not isinstance(name, str) or not name:
        return
    with _REGISTERED_SECRETS_LOCK:
        if isinstance(value, str) and len(value) >= 8:
            _REGISTERED_SECRETS[name] = value
        else:
            _REGISTERED_SECRETS.pop(name, None)


def redact_text(value: object) -> str:
    text = str(value)
    text = _TELEGRAM_URL_TOKEN.sub(r"\1[REDACTED]", text)
    text = _TELEGRAM_TOKEN.sub("[REDACTED]", text)
    text = _STEAM_TRADE_URL.sub(
        lambda match: _STEAM_TRADE_TOKEN.sub(r"\1[REDACTED]", match.group(0)),
        text,
    )
    for name in (
        "TG_TOKEN", "STEAM_PASSWORD", "PLAYEROK_TOKEN", "PLAYEROK_API_KEY", "SUPPLIER_TOKEN",
        "ASF_IPC_PASSWORD",
    ):
        secret = os.getenv(name, "")
        if secret and len(secret) >= 8:
            text = re.sub(re.escape(secret), "[REDACTED]", text, flags=re.IGNORECASE)
    with _REGISTERED_SECRETS_LOCK:
        registered_secrets = sorted(_REGISTERED_SECRETS.values(), key=len, reverse=True)
    for secret in registered_secrets:
        text = re.sub(re.escape(secret), "[REDACTED]", text, flags=re.IGNORECASE)
    return text


class RedactingFormatter(logging.Formatter):
    """Sanitize the complete formatted record, including exception text."""

    def format(self, record: logging.LogRecord) -> str:
        return redact_text(super().format(record))
