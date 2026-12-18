"""Read-only Steam account route recommendations over explicit stock sources."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import json
import math
from pathlib import Path
import stat
from typing import Any

from services.steam_account_inventory import (
    SteamAccountInventorySnapshot,
    проверить_класс_steam,
    сформировать_кэш_инвентаря,
)
from services.steam_account_inventory_projection import проецировать_остатки_снимков
from services.steam_asset_identity import сформировать_идентификатор_единицы
from services.sqlite_trading_read_model import прочитать_состояния_единиц
from services.steam_set_product_rules import SteamSetProductRules


_MAX_VOUCHER_LEDGER_BYTES = 8 * 1024 * 1024


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Локальный журнал резервов содержит повторяющиеся поля")
        result[key] = value
    return result


def _read_vouchers(path: str | Path) -> dict[str, Any]:
    target = Path(path).expanduser()
    try:
        if not target.exists():
            if target.is_symlink():
                raise ValueError
            return {}
        info = target.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or target.is_symlink()
            or getattr(info, "st_file_attributes", 0) & 0x400
            or info.st_size > _MAX_VOUCHER_LEDGER_BYTES
        ):
            raise ValueError
        with target.open("rb") as handle:
            raw = handle.read(_MAX_VOUCHER_LEDGER_BYTES + 1)
        if len(raw) > _MAX_VOUCHER_LEDGER_BYTES:
            raise ValueError
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_json_keys)
        if not isinstance(data, dict):
            raise ValueError
        admin_id = data.get("admin_id")
        if admin_id is not None and (
            isinstance(admin_id, bool)
            or not isinstance(admin_id, int)
            or not 0 < admin_id < (1 << 63)
        ):
            raise ValueError
        vouchers = data.get("vouchers", {})
        if not isinstance(vouchers, dict):
            raise ValueError
        return vouchers
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError, TypeError, ValueError):
        raise ValueError("Локальный журнал ваучеров недоступен или повреждён") from None


def прочитать_legacy_резервы_steam(
    путь_funpay: str | Path,
    путь_ваучеров: str | Path,
) -> tuple[dict[str, Any], dict[str, Any], list[str], dict[str, list[str]]]:
    """Read legacy holds and sold tombstones without importing bot runtime."""
    from funpay_orders import (
        collect_consumed_asset_ids,
        collect_consumed_asset_ids_by_steamid,
    )
    from services.dashboard_order_read_model import _read_ledger

    ledger = _read_ledger(путь_funpay, "funpay_ledger")
    orders = ledger.get("orders")
    if not isinstance(orders, dict):
        raise ValueError("Локальный журнал FunPay не подтверждён")
    vouchers = _read_vouchers(путь_ваучеров)
    consumed = collect_consumed_asset_ids(
        orders, ledger.get("consumed_asset_ids", ()),
    )
    by_owner = collect_consumed_asset_ids_by_steamid(
        orders, ledger.get("consumed_asset_ids_by_steamid", {}),
    )
    if consumed is None or by_owner is None:
        raise ValueError("Списанные Steam-единицы не подтверждены")
    return orders, vouchers, consumed, by_owner


@dataclass(frozen=True, slots=True)
class РекомендацияМаршрутаSteam:
    """Advisory result without asset IDs; this object never reserves stock."""

    steamid64: str | None
    доступно_наборов: int
    запрошено_наборов: int
    доступно_карт: int
    требуется_карт: int


def предпросмотреть_маршрут_steam(
    снимки: tuple[SteamAccountInventorySnapshot, ...],
    порядок_аккаунтов: Iterable[str],
    правила: SteamSetProductRules,
    товар_id: str,
    количество: int,
    путь_ядра: str | Path,
    *,
    заказы: Mapping[str, Any],
    ваучеры: Mapping[str, Any],
    проданные_asset_id: list[str] | tuple[str, ...],
    проданные_asset_id_по_владельцам: Mapping[str, Any],
    сейчас: int | float,
    исключить_steamid64: str | None = None,
) -> РекомендацияМаршрутаSteam:
    """Recommend the first profile with a complete set in the confirmed stock intersection.

    Caller must obtain complete fresh ASF snapshots and confirm each snapshot's
    configured SteamID64 binding before calling. This function further excludes
    legacy FunPay/voucher holds and requires each candidate unit to exist in the
    core SQLite warehouse as ``available``. Missing or blocked core units are
    never treated as stock. No database or ledger is changed.
    """
    if not isinstance(снимки, tuple) or not снимки:
        raise ValueError("Для маршрута нужны полные снимки Steam")
    if not isinstance(правила, SteamSetProductRules):
        raise ValueError("Правила наборов Steam не подтверждены")
    if not isinstance(товар_id, str) or товар_id not in правила.товары():
        raise ValueError("У товара нет подтверждённых правил Steam")
    if type(количество) is not int or not 1 <= количество <= 5:
        raise ValueError("Количество наборов должно быть от 1 до 5")
    if (
        isinstance(сейчас, bool)
        or not isinstance(сейчас, (int, float))
        or not math.isfinite(сейчас)
    ):
        raise ValueError("Время снимка Steam задано некорректно")
    if not isinstance(заказы, Mapping) or not isinstance(ваучеры, Mapping):
        raise ValueError("Журналы резервов Steam не подтверждены")
    if not isinstance(проданные_asset_id, (list, tuple)) or not isinstance(
        проданные_asset_id_по_владельцам, Mapping,
    ):
        raise ValueError("Списки проданных Steam-единиц не подтверждены")
    if исключить_steamid64 is not None:
        try:
            сформировать_идентификатор_единицы(исключить_steamid64, "1")
        except (TypeError, ValueError):
            raise ValueError("Исключаемый Steam-профиль задан некорректно") from None

    snapshots_by_owner: dict[str, SteamAccountInventorySnapshot] = {}
    unit_to_product: dict[str, str] = {}
    target_classes = set(правила.классы(товар_id))
    for snapshot in снимки:
        if not isinstance(snapshot, SteamAccountInventorySnapshot):
            raise ValueError("Набор содержит некорректный снимок Steam")
        сформировать_кэш_инвентаря(snapshot, сейчас)
        owner = snapshot.steamid64
        if owner in snapshots_by_owner:
            raise ValueError("В снимках Steam повторяется профиль")
        snapshots_by_owner[owner] = snapshot
        seen_units: set[str] = set()
        for card in snapshot.cards:
            if card.unit_id in seen_units:
                raise ValueError("В снимке Steam повторяется складская единица")
            seen_units.add(card.unit_id)
            if card.class_id is None or card.instance_id is None:
                continue
            identity = проверить_класс_steam(card.class_id, card.instance_id)
            if identity in target_classes:
                unit_to_product[card.unit_id] = товар_id

    try:
        order = tuple(порядок_аккаунтов)
    except TypeError:
        raise ValueError("Порядок Steam-профилей задан некорректно") from None
    if (
        not order
        or any(not isinstance(owner, str) for owner in order)
        or len(order) != len(snapshots_by_owner)
        or len(set(order)) != len(order)
        or set(order) != set(snapshots_by_owner)
    ):
        raise ValueError("Порядок профилей не совпадает с полными снимками Steam")

    # Apply every legacy ledger before consulting the transactional warehouse.
    projected = проецировать_остатки_снимков(
        снимки,
        сейчас,
        orders=заказы,
        vouchers=ваучеры,
        consumed_asset_ids=проданные_asset_id,
        consumed_asset_ids_by_steamid=проданные_asset_id_по_владельцам,
    )
    if not unit_to_product:
        return РекомендацияМаршрутаSteam(
            steamid64=None,
            доступно_наборов=0,
            запрошено_наборов=количество,
            доступно_карт=0,
            требуется_карт=количество * len(target_classes),
        )
    states = прочитать_состояния_единиц(путь_ядра, unit_to_product)
    if states is None:
        raise ValueError("Общий склад Steam ещё не содержит подтверждённую базу")

    allowed_units = {
        unit_id for unit_id, product_id in unit_to_product.items()
        if product_id == товар_id and states.get(unit_id) == "available"
    }
    cards_by_owner: dict[str, dict[tuple[str, str], list[str]]] = {}
    for owner in order:
        snapshot = snapshots_by_owner[owner]
        available_units: set[str] = set()
        for cards in projected[owner].get("games", {}).values():
            if not isinstance(cards, Mapping):
                raise ValueError("Проекция Steam повреждена")
            for assets in cards.values():
                if not isinstance(assets, list):
                    raise ValueError("Проекция Steam повреждена")
                for asset_id in assets:
                    unit_id = f"steam-card:v1:{owner}:{asset_id}"
                    if unit_id in allowed_units:
                        available_units.add(unit_id)

        by_class = {identity: [] for identity in target_classes}
        for card in snapshot.cards:
            if card.unit_id not in available_units:
                continue
            if card.class_id is None or card.instance_id is None:
                continue
            identity = проверить_класс_steam(card.class_id, card.instance_id)
            if identity in by_class:
                by_class[identity].append(card.unit_id)
        cards_by_owner[owner] = by_class

    for owner in order:
        if owner == исключить_steamid64:
            continue
        by_class = cards_by_owner[owner]
        complete_sets = min(len(by_class[identity]) for identity in target_classes)
        if complete_sets >= количество:
            required_cards = количество * len(target_classes)
            return РекомендацияМаршрутаSteam(
                steamid64=owner,
                доступно_наборов=complete_sets,
                запрошено_наборов=количество,
                доступно_карт=sum(len(units) for units in by_class.values()),
                требуется_карт=required_cards,
            )

    best_sets = max(
        (
            min(len(cards[identity]) for identity in target_classes)
            for owner, cards in cards_by_owner.items()
            if owner != исключить_steamid64
        ),
        default=0,
    )
    best_cards = max(
        (
            sum(len(units) for units in cards.values())
            for owner, cards in cards_by_owner.items()
            if owner != исключить_steamid64
        ),
        default=0,
    )
    return РекомендацияМаршрутаSteam(
        steamid64=None,
        доступно_наборов=best_sets,
        запрошено_наборов=количество,
        доступно_карт=best_cards,
        требуется_карт=количество * len(target_classes),
    )
