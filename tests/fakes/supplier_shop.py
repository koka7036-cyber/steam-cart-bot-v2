"""Связка fake-поставщика с изолированным торговым ядром для тестов."""
from __future__ import annotations

from supplier_purchase import (
    ОтветЗакупки,
    СостояниеЗакупки,
    разобрать_ответ_закупки,
)
from supplier_purchase_journal import КонфликтЗакупки, СостояниеЖурналаЗакупок
from services.supplier_delivery_vault import (
    ДекодерПоставки,
    ЗашифрованноеХранилищеВыдачи,
)
from tests.fakes.supplier import ЛокальнаяЗакупка


class ЛокальнаяИнтеграцияПоставщика:
    """Восстанавливает fake-заказ и безопасно импортирует его через vault."""

    def __init__(
        self,
        закупка: ЛокальнаяЗакупка,
        vault: ЗашифрованноеХранилищеВыдачи,
        товар_id: str,
        *,
        товар_поставщика_id: int,
        декодер: ДекодерПоставки,
    ) -> None:
        if not isinstance(закупка, ЛокальнаяЗакупка):
            raise ValueError("Требуется локальная fake-закупка")
        if not isinstance(vault, ЗашифрованноеХранилищеВыдачи):
            raise ValueError("Для fake-закупки требуется защищённый vault")
        if not isinstance(товар_id, str) or not товар_id.strip():
            raise ValueError("Для импорта нужен идентификатор товара ядра")
        if (
            isinstance(товар_поставщика_id, bool)
            or not isinstance(товар_поставщика_id, int)
            or товар_поставщика_id < 1
        ):
            raise ValueError("Для импорта нужен явный ID товара поставщика")
        if not callable(getattr(декодер, "декодировать", None)):
            raise ValueError("Для импорта нужен закреплённый декодер поставки")
        self.закупка = закупка
        self.vault = vault
        self.товар_id = товар_id
        self.товар_поставщика_id = товар_поставщика_id
        self.декодер = декодер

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

        self.vault.импортировать_поставку(
            self.декодер.поставщик_id,
            result,
            товар_поставщика_id=self.товар_поставщика_id,
            локальный_товар_id=self.товар_id,
            декодер=self.декодер,
        )
        return result
