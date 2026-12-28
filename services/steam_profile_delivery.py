"""Безопасное связывание резерва Steam-профиля с проверенным получателем FunPay."""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any
from pathlib import Path

from services.steam_inventory_reservation_adapter import (
    SteamInventoryReservationAdapter,
)
from services.steam_profile_snapshot_source import ПодтверждённыеСнимкиПрофилейSteam
from services.steam_set_product_rules import SteamSetProductRules, проверить_состав_набора_steam
from services.steam_recipient_evidence import подтвердить_получателя_funpay
from services.steam_session_registry import SteamSessionRegistry
from services.steam_web_identity import SteamVerifiedSessionRegistry
from services.steam_reserved_session import проверить_резерв_и_снимок_funpay, загрузить_сессию_резерва
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_trade_adapter import SteamTradeAdapter
from services.steam_trade_response import РезультатОтветаSteam
from services.trading_core import Выдача, Заказ, СостояниеРезерва, СостояниеВыдачи


def создать_предложение_для_подтверждённого_резерва(
    *,
    заказ: Заказ,
    запись_funpay: Mapping[str, Any],
    хранилище: SQLiteТорговоеХранилище,
    адаптер_резерва: SteamInventoryReservationAdapter,
    реестр_сессий: SteamSessionRegistry,
    адаптер_выдачи: SteamTradeAdapter,
    данные_формы: dict[str, Any],
    заголовки: dict[str, str],
    правила_steam: SteamSetProductRules,
    снимки_steam: ПодтверждённыеСнимкиПрофилейSteam,
    попытка: Выдача,
    сейчас: int | None = None,
    каталог_сессий: str | Path | None = None,
) -> РезультатОтветаSteam:
    """Создать ровно одно предложение по durable резерву и аттестации заказа.

    Проверки проходят до сетевого адаптера: текущая запись FunPay должна
    содержать независимую отметку оператора, legacy-резерв обязан совпадать
    с резервом ядра, а выбранная проверенная сессия — владеть всеми активами.
    Вызывающая сторона обязана перечитать запись под FunPay lock непосредственно
    перед вызовом: этот модуль сам не загружает JSON-ledger и не управляет lock.
    Функция не включает live-транспорт; его разрешение задаётся отдельно при
    создании SteamProfileTradeTransport и по умолчанию выключено.
    """
    if not isinstance(заказ, Заказ) or заказ.площадка != "FunPay":
        raise ValueError("Для профильной выдачи нужен нормализованный заказ FunPay")
    if not isinstance(запись_funpay, Mapping):
        raise ValueError("Текущая запись FunPay недоступна")
    if not isinstance(хранилище, SQLiteТорговоеХранилище):
        raise ValueError("Надёжное хранилище торгового ядра недоступно")
    reservation_id = запись_funpay.get("core_reservation_id")
    if not isinstance(reservation_id, str) or not reservation_id.strip():
        raise ValueError("В записи FunPay отсутствует связь с резервом ядра")
    резерв = хранилище.получить_резерв(reservation_id)
    if резерв is None or резерв.состояние is not СостояниеРезерва.СОЗДАН:
        raise ValueError("Steam-резерв отсутствует или уже не активен")
    expected_order_id = f"{заказ.площадка}:{заказ.идентификатор}"
    if резерв.заказ_id != expected_order_id or резерв.товар_id != заказ.товар_id:
        raise ValueError("Steam-резерв не соответствует заказу FunPay")
    сохранённый_заказ = хранилище.получить_заказ(заказ.площадка, заказ.идентификатор)
    if (сохранённый_заказ is None or сохранённый_заказ.товар_id != заказ.товар_id
            or сохранённый_заказ.количество != заказ.количество
            or сохранённый_заказ.ключ_идемпотентности != заказ.ключ_идемпотентности):
        raise ValueError("Заказ Steam не совпадает с сохранённым заказом ядра")
    if (type(попытка) is not Выдача or попытка.заказ_id != expected_order_id
            or попытка.резерв_id != reservation_id
            or попытка.состояние is not СостояниеВыдачи.ВЫПОЛНЯЕТСЯ):
        raise ValueError("Активная попытка выдачи Steam не подтверждена")
    if not isinstance(адаптер_резерва, SteamInventoryReservationAdapter):
        raise ValueError("Адаптер точного резерва Steam недоступен")
    if not isinstance(реестр_сессий, SteamSessionRegistry):
        raise ValueError("Реестр проверенных Steam-сессий недоступен")
    if not isinstance(адаптер_выдачи, SteamTradeAdapter):
        raise ValueError("Профильный адаптер выдачи Steam недоступен")
    if запись_funpay.get("status") != "sending":
        raise ValueError("Заказ FunPay не находится в состоянии отправки")

    partner_id = запись_funpay.get("steam_trade_partner_id")
    получатель = подтвердить_получателя_funpay(
        заказ, запись_funpay, partner_id, сейчас=сейчас,
    )
    if каталог_сессий is not None:
        if (not isinstance(реестр_сессий, SteamVerifiedSessionRegistry)
                or not адаптер_выдачи.использует_реестр_профиля(реестр_сессий)):
            raise ValueError("Для загрузки файла нужен общий реестр с проверкой личности Steam")
        проверенный_профиль = проверить_резерв_и_снимок_funpay(
            заказ, запись_funpay, хранилище, снимки_steam, правила_steam,
        )
        загрузить_сессию_резерва(проверенный_профиль, каталог_сессий, реестр_сессий)
    профиль = адаптер_резерва.восстановить_профиль_резерва(резерв, реестр_сессий)

    legacy_reservation = запись_funpay.get("reservation")
    if not isinstance(legacy_reservation, Mapping):
        raise ValueError("В журнале FunPay отсутствует сохранённый резерв")
    legacy_assets = legacy_reservation.get("asset_ids")
    if (
        legacy_reservation.get("steamid64") != профиль.steamid64
        or not isinstance(legacy_assets, (list, tuple))
        or any(not isinstance(asset, str) or not asset.isascii() or not asset.isdigit()
               for asset in legacy_assets)
        or tuple(legacy_assets) != профиль.asset_ids
    ):
        raise ValueError("Резерв Steam в журнале FunPay не совпадает с резервом ядра")
    проверить_состав_набора_steam(
        снимки_steam, правила_steam, заказ.товар_id, профиль.steamid64,
        профиль.asset_ids, заказ.количество,
    )

    if not isinstance(данные_формы, dict) or not isinstance(заголовки, dict):
        raise ValueError("Форма и заголовки Steam заданы некорректно")
    try:
        trade_offer = json.loads(данные_формы.get("json_tradeoffer", ""))
    except (TypeError, ValueError):
        raise ValueError("Состав предложения Steam не удалось проверить") from None
    own_side = trade_offer.get("me") if isinstance(trade_offer, dict) else None
    buyer_side = trade_offer.get("them") if isinstance(trade_offer, dict) else None
    own_assets = own_side.get("assets") if isinstance(own_side, dict) else None
    if not isinstance(own_assets, list):
        raise ValueError("Состав активов предложения Steam задан некорректно")
    offered_assets = tuple(
        item.get("assetid") if isinstance(item, dict) else None
        for item in own_assets
    )
    if (
        any(not isinstance(asset, str) or not asset.isascii() or not asset.isdigit()
            for asset in offered_assets)
        or len(offered_assets) != len(set(offered_assets))
        or set(offered_assets) != set(профиль.asset_ids)
        or any(
            not isinstance(item, dict)
            or type(item.get("appid")) is not int
            or item.get("appid") != 753
            or str(item.get("contextid")) != "6"
            or type(item.get("amount")) is not int
            or item.get("amount") != 1
            for item in own_assets
        )
        or own_side.get("currency") != []
        or not isinstance(buyer_side, dict)
        or buyer_side.get("assets") != []
        or buyer_side.get("currency") != []
    ):
        raise ValueError("Состав предложения Steam не совпадает с точным резервом")
    if данные_формы.get("partner") != получатель.steamid64:
        raise ValueError("Получатель формы Steam не совпадает с аттестацией заказа")

    if not хранилище.заявить_отправку_steam(попытка):
        raise ValueError("Отправка Steam уже заявлена или попытка выдачи не подтверждена")

    return адаптер_выдачи.create_offer_for_account(
        steamid64=профиль.steamid64,
        expected_recipient_steamid64=получатель.steamid64,
        data=данные_формы,
        headers=заголовки,
    )
