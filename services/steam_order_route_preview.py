"""Read-only preflight combining a FunPay recipient attestation and Steam route advisory."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from services.steam_account_inventory import SteamAccountInventorySnapshot
from services.steam_recipient_evidence import подтвердить_получателя_funpay
from services.steam_route_advisory import предпросмотреть_маршрут_steam
from services.steam_set_product_rules import SteamSetProductRules
from services.trading_core import Заказ


@dataclass(frozen=True, slots=True)
class ПредварительныйМаршрутЗаказаSteam:
    """Safe summary; identifiers, inventory units and trade data are omitted."""

    аттестация_совпала_со_снимком_заказа: bool
    маршрут_доступен: bool
    доступно_наборов: int
    запрошено_наборов: int
    доступно_карт: int
    требуется_карт: int
    текущий_trade_url_проверен: bool = False
    резерв_создан: bool = False
    trade_offer_отправлен: bool = False


def предпросмотреть_маршрут_заказа_funpay(
    заказ: Заказ,
    запись: Mapping[str, Any],
    partner_id: object,
    снимки: tuple[SteamAccountInventorySnapshot, ...],
    порядок_аккаунтов: tuple[str, ...],
    правила: SteamSetProductRules,
    товар_id: str,
    количество: int,
    путь_ядра: str | Path,
    *,
    заказы: Mapping[str, Any],
    ваучеры: Mapping[str, Any],
    проданные_asset_id: list[str] | tuple[str, ...],
    проданные_asset_id_по_владельцам: Mapping[str, Any],
    сейчас: int,
) -> ПредварительныйМаршрутЗаказаSteam:
    """Preview a seller route for an attested order without reserving or sending.

    ``partner_id`` must come from a fresh, independent read of the current
    marketplace order. The returned status only says that it matches the
    saved operator attestation; it does not validate a current trade URL or
    Steam Trade Offer. Callers must also provide complete, freshly bound ASF
    snapshots. No input file or database is modified.
    """
    if not isinstance(заказ, Заказ):
        raise ValueError("Для маршрута нужен нормализованный заказ FunPay")
    if заказ.товар_id != товар_id or заказ.количество != количество:
        raise ValueError("Параметры маршрута не совпадают с текущим заказом")
    if type(количество) is not int or not 1 <= количество <= 5:
        raise ValueError("Количество наборов должно быть от 1 до 5")
    if (
        not isinstance(правила, SteamSetProductRules)
        or not isinstance(товар_id, str)
        or товар_id not in правила.товары()
    ):
        raise ValueError("У товара нет подтверждённых правил Steam")
    if not isinstance(снимки, tuple) or not снимки:
        raise ValueError("Для маршрута нужны полные снимки Steam")
    if isinstance(порядок_аккаунтов, (str, bytes)) or not isinstance(порядок_аккаунтов, tuple):
        raise ValueError("Порядок Steam-аккаунтов должен быть отдельным кортежем")
    if any(not isinstance(owner, str) for owner in порядок_аккаунтов):
        raise ValueError("Steam-профиль должен иметь тип SteamID64")

    получатель = подтвердить_получателя_funpay(
        заказ, запись, partner_id, сейчас=сейчас,
    )
    record_key = f"fp-order-{заказ.идентификатор}"
    saved_record = заказы.get(record_key) if isinstance(заказы, Mapping) else None
    if not isinstance(saved_record, Mapping) or dict(saved_record) != dict(запись):
        raise ValueError("Запись заказа не совпадает с текущим журналом FunPay")
    if (
        ("reservation" in запись and запись.get("reservation") is not None)
        or запись.get("manual_review_reason")
    ):
        raise ValueError("Заказ зарезервирован или требует ручной проверки")

    # Validate the complete account snapshot set, but never select the buyer as sender.
    recommendation = предпросмотреть_маршрут_steam(
        снимки,
        порядок_аккаунтов,
        правила,
        товар_id,
        количество,
        путь_ядра,
        заказы=заказы,
        ваучеры=ваучеры,
        проданные_asset_id=проданные_asset_id,
        проданные_asset_id_по_владельцам=проданные_asset_id_по_владельцам,
        сейчас=сейчас,
        исключить_steamid64=получатель.steamid64,
    )

    return ПредварительныйМаршрутЗаказаSteam(
        аттестация_совпала_со_снимком_заказа=True,
        маршрут_доступен=recommendation.steamid64 is not None,
        доступно_наборов=recommendation.доступно_наборов,
        запрошено_наборов=recommendation.запрошено_наборов,
        доступно_карт=recommendation.доступно_карт,
        требуется_карт=recommendation.требуется_карт,
    )
