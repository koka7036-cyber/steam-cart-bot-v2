"""Явная сверка привязанных лотов Playerok. Только чтение через необязательный SDK."""
from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import re
from typing import Any

from listing_snapshots import ListingSnapshot
from playerok_listing_status import observed_playerok_status
from services.playerok_chat_reader import PlayerokChatReader, создать_sdk_клиент_playerok

MAX_BOUND_ITEMS = 12


class PlayerokListingReader(PlayerokChatReader):
    """Использует тот же ограниченный жизненный цикл SDK, что и чтение чатов."""

    def читать_лоты(self, ids: tuple[str, ...], my_item_type: type) -> ListingSnapshot:
        if (not isinstance(ids, tuple) or not 1 <= len(ids) <= MAX_BOUND_ITEMS
                or any(not isinstance(i, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", i) for i in ids)
                or len(set(ids)) != len(ids) or not isinstance(my_item_type, type)):
            raise ValueError("Некорректный список привязок Playerok")

        async def read(client: Any):
            rows = []
            for identity in ids:
                item = await client.get_item(id=identity)
                if item is None:
                    continue
                # SDK различает MyItem и чужие Item/ItemProfile.
                if not isinstance(item, my_item_type) or getattr(item, "id", None) != identity:
                    raise ValueError("Принадлежность лота Playerok не подтверждена")
                title = getattr(item, "name", None)
                description = getattr(item, "description", None)
                category = getattr(getattr(item, "category", None), "id", None)
                if (not isinstance(title, str) or not title.strip() or len(title) > 256
                        or not isinstance(description, str) or len(description) > 2000
                        or not isinstance(category, str) or not category.strip() or len(category) > 256):
                    raise ValueError("SDK вернул неполные сведения о лоте Playerok")
                row = {"id": identity, "title": title.strip(), "description": description,
                       "category": category, "price": None, "currency": None, "quantity": None}
                status = observed_playerok_status(getattr(item, "status", None))
                if status is not None:
                    row["playerok_status"] = status
                rows.append(row)
            return rows

        rows = self._выполнить(read)
        # Привязанные ID не образуют полный каталог. Валюта, единицы цены и
        # количество этим методом SDK не подтверждены.
        return ListingSnapshot("Playerok", datetime.now(timezone.utc), False, tuple(rows))


def поставщик_чтения_лотов_playerok(ids: tuple[str, ...], *, каталог_данных: str | Path | None = None) -> ListingSnapshot:
    token = os.environ.get("PLAYEROK_TOKEN", "").strip()
    if not token:
        raise ValueError("PLAYEROK_TOKEN не настроен")
    from PyPlayerokAPI.models.item import MyItem

    reader = PlayerokListingReader(
        lambda value: создать_sdk_клиент_playerok(value, project_root=каталог_данных),
        token=token,
    )
    return reader.читать_лоты(ids, MyItem)
