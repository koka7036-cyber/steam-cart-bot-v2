"""Синтетический поставщик для тестов без сети и реальных закупок."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

from supplier_model import ТоварПоставщика
from supplier_purchase import ПланЗакупки, собрать_план_закупки


class ЛокальныйПоставщик:
    """В памяти имитирует каталог и идемпотентный контракт закупки."""

    def __init__(self, товары: list[ТоварПоставщика] | tuple[ТоварПоставщика, ...]) -> None:
        if not isinstance(товары, (list, tuple)) or any(
            not isinstance(item, ТоварПоставщика) for item in товары
        ):
            raise ValueError("Локальному поставщику нужен список нормализованных товаров")
        self._товары = {item.идентификатор_товара: item for item in товары}
        if len(self._товары) != len(товары):
            raise ValueError("Каталог локального поставщика содержит повторяющиеся ID")
        self._заказы_по_ключу: dict[str, tuple[tuple[object, ...], dict[str, object]]] = {}
        self._заказы_по_id: dict[str, dict[str, object]] = {}
        self._потерять_ответ = False
        self._отклонить_заказ = False

    def каталог(self) -> tuple[ТоварПоставщика, ...]:
        """Вернуть независимый snapshot каталога с текущим синтетическим остатком."""
        return tuple(
            replace(item, доступно=self._доступно(item.идентификатор_товара))
            for item in self._товары.values()
        )

    def потерять_следующий_ответ(self) -> None:
        """Смоделировать таймаут после принятия очередного заказа."""
        self._потерять_ответ = True

    def отклонить_следующий_заказ(self) -> None:
        """Смоделировать ошибку API до принятия очередного заказа."""
        self._отклонить_заказ = True

    @property
    def количество_заказов(self) -> int:
        return len(self._заказы_по_id)

    def создать_заказ(self, план: ПланЗакупки) -> dict[str, object]:
        """Принять синтетический заказ; повтор ключа возвращает исходный ответ."""
        товар, проверенный = self._проверить_план(план)
        binding = (
            проверенный.товар_id,
            проверенный.количество,
            проверенный.цена_единицы_коп,
            проверенный.максимум_итого_коп,
            проверенный.итого_по_снимку_коп,
            tuple(sorted(проверенный.тело_для_запроса().items())),
        )
        existing = self._заказы_по_ключу.get(проверенный.ключ_идемпотентности)
        if existing is not None:
            if existing[0] != binding:
                raise ValueError("Ключ уже связан с другими параметрами заказа")
            return deepcopy(existing[1])

        if self._отклонить_заказ:
            self._отклонить_заказ = False
            raise RuntimeError("Локальный поставщик смоделировал синтетическую ошибку API")

        stock = товар.доступно
        if stock is not None and stock < проверенный.количество:
            raise ValueError("У локального поставщика недостаточно товара")
        total = проверенный.цена_единицы_коп * проверенный.количество
        if total > проверенный.максимум_итого_коп:
            raise ValueError("Расчётная сумма превышает лимит закупки")

        order_id = f"FAKE-ORDER-{len(self._заказы_по_id) + 1:06d}"
        response: dict[str, object] = {
            "ok": True,
            "data": {
                "id": order_id,
                "status": "delivered",
                "product": {"id": проверенный.товар_id},
                "quantity": проверенный.количество,
                "total_kopeks": total,
                "delivery_data": f"FAKE-DELIVERY-{len(self._заказы_по_id) + 1:06d}",
            },
        }
        self._заказы_по_id[order_id] = response
        self._заказы_по_ключу[проверенный.ключ_идемпотентности] = (binding, response)
        if stock is not None:
            self._товары[товар.идентификатор_товара] = replace(товар, доступно=stock - проверенный.количество)

        if self._потерять_ответ:
            self._потерять_ответ = False
            raise TimeoutError("Локальный поставщик смоделировал синтетический таймаут")
        return deepcopy(response)

    def получить_заказ(self, заказ_id: str) -> dict[str, object]:
        """Вернуть синтетический ответ GET, не создавая заказ повторно."""
        response = self._заказы_по_id.get(заказ_id)
        if response is None:
            raise KeyError("Заказ локального поставщика не найден")
        return deepcopy(response)

    def _проверить_план(self, план: ПланЗакупки) -> tuple[ТоварПоставщика, ПланЗакупки]:
        if not isinstance(план, ПланЗакупки):
            raise ValueError("Локальному поставщику нужен проверенный план закупки")
        товар = self._товары.get(str(план.товар_id))
        if товар is None:
            raise ValueError("Товар отсутствует в локальном каталоге поставщика")
        price_kopeks = товар.цена_единицы * 100
        if price_kopeks != price_kopeks.to_integral_value():
            raise ValueError("Цена локального товара должна быть выражена в целых копейках")
        body = план.тело_для_запроса()
        client_order_id = body.get("client_order_id")
        проверенный = собрать_план_закупки(
            ключ_идемпотентности=план.ключ_идемпотентности,
            товар_id=план.товар_id,
            количество=план.количество,
            цена_единицы_коп=int(price_kopeks),
            доступно=None,
            максимум_итого_коп=план.максимум_итого_коп,
            client_order_id=client_order_id if isinstance(client_order_id, str) else None,
        )
        if (
            план.режим != "dry_run"
            or план.закупка_разрешена is not False
            or проверенный != план
        ):
            raise ValueError("План не соответствует каталогу и безопасному режиму")
        return товар, проверенный

    def _доступно(self, товар_id: str) -> int | None:
        return self._товары[товар_id].доступно
