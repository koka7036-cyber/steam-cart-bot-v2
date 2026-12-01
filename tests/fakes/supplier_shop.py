"""Связка fake-поставщика с изолированным торговым ядром для тестов."""
from __future__ import annotations

from supplier_purchase import (
    ОтветЗакупки,
    СостояниеЗакупки,
    разобрать_ответ_закупки,
)
from supplier_purchase_journal import КонфликтЗакупки, СостояниеЖурналаЗакупок
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from tests.fakes.supplier import ЛокальнаяЗакупка


class ЛокальнаяИнтеграцияПоставщика:
    """Восстанавливает fake-заказ и вносит непрозрачные synthetic ID в тестовый склад.

    Значение `delivery_data` проверяется общим контрактом ответа, но не
    интерпретируется как inventory IDs и не сохраняется; ядро получает только
    созданные стендом идентификаторы единиц.
    """

    def __init__(self, закупка: ЛокальнаяЗакупка, склад: SQLiteТорговоеХранилище, товар_id: str) -> None:
        if not isinstance(закупка, ЛокальнаяЗакупка):
            raise ValueError("Требуется локальная fake-закупка")
        if not isinstance(склад, SQLiteТорговоеХранилище):
            raise ValueError("Требуется изолированное SQLite-хранилище")
        if not isinstance(товар_id, str) or not товар_id.strip():
            raise ValueError("Для пополнения нужен идентификатор товара ядра")
        self.закупка = закупка
        self.склад = склад
        self.товар_id = товар_id

    def восстановить_и_пополнить(self, ключ_идемпотентности: str) -> ОтветЗакупки:
        """Сверить сохранённую fake-закупку и внести единицы после delivered."""
        record = self.закупка.журнал.получить(ключ_идемпотентности)
        if record is None:
            raise KeyError("Операция закупки не найдена в журнале")
        if record.состояние is СостояниеЖурналаЗакупок.ВЫДАН:
            plan = self.закупка.журнал.получить_план(ключ_идемпотентности)
            if plan is None or record.заказ_id is None:
                raise КонфликтЗакупки("Для проверки выданного заказа недостаточно данных журнала")
            action = self.закупка.журнал.начать_попытку(
                ключ_идемпотентности, проверка_выданного=True,
            )
            if action.метод != "GET" or action.заказ_id != record.заказ_id:
                raise КонфликтЗакупки("Журнал вернул неподдерживаемое действие проверки заказа")
            result = разобрать_ответ_закупки(
                plan,
                self.закупка.поставщик.получить_заказ(action.заказ_id),
            )
            if result.идентификатор != record.заказ_id:
                raise КонфликтЗакупки("GET поставщика вернул другой ID заказа")
        else:
            result = self.закупка.восстановить(ключ_идемпотентности)
        if result.состояние is not СостояниеЗакупки.ВЫДАН:
            return result

        unit_ids = tuple(
            f"fake-supplier:{result.идентификатор}:{number:03d}"
            for number in range(1, result.количество + 1)
        )
        self.склад.зачислить_поступление(
            f"supplier:{ключ_идемпотентности}", self.товар_id, unit_ids,
        )
        return result
