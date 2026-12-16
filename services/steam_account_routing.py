"""Выбор Steam-профиля и точный резерв по явной карте товаров."""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
import math
import time
from typing import Any

from services.sqlite_trading_store import НедостаточноЕдиниц
from services.steam_asset_identity import (
    разобрать_идентификатор_единицы,
    сформировать_идентификатор_единицы,
)
from services.steam_inventory_reservation_adapter import (
    КАРТ_НА_НАБОРЕ,
    SteamInventoryReservationAdapter,
    проверить_размер_набора_steam,
)
from services.steam_session_registry import SteamSessionRegistry
from services.trading_core import Заказ, Резерв


def _finite_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


@dataclass(frozen=True, slots=True)
class SteamAccountReservationRoute:
    """Результат выбора профиля с уже зафиксированным точным резервом."""

    steamid64: str
    reservation: Резерв


@dataclass(frozen=True, slots=True)
class SteamAccountRoutePreview:
    """Рекомендация по профилю и единицам; сама по себе ничего не резервирует."""

    steamid64: str
    unit_ids: tuple[str, ...]
    required_units: int


class SteamAccountReservationRouter:
    """Preview and reserve exact card units from the first eligible account.

    Product identity must be supplied as an exact ``unit_id -> product_id``
    mapping. This class never infers products from Steam display names, never
    writes an inventory cache, and never performs a Steam/ASF network action.
    A registered session is required for an advisory preview. The reservation
    adapter revalidates the live session immediately before atomic reservation.
    """

    def __init__(
        self,
        reservation_adapter: SteamInventoryReservationAdapter,
        session_registry: SteamSessionRegistry,
        *,
        max_snapshot_age_seconds: int | float = 120,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if not isinstance(reservation_adapter, SteamInventoryReservationAdapter):
            raise ValueError("Для маршрутизации Steam нужен адаптер точного резерва")
        if not isinstance(session_registry, SteamSessionRegistry):
            raise ValueError("Для маршрутизации Steam нужен реестр проверенных сессий")
        if not _finite_number(max_snapshot_age_seconds) or max_snapshot_age_seconds <= 0:
            raise ValueError("Максимальный возраст Steam-снимка задан некорректно")
        if not callable(clock):
            raise ValueError("Для проверки свежести Steam-снимка нужны часы")
        self._reservation_adapter = reservation_adapter
        self._session_registry = session_registry
        self._max_snapshot_age_seconds = float(max_snapshot_age_seconds)
        self._clock = clock

    def зарезервировать_наборы(
        self,
        заказ: Заказ,
        резерв_id: str,
        порядок_аккаунтов: Iterable[str],
        остатки_по_аккаунтам: Mapping[str, Mapping[str, Any]],
        продукт_по_unit_id: Mapping[str, str],
        *,
        карт_на_наборе: int = КАРТ_НА_НАБОРЕ,
    ) -> SteamAccountReservationRoute:
        """Route using ordered accounts, fresh owner caches, and exact product IDs.

        Stale or unavailable profiles are skipped in the caller's explicit
        preference order. Once a candidate reaches the atomic core reservation,
        any conflict is returned to the caller; the router never silently moves
        an order to another Steam account after a failed reservation attempt.
        """
        preview = self.предпросмотреть_маршрут(
            заказ,
            порядок_аккаунтов,
            остатки_по_аккаунтам,
            продукт_по_unit_id,
            карт_на_наборе=карт_на_наборе,
        )
        selected_assets = tuple(unit_id.rsplit(":", 1)[1] for unit_id in preview.unit_ids)
        reservation = self._reservation_adapter.зарезервировать_наборы_для_сессии(
            заказ,
            резерв_id,
            self._session_registry,
            preview.steamid64,
            selected_assets,
            карт_на_наборе=карт_на_наборе,
        )
        return SteamAccountReservationRoute(preview.steamid64, reservation)

    def предпросмотреть_маршрут(
        self,
        заказ: Заказ,
        порядок_аккаунтов: Iterable[str],
        остатки_по_аккаунтам: Mapping[str, Mapping[str, Any]],
        продукт_по_unit_id: Mapping[str, str],
        *,
        карт_на_наборе: int = КАРТ_НА_НАБОРЕ,
    ) -> SteamAccountRoutePreview:
        """Return the first eligible account and exact units without reserving them.

        The result is advisory: another order can reserve those units before a
        caller performs the separate atomic reservation.
        """
        if not isinstance(заказ, Заказ):
            raise ValueError("Для маршрутизации Steam нужен нормализованный заказ")
        if isinstance(порядок_аккаунтов, (str, bytes)):
            raise ValueError("Порядок Steam-аккаунтов должен быть отдельным списком")
        if not isinstance(остатки_по_аккаунтам, Mapping):
            raise ValueError("Остатки Steam должны быть сгруппированы по аккаунтам")
        if not isinstance(продукт_по_unit_id, Mapping):
            raise ValueError("Для выбора Steam-единиц нужна явная карта товаров")

        try:
            raw_accounts = tuple(порядок_аккаунтов)
        except TypeError:
            raise ValueError("Порядок Steam-аккаунтов должен быть итерируемым") from None
        if not raw_accounts:
            raise НедостаточноЕдиниц("Нет настроенного Steam-аккаунта для резерва")

        accounts: list[str] = []
        for raw_account in raw_accounts:
            if not isinstance(raw_account, str):
                raise ValueError("Steam-аккаунт должен иметь тип SteamID64")
            try:
                account = разобрать_идентификатор_единицы(
                    сформировать_идентификатор_единицы(raw_account, "1")
                ).steamid64
            except (TypeError, ValueError):
                raise ValueError("В порядке маршрутизации указан некорректный SteamID64") from None
            if account in accounts:
                raise ValueError("В порядке маршрутизации повторяется SteamID64")
            accounts.append(account)

        for unit_id, product_id in продукт_по_unit_id.items():
            if not isinstance(unit_id, str) or not isinstance(product_id, str) or not product_id.strip():
                raise ValueError("Карта Steam unit ID к товару задана некорректно")
            try:
                reference = разобрать_идентификатор_единицы(unit_id)
            except (TypeError, ValueError):
                raise ValueError("Карта товаров содержит некорректный Steam unit ID") from None
            if сформировать_идентификатор_единицы(reference.steamid64, reference.asset_id) != unit_id:
                raise ValueError("Карта товаров содержит неканонический Steam unit ID")

        now = self._clock()
        if not _finite_number(now):
            raise ValueError("Текущее время для проверки Steam-снимка задано некорректно")
        required_count = заказ.количество * проверить_размер_набора_steam(карт_на_наборе)

        for account in accounts:
            cache = остатки_по_аккаунтам.get(account)
            if not isinstance(cache, Mapping):
                continue
            if cache.get("steamid64") != account:
                raise ValueError("Владелец Steam-снимка не совпадает с владельцем кэша")
            updated_at = cache.get("updated_at")
            if (
                not _finite_number(updated_at)
                or updated_at > now
                or now - updated_at > self._max_snapshot_age_seconds
            ):
                continue

            try:
                session_registered = self._session_registry.содержит_зарегистрированную_сессию(account)
            except (TypeError, ValueError):
                session_registered = False
            if not session_registered:
                continue

            available_units = self.доступные_единицы_снимка(cache, account)
            matching_units = tuple(
                unit_id
                for unit_id in available_units
                if продукт_по_unit_id.get(unit_id) == заказ.товар_id
            )
            if len(matching_units) < required_count:
                continue

            return SteamAccountRoutePreview(
                account,
                matching_units[:required_count],
                required_count,
            )

        raise НедостаточноЕдиниц(
            "Нет свежего подтверждённого Steam-аккаунта с полным набором товара"
        )

    @staticmethod
    def доступные_единицы_снимка(cache: Mapping[str, Any], account: str) -> tuple[str, ...]:
        if not isinstance(cache, Mapping) or cache.get("steamid64") != account:
            raise ValueError("Владелец Steam-снимка не совпадает с аккаунтом")
        games = cache.get("games")
        if not isinstance(games, Mapping):
            raise ValueError("Steam-снимок не содержит проверяемые остатки карточек")
        units: list[str] = []
        seen: set[str] = set()
        for cards in games.values():
            if not isinstance(cards, Mapping):
                raise ValueError("Steam-снимок содержит повреждённую группу карточек")
            for asset_ids in cards.values():
                if not isinstance(asset_ids, (list, tuple)):
                    raise ValueError("Steam-снимок содержит некорректный список asset ID")
                for asset_id in asset_ids:
                    if not isinstance(asset_id, str):
                        raise ValueError("Steam-снимок содержит некорректный asset ID")
                    try:
                        unit_id = сформировать_идентификатор_единицы(account, asset_id)
                    except (TypeError, ValueError):
                        raise ValueError("Steam-снимок содержит некорректный asset ID") from None
                    canonical_asset_id = unit_id.rsplit(":", 1)[1]
                    if canonical_asset_id != asset_id or unit_id in seen:
                        raise ValueError("Steam-снимок содержит неканонический или повторный asset ID")
                    seen.add(unit_id)
                    units.append(unit_id)
        return tuple(units)
