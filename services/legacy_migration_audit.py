"""Предварительная проверка legacy заказов FunPay и Steam inventory без записи."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import stat
import sqlite3
from typing import Any


_ИЗВЕСТНЫЕ_СОСТОЯНИЯ = {
    "new", "awaiting_input", "input_received", "reserved", "review",
    "retry_required", "sending", "delivery_uncertain", "offer_sent",
    "offer_pending_confirmation", "completion_review", "refund_review",
    "completed", "delivered", "cancelled", "refunded", "refunded_cancelled",
}
_АКТИВНЫЕ_СОСТОЯНИЯ = {
    "awaiting_input", "input_received", "reserved", "review", "retry_required",
    "sending", "delivery_uncertain", "offer_sent", "offer_pending_confirmation",
    "completion_review", "refund_review",
}
_СОСТОЯНИЯ_БЕЗ_РЕЗЕРВА_НЕДОПУСТИМЫ = {
    "reserved", "sending", "delivery_uncertain", "offer_sent",
    "offer_pending_confirmation", "completion_review", "refund_review",
}
_ПРИЧИНЫ_REVIEW_ТРЕБУЮЩИЕ_РЕЗЕРВ = {"wrong_recipient", "recipient_unverified"}
МАКСИМАЛЬНЫЙ_РАЗМЕР_ИСТОЧНИКА = 64 * 1024 * 1024


class ОшибкаИсточникаМиграции(ValueError):
    """Источник нельзя безопасно прочитать; детали пути не включаются в текст."""


@dataclass(frozen=True)
class МетаданныеИсточника:
    роль: str
    байтов: int
    sha256: str


@dataclass(frozen=True)
class ОтчётПредварительнойПроверки:
    """Агрегированная сводка без идентификаторов заказов, покупателей и asset ID."""

    режим: str
    готово_к_импорту: bool
    всего_заказов: int
    активных_заказов: int
    заказов_с_резервом: int
    заказов_на_ручной_проверке: int
    единиц_инвентаря: int
    препятствия: tuple[str, ...]


@dataclass(frozen=True)
class ОтчётPlayerok:
    """Безопасные агрегаты read-only проверки Playerok ledger."""

    готово_к_импорту: bool
    всего_заказов: int
    ожидающих_receipt: int
    препятствия: tuple[str, ...]


@dataclass(frozen=True)
class ОтчётСверкиSQLite:
    """Сверка агрегатов и точных FunPay order IDs с изолированным SQLite snapshot."""

    проверено: bool
    совпало_заказов: int
    отсутствует_в_sqlite: int
    лишних_в_sqlite: int
    совпало_резервов: int
    расхождений_резервов: int
    единиц_sqlite: int
    препятствия: tuple[str, ...]


@dataclass(frozen=True)
class ОтчётСверкиСклада:
    """Сверка явного asset→unit mapping с известными legacy единицами."""

    проверено: bool
    сопоставлено_активов: int
    совпало_резервов_по_единицам: int
    расхождений_склада: int
    препятствия: tuple[str, ...]


def сверить_со_sqlite_snapshot(заказы: object, путь: str | Path) -> ОтчётСверкиSQLite:
    """Сравнить FunPay order IDs и количество зарезервированных asset IDs с SQLite.

    База открывается immutable/read-only и не мигрируется. Asset ID не сравниваются
    с unit_id: их соответствие не определено контрактом проекта.
    """
    препятствия: list[str] = []
    legacy = заказы.get("orders") if isinstance(заказы, Mapping) else None
    if not isinstance(legacy, Mapping):
        return ОтчётСверкиSQLite(False, 0, 0, 0, 0, 0, 0, ("неподдерживаемая_структура_ledger",))
    expected_orders = {str(key) for key in legacy}
    expected_reservations: dict[str, int] = {}
    for order_id, record in legacy.items():
        if not isinstance(record, Mapping):
            continue
        reservation = record.get("reservation")
        if isinstance(reservation, Mapping):
            assets = _список_активов(reservation.get("asset_ids"))
            if assets is not None:
                expected_reservations[str(order_id)] = len(assets)

    try:
        db_path = Path(путь).expanduser()
        if not db_path.is_absolute() or db_path.is_symlink() or not db_path.is_file():
            raise ValueError
        if Path(str(db_path) + "-wal").exists() or Path(str(db_path) + "-shm").exists():
            препятствия.append("sqlite_snapshot_сопровождается_wal_или_shm")
            return ОтчётСверкиSQLite(False, 0, 0, 0, 0, 0, 0, tuple(препятствия))
        uri = db_path.resolve().as_uri() + "?mode=ro&immutable=1"
        connection = sqlite3.connect(uri, uri=True, timeout=2)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only=ON")
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"orders", "reservations", "inventory_units"}.issubset(tables):
            raise ValueError
        sqlite_orders = {row[0] for row in connection.execute(
            "SELECT order_id FROM orders WHERE platform='FunPay'")}
        sqlite_reservations = {row[0]: row[1] for row in connection.execute(
            "SELECT order_id, quantity FROM reservations WHERE order_platform='FunPay'")}
        unit_count = int(connection.execute("SELECT COUNT(*) FROM inventory_units").fetchone()[0])
        integrity = connection.execute("PRAGMA quick_check").fetchone()[0]
        connection.close()
        if integrity != "ok":
            препятствия.append("sqlite_snapshot_не_прошёл_quick_check")
    except (OSError, sqlite3.Error, ValueError, RuntimeError):
        return ОтчётСверкиSQLite(False, 0, 0, 0, 0, 0, 0, ("sqlite_snapshot_недоступен_или_неподдерживаем",))

    matched_orders = expected_orders & sqlite_orders
    matched_reservations = sum(
        1 for order_id, quantity in expected_reservations.items()
        if sqlite_reservations.get(order_id) == quantity
    )


    reservation_mismatches = sum(
        1 for order_id, quantity in expected_reservations.items()
        if sqlite_reservations.get(order_id) != quantity
    ) + sum(1 for order_id in sqlite_reservations if order_id not in expected_reservations)
    if expected_orders != sqlite_orders:
        препятствия.append("идентификаторы_funpay_заказов_расходятся")
    if reservation_mismatches:
        препятствия.append("количество_или_идентичность_резервов_расходится")
    препятствия.append("соответствие_asset_id_и_sqlite_unit_id_не_задано")
    return ОтчётСверкиSQLite(
        True, len(matched_orders), len(expected_orders - sqlite_orders),
        len(sqlite_orders - expected_orders), matched_reservations,
        reservation_mismatches, unit_count, tuple(dict.fromkeys(препятствия)),
    )


def сверить_склад_со_sqlite_snapshot(
    заказы: object, инвентарь: object, asset_to_unit: object, путь: str | Path,
) -> ОтчётСверкиСклада:
    """Сверить явный mapping всех известных legacy asset IDs с SQLite units.

    Mapping является входным подтверждением оператора. Функция проверяет его
    биекцию, наличие units, состояние доступных/списанных единиц и точный состав
    резервов по FunPay order ID. Никаких соответствий по догадке не строится.
    """
    blockers: list[str] = []
    issues = 0
    known: dict[str, str] = {}
    reserved_by_order: dict[str, set[str]] = {}
    reservation_owner_by_asset: dict[str, str] = {}
    raw_orders = заказы.get("orders") if isinstance(заказы, Mapping) else None
    games = инвентарь.get("games") if isinstance(инвентарь, Mapping) else None
    mapping = asset_to_unit.get("asset_to_unit") if isinstance(asset_to_unit, Mapping) else None
    if not isinstance(raw_orders, Mapping) or not isinstance(games, Mapping) or not isinstance(mapping, Mapping):
        return ОтчётСверкиСклада(False, 0, 0, 0, ("неподдерживаемая_структура_для_mapping_сверки",))

    def add_asset(value: Any, state: str, owner: str | None = None) -> None:
        nonlocal issues
        asset_id = _идентификатор_актива(value)
        if asset_id is None or asset_id in known:
            issues += 1
            blockers.append("повреждённые_или_конфликтующие_legacy_asset_id")
            return
        known[asset_id] = state
        if owner is not None:
            reserved_by_order.setdefault(owner, set()).add(asset_id)
            reservation_owner_by_asset[asset_id] = owner

    for game_cards in games.values():
        if not isinstance(game_cards, Mapping):
            issues += 1
            blockers.append("повреждённая_структура_инвентаря")
            continue
        for card_assets in game_cards.values():
            if not isinstance(card_assets, list):
                issues += 1
                blockers.append("повреждённая_структура_инвентаря")
                continue
            for asset_id in card_assets:
                add_asset(asset_id, "available")

    for order_id, record in raw_orders.items():
        if not isinstance(record, Mapping):
            issues += 1
            blockers.append("повреждённая_запись_заказа")
            continue
        reservation = record.get("reservation")
        if reservation is not None:
            if (
                not isinstance(reservation, Mapping)
                or not isinstance(reservation.get("asset_ids"), list)
                or not reservation["asset_ids"]
            ):
                issues += 1
                blockers.append("повреждённый_резерв_в_legacy")
            else:
                for asset_id in reservation["asset_ids"]:
                    add_asset(asset_id, "reserved", str(order_id))

    consumed: set[str] = set()
    consumed_lists = [заказы.get("consumed_asset_ids", [])]
    consumed_lists.extend(
        record.get("consumed_asset_ids", []) for record in raw_orders.values()
        if isinstance(record, Mapping) and "consumed_asset_ids" in record
    )
    for values in consumed_lists:
        if not isinstance(values, (list, tuple)):
            issues += 1
            blockers.append("повреждённый_список_списанных_единиц")
            continue
        for value in values:
            asset_id = _идентификатор_актива(value)
            if asset_id is None:
                issues += 1
                blockers.append("некорректный_asset_id")
            else:
                consumed.add(asset_id)
    for asset_id in consumed:
        if asset_id in known:
            issues += 1
            blockers.append("legacy_asset_одновременно_доступен_или_зарезервирован_и_списан")
        else:
            known[asset_id] = "consumed"

    normalized_mapping: dict[str, str] = {}
    for raw_asset, raw_unit in mapping.items():
        asset_id = _идентификатор_актива(raw_asset)
        unit_id = raw_unit.strip() if isinstance(raw_unit, str) else ""
        if asset_id is None or not unit_id or len(unit_id) > 256 or any(ord(char) < 32 for char in unit_id):
            issues += 1
            blockers.append("некорректная_запись_asset_unit_mapping")
            continue
        normalized_mapping[asset_id] = unit_id
    unit_values = tuple(normalized_mapping.values())
    if len(unit_values) != len(set(unit_values)):
        issues += 1
        blockers.append("mapping_asset_id_не_является_биекцией")
    missing_mapping = set(known) - set(normalized_mapping)
    extra_mapping = set(normalized_mapping) - set(known)
    if missing_mapping:
        issues += len(missing_mapping)
        blockers.append("legacy_asset_id_без_mapping")
    if extra_mapping:
        issues += len(extra_mapping)
        blockers.append("mapping_содержит_лишний_asset_id")

    try:
        db_path = Path(путь).expanduser()
        if not db_path.is_absolute() or db_path.is_symlink() or not db_path.is_file():
            raise ValueError
        if Path(str(db_path) + "-wal").exists() or Path(str(db_path) + "-shm").exists():
            return ОтчётСверкиСклада(False, 0, 0, issues, tuple(dict.fromkeys(
                [*blockers, "sqlite_snapshot_сопровождается_wal_или_shm"])))
        connection = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True, timeout=2)
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"inventory_units", "reservations", "reservation_units"}.issubset(tables):
            connection.close()
            raise ValueError
        units = {
            row[0]: {"state": row[1], "reservation_id": row[2], "order_platform": row[3], "order_id": row[4]}
            for row in connection.execute(
                "SELECT unit_id, state, reservation_id, order_platform, order_id FROM inventory_units"
            )
        }
        actual_reservations: dict[str, list[tuple[str, str]]] = {}
        for order_id, reservation_id, unit_id in connection.execute(
            """SELECT r.order_id, r.reservation_id, ru.unit_id FROM reservations r
               LEFT JOIN reservation_units ru ON ru.reservation_id=r.reservation_id
               WHERE r.order_platform='FunPay'"""
        ):
            linked_units = actual_reservations.setdefault(order_id, [])
            if unit_id is not None:
                linked_units.append((unit_id, reservation_id))
        integrity = connection.execute("PRAGMA quick_check").fetchone()[0]
        foreign_key_error = connection.execute("PRAGMA foreign_key_check").fetchone()
        connection.close()
        if integrity != "ok":
            issues += 1
            blockers.append("sqlite_snapshot_не_прошёл_quick_check")
        if foreign_key_error is not None:
            issues += 1
            blockers.append("sqlite_snapshot_нарушает_внешние_ключи")
    except (OSError, sqlite3.Error, ValueError, RuntimeError):
        return ОтчётСверкиСклада(False, 0, 0, issues, tuple(dict.fromkeys(
            [*blockers, "sqlite_snapshot_недоступен_или_неподдерживаем"])))

    matched_assets = 0
    for asset_id, expected_state in known.items():
        unit_id = normalized_mapping.get(asset_id)
        if unit_id is None:
            continue
        unit = units.get(unit_id)
        if unit is None:
            issues += 1
            blockers.append("mapping_unit_id_отсутствует_в_sqlite")
            continue
        matched_assets += 1
        if expected_state == "available" and unit["state"] != "available":
            issues += 1
            blockers.append("состояние_доступной_единицы_расходится")
        elif expected_state == "consumed" and unit["state"] != "consumed":
            issues += 1
            blockers.append("состояние_списанной_единицы_расходится")
        elif expected_state == "reserved":
            if unit["state"] not in {"reserved", "manual_review"}:
                issues += 1
                blockers.append("состояние_зарезервированной_единицы_расходится")
            if (
                unit["order_platform"] != "FunPay"
                or unit["order_id"] != reservation_owner_by_asset.get(asset_id)
            ):
                issues += 1
                blockers.append("владелец_зарезервированной_unit_расходится")

    matched_reservations = 0
    expected_orders = set(reserved_by_order) | set(actual_reservations)
    for order_id in expected_orders:
        expected_units = {
            normalized_mapping[asset_id]
            for asset_id in reserved_by_order.get(order_id, set())
            if asset_id in normalized_mapping
        }
        actual_units = actual_reservations.get(order_id, [])
        actual_unit_ids = [unit_id for unit_id, _reservation_id in actual_units]
        invalid_owners = any(
            units.get(unit_id, {}).get("reservation_id") != reservation_id
            or units.get(unit_id, {}).get("order_platform") != "FunPay"
            or units.get(unit_id, {}).get("order_id") != order_id
            for unit_id, reservation_id in actual_units
        )
        if (
            expected_units == set(actual_unit_ids)
            and len(actual_unit_ids) == len(set(actual_unit_ids))
            and order_id in reserved_by_order
            and not invalid_owners
        ):
            matched_reservations += 1
        else:
            issues += 1
            blockers.append("состав_резерва_по_unit_id_расходится")
    return ОтчётСверкиСклада(
        True, matched_assets, matched_reservations, issues, tuple(dict.fromkeys(blockers)),
    )


def _объект_json_без_дублей(пары: list[tuple[str, Any]]) -> dict[str, Any]:
    объект: dict[str, Any] = {}
    for ключ, значение in пары:
        if ключ in объект:
            raise ОшибкаИсточникаМиграции("Источник содержит повторяющиеся ключи JSON")
        объект[ключ] = значение
    return объект


def _отклонить_нестандартное_число(значение: str) -> None:
    raise ОшибкаИсточникаМиграции("Источник содержит число вне стандарта JSON")


def _ссылка_или_точка_перекрепления(сведения: os.stat_result) -> bool:
    флаг_ссылки = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
    атрибуты = getattr(сведения, "st_file_attributes", 0)
    return stat.S_ISLNK(сведения.st_mode) or bool(атрибуты & флаг_ссылки)


def _идентичность_файла(сведения: os.stat_result) -> tuple[int, int, int, int]:
    return сведения.st_dev, сведения.st_ino, сведения.st_size, сведения.st_mtime_ns


def прочитать_json_источник(
    путь: str | Path, роль: str,
) -> tuple[Any, МетаданныеИсточника]:
    """Прочитать один явно заданный файл и вернуть digest именно разобранных байтов."""
    if роль not in {"orders", "inventory", "playerok_orders", "asset_unit_map"}:
        raise ОшибкаИсточникаМиграции("Неизвестная роль источника")
    try:
        источник = Path(путь).expanduser()
        if ".." in источник.parts:
            raise ОшибкаИсточникаМиграции("Относительные переходы к родительскому каталогу запрещены")
        if not источник.is_absolute():
            источник = Path.cwd() / источник
        for родитель in reversed(источник.parents):
            сведения_родителя = родитель.lstat()
            if _ссылка_или_точка_перекрепления(сведения_родителя):
                raise ОшибкаИсточникаМиграции("Путь к источнику содержит ссылку")
        сведения_пути = источник.lstat()
        if _ссылка_или_точка_перекрепления(сведения_пути) or not stat.S_ISREG(сведения_пути.st_mode):
            raise ОшибкаИсточникаМиграции("Источник должен быть обычным файлом")
        if сведения_пути.st_size > МАКСИМАЛЬНЫЙ_РАЗМЕР_ИСТОЧНИКА:
            raise ОшибкаИсточникаМиграции("Источник превышает допустимый размер")
        with источник.open("rb") as файл:
            до = os.fstat(файл.fileno())
            if not stat.S_ISREG(до.st_mode) or до.st_size > МАКСИМАЛЬНЫЙ_РАЗМЕР_ИСТОЧНИКА:
                raise ОшибкаИсточникаМиграции("Источник изменился или превышает допустимый размер")
            if _идентичность_файла(сведения_пути) != _идентичность_файла(до):
                raise ОшибкаИсточникаМиграции("Источник заменён перед чтением")
            содержимое = файл.read(МАКСИМАЛЬНЫЙ_РАЗМЕР_ИСТОЧНИКА + 1)
            после = os.fstat(файл.fileno())
        if len(содержимое) > МАКСИМАЛЬНЫЙ_РАЗМЕР_ИСТОЧНИКА:
            raise ОшибкаИсточникаМиграции("Источник превышает допустимый размер")
        if _идентичность_файла(до) != _идентичность_файла(после):
            raise ОшибкаИсточникаМиграции("Источник изменился во время чтения")
        сведения_после_чтения = источник.lstat()
        if _ссылка_или_точка_перекрепления(сведения_после_чтения) or (
            _идентичность_файла(сведения_пути) != _идентичность_файла(сведения_после_чтения)
        ):
            raise ОшибкаИсточникаМиграции("Путь к источнику изменился во время чтения")
        текст = содержимое.decode("utf-8-sig")
        документ = json.loads(
            текст,
            object_pairs_hook=_объект_json_без_дублей,
            parse_constant=_отклонить_нестандартное_число,
        )
    except ОшибкаИсточникаМиграции:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError, RuntimeError, ValueError):
        raise ОшибкаИсточникаМиграции("Источник недоступен или имеет неверный формат") from None
    метаданные = МетаданныеИсточника(
        роль=роль,
        байтов=len(содержимое),
        sha256=hashlib.sha256(содержимое).hexdigest(),
    )
    return документ, метаданные


def проверить_playerok_структуру(ledger: object) -> ОтчётPlayerok:
    """Проверить форму Playerok JSON без изменения данных или импорта.

    Используется тот же allowlist-нормализатор, что и legacy ledger loader.
    Любая нормализация означает, что источник требует отдельного разбора.
    Даже каноничная структура не подтверждает product mapping или source of
    truth и потому никогда не открывает gate миграции.
    """
    from playerok_orders import _sanitize_ledger

    if not isinstance(ledger, dict) or not isinstance(ledger.get("orders"), dict):
        return ОтчётPlayerok(
            False, 0, 0,
            ("повреждённая_структура_playerok_ledger", "импорт_в_sqlite_не_реализован"),
        )
    orders = ledger["orders"]
    try:
        normalized = _sanitize_ledger(ledger)
    except (TypeError, ValueError, OverflowError):
        return ОтчётPlayerok(
            False, len(orders), 0,
            ("повреждённая_структура_playerok_ledger", "импорт_в_sqlite_не_реализован"),
        )

    blockers: list[str] = []
    if normalized != ledger:
        blockers.append("playerok_ledger_требует_нормализации")
    if any(receipt["deal_id"] not in orders for receipt in normalized["core_outbox"]):
        blockers.append("playerok_outbox_без_сделки")
    if orders:
        blockers.append("идентичность_playerok_товара_не_подтверждена")
    blockers.extend((
        "источник_playerok_ledger_не_подтверждён",
        "импорт_в_sqlite_не_реализован",
    ))
    return ОтчётPlayerok(
        готово_к_импорту=False,
        всего_заказов=len(orders),
        ожидающих_receipt=len(normalized["core_outbox"]),
        препятствия=tuple(dict.fromkeys(blockers)),
    )


def _идентификатор_актива(значение: Any) -> str | None:
    if isinstance(значение, bool) or not isinstance(значение, (str, int)):
        return None
    нормализовано = str(значение)
    if not нормализовано or not нормализовано.isascii() or not нормализовано.isdigit():
        return None
    return нормализовано


def _список_активов(значения: Any) -> tuple[str, ...] | None:
    if not isinstance(значения, list) or not значения:
        return None
    нормализованные = tuple(_идентификатор_актива(значение) for значение in значения)
    if any(значение is None for значение in нормализованные) or len(set(нормализованные)) != len(нормализованные):
        return None
    return tuple(значение for значение in нормализованные if значение is not None)


def проверить_структуры(заказы: object, инвентарь: object) -> ОтчётПредварительнойПроверки:
    """Проверить минимальные legacy инварианты без записи и импорта.

    Результат никогда не разрешает переключение: эта версия не создаёт SQLite
    записи и не может подтвердить связь площадочного заказа с товаром.
    """
    препятствия: list[str] = []

    if not isinstance(заказы, Mapping) or not isinstance(заказы.get("orders"), Mapping):
        заказы_ledger: Mapping[str, Any] = {}
        списанные_в_источнике: Any = None
        препятствия.append("неподдерживаемая_структура_ledger")
    else:
        заказы_ledger = заказы["orders"]
        списанные_в_источнике = заказы.get("consumed_asset_ids", [])

    всего = len(заказы_ledger)
    активных = 0
    с_резервом = 0
    ручная_проверка = 0
    резервы: set[str] = set()
    списанные_единицы: set[str] = set()
    владельцы_списаний: dict[str, int] = {}
    id_инвентаря: set[str] = set()
    единиц_по_содержимому = 0

    def добавить_списанные_единицы(значения: Any, владелец: int | None = None) -> None:
        if not isinstance(значения, list):
            препятствия.append("повреждённый_список_списанных_единиц")
            return
        локальные_единицы: set[str] = set()
        for значение in значения:
            id_актива = _идентификатор_актива(значение)
            if id_актива is None:
                препятствия.append("некорректный_asset_id")
                continue
            if id_актива in локальные_единицы:
                препятствия.append("дубликат_asset_id")
            локальные_единицы.add(id_актива)
            прежний_владелец = владельцы_списаний.get(id_актива)
            if владелец is not None and прежний_владелец is not None and прежний_владелец != владелец:
                препятствия.append("конфликт_резервов_или_списаний")
            elif владелец is not None:
                владельцы_списаний[id_актива] = владелец
            списанные_единицы.add(id_актива)

    if списанные_в_источнике is not None:
        добавить_списанные_единицы(списанные_в_источнике)
    elif isinstance(заказы, Mapping) and isinstance(заказы.get("orders"), Mapping) and "consumed_asset_ids" in заказы:
        препятствия.append("повреждённый_список_списанных_единиц")

    for позиция, запись in enumerate(заказы_ledger.values()):
        if not isinstance(запись, Mapping):
            препятствия.append("повреждённая_запись_заказа")
            continue
        состояние = запись.get("status")
        if not isinstance(состояние, str) or состояние not in _ИЗВЕСТНЫЕ_СОСТОЯНИЯ:
            препятствия.append("неизвестное_состояние_заказа")
            состояние_известно = False
        else:
            состояние_известно = True
        if состояние_известно and состояние in _АКТИВНЫЕ_СОСТОЯНИЯ:
            активных += 1
        if состояние_известно and состояние in {"review", "refund_review", "delivery_uncertain", "completion_review"}:
            ручная_проверка += 1

        причина_ручной_проверки = запись.get("manual_review_reason")
        if причина_ручной_проверки is not None and not isinstance(причина_ручной_проверки, str):
            препятствия.append("некорректная_причина_ручной_проверки")
            причина_ручной_проверки = None
        if "consumed_asset_ids" in запись:
            добавить_списанные_единицы(запись.get("consumed_asset_ids"), позиция)

        резерв = запись.get("reservation")
        if резерв is None:
            if состояние in _СОСТОЯНИЯ_БЕЗ_РЕЗЕРВА_НЕДОПУСТИМЫ or (
                состояние == "review" and причина_ручной_проверки in _ПРИЧИНЫ_REVIEW_ТРЕБУЮЩИЕ_РЕЗЕРВ
            ):
                препятствия.append("активный_заказ_без_резерва")
            continue
        if not isinstance(резерв, Mapping):
            препятствия.append("повреждённая_структура_резерва")
            continue
        id_активов = _список_активов(резерв.get("asset_ids"))
        if id_активов is None:
            препятствия.append("некорректный_asset_id")
            continue
        с_резервом += 1
        for id_актива in id_активов:
            if id_актива in резервы:
                препятствия.append("конфликт_резервов_или_списаний")
            резервы.add(id_актива)

    if not isinstance(инвентарь, Mapping) or not isinstance(инвентарь.get("games"), Mapping):
        препятствия.append("неподдерживаемая_структура_инвентаря")
    else:
        for карточки in инвентарь["games"].values():
            if not isinstance(карточки, Mapping):
                препятствия.append("повреждённая_структура_инвентаря")
                continue
            for список_id in карточки.values():
                if not isinstance(список_id, list):
                    препятствия.append("повреждённая_структура_инвентаря")
                    continue
                for значение in список_id:
                    единиц_по_содержимому += 1
                    id_актива = _идентификатор_актива(значение)
                    if id_актива is None:
                        препятствия.append("некорректный_asset_id")
                        continue
                    if id_актива in id_инвентаря:
                        препятствия.append("дубликат_asset_id")
                    id_инвентаря.add(id_актива)
        счётчик_инвентаря = инвентарь.get("total_cards")
        if (
            isinstance(счётчик_инвентаря, bool)
            or not isinstance(счётчик_инвентаря, int)
            or счётчик_инвентаря < 0
            or счётчик_инвентаря != единиц_по_содержимому
        ):
            препятствия.append("счётчик_инвентаря_не_совпадает")

    if резервы & списанные_единицы:
        препятствия.append("конфликт_резервов_или_списаний")
    if резервы & id_инвентаря:
        препятствия.append("зарезервированная_единица_доступна_в_cache")
    if списанные_единицы & id_инвентаря:
        препятствия.append("списанная_единица_присутствует_в_инвентаре")
    if всего:
        препятствия.append("идентичность_заказа_и_товара_не_подтверждена")

    # Это диагностическая стадия; даже идеальные входы не создают импортируемую БД.
    препятствия.extend(("источник_ledger_не_подтверждён", "live_steam_inventory_не_сверен"))
    препятствия.append("импорт_в_sqlite_не_реализован")
    return ОтчётПредварительнойПроверки(
        режим="только_проверка",
        готово_к_импорту=False,
        всего_заказов=всего,
        активных_заказов=активных,
        заказов_с_резервом=с_резервом,
        заказов_на_ручной_проверке=ручная_проверка,
        единиц_инвентаря=len(id_инвентаря),
        препятствия=tuple(dict.fromkeys(препятствия)),
    )
