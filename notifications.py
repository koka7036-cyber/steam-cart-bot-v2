"""Одноразовые Telegram-уведомления без хранения credentials."""
from __future__ import annotations

from typing import Any, Callable
import requests


def отправить_телеграм(token: str, chat_id: str | int, text: str, *, post: Callable[..., Any] | None = None) -> bool:
    if not token.strip() or not str(chat_id).strip() or not text.strip():
        raise ValueError("token, chat_id и text обязательны")
    request = post or requests.post
    response = request(
        f"https://api.telegram.org/bot{token.strip()}/sendMessage",
        json={"chat_id": chat_id, "text": text},
        timeout=15,
    )
    response.raise_for_status()
    payload = response.json()
    return isinstance(payload, dict) and payload.get("ok") is True
