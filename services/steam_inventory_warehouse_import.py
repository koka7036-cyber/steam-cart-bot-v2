"""Явный импорт сопоставленных Steam asset ID в общий локальный склад."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import math
import time

from services.sqlite_trading_store import (
    ОтчётСверкиЕдиниц,
    SQLiteТорговоеХранилище,
)
from services.steam_account_inventory import (
    SteamAccountInventorySnapshot,
    SteamInventoryCard,
)
from services.steam_asset_identity import разобрать_идентификатор_единицы
from services.steam_profile_snapshot_source import ПодтверждённыеСнимкиПрофилейSteam


_МАКСИМУМ_СНИМКОВЫХ_ЕДИНИЦ = 100_000
_МАКСИМУМ_ЗАПИСЕЙ_КАРТЫ = 10_000
_МАКСИМАЛЬНЫЙ_ВОЗРАСТ_СНИМКА_СЕКУНД = 120.0


@dataclass(frozen=True, slots=True)
class ОтчётИмпортаСнимковSteam:
    наблюдалось_единиц: int
    сопоставлено_единиц: int
    без_сопоставления: int
    сверка: ОтчётСверкиЕдиниц | None


def импортировать_снимки_steam_в_общий_склад(
    снимки: ПодтверждённыеСнимкиПрофилейSteam,
    карта_товаров: Mapping[str, str],
    хранилище: SQLiteТорговоеХранилище,
    *,
    применить: bool = False,
) -> ОтчётИмпортаСнимковSteam:
    """Сверить явную карту с подтверждёнными снимками и складом SQLite.

    По умолчанию операция является предпросмотром. Импортируются только
    обнаруженные сейчас unit ID из явно заданной карты. Неизвестные единицы
    игнорируются, а отсутствие единицы в снимке никогда не удаляет её со
    склада и не меняет резерв, потреблённое состояние или ручную проверку.
    Эта функция не обращается к ASF/Steam, не отправляет Trade Offers и не
    подключена к заказному runtime.
    """
    if type(применить) is not bool:
        raise ValueError("Нужен явный булев режим сверки склада")
    _owners, observed = проверить_снимки_steam(снимки)
    карта = _проверить_карту(карта_товаров)
    if not isinstance(хранилище, SQLiteТорговоеХранилище):
        raise ValueError("SQLite-хранилище общего склада не подтверждено")

    mapped = {
        unit_id: product_id
        for unit_id, product_id in карта.items()
        if unit_id in observed
    }
    if not mapped:
        return ОтчётИмпортаСнимковSteam(
            len(observed), 0, len(observed), None,
        )

    reconciliation = хранилище.сверить_единицы_товаров(
        mapped, применить=применить,
    )
    return ОтчётИмпортаСнимковSteam(
        наблюдалось_единиц=len(observed),
        сопоставлено_единиц=len(mapped),
        без_сопоставления=len(observed) - len(mapped),
        сверка=reconciliation,
    )


def проверить_снимки_steam(
    batch: ПодтверждённыеСнимкиПрофилейSteam,
) -> tuple[tuple[str, ...], frozenset[str]]:
    if not isinstance(batch, ПодтверждённыеСнимкиПрофилейSteam):
        raise ValueError("Пакет снимков Steam не подтверждён")
    names = batch.порядок_профилей
    owners = batch.steamid64_по_профилям
    snapshots = batch.снимки
    captured_at = batch.получено_монотонно
    if (
        isinstance(captured_at, bool)
        or not isinstance(captured_at, (int, float))
    ):
        raise ValueError("Время получения снимков Steam не подтверждено")
    try:
        captured_at = float(captured_at)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Время получения снимков Steam не подтверждено") from None
    if not math.isfinite(captured_at):
        raise ValueError("Время получения снимков Steam не подтверждено")
    age = time.monotonic() - captured_at
    if age < 0 or age > _МАКСИМАЛЬНЫЙ_ВОЗРАСТ_СНИМКА_СЕКУНД:
        raise ValueError("Пакет снимков Steam устарел; требуется свежая проверка")
    if (
        not isinstance(names, tuple)
        or not isinstance(owners, tuple)
        or not isinstance(snapshots, tuple)
        or not names
        or len(names) != len(owners)
        or len(owners) != len(snapshots)
        or any(not isinstance(name, str) or not name.strip() for name in names)
        or any(not isinstance(owner, str) for owner in owners)
        or len(set(names)) != len(names)
        or len(set(owners)) != len(owners)
    ):
        raise ValueError("Порядок профилей и снимки Steam не совпадают")

    seen: set[str] = set()
    for owner, snapshot in zip(owners, snapshots, strict=True):
        if not isinstance(owner, str):
            raise ValueError("Владелец снимка Steam не подтверждён")
        try:
            parsed_owner = разобрать_идентификатор_единицы(
                f"steam-card:v1:{owner}:1",
            ).steamid64
        except (TypeError, ValueError):
            raise ValueError("Владелец снимка Steam не подтверждён") from None
        if (
            parsed_owner != owner
            or not isinstance(snapshot, SteamAccountInventorySnapshot)
            or snapshot.steamid64 != owner
            or not isinstance(snapshot.cards, tuple)
        ):
            raise ValueError("Владелец снимка Steam не совпадает с профилем")
        if len(seen) + len(snapshot.cards) > _МАКСИМУМ_СНИМКОВЫХ_ЕДИНИЦ:
            raise ValueError("Снимок Steam превышает безопасный лимит единиц")
        for card in snapshot.cards:
            if not isinstance(card, SteamInventoryCard):
                raise ValueError("Снимок Steam содержит неподдерживаемую единицу")
            try:
                reference = разобрать_идентификатор_единицы(card.unit_id)
            except (TypeError, ValueError):
                raise ValueError("Снимок Steam содержит некорректный unit ID") from None
            if (
                reference.steamid64 != owner
                or reference.asset_id != card.asset_id
                or card.unit_id in seen
            ):
                raise ValueError("Владелец или идентификатор единицы Steam не совпадает")
            seen.add(card.unit_id)
    return owners, frozenset(seen)


def _проверить_карту(карта: Mapping[str, str]) -> dict[str, str]:
    if not isinstance(карта, Mapping) or len(карта) > _МАКСИМУМ_ЗАПИСЕЙ_КАРТЫ:
        raise ValueError("Карта товаров Steam не подтверждена")
    result: dict[str, str] = {}
    for unit_id, product_id in карта.items():
        if (
            not isinstance(unit_id, str)
            or not isinstance(product_id, str)
            or not product_id.strip()
        ):
            raise ValueError("Карта товаров Steam содержит некорректную запись")
        try:
            reference = разобрать_идентификатор_единицы(unit_id)
        except (TypeError, ValueError):
            raise ValueError("Карта товаров Steam содержит некорректный unit ID") from None
        if unit_id != f"steam-card:v1:{reference.steamid64}:{reference.asset_id}":
            raise ValueError("Карта товаров Steam содержит неканонический unit ID")
        result[unit_id] = product_id
    return result
