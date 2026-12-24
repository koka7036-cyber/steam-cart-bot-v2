"""Список чатов FunPay по локальному журналу заказов без сетевых запросов."""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat

from services.asf_log_diagnostics import (
    _каталог_и_родители_обычные, _метаданные_дескриптора_не_менялись,
    _сетевой_путь, _тот_же_файл, _точка_перенаправления,
)
from services.dashboard_order_read_model import (
    _MAX_LEDGER_BYTES, _MAX_ORDERS_PER_LEDGER, _reject_duplicate_keys, _timestamp,
)
from services.funpay_candidate_preview import допустимый_номер_funpay


_MAX_CHATS = 24
_MAX_ORDERS = 20


def _обычный_файл(info) -> bool:
    return (stat.S_ISREG(info.st_mode) and not _точка_перенаправления(info)
            and info.st_nlink == 1 and info.st_size <= _MAX_LEDGER_BYTES)


def _прочитать_журнал(path: Path) -> dict | None:
    """Прочитать ограниченный журнал через один проверенный дескриптор."""
    try:
        if (path.name != "funpay_orders.json" or not path.is_absolute() or ".." in path.parts
                or _сетевой_путь(path) or _каталог_и_родители_обычные(path.parent) is not True):
            raise ValueError
        try:
            initial = path.lstat()
        except FileNotFoundError:
            if _каталог_и_родители_обычные(path.parent) is not True:
                raise ValueError from None
            return None
        if not _обычный_файл(initial):
            raise ValueError
        flags = (os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
                 | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(os.open(path, flags), "rb") as stream:
            before = os.fstat(stream.fileno())
            if not _обычный_файл(before) or not _тот_же_файл(initial, before):
                raise ValueError
            raw = stream.read(_MAX_LEDGER_BYTES + 1)
            after = os.fstat(stream.fileno())
            final = path.lstat()
            if (len(raw) != before.st_size or not _обычный_файл(after) or not _обычный_файл(final)
                    or not _метаданные_дескриптора_не_менялись(before, after)
                    or not _тот_же_файл(after, final)
                    or _каталог_и_родители_обычные(path.parent) is not True):
                raise ValueError
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys)
        if (not isinstance(data, dict) or not isinstance(data.get("orders"), dict)
                or len(data["orders"]) > _MAX_ORDERS_PER_LEDGER):
            raise ValueError
        return data
    except (OSError, ValueError, RuntimeError, TypeError):
        raise ValueError("Локальный журнал FunPay недоступен или повреждён") from None

def _id_чата(value: object) -> bool:
    return (isinstance(value, str) and 1 <= len(value) <= 15 and value.isascii()
            and value.isdigit() and value[0] != "0")


def прочитать_индекс_чатов_funpay(path: Path) -> dict:
    """Вернуть только ID чатов и заказов, найденные в проверенном локальном журнале."""
    ledger = _прочитать_журнал(Path(path))
    if ledger is None:
        return {"источник": "нет_файла", "чаты": []}

    groups = {}
    for key, row in ledger["orders"].items():
        if not isinstance(row, dict):
            continue
        number = row.get("funpay_order_number")
        chat = row.get("node_id")
        if (not допустимый_номер_funpay(number) or key != f"fp-order-{number}"
                or row.get("key") != key or not _id_чата(chat)):
            continue
        changed = _timestamp(row.get("updated_at")) or _timestamp(row.get("created_at"))
        groups.setdefault(chat, []).append((number, changed))

    chats = []
    for chat, orders in groups.items():
        orders.sort(key=lambda item: (-(item[1] or 0), item[0]))
        chats.append({"чат_id": chat, "заказы": [number for number, _ in orders[:_MAX_ORDERS]],
                      "число_заказов": len(orders), "изменено": orders[0][1]})
    chats.sort(key=lambda item: (-(item["изменено"] or 0), item["чат_id"]))
    return {"источник": "локальный_журнал", "чаты": chats[:_MAX_CHATS]}
