"""Подсчёт карт для предпросмотра, без резервирования и отправки."""
from pathlib import Path
import stat

from services.sqlite_trading_read_model import прочитать_резервы_профилей_steam, прочитать_состояния_единиц
from services.steam_account_inventory import SteamAccountInventorySnapshot, сформировать_кэш_инвентаря
from services.steam_account_inventory_projection import проектировать_остаток_аккаунта
from services.steam_route_advisory import прочитать_legacy_резервы_steam
from services.steam_set_product_rules import SteamSetProductRules, сформировать_карту_поступления_steam


def source_signature(path: Path | str) -> tuple[int, ...]:
    try:
        info = Path(path).lstat()
    except OSError:
        raise ValueError("Отсутствует источник данных для предпросмотра") from None
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError("Источник предпросмотра должен быть обычным файлом")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def preview_steam_move(
    snapshot: SteamAccountInventorySnapshot, rules: SteamSetProductRules,
    db_path: Path, orders_path: Path, vouchers_path: Path, *, now: float,
) -> dict[str, int]:
    """Вернуть одну причину на карту, сохраняя приоритет действующих резервов."""
    paths = (db_path, orders_path, vouchers_path)
    before = tuple(map(source_signature, paths))
    cache = сформировать_кэш_инвентаря(snapshot, now)
    for card in snapshot.cards:
        if card.asset_id.startswith("0") or (card.tradable is not None and type(card.tradable) is not bool):
            raise ValueError("Некорректная запись снимка")
    units = сформировать_карту_поступления_steam(snapshot, rules)
    ledgers = прочитать_legacy_резервы_steam(orders_path, vouchers_path, strict=True)
    filtered = проектировать_остаток_аккаунта(cache, snapshot.steamid64, *ledgers, strict=True)
    free = {asset for game in filtered["games"].values() for ids in game.values() for asset in ids}
    if units:
        states = прочитать_состояния_единиц(db_path, units)
    else:
        # Даже при пустом снимке не подтверждаем нулевые итоги по повреждённой базе.
        holds = прочитать_резервы_профилей_steam(db_path, (snapshot.steamid64,))
        states = {} if holds is not None else None
    if states is None or before != tuple(map(source_signature, paths)):
        raise ValueError("Данные склада изменились, повторите проверку")

    counts = {"всего": len(snapshot.cards), "кандидаты": 0, "резерв": 0, "проверка": 0,
              "ограничение": 0, "нет_метки": 0, "не_учтены": 0, "исключены": 0}
    for card in snapshot.cards:
        state = states.get(card.unit_id)
        if state == "reserved":
            key = "резерв"
        elif state == "manual_review":
            key = "проверка"
        elif state == "consumed" or card.asset_id not in free:
            key = "исключены"
        elif state != "available":
            key = "не_учтены"
        elif card.tradable is False:
            key = "ограничение"
        elif card.tradable is not True:
            key = "нет_метки"
        else:
            key = "кандидаты"
        counts[key] += 1
    return counts
