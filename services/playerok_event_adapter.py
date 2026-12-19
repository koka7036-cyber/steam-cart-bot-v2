"""Безопасное преобразование callback Playerok в событие durable inbox."""
from __future__ import annotations

from collections.abc import Mapping
from hashlib import sha256
from typing import Any

from services.trading_core import ТорговоеСобытие


_ТИПЫ_СОБЫТИЙ = {
    "INITIAL_SYNC", "ITEM_PAID", "NEW_DEAL", "NEW_MESSAGE", "ITEM_SENT", "DEAL_CONFIRMED",
    "DEAL_CONFIRMED_AUTOMATICALLY", "DEAL_ROLLED_BACK", "DEAL_HAS_PROBLEM",
    "DEAL_PROBLEM_RESOLVED", "DEAL_STATUS_CHANGED",
}
_СТАТУСЫ = {
    "paid", "pending", "sent", "confirmed", "rolled_back", "problem",
    "problem_resolved", "unknown",
}


def безопасный_тип_playerok(value: object) -> str | None:
    """Вернуть только канонический тип и статус, известные адаптеру."""
    if not isinstance(value, str) or len(value) > 80 or value.count(":") != 1:
        return None
    kind, status = value.split(":")
    if kind != kind.upper().lower() or kind.upper() not in _ТИПЫ_СОБЫТИЙ or status not in _СТАТУСЫ:
        return None
    return value


def нормализовать_playerok_событие(event: Any) -> ТорговоеСобытие | None:
    """Создать минимальное событие inbox; payload и сообщения не сохраняются."""
    if not isinstance(event, Mapping):
        return None
    deal_id = event.get("deal_id")
    event_type = event.get("event_type")
    status = event.get("status")
    if (
        not isinstance(deal_id, str)
        or not deal_id.strip()
        or deal_id != deal_id.strip()
        or len(deal_id) > 128
        or any(
            ord(char) < 32
            or 0x7F <= ord(char) <= 0x9F
            or char in "\u2028\u2029"
            or 0xD800 <= ord(char) <= 0xDFFF
            for char in deal_id
        )
        or not isinstance(event_type, str)
        or event_type not in _ТИПЫ_СОБЫТИЙ
        or not isinstance(status, str)
        or not status
        or len(status) > 64
        or status != status.strip()
        or any(
            ord(char) < 32
            or 0x7F <= ord(char) <= 0x9F
            or char in "\u2028\u2029"
            or 0xD800 <= ord(char) <= 0xDFFF
            for char in status
        )
    ):
        return None
    normalized_status = status if status in _СТАТУСЫ else "unknown"
    item_id = event.get("item_id")
    if item_id is not None:
        if not isinstance(item_id, (str, int)) or isinstance(item_id, bool):
            return None
        item_id = str(item_id).strip()
        if (
            not item_id
            or len(item_id) > 128
            or "http://" in item_id.lower()
            or "https://" in item_id.lower()
            or any(
                ord(char) < 32
                or 0x7F <= ord(char) <= 0x9F
                or char in "\u2028\u2029"
                or 0xD800 <= ord(char) <= 0xDFFF
                for char in item_id
            )
        ):
            return None
    sets = event.get("sets")
    if sets is not None and not (isinstance(sets, int) and not isinstance(sets, bool) and sets in (1, 5)):
        return None
    identity = "\0".join((deal_id, event_type, status, item_id or "", str(sets or ""))).encode("utf-8")
    event_id = sha256(identity).hexdigest()
    return ТорговоеСобытие(
        источник="Playerok",
        идентификатор=event_id,
        тип=f"{event_type.lower()}:{normalized_status}",
        ключ_идемпотентности=f"Playerok:{event_id}",
        заказ_id=deal_id,
    )
