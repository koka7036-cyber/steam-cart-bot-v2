"""Явные правила сборки Steam-наборов и безопасный маршрут точного резерва."""
from __future__ import annotations

import json
import math
import stat
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path
from types import MappingProxyType
import time

from services.steam_account_inventory import (
    SteamAccountInventorySnapshot,
    проверить_класс_steam,
    снимок_из_кэша_steam,
    сформировать_кэш_инвентаря,
)
from services.steam_account_routing import SteamAccountReservationRouter
from services.steam_inventory_reservation_adapter import проверить_размер_набора_steam
from services.steam_inventory_warehouse_import import проверить_снимки_steam
from services.steam_profile_snapshot_source import ПодтверждённыеСнимкиПрофилейSteam
from services.steam_session_registry import SteamSessionRegistry
from services.sqlite_trading_store import (
    КонфликтРезервирования, ОтчётСверкиЕдиниц, SQLiteТорговоеХранилище,
)
from services.trading_core import Заказ


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повторный ключ в правилах Steam")
        result[key] = value
    return result


def _finite_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


class SteamSetProductRules:
    """Каждый товар задаёт разные классы, входящие в один набор."""

    def __init__(self, document: object, product_ids: Iterable[str]) -> None:
        if isinstance(product_ids, (str, bytes)):
            raise ValueError("Каталог должен содержать отдельные ID товаров")
        allowed = frozenset(product_ids)
        if (not isinstance(document, dict) or set(document) != {"version", "products"}
                or type(document["version"]) is not int or document["version"] != 1
                or not isinstance(document["products"], dict)):
            raise ValueError("Формат правил Steam не поддерживается")
        rules = {}
        used = set()
        for product, raw_classes in document["products"].items():
            if not isinstance(product, str) or not product.strip() or product not in allowed:
                raise ValueError("Товар из правил Steam отсутствует в каталоге")
            if not isinstance(raw_classes, list):
                raise ValueError("Классы набора Steam должны быть списком")
            проверить_размер_набора_steam(len(raw_classes))
            classes = []
            for pair in raw_classes:
                if not isinstance(pair, list) or len(pair) != 2:
                    raise ValueError("Ожидается пара classid/instanceid")
                identity = проверить_класс_steam(*pair)
                if identity in used:
                    raise ValueError("Класс Steam повторяется в правилах")
                used.add(identity)
                classes.append(identity)
            rules[product] = tuple(classes)
        self._rules = MappingProxyType(rules)

    @classmethod
    def загрузить(cls, path: str | Path, product_ids: Iterable[str]) -> SteamSetProductRules:
        try:
            with Path(path).open("rb") as stream:
                raw = stream.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise ValueError("Файл правил слишком велик")
            document = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        except (OSError, UnicodeError, RecursionError, json.JSONDecodeError):
            raise ValueError("Файл правил Steam недоступен или повреждён") from None
        return cls(document, product_ids)

    def классы(self, product_id: str) -> tuple[tuple[str, str], ...]:
        try:
            return self._rules[product_id]
        except KeyError:
            raise ValueError("Для товара нет правил сборки Steam-набора") from None

    def товары(self) -> tuple[str, ...]:
        return tuple(self._rules)


def проверить_состав_набора_steam(
    снимки: ПодтверждённыеСнимкиПрофилейSteam, правила: SteamSetProductRules,
    товар_id: str, steamid64: str, asset_ids: tuple | list, количество: int,
) -> int:
    """Проверить точные активы владельца по свежему снимку и классам товара.

    Возвращает число карточек на набор. Склад и резерв не изменяются.
    """
    if not isinstance(правила, SteamSetProductRules):
        raise ValueError("Правила Steam-наборов не подтверждены")
    if type(количество) is not int or количество < 1:
        raise ValueError("Количество наборов должно быть положительным целым")
    классы = правила.классы(товар_id)
    проверить_снимки_steam(снимки)
    snapshot = next((s for s in снимки.снимки if s.steamid64 == steamid64), None)
    if snapshot is None or not isinstance(asset_ids, (tuple, list)):
        raise ValueError("Владелец или активы отсутствуют в свежем снимке Steam")
    if (len(asset_ids) != len(классы) * количество
            or any(type(asset) is not str for asset in asset_ids)
            or len(set(asset_ids)) != len(asset_ids)):
        raise ValueError("Число уникальных активов не соответствует Steam-наборам")
    cards = {card.asset_id: card for card in snapshot.cards}
    counts = Counter()
    for asset in asset_ids:
        card = cards.get(asset)
        if card is None:
            raise ValueError("Актив отсутствует в свежем снимке владельца Steam")
        counts[проверить_класс_steam(card.class_id, card.instance_id)] += 1
    if counts != Counter({identity: количество for identity in классы}):
        raise ValueError("Состав активов не соответствует правилам Steam-набора")
    return len(классы)


def оценить_наборы_steam(cache: dict, rules: SteamSetProductRules) -> dict[str, int]:
    """Посчитать полные наборы в снимке без проверки сессии и изменения склада."""
    snapshot = снимок_из_кэша_steam(cache)
    if not isinstance(rules, SteamSetProductRules):
        raise ValueError("Нужны правила Steam")
    counts = Counter(проверить_класс_steam(card.class_id, card.instance_id) for card in snapshot.cards)
    return {product: min(counts[identity] for identity in rules.классы(product))
            for product in rules.товары()}


def сформировать_карту_поступления_steam(snapshot: SteamAccountInventorySnapshot, rules: SteamSetProductRules):
    """Сопоставить точные единицы с явно заданными классами товаров."""
    if not isinstance(rules, SteamSetProductRules):
        raise ValueError("Нужны правила Steam")
    сформировать_кэш_инвентаря(snapshot, 0)
    products = {pair: product for product in rules.товары() for pair in rules.классы(product)}
    result = {}
    for card in snapshot.cards:
        pair = проверить_класс_steam(card.class_id, card.instance_id)
        if pair in products:
            result[card.unit_id] = products[pair]
    return result


def прочитать_сводку_наборов_steam(cache_path: Path, rules_path: Path, product_names: Mapping[str, str],
                                    *, путь_ядра: Path | None = None) -> dict:
    """Локальная сводка для панели. Не подтверждает свежесть или доступность резерва."""
    def signature(path):
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Недопустимый файл Steam")
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns

    try:
        cache_path, rules_path = Path(cache_path), Path(rules_path)
        try:
            cache_sig = signature(cache_path)
        except FileNotFoundError:
            return {"состояние": "нет_снимка", "товары": []}
        try:
            rules_sig = signature(rules_path)
        except FileNotFoundError:
            return {"состояние": "нет_правил", "товары": []}
        if cache_sig[2] > 8 * 1024 * 1024 or rules_sig[2] > 1024 * 1024:
            raise ValueError("Файл Steam слишком велик")
        with cache_path.open("rb") as stream:
            raw = stream.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            raise ValueError("Снимок Steam слишком велик")
        cache = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        rules = SteamSetProductRules.загрузить(rules_path, product_names)
        counts = оценить_наборы_steam(cache, rules)
        if signature(cache_path) != cache_sig or signature(rules_path) != rules_sig:
            raise ValueError("Файлы Steam изменились")
        rows = [{"название": product_names[product], "наборов": count} for product, count in counts.items()]
        result = {"состояние": "готово", "товары": rows}
        if путь_ядра is not None:
            from services.sqlite_trading_read_model import ОшибкаЧтенияСводкиСклада, прочитать_сверку_единиц
            try:
                units = сформировать_карту_поступления_steam(снимок_из_кэша_steam(cache), rules)
                if not units:
                    result["сверка"] = {"состояние": "нет_единиц"}
                else:
                    report = прочитать_сверку_единиц(путь_ядра, units)
                    result["сверка"] = ({"состояние": "нет_базы"} if report is None else {
                        "состояние": "готово", "новых": report.новых, "свободных": report.свободных,
                        "заблокированных": report.заблокированных,
                    })
            except КонфликтРезервирования:
                result["сверка"] = {"состояние": "конфликт"}
            except (ОшибкаЧтенияСводкиСклада, ValueError):
                result["сверка"] = {"состояние": "не_подтверждено"}
        return result
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
        return {"состояние": "не_подтверждено", "товары": []}


def сформировать_карту_наборов_steam(
    snapshots: tuple[SteamAccountInventorySnapshot, ...],
    caches: Mapping[str, Mapping],
    rules: SteamSetProductRules,
    product_id: str,
    quantity: int,
) -> Mapping[str, str]:
    """Выбрать полные наборы одного аккаунта из доступных после фильтрации единиц.

    Имена карточек не участвуют в выборе. Кэш должен быть проекцией тех же
    снимков после исключения занятых единиц. Свежесть и сессия проверяются
    маршрутизатором перед резервом.
    """
    if not isinstance(rules, SteamSetProductRules) or not isinstance(caches, Mapping):
        raise ValueError("Для маршрута нужны правила и проекции Steam")
    if not isinstance(snapshots, tuple) or not snapshots:
        raise ValueError("Для маршрута нужны полные снимки Steam")
    if type(quantity) is not int or quantity < 1:
        raise ValueError("Количество наборов должно быть положительным целым")
    classes = rules.классы(product_id)
    owners = set()
    result = {}
    for snapshot in snapshots:
        if not isinstance(snapshot, SteamAccountInventorySnapshot):
            raise ValueError("Некорректный снимок Steam")
        owner = snapshot.steamid64
        if owner in owners:
            raise ValueError("Повторный аккаунт в снимках Steam")
        owners.add(owner)
        # Проверяем владельца и уникальность unit ID до сопоставления классов.
        сформировать_кэш_инвентаря(snapshot, 0)
        cache = caches.get(owner)
        if cache is None:
            continue
        available = set(SteamAccountReservationRouter.доступные_единицы_снимка(cache, owner))
        units = {card.unit_id: card for card in snapshot.cards}
        if not available.issubset(units):
            raise ValueError("Проекция содержит единицы вне исходного Steam-снимка")
        by_class = {identity: [] for identity in classes}
        for card in snapshot.cards:
            identity = проверить_класс_steam(card.class_id, card.instance_id)
            if card.unit_id in available and identity in by_class:
                by_class[identity].append(card.unit_id)
        if any(len(by_class[identity]) < quantity for identity in classes):
            continue
        for identity in classes:
            for unit_id in by_class[identity][:quantity]:
                result[unit_id] = product_id
    return MappingProxyType(result)


class SteamSetReservationService:
    """Передаёт ядру только сбалансированные наборы. Выдачу не запускает."""

    def __init__(self, router: SteamAccountReservationRouter, rules: SteamSetProductRules) -> None:
        if not isinstance(router, SteamAccountReservationRouter) or not isinstance(rules, SteamSetProductRules):
            raise ValueError("Для сервиса нужны маршрутизатор и правила Steam")
        self._router = router
        self._rules = rules

    def _карта(self, order: Заказ, snapshots: tuple, caches: Mapping):
        if not isinstance(order, Заказ):
            raise ValueError("Нужен нормализованный заказ")
        return сформировать_карту_наборов_steam(
            snapshots, caches, self._rules, order.товар_id, order.количество,
        )

    def предпросмотреть(self, order: Заказ, account_order: Iterable[str], snapshots: tuple, caches: Mapping):
        mapping = self._карта(order, snapshots, caches)
        return self._router.предпросмотреть_маршрут(
            order, account_order, caches, mapping, карт_на_наборе=len(self._rules.классы(order.товар_id)),
        )

    def предпросмотреть_из_кэшей(self, order: Заказ, account_order: Iterable[str], caches: Mapping):
        """Предпросмотр по локальным кэшам с сохранёнными классами карточек."""
        return self.предпросмотреть(order, account_order, self._снимки_кэшей(caches), caches)

    def зарезервировать_из_кэшей(
        self, order: Заказ, reservation_id: str, account_order: Iterable[str], caches: Mapping,
    ):
        """Явный точный резерв уже зарегистрированных единиц через ядро."""
        return self.зарезервировать(order, reservation_id, account_order, self._снимки_кэшей(caches), caches)

    @staticmethod
    def _снимки_кэшей(caches: Mapping) -> tuple:
        if not isinstance(caches, Mapping):
            raise ValueError("Нужны кэши Steam по аккаунтам")
        snapshots = tuple(снимок_из_кэша_steam(cache) for cache in caches.values())
        if any(snapshot.steamid64 != owner for owner, snapshot in zip(caches, snapshots)):
            raise ValueError("Владелец кэша Steam не совпадает с аккаунтом")
        return snapshots

    def зарезервировать(
        self, order: Заказ, reservation_id: str, account_order: Iterable[str],
        snapshots: tuple, caches: Mapping,
    ):
        mapping = self._карта(order, snapshots, caches)
        return self._router.зарезервировать_наборы(
            order, reservation_id, account_order, caches, mapping,
            карт_на_наборе=len(self._rules.классы(order.товар_id)),
        )


class SteamStockReconciliationService:
    """Явная сверка отфильтрованных снимков с ядром. Выдачу и продажу не запускает.

    Вызывающая сторона передаёт проекции после исключения резервов и списаний.
    По умолчанию выполняется только чтение ядра. Запись требует отдельного opt-in.
    """

    def __init__(self, store: SQLiteТорговоеХранилище, sessions: SteamSessionRegistry,
                 rules: SteamSetProductRules, *, clock=time.time, max_age_seconds=120) -> None:
        if not isinstance(store, SQLiteТорговоеХранилище) or not isinstance(sessions, SteamSessionRegistry):
            raise ValueError("Для сверки нужны торговое ядро и реестр Steam-сессий")
        if not isinstance(rules, SteamSetProductRules) or not callable(clock):
            raise ValueError("Для сверки нужны правила Steam и часы")
        if not _finite_number(max_age_seconds) or max_age_seconds <= 0:
            raise ValueError("Допустимый возраст снимка задан некорректно")
        self._store, self._sessions, self._rules = store, sessions, rules
        self._clock, self._max_age = clock, max_age_seconds

    def сверить(self, caches: Mapping, *, применить: bool = False) -> ОтчётСверкиЕдиниц:
        if not isinstance(caches, Mapping) or type(применить) is not bool:
            raise ValueError("Нужны проекции Steam и явный режим сверки")
        now = self._clock()
        if not _finite_number(now):
            raise ValueError("Текущее время задано некорректно")
        units = {}
        for owner, cache in caches.items():
            snapshot = снимок_из_кэша_steam(cache)
            if snapshot.steamid64 != owner:
                raise ValueError("Владелец проекции Steam не совпадает с аккаунтом")
            updated = cache.get("updated_at")
            if not _finite_number(updated) or updated > now or now - updated > self._max_age:
                raise ValueError("Проекция Steam устарела или имеет неверное время")
            if применить:
                if self._sessions.get(owner) is None:
                    raise ValueError("Steam-сессия не подтверждена")
            elif not self._sessions.содержит_зарегистрированную_сессию(owner):
                raise ValueError("Steam-сессия не зарегистрирована")
            for unit, product in сформировать_карту_поступления_steam(snapshot, self._rules).items():
                if unit in units:
                    raise ValueError("Повторная единица в проекциях Steam")
                units[unit] = product
        if not units:
            return ОтчётСверкиЕдиниц(0, 0, 0, применить)
        return self._store.сверить_единицы_товаров(units, применить=применить)
