"""Защищённая доставка цифрового материала через явно разрешённый транспорт.

Модуль не создаёт сетевых клиентов. По умолчанию передача выключена.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
import re

from product_model import Product
from services.delivery_plan import СпособВыдачи
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.supplier_delivery_vault import (
    ВыдаваемыйМатериал,
    ЗашифрованноеХранилищеВыдачи,
)
from services.trading_core import (
    Выдача, Заказ, СнимокЗаказа, СостояниеЗаказа,
    СостояниеВыдачи, СостояниеРезерва,
)

_ИД = re.compile(r"[A-Za-z0-9._:-]{1,256}\Z", re.ASCII)
_АКТОР = re.compile(r"[A-Za-z0-9._:-]{1,128}\Z", re.ASCII)
_ПРОВАЙДЕР = re.compile(r"[A-Za-z0-9._:-]{1,64}\Z", re.ASCII)
_СПОСОБЫ = frozenset({
    СпособВыдачи.KEY, СпособВыдачи.DIGITAL_MATERIAL, СпособВыдачи.INSTRUCTIONS,
})


@dataclass(frozen=True)
class ПодтверждённыйПолучательМатериала:
    """Результат доверенной проверки адресата площадкой для конкретной ревизии."""

    площадка: str
    заказ_id: str
    ревизия_оплаты: int
    адресат_id: str = field(repr=False)

    def __post_init__(self) -> None:
        if (
            not isinstance(self.площадка, str) or not _ИД.fullmatch(self.площадка)
            or ":" in self.площадка
            or not isinstance(self.заказ_id, str) or not _ИД.fullmatch(self.заказ_id)
            or type(self.ревизия_оплаты) is not int or self.ревизия_оплаты < 1
            or not isinstance(self.адресат_id, str) or not _ИД.fullmatch(self.адресат_id)
        ):
            raise ValueError("Подтверждение получателя задано некорректно")


@dataclass(frozen=True)
class КвитанцияЦифровойВыдачи:
    """Подтверждённая площадкой доставка конкретной попытки и адресату.

    Транспорт возвращает объект только при подтверждённой доставке. Принятие
    запроса в очередь или отсутствие ответа подтверждением не являются.
    """

    попытка_id: str
    получатель: ПодтверждённыйПолучательМатериала = field(repr=False)
    ключ_идемпотентности: str = field(repr=False)
    провайдер: str
    ссылка: str = field(repr=False)

    def __post_init__(self) -> None:
        if (
            not isinstance(self.попытка_id, str) or not _ИД.fullmatch(self.попытка_id)
            or type(self.получатель) is not ПодтверждённыйПолучательМатериала
            or not isinstance(self.ключ_идемпотентности, str)
            or not 1 <= len(self.ключ_идемпотентности) <= 512
            or any(ord(c) < 33 or ord(c) == 127 for c in self.ключ_идемпотентности)
            or not isinstance(self.провайдер, str) or not _ПРОВАЙДЕР.fullmatch(self.провайдер)
            or not isinstance(self.ссылка, str) or not _ИД.fullmatch(self.ссылка)
        ):
            raise ValueError("Квитанция цифровой выдачи задана некорректно")


class АдаптерЗащищённойЦифровойВыдачи:
    """Вызываемый адаптер для шлюза проверенной выдачи.

    Источник адресата обязан независимо подтвердить принадлежность чата заказу
    на площадке. Транспорт обязан подтвердить фактическую доставку и вернуть
    квитанцию. Оба передаются доверенным кодом, по умолчанию передача запрещена.
    """

    def __init__(
        self,
        store: SQLiteТорговоеХранилище,
        vault: ЗашифрованноеХранилищеВыдачи,
        получить_товар: Callable[[str], Product | None],
        получить_получателя: Callable[[Заказ, СнимокЗаказа], ПодтверждённыйПолучательМатериала | None],
        доставить: Callable[
            [ПодтверждённыйПолучательМатериала, tuple[ВыдаваемыйМатериал, ...], Выдача],
            КвитанцияЦифровойВыдачи | None,
        ],
        *,
        способ: СпособВыдачи,
        actor: str,
        разрешить_передачу: bool = False,
    ) -> None:
        if not isinstance(store, SQLiteТорговоеХранилище) or not isinstance(
            vault, ЗашифрованноеХранилищеВыдачи,
        ):
            raise ValueError("Требуются торговое и защищённое хранилища")
        if type(способ) is not СпособВыдачи or способ not in _СПОСОБЫ:
            raise ValueError("Способ защищённой цифровой выдачи не поддерживается")
        if not isinstance(actor, str) or not _АКТОР.fullmatch(actor):
            raise ValueError("Идентификатор адаптера задан некорректно")
        if type(разрешить_передачу) is not bool:
            raise ValueError("Разрешение передачи должно быть логическим")
        if not all(callable(fn) for fn in (получить_товар, получить_получателя, доставить)):
            raise ValueError("Требуются источники каталога, адресата и транспорт")
        self._store = store
        self._vault = vault
        self._product = получить_товар
        self._recipient = получить_получателя
        self._send = доставить
        self._method = способ
        self._actor = actor
        self._enabled = разрешить_передачу

    def _проверить(self, попытка: Выдача) -> tuple[Заказ, СнимокЗаказа]:
        if (
            type(попытка) is not Выдача
            or попытка.состояние is not СостояниеВыдачи.ВЫПОЛНЯЕТСЯ
            or self._store.получить_выдачу(попытка.идентификатор) != попытка
        ):
            raise ValueError("Активная попытка выдачи не подтверждена")
        reserve = self._store.получить_резерв(попытка.резерв_id)
        if (
            reserve is None or reserve.состояние is not СостояниеРезерва.СОЗДАН
            or reserve.заказ_id != попытка.заказ_id
        ):
            raise ValueError("Активный резерв выдачи не подтверждён")
        platform, separator, order_id = reserve.заказ_id.partition(":")
        if not separator or not platform or not order_id:
            raise ValueError("Заказ выдачи не подтверждён")
        order = self._store.получить_заказ(platform, order_id)
        snapshot = self._store.получить_снимок_заказа(platform, order_id)
        if (
            order is None or snapshot is None
            or order.состояние is not СостояниеЗаказа.РЕЗЕРВ_СОЗДАН
            or snapshot.заказ != replace(order, состояние=СостояниеЗаказа.ОПЛАЧЕН)
            or reserve.товар_id != order.товар_id or len(reserve.единицы) != order.количество
        ):
            raise ValueError("Оплата и точный резерв выдачи не подтверждены")
        product = self._product(order.товар_id)
        if (
            not isinstance(product, Product) or product.product_id != order.товар_id
            or product.catalog_active is not True or product.delivery_method != self._method.value
        ):
            raise ValueError("Способ выдачи товара не подтверждён")
        return order, snapshot

    def __call__(self, попытка: Выдача) -> Выдача:
        if not self._enabled:
            raise PermissionError("Передача цифрового материала выключена")
        try:
            order, snapshot = self._проверить(попытка)
            recipient = self._recipient(order, snapshot)
            if (
                type(recipient) is not ПодтверждённыйПолучательМатериала
                or recipient.площадка != order.площадка
                or recipient.заказ_id != order.идентификатор
                or recipient.ревизия_оплаты != snapshot.ревизия
            ):
                raise ValueError("Получатель заказа не подтверждён")
            current_order, current_snapshot = self._проверить(попытка)
            if (current_order, current_snapshot) != (order, snapshot):
                raise ValueError("Заказ изменился до раскрытия материала")
            materials = self._vault.получить_для_выдачи(попытка.резерв_id, actor=self._actor)
            reserve = self._store.получить_резерв(попытка.резерв_id)
            if (
                reserve is None or len(materials) != len(reserve.единицы)
                or {item.единица_id for item in materials} != set(reserve.единицы)
                or self._проверить(попытка) != (order, snapshot)
            ):
                raise ValueError("Состав или состояние выдачи изменились")
            current_recipient = self._recipient(order, snapshot)
            if (
                type(current_recipient) is not ПодтверждённыйПолучательМатериала
                or current_recipient != recipient
                or self._проверить(попытка) != (order, snapshot)
            ):
                raise ValueError("Получатель или заказ изменился до отправки")
            receipt = self._send(recipient, materials, попытка)
            if (
                type(receipt) is not КвитанцияЦифровойВыдачи
                or receipt.попытка_id != попытка.идентификатор
                or receipt.получатель != recipient
                or receipt.провайдер != order.площадка
                or receipt.ключ_идемпотентности != попытка.ключ_идемпотентности
            ):
                return replace(попытка, состояние=СостояниеВыдачи.НЕИЗВЕСТНО)
            return replace(
                попытка, состояние=СостояниеВыдачи.ВЫПОЛНЕНА,
                внешний_провайдер=receipt.провайдер, внешняя_ссылка=receipt.ссылка,
            )
        except Exception:
            # Ни ошибка транспорта, ни сбой после раскрытия не доказывают
            # отсутствие доставки. Повтор допускается только после ручной сверки.
            raise RuntimeError("Результат цифровой выдачи не подтверждён") from None