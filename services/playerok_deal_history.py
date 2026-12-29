"""Чтение страниц истории продаж Playerok без изменения сделок."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
import os
from pathlib import Path
import re
from threading import Lock

from services.playerok_chat_reader import PlayerokChatReader, создать_sdk_клиент_playerok, доступ_и_фабрика_playerok


_ID = re.compile(r"[A-Za-z0-9._-]{1,128}\Z", re.ASCII)
_STATUS_LABELS = {
    "PAID": "Оплачена",
    "PENDING": "Ожидает отправки",
    "SENT": "Отправлена",
    "CONFIRMED": "Подтверждена",
    "CONFIRMED_AUTOMATICALLY": "Подтверждена автоматически",
    "ROLLED_BACK": "Возвращена",
}


def _id(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _cursor(value):
    return isinstance(value, str) and 1 <= len(value) <= 512 and all(33 <= ord(c) <= 126 for c in value)


def _date(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 64:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).isoformat()
    except ValueError:
        return None


class PlayerokDealHistoryReader(PlayerokChatReader):
    """Читает одну страницу исходящих сделок с проверкой владельца каждого лота."""

    def читать_продажи(self, cursor=None, limit=24, *, deal_type=None, out_direction=None, status_type=None):
        """Вернуть минимальную страницу. Курсор передаётся в следующий явный запрос."""
        if cursor is not None and not _cursor(cursor):
            raise ValueError("Некорректный курсор истории Playerok")
        if type(limit) is not int or not 1 <= limit <= 24:
            raise ValueError("Размер страницы Playerok должен быть от 1 до 24")
        if deal_type is None and out_direction is None and status_type is None:
            from PyPlayerokAPI.models.item import ItemDeal
            from PyPlayerokAPI.types.enums import ItemDealDirections, ItemDealStatuses
            deal_type, out_direction, status_type = ItemDeal, ItemDealDirections.OUT, ItemDealStatuses
        if (not isinstance(deal_type, type) or not isinstance(status_type, type)
                or not issubclass(status_type, Enum) or not isinstance(out_direction, Enum)
                or out_direction.name != "OUT"):
            raise ValueError("Некорректный контракт SDK Playerok")

        async def read(client):
            account = await client.get_me(force_reload=True)
            owner_id = getattr(account, "id", None)
            if not _id(owner_id):
                raise ValueError("Владелец аккаунта Playerok не подтверждён")
            page = await client.get_deals(count=limit, statuses=None, direction=out_direction, after_cursor=cursor)
            return owner_id, page

        owner_id, page = self._выполнить(read)
        deals = getattr(page, "deals", None)
        info = getattr(page, "page_info", None)
        has_next = getattr(info, "has_next_page", None)
        next_cursor = getattr(info, "end_cursor", None) if has_next is True else None
        if (not isinstance(deals, list) or len(deals) > limit or type(has_next) is not bool
                or (has_next and (not deals or not _cursor(next_cursor) or next_cursor == cursor))):
            raise ValueError("SDK вернул неподтверждённую страницу сделок Playerok")

        rows, seen = [], set()
        for deal in deals:
            identity = getattr(deal, "id", None)
            item = getattr(deal, "item", None)
            item_id = getattr(item, "id", None)
            owner = getattr(getattr(item, "user", None), "id", None)
            status = getattr(deal, "status", None)
            problem = getattr(deal, "has_problem", None)
            if (type(deal) is not deal_type or not _id(identity) or identity in seen or not _id(item_id)
                    or owner != owner_id or getattr(deal, "direction", None) is not out_direction
                    or type(status) is not status_type or status.name not in _STATUS_LABELS
                    or (problem is not None and type(problem) is not bool)):
                raise ValueError("Сделка Playerok не подтверждена или принадлежит другому аккаунту")
            seen.add(identity)
            # Не передаём реквизиты, сообщения, данные покупателя и транзакции.
            row = {"сделка_id": identity, "лот_id": item_id, "статус": status.name,
                         "название_статуса": _STATUS_LABELS[status.name], "спор": problem,
                         "создана": _date(getattr(deal, "created_at", None)),
                         "завершена": _date(getattr(deal, "completed_at", None))}
            if getattr(deal, "playerok_quantity", None) is not None:
                row["количество"] = deal.playerok_quantity
            rows.append(row)
        return {"сделки": rows, "есть_ещё": has_next, "следующий_курсор": next_cursor}


def поставщик_истории_продаж_playerok(*, каталог_проекта: str | Path | None = None):
    """Создать функцию явного чтения. Токен читается только при её вызове."""
    lock = Lock()

    def read(cursor=None, limit=24):
        token, factory = доступ_и_фабрика_playerok(создать_sdk_клиент_playerok, каталог_проекта)
        if not lock.acquire(blocking=False):
            raise RuntimeError("Чтение истории Playerok уже выполняется")
        try:
            reader = PlayerokDealHistoryReader(
                factory, token=token,
            )
            return reader.читать_продажи(cursor, limit)
        finally:
            lock.release()

    return read
