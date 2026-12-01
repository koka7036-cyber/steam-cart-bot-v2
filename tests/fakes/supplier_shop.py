"""Связка fake-поставщика с изолированным торговым ядром для тестов."""
from __future__ import annotations

from supplier_purchase import ОтветЗакупки, СостояниеЗакупки
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from tests.fakes.supplier import ЛокальнаяЗакупка


class ЛокальнаяИнтеграцияПоставщика:
    """Восстанавливает fake-заказ и вносит непрозрачные synthetic ID в тестовый склад.

    Содержимое `delivery_data` намеренно не разбирается и не сохраняется:
    торговое ядро получает только созданные стендом идентификаторы единиц.
    """

    def __init__(
        self,
        закупка: ЛокальнаяЗакупка,
        склад: SQLiteТорговоеХранилище,
        товар_id: str,
    ) -> None:
        if not isinstance(закупка, ЛокальнаяЗакупка):
            raise ValueError("Требуется локальная fake-закупка")
        if not isinstance(склад, SQLiteТорговоеХранилище):
            raise ValueError("Требуется изолированное SQLite-хранилище")
        if not isinstance(товар_id, str) or not товар_id.strip():
            raise ValueError("Для пополнения нужен идентификатор товара ядра")
        self.закупка = закупка
        self.склад = склад
        self.товар_id = товар_id
        self._завершённые_пополнения: dict[str, ОтветЗакупки] = {}

    def восстановить_и_пополнить(self, ключ_идемпотентности: str) -> ОтветЗакупки:
        """Сверить сохранённую fake-закупку и внести единицы после delivered."""
        previous = self._завершённые_пополнения.get(ключ_идемпотентности)
        if previous is not None:
            return previous

        result = self.закупка.восстановить(ключ_идемпотентности)
        if result.состояние is not СостояниеЗакупки.ВЫДАН:
            return result

        unit_ids = tuple(
            f"fake-supplier:{result.идентификатор}:{number:03d}"
            for number in range(1, result.количество + 1)
        )
        self.склад.добавить_единицы(self.товар_id, unit_ids)
        self._завершённые_пополнения[ключ_идемпотентности] = result
        return result
