"""Допуск к выдаче по свежим данным ядра и явно зарегистрированному адаптеру."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from hashlib import sha256
import json
from types import MappingProxyType

from product_model import Product
from services.delivery_execution import ИсполнительВыдачи
from services.delivery_plan import (
    ПланВыдачи,
    СпособВыдачи,
    составить_план_выдачи,
    проверить_план_выдачи,
)
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_set_product_rules import SteamSetProductRules
from services.trading_core import Выдача, Заказ, Резерв, СнимокЗаказа


def ключ_проверенной_выдачи(заказ: Заказ) -> str:
    """Стабильный ключ попытки для идентичности заказа ядра."""
    if not isinstance(заказ, Заказ):
        raise ValueError("Для ключа выдачи требуется заказ ядра")
    return "delivery:" + sha256(json.dumps(
        (заказ.площадка, заказ.идентификатор, заказ.ключ_идемпотентности),
        ensure_ascii=True, separators=(",", ":"),
    ).encode("ascii")).hexdigest()


class ШлюзПровереннойВыдачи:
    """Проверяет план по текущему каталогу и журналу перед вызовом адаптера.

    По умолчанию исполнение запрещено. Регистрация и разрешение адаптеров
    выполняются доверенной стороной. Ручной способ никогда не вызывает адаптер.
    """

    def __init__(
        self,
        хранилище: SQLiteТорговоеХранилище,
        получить_товар: Callable[[str], Product | None],
        *,
        адаптеры: Mapping[СпособВыдачи, Callable[[Выдача], Выдача]] | None = None,
        правила_steam: SteamSetProductRules | None = None,
        разрешить_исполнение: bool = False,
    ) -> None:
        if not isinstance(хранилище, SQLiteТорговоеХранилище) or not callable(получить_товар):
            raise ValueError("Для шлюза нужны хранилище и источник каталога")
        if type(разрешить_исполнение) is not bool:
            raise ValueError("Разрешение исполнения должно быть логическим")
        if правила_steam is not None and not isinstance(правила_steam, SteamSetProductRules):
            raise ValueError("Правила Steam заданы некорректно")
        if адаптеры is not None and not isinstance(адаптеры, Mapping):
            raise ValueError("Адаптеры должны быть отображением")
        routes = dict(адаптеры or {})
        if any(type(method) is not СпособВыдачи or method is СпособВыдачи.MANUAL
               or not callable(adapter) for method, adapter in routes.items()):
            raise ValueError("Разрешены только явные адаптеры автоматических способов")
        self._store = хранилище
        self._product = получить_товар
        self._adapters = MappingProxyType(routes)
        self._steam_rules = правила_steam
        self._enabled = разрешить_исполнение

    def _данные(
        self, площадка: str, заказ_id: str,
    ) -> tuple[Product, Заказ, Резерв, СнимокЗаказа | None, int]:
        order = self._store.получить_заказ(площадка, заказ_id)
        reserve = self._store.получить_резерв_заказа(площадка, заказ_id)
        snapshot = self._store.получить_снимок_заказа(площадка, заказ_id)
        if order is None or reserve is None:
            raise ValueError("Заказ или резерв ядра не найден")
        product = self._product(order.товар_id)
        if not isinstance(product, Product):
            raise ValueError("Товар отсутствует в каталоге")
        units = 1
        if product.delivery_method == СпособВыдачи.STEAM_TRADE.value:
            if self._steam_rules is None:
                raise ValueError("Для Steam нужны проверенные правила состава набора")
            units = len(self._steam_rules.классы(product.product_id))
        return product, order, reserve, snapshot, units

    def составить(self, площадка: str, заказ_id: str) -> ПланВыдачи:
        product, order, reserve, snapshot, units = self._данные(площадка, заказ_id)
        return составить_план_выдачи(
            product, order, reserve, snapshot, единиц_на_товар=units,
        )

    def выполнить(self, план: ПланВыдачи) -> tuple[Выдача, bool]:
        if not self._enabled:
            raise PermissionError("Исполнение выдачи выключено")
        if type(план) is not ПланВыдачи or план.требует_оператора:
            raise ValueError("Для ручного способа требуется оператор")
        product, order, reserve, snapshot, units = self._данные(план.площадка, план.заказ_id)
        if not проверить_план_выдачи(
            план, product, order, reserve, snapshot, единиц_на_товар=units,
        ):
            raise ValueError("План выдачи устарел или не совпадает с журналом")
        adapter = self._adapters.get(план.способ)
        if adapter is None:
            raise ValueError("Для способа выдачи нет разрешённого адаптера")
        return ИсполнительВыдачи(self._store).выполнить(
            order, reserve, ключ_проверенной_выдачи(order), adapter, ожидаемый_снимок=snapshot,
        )
