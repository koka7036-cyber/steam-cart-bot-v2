"""Фильтрация старого кэша Steam по состоянию общего склада без записи в него."""
from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any

from services.sqlite_trading_read_model import (
    ОшибкаЧтенияСводкиСклада,
    _снимок_склада_steam,
)
from services.steam_account_inventory import отфильтровать_классы_кэша_steam
from services.steam_asset_identity import (
    разобрать_идентификатор_единицы,
    сформировать_идентификатор_единицы,
)


def исключить_занятые_ядром_steam(cache: dict[str, Any], db_path: str | Path) -> dict[str, Any]:
    """Вернуть копию кэша без занятых единиц владельца. Ошибки склада запрещают выдачу."""
    path = Path(db_path).expanduser()
    # Сломанная ссылка тоже считается существующим, но неподтверждённым складом.
    if path.is_symlink() or getattr(path.lstat() if path.exists() else None, "st_file_attributes", 0) & 0x400:
        raise ValueError("Недопустимый путь к складу Steam")
    if not path.exists():
        return cache
    try:
        if not isinstance(cache, dict) or not isinstance(cache.get("games"), dict):
            raise ValueError("Некорректный кэш Steam")
        owner = cache.get("steamid64")
        сформировать_идентификатор_единицы(owner, "1")
        with _снимок_склада_steam(path) as db:
            if db is None:
                raise ValueError("Склад Steam исчез во время чтения")
            rows = db.execute("""
                SELECT u.unit_id, u.state, u.reservation_id, u.order_platform, u.order_id,
                       u.product_id, r.state AS reservation_state,
                       r.order_platform AS reservation_platform, r.order_id AS reservation_order,
                       r.product_id AS reservation_product, r.unit_count,
                       ru.unit_id AS linked_unit,
                       EXISTS (
                           SELECT 1 FROM reservation_units history
                           JOIN reservations active ON active.reservation_id = history.reservation_id
                           WHERE history.unit_id = u.unit_id AND active.state != 'released'
                       ) AS active_link,
                       (SELECT COUNT(*) FROM reservation_units members
                        WHERE members.reservation_id = r.reservation_id) AS member_count
                FROM inventory_units u
                LEFT JOIN reservations r ON r.reservation_id = u.reservation_id
                LEFT JOIN reservation_units ru ON ru.reservation_id = u.reservation_id
                    AND ru.unit_id = u.unit_id
                WHERE u.unit_id GLOB ?
            """, (f"steam-card:v1:{owner}:*",)).fetchall()
            blocked = set()
            for row in rows:
                ref = разобрать_идентификатор_единицы(row["unit_id"])
                if ref.steamid64 != owner:
                    raise ValueError("Владелец единицы Steam не подтверждён")
                state = row["state"]
                if state == "available":
                    if row["active_link"] or any(
                        row[key] is not None for key in ("reservation_id", "order_platform", "order_id")
                    ):
                        raise ValueError("Состояние единицы Steam не подтверждено")
                    continue
                if state not in {"reserved", "consumed", "manual_review"}:
                    raise ValueError("Неизвестное состояние единицы Steam")
                if (row["linked_unit"] is None or row["reservation_state"] != state
                        or row["unit_count"] != row["member_count"] or row["unit_count"] < 1
                        or row["order_platform"] != row["reservation_platform"]
                        or row["order_id"] != row["reservation_order"]
                        or row["product_id"] != row["reservation_product"]):
                    raise ValueError("Связь единицы Steam с резервом не подтверждена")
                blocked.add(ref.asset_id)
        games = {}
        seen = set()
        for game, groups in cache["games"].items():
            if not isinstance(groups, dict):
                raise ValueError("Некорректная группа карточек Steam")
            for name, assets in groups.items():
                if not isinstance(assets, list):
                    raise ValueError("Некорректный список карточек Steam")
                remaining = []
                for asset in assets:
                    unit = сформировать_идентификатор_единицы(owner, asset)
                    canonical = разобрать_идентификатор_единицы(unit).asset_id
                    if canonical in seen:
                        raise ValueError("Повторная карточка Steam")
                    seen.add(canonical)
                    if canonical not in blocked:
                        remaining.append(asset)
                if remaining:
                    games.setdefault(game, {})[name] = remaining
        result = {**cache, "games": games, "total_cards": sum(
            len(assets) for groups in games.values() for assets in groups.values()
        )}
        return отфильтровать_классы_кэша_steam(result)
    except (OSError, sqlite3.Error, ОшибкаЧтенияСводкиСклада, TypeError) as exc:
        raise ValueError("Склад Steam недоступен или не подтверждён") from exc
