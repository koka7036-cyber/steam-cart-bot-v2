"""Преобразование выбранных Steam asset ID в точные складские резервы ядра."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from services.steam_asset_identity import (
    разобрать_идентификатор_единицы,
    сформировать_идентификатор_единицы,
)
from services.steam_session_registry import SteamSessionRegistry
from services.trading_core import Заказ, МенеджерРезервов, Резерв


КАРТ_НА_НАБОРЕ = 5


@dataclass(frozen=True, slots=True)
class SteamReservationProfile:
    """Владелец и точные asset ID, восстановленные из durable резерва."""

    steamid64: str
    asset_ids: tuple[str, ...]


class SteamInventoryReservationAdapter:
    """Связывает Steam ID аккаунта, asset ID и атомарный резерв ядра.

    Адаптер не выбирает аккаунт, не читает Steam inventory и не отправляет
    Trade Offers. Вызывающая сторона обязана передать проверенный SteamID64.
    """

    def __init__(self, менеджер_резервов: МенеджерРезервов) -> None:
        self._менеджер_резервов = менеджер_резервов

    def зарезервировать_активы(
        self,
        заказ: Заказ,
        резерв_id: str,
        steamid64: str,
        asset_ids: Iterable[str | int],
    ) -> Резерв:
        if isinstance(asset_ids, (str, bytes)):
            raise ValueError("Steam asset ID должны быть переданы отдельным списком")
        try:
            iterator = iter(asset_ids)
        except TypeError:
            raise ValueError("Steam asset ID должны быть итерируемыми") from None
        unit_ids = (
            сформировать_идентификатор_единицы(steamid64, asset_id)
            for asset_id in iterator
        )
        return self._менеджер_резервов.зарезервировать_точные_единицы(
            заказ, резерв_id, unit_ids
        )

    def зарезервировать_наборы(
        self,
        заказ: Заказ,
        резерв_id: str,
        steamid64: str,
        asset_ids: Iterable[str | int],
    ) -> Резерв:
        """Зарезервировать ровно пять Steam assets на каждый набор заказа."""
        if isinstance(asset_ids, (str, bytes)):
            raise ValueError("Steam asset ID должны быть переданы отдельным списком")
        try:
            selected_assets = tuple(asset_ids)
        except TypeError:
            raise ValueError("Steam asset ID должны быть итерируемыми") from None
        expected_count = заказ.количество * КАРТ_НА_НАБОРЕ
        if len(selected_assets) != expected_count:
            raise ValueError("Требуется пять Steam asset ID на каждый набор заказа")
        if len(set(selected_assets)) != len(selected_assets):
            raise ValueError("В выбранном Steam-комплекте повторяется asset ID")
        return self.зарезервировать_активы(
            заказ, резерв_id, steamid64, selected_assets
        )

    def зарезервировать_наборы_для_сессии(
        self,
        заказ: Заказ,
        резерв_id: str,
        реестр_сессий: SteamSessionRegistry,
        steamid64: str,
        asset_ids: Iterable[str | int],
    ) -> Резерв:
        """Проверить живую сессию выбранного аккаунта до создания резерва."""
        session = self._получить_подтверждённую_сессию(реестр_сессий, steamid64)
        return self.зарезервировать_наборы(
            заказ, резерв_id, session.steamid64, asset_ids,
        )

    @classmethod
    def восстановить_профиль_резерва(
        cls,
        резерв: Резерв,
        реестр_сессий: SteamSessionRegistry,
    ) -> SteamReservationProfile:
        """Восстановить владельца и активы только из сохранённого резерва.

        Метод не выбирает другой аккаунт, не резервирует товар и не вызывает
        Steam/ASF. После перезапуска профиль определяется по точным unit ID;
        продолжается работа только при подтверждённой сессии этого владельца.
        """
        if not isinstance(резерв, Резерв):
            raise ValueError("Для восстановления требуется сохранённый Steam-резерв")
        if not резерв.единицы:
            raise ValueError("Steam-резерв не содержит складских единиц")

        steamid64: str | None = None
        asset_ids: list[str] = []
        for unit_id in резерв.единицы:
            try:
                reference = разобрать_идентификатор_единицы(unit_id)
            except (TypeError, ValueError):
                raise ValueError("Steam-резерв содержит некорректный unit ID") from None
            if сформировать_идентификатор_единицы(
                reference.steamid64, reference.asset_id,
            ) != unit_id:
                raise ValueError("Steam-резерв содержит неканонический unit ID")
            if steamid64 is None:
                steamid64 = reference.steamid64
            elif reference.steamid64 != steamid64:
                raise ValueError("Steam-резерв относится к нескольким Steam-аккаунтам")
            asset_ids.append(reference.asset_id)

        if len(asset_ids) != len(set(asset_ids)):
            raise ValueError("Steam-резерв содержит повторный asset ID")
        session = cls._получить_подтверждённую_сессию(реестр_сессий, steamid64)
        return SteamReservationProfile(session.steamid64, tuple(asset_ids))

    @staticmethod
    def _получить_подтверждённую_сессию(
        реестр_сессий: SteamSessionRegistry,
        steamid64: str,
    ):
        if not isinstance(реестр_сессий, SteamSessionRegistry):
            raise ValueError("Для операции Steam нужен реестр проверенных web-сессий")
        try:
            session = реестр_сессий.get(steamid64)
        except ValueError:
            session = None
        if session is None or session.steamid64 != steamid64:
            raise ValueError("Steam web-сессия не подтверждена для выбранного аккаунта")
        return session

    @classmethod
    def asset_ids_для_резерва_сессии(
        cls,
        резерв: Резерв,
        реестр_сессий: SteamSessionRegistry,
        steamid64: str,
    ) -> tuple[str, ...]:
        """Разрешить чтение asset ID только при активной сессии того же профиля."""
        session = cls._получить_подтверждённую_сессию(реестр_сессий, steamid64)
        return cls.asset_ids_для_резерва(резерв, session.steamid64)

    @staticmethod
    def asset_ids_для_резерва(резерв: Резерв, steamid64: str) -> tuple[str, ...]:
        """Вернуть Steam asset ID только если весь резерв принадлежит аккаунту."""
        if not isinstance(резерв, Резерв):
            raise ValueError("Для преобразования требуется резерв торгового ядра")
        expected_account = разобрать_идентификатор_единицы(
            сформировать_идентификатор_единицы(steamid64, "1")
        ).steamid64
        asset_ids: list[str] = []
        for unit_id in резерв.единицы:
            reference = разобрать_идентификатор_единицы(unit_id)
            if reference.steamid64 != expected_account:
                raise ValueError("Складская единица не принадлежит выбранному Steam-аккаунту")
            asset_ids.append(reference.asset_id)
        if not asset_ids or len(asset_ids) != len(set(asset_ids)):
            raise ValueError("Резерв Steam содержит пустой или повторный asset ID")
        return tuple(asset_ids)
