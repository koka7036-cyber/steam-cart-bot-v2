"""Ограниченное чтение полного списка продаж Playerok без загрузки лотов.

Курсор сканирования существует только внутри вызова. При изменении списка,
неполной странице или ошибке вызывающая сторона не получает частичный снимок.
"""
from __future__ import annotations

import asyncio

from services.playerok_key_client import PlayerokAccessError


async def scan_playerok_sales(client, *, max_pages=100, cancelled=None):
    """Вернуть кортеж сводок продаж. Никаких записей или запросов лотов.

    Сводка имеет id, status, has_problem, created_at, playerok_quantity;
    item всегда None. Перед обработкой значимой сделки нужно отдельно прочитать
    её через get_deal и подтвердить владельца и лот. Ошибка требует ручной
    проверки, если лот удалён или недоступен.
    """
    from PyPlayerokAPI.types.enums import ItemDealDirections

    if type(max_pages) is not int or not 1 <= max_pages <= 100:
        raise ValueError("Некорректный предел страниц Playerok.")
    if cancelled is not None and not callable(cancelled):
        raise ValueError("Некорректный признак остановки Playerok.")

    def check_cancelled():
        if cancelled is not None and cancelled():
            raise PlayerokAccessError("Чтение продаж Playerok остановлено.")

    async def read():
        cursor = None
        cursors, ids, rows = set(), set(), []
        expected = None
        for _ in range(max_pages):
            check_cancelled()
            page = await client.get_deal_summaries(count=24, direction=ItemDealDirections.OUT,
                                                    after_cursor=cursor)
            # Не передаём даже полный последний ответ после запроса остановки.
            check_cancelled()
            total = getattr(page, "total_count", None)
            info = getattr(page, "page_info", None)
            items = getattr(page, "deals", None)
            more = getattr(info, "has_next_page", None)
            end = getattr(info, "end_cursor", None)
            if (type(total) is not int or not 0 <= total <= 2400 or not isinstance(items, (list, tuple))
                    or len(items) > 24 or type(more) is not bool
                    or (expected is not None and total != expected)):
                raise PlayerokAccessError("Список продаж Playerok изменился или получен не полностью.")
            expected = total
            for item in items:
                identity = getattr(item, "id", None)
                if (not isinstance(identity, str) or not 1 <= len(identity) <= 128
                        or any(not 33 <= ord(c) <= 126 for c in identity) or identity in ids):
                    raise PlayerokAccessError("Повтор или некорректный номер сделки Playerok.")
                ids.add(identity)
                rows.append(item)
            if len(rows) > expected:
                raise PlayerokAccessError("Число продаж Playerok изменилось.")
            if not more:
                if len(rows) != expected:
                    raise PlayerokAccessError("Список продаж Playerok получен не полностью.")
                check_cancelled()
                return tuple(rows)
            if (not items or len(rows) >= expected or not isinstance(end, str) or not 1 <= len(end) <= 2048
                    or any(not 33 <= ord(c) <= 126 for c in end) or end in cursors):
                raise PlayerokAccessError("Курсор продаж Playerok не продвигается.")
            cursors.add(end)
            cursor = end
        raise PlayerokAccessError("Превышен предел страниц продаж Playerok. Требуется проверка.")

    try:
        return await asyncio.wait_for(read(), timeout=180)
    except asyncio.TimeoutError:
        raise PlayerokAccessError("Превышено время чтения продаж Playerok.") from None
