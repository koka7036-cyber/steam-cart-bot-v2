"""Проверка точного резерва FunPay и загрузка сессии его владельца."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from services.steam_asset_identity import разобрать_идентификатор_единицы
from services.steam_inventory_reservation_adapter import SteamInventoryReservationAdapter, SteamReservationProfile
from services.steam_profile_snapshot_source import ПодтверждённыеСнимкиПрофилейSteam
from services.steam_session_file_source import SteamSessionFileSource
from services.steam_session_registry import SteamSessionRegistry
from services.steam_set_product_rules import SteamSetProductRules, проверить_состав_набора_steam
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import Заказ, СостояниеЗаказа, СостояниеРезерва


def проверить_резерв_и_снимок_funpay(
    заказ: Заказ, запись: Mapping, хранилище: SQLiteТорговоеХранилище,
    снимки: ПодтверждённыеСнимкиПрофилейSteam, правила: SteamSetProductRules,
) -> SteamReservationProfile:
    """Сверить сохранённый резерв без записи и без обращения к Steam.

    Результат служит предварительной проверкой. Перед отправкой вызывающая
    сторона обязана повторно проверить актуальный журнал и резерв под блокировкой.
    """
    if not isinstance(заказ, Заказ) or заказ.площадка != "FunPay":
        raise ValueError("Нужен нормализованный заказ FunPay")
    if not isinstance(запись, Mapping) or not isinstance(хранилище, SQLiteТорговоеХранилище):
        raise ValueError("Журнал или хранилище FunPay недоступны")
    if (запись.get("key") != f"fp-order-{заказ.идентификатор}"
            or запись.get("funpay_order_number") != заказ.идентификатор
            or заказ.ключ_идемпотентности != f"FunPay:{заказ.идентификатор}"
            or запись.get("status") not in {"reserved", "sending"}
            or запись.get("funpay_refunded")
            or type(запись.get("sets_total")) is not int
            or запись["sets_total"] != заказ.количество):
        raise ValueError("Запись FunPay не соответствует активному заказу")
    link = запись.get("core_reservation_id")
    if not isinstance(link, str) or not link or link != link.strip():
        raise ValueError("В записи FunPay отсутствует связь с резервом ядра")
    reserve = хранилище.получить_резерв(link)
    saved = хранилище.получить_заказ("FunPay", заказ.идентификатор)
    if (reserve is None or reserve.состояние is not СостояниеРезерва.СОЗДАН
            or reserve.заказ_id != f"FunPay:{заказ.идентификатор}"
            or reserve.товар_id != заказ.товар_id
            or saved is None or saved.товар_id != заказ.товар_id
            or saved.количество != заказ.количество
            or saved.ключ_идемпотентности != заказ.ключ_идемпотентности
            or saved.состояние not in {СостояниеЗаказа.РЕЗЕРВ_СОЗДАН, СостояниеЗаказа.ВЫДАЁТСЯ}):
        raise ValueError("Резерв ядра не соответствует активному заказу FunPay")
    legacy = запись.get("reservation")
    if not isinstance(legacy, Mapping):
        raise ValueError("В журнале FunPay отсутствует сохранённый резерв")
    try:
        owner = разобрать_идентификатор_единицы(reserve.единицы[0]).steamid64
        assets = SteamInventoryReservationAdapter.asset_ids_для_резерва(reserve, owner)
    except (IndexError, TypeError, ValueError):
        raise ValueError("Steam-резерв не подтверждён") from None
    raw_assets = legacy.get("asset_ids")
    if (legacy.get("steamid64") != owner or not isinstance(raw_assets, (list, tuple))
            or any(type(asset) is not str for asset in raw_assets) or tuple(raw_assets) != assets):
        raise ValueError("Резерв Steam в журнале FunPay не совпадает с резервом ядра")
    проверить_состав_набора_steam(снимки, правила, заказ.товар_id, owner, assets, заказ.количество)
    return SteamReservationProfile(owner, assets)


def загрузить_сессию_резерва(
    профиль: SteamReservationProfile, каталог: str | Path, реестр: SteamSessionRegistry,
) -> None:
    """Загрузить только сессию владельца проверенного резерва. Без запасного аккаунта."""
    if not isinstance(профиль, SteamReservationProfile) or not isinstance(реестр, SteamSessionRegistry):
        raise ValueError("Нужны профиль резерва и реестр Steam-сессий")
    if not SteamSessionFileSource(каталог, реестр).загрузить(профиль.steamid64):
        raise ValueError("Файл Steam-сессии владельца резерва отсутствует")
