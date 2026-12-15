"""Локальный предпросмотр кандидата FunPay без подтверждения привязки."""
from __future__ import annotations

import re
import stat
from pathlib import Path

from integrations.funpay_cardinal.steam_cart_bridge import (
    preview_catalog_mapping_for_order,
    read_order_event,
)
from services.dashboard_order_read_model import _read_ledger


def допустимый_номер_funpay(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[A-Z0-9]{4,24}", value, re.ASCII) is not None


def прочитать_кандидата_funpay(каталог: Path, номер: str, товары) -> dict:
    """Читать только локальные источники. Результат никогда не разрешает выдачу."""
    if not допустимый_номер_funpay(номер):
        raise ValueError("Недопустимый номер заказа")
    root = Path(каталог)
    ledger = _read_ledger(root / "funpay_orders.json", "funpay_ledger")
    records = [
        row for key, row in ledger["orders"].items()
        if isinstance(row, dict) and row.get("funpay_order_number") == номер
        and key == f"fp-order-{номер}" and row.get("key", key) == key
    ]
    empty = {"статус": "не_подтверждено"}
    if len(records) != 1:
        return empty
    inbox = root / "funpay_cardinal_inbox"
    for path, is_directory in ((inbox, True), (inbox / f"{номер}.json", False)):
        try:
            attributes = path.lstat()
        except FileNotFoundError:
            return empty
        if not (stat.S_ISDIR(attributes.st_mode) if is_directory else stat.S_ISREG(attributes.st_mode)) or (
            getattr(attributes, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        ):
            raise ValueError("Ссылки в журнале Cardinal не поддерживаются")
    event = read_order_event(inbox, номер)
    candidate = preview_catalog_mapping_for_order(номер, records[0], event, товары)
    if candidate is None:
        return empty
    product_id, sets = candidate
    return {"статус": "кандидат", "товар_id": product_id, "наборов": sets}
