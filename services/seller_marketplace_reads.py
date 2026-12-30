"""Явные запросы чтения площадок для рабочего окна продавца."""
from __future__ import annotations

import asyncio
import re


_STATUSES = {
    "PAID": "Оплачен", "PENDING": "Ожидает", "SENT": "Отправлен",
    "CONFIRMED": "Подтверждён", "CONFIRMED_AUTOMATICALLY": "Подтверждён автоматически",
    "ROLLED_BACK": "Возврат",
}


def _text(value, limit=160):
    return value[:limit] if isinstance(value, str) else ""


def read_playerok_orders(key, *, factory=None, direction=None):
    from services.playerok_key_client import PlayerokKeyClient
    if direction is None:
        from PyPlayerokAPI.types.enums import ItemDealDirections
        direction = ItemDealDirections.OUT

    async def read():
        client = (factory or PlayerokKeyClient)(key)
        try:
            page = await client.get_deal_summaries(count=10, direction=direction)
            rows = []
            for deal in page.deals:
                status = getattr(getattr(deal, "status", None), "name", "")
                item = getattr(deal, "item", None)
                quantity = getattr(deal, "playerok_quantity", None)
                rows.append({"id": _text(getattr(deal, "id", None)),
                             "name": _text(getattr(item, "name", None)),
                             "status": "Есть спор" if deal.has_problem else _STATUSES.get(status, "Статус не подтверждён"),
                             "quantity": quantity if isinstance(quantity, dict) else None})
            return {"rows": rows, "has_more": bool(page.page_info.has_next_page)}
        finally:
            await client.close()

    return asyncio.run(asyncio.wait_for(read(), timeout=55))


def read_playerok_chats(key, chat_id=None):
    from services.playerok_chat_reader import PlayerokChatReader
    from services.playerok_key_client import PlayerokKeyClient
    reader = PlayerokChatReader(PlayerokKeyClient, token=key, timeout_seconds=30)
    return reader.читать_сообщения(chat_id) if chat_id else reader.читать_чаты()


def read_funpay_listing(root, identity, key=None):
    if not isinstance(identity, str) or not re.fullmatch(r"[1-9][0-9]{0,14}", identity):
        raise ValueError("Укажите числовой номер лота FunPay.")
    from services.funpay_listing_reader import читать_лоты_funpay
    snapshot = читать_лоты_funpay((identity,), каталог_данных=root, workspace_key=key)
    row = snapshot.listings[0]
    return {"id": row["id"], "name": row["title"], "category": row["category"],
            "price": str(row["price"]) if row["price"] is not None else None,
            "currency": row["currency"], "quantity": row["quantity"]}


def read_playerok_listing(key, identity):
    """Прочитать только собственный лот через официальный ключ."""
    from PyPlayerokAPI.models.item import MyItem
    from services.playerok_key_client import PlayerokKeyClient
    from services.playerok_listing_reader import PlayerokListingReader

    snapshot = PlayerokListingReader(PlayerokKeyClient, token=key).читать_лоты((identity,), MyItem)
    if len(snapshot.listings) != 1 or snapshot.listings[0]["id"] != identity:
        raise ValueError("Лот Playerok не подтверждён.")
    row = snapshot.listings[0]
    return {"id": identity, "name": row["title"], "category": row["category"],
            "status": row.get("playerok_status"), "price": None, "currency": None, "quantity": None}
