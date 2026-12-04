"""Предварительная проверка legacy заказов FunPay и Steam inventory без записи."""
from __future__ import annotations

from collections.abc import Mapping
from contextlib import closing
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
МАКСИМАЛЬНЫЙ_РАЗМЕР_SQLITE_СНИМКА = 128 * 1024 * 1024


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
    состояния_заказов: tuple[tuple[str, int], ...]
    заказов_с_неизвестным_состоянием: int
    препятствия: tuple[str, ...]


@dataclass(frozen=True)
class ОтчётСверкиSQLite:
    """Агрегированная read-only сверка legacy IDs с изолированной SQLite-копией."""

    проверено: bool
    совпало_заказов: int
    сопоставлено_единиц: int
    совпало_резервов: int
    расхождений: int
    препятствия: tuple[str, ...]


@dataclass(frozen=True)
class ОтчётАудитаLegacyПоставок:
    """Агрегированный аудит supplier receipts без ID и цифрового материала."""

    проверено: bool
    всего_поставок: int
    защищённых_поставок: int
    незащищённых_поставок: int
    единиц_в_незащищённых_поставках: int
    неконсистентных_поставок: int
    препятствия: tuple[str, ...]


def аудировать_legacy_поставки(sqlite_snapshot: str | Path) -> ОтчётАудитаLegacyПоставок:
    """Посчитать защищённые и legacy receipts из закрытой read-only SQLite-копии.

    Метод не читает значения unit ID, supplier ID, order ID, ciphertext или HMAC.
    Он проверяет структуру/целостность базы и только агрегированные counts. Наличие
    корректных key ID не доказывает правильность ключей или AEAD ciphertext.
    """
    try:
        db_path = Path(sqlite_snapshot).expanduser()
        if not db_path.is_absolute():
            db_path = Path.cwd() / db_path
        if ".." in db_path.parts:
            raise ValueError
        for parent in reversed(db_path.parents):
            if _ссылка_или_точка_перекрепления(parent.lstat()):
                raise ValueError
        path_info = db_path.lstat()
        if (
            _ссылка_или_точка_перекрепления(path_info)
            or not stat.S_ISREG(path_info.st_mode)
            or path_info.st_size > МАКСИМАЛЬНЫЙ_РАЗМЕР_SQLITE_СНИМКА
            or path_info.st_size < 16
        ):
            raise ValueError
        resolved = db_path.resolve(strict=True)
        if resolved != db_path:
            raise ValueError
        for sidecar in (Path(str(db_path) + "-wal"), Path(str(db_path) + "-shm")):
            try:
                sidecar.lstat()
            except FileNotFoundError:
                continue
            raise ValueError
        with db_path.open("rb") as stream:
            if stream.read(16) != b"SQLite format 3\x00":
                raise ValueError
        if _идентичность_файла(path_info) != _идентичность_файла(db_path.lstat()):
            raise ValueError

        uri = resolved.as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as connection:
            tables = {
                row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'",
                )
            }
            required = {
                "supplier_inventory_imports", "supplier_inventory_import_units", "inventory_units",
            }
            if not required.issubset(tables):
                raise ValueError
            columns = {
                row[1] for row in connection.execute(
                    "PRAGMA table_info(supplier_inventory_imports)",
                )
            }
            base_columns = {"supplier_id", "supplier_order_id", "quantity"}
            if not base_columns.issubset(columns):
                raise ValueError

            total = int(connection.execute(
                "SELECT COUNT(*) FROM supplier_inventory_imports",
            ).fetchone()[0])
            protected = 0
            unprotected = total
            inconsistent = 0
            unprotected_units = int(connection.execute(
                "SELECT COALESCE(SUM(CASE WHEN quantity > 0 THEN quantity ELSE 0 END), 0) "
                "FROM supplier_inventory_imports",
            ).fetchone()[0])

            metadata_schema = {"delivery_key_id", "delivery_hmac"}.issubset(columns)
            protected_schema = metadata_schema and "supplier_delivery_materials" in tables
            if protected_schema:
                row = connection.execute(
                    """SELECT
                           COUNT(*) AS total,
                           COALESCE(SUM(CASE WHEN
                               receipt.delivery_key_id IS NULL AND receipt.delivery_hmac IS NULL
                               THEN 1 ELSE 0 END), 0) AS unprotected,
                           COALESCE(SUM(CASE WHEN
                               (receipt.delivery_key_id IS NOT NULL OR receipt.delivery_hmac IS NOT NULL)
                               AND (receipt.delivery_key_id IS NULL
                                    OR receipt.delivery_key_id = ''
                                    OR receipt.delivery_hmac IS NULL
                                    OR typeof(receipt.delivery_hmac) != 'blob'
                                    OR length(receipt.delivery_hmac) != 32
                                    OR (SELECT COUNT(*) FROM supplier_inventory_import_units link
                                        WHERE link.supplier_id = receipt.supplier_id
                                          AND link.supplier_order_id = receipt.supplier_order_id)
                                       != receipt.quantity
                                    OR (SELECT COUNT(*) FROM supplier_delivery_materials material
                                        JOIN supplier_inventory_import_units link
                                          ON link.unit_id = material.unit_id
                                        WHERE link.supplier_id = receipt.supplier_id
                                          AND link.supplier_order_id = receipt.supplier_order_id
                                          AND material.key_id = receipt.delivery_key_id)
                                       != receipt.quantity)
                               THEN 1 ELSE 0 END), 0) AS inconsistent,
                           COALESCE(SUM(CASE WHEN
                               receipt.delivery_key_id IS NULL AND receipt.delivery_hmac IS NULL
                               AND receipt.quantity > 0 THEN receipt.quantity ELSE 0 END), 0)
                               AS unprotected_units
                       FROM supplier_inventory_imports receipt""",
                ).fetchone()
                total = int(row[0])
                unprotected = int(row[1])
                inconsistent = int(row[2])
                protected = max(total - unprotected - inconsistent, 0)
                unprotected_units = int(row[3])
            elif metadata_schema:
                row = connection.execute(
                    """SELECT COUNT(*),
                              COALESCE(SUM(CASE WHEN delivery_key_id IS NULL
                                AND delivery_hmac IS NULL THEN 1 ELSE 0 END), 0),
                              COALESCE(SUM(CASE WHEN delivery_key_id IS NOT NULL
                                OR delivery_hmac IS NOT NULL THEN 1 ELSE 0 END), 0),
                              COALESCE(SUM(CASE WHEN delivery_key_id IS NULL
                                AND delivery_hmac IS NULL AND quantity > 0
                                THEN quantity ELSE 0 END), 0)
                       FROM supplier_inventory_imports""",
                ).fetchone()
                total = int(row[0])
                unprotected = int(row[1])
                inconsistent = int(row[2])
                unprotected_units = int(row[3])
                protected = 0

            integrity = connection.execute("PRAGMA quick_check").fetchone()[0]
            foreign_key_error = connection.execute("PRAGMA foreign_key_check").fetchone()
        if _идентичность_файла(path_info) != _идентичность_файла(db_path.lstat()):
            raise ValueError
        blockers: list[str] = []
        if unprotected:
            blockers.append("есть_незащищённые_поставки")
        if inconsistent:
            blockers.append("неконсистентные_метаданные_поставок")
        if integrity != "ok":
            blockers.append("sqlite_snapshot_не_прошёл_quick_check")
        if foreign_key_error is not None:
            blockers.append("sqlite_snapshot_нарушает_внешние_ключи")
        return ОтчётАудитаLegacyПоставок(
            True, total, protected, unprotected, unprotected_units,
            inconsistent, tuple(blockers),
        )
    except (OSError, sqlite3.Error, ValueError, RuntimeError, TypeError):
        return ОтчётАудитаLegacyПоставок(
            False, 0, 0, 0, 0, 0,
            ("sqlite_snapshot_недоступен_или_неподдерживаем",),
        )


def сверить_склад_со_sqlite_snapshot(
    заказы: object,
    инвентарь: object,
    asset_unit_map: object,
    sqlite_snapshot: str | Path,
) -> ОтчётСверкиSQLite:
    """Сверить явную asset→unit карту, заказы и резервы без записи в источники.

    Путь должен указывать на закрытую SQLite-копию без WAL/SHM. Соответствие
    площадочного заказа конкретному товару эта проверка не доказывает.
    """
    blockers: list[str] = []
    mismatches = 0
    legacy_orders = заказы.get("orders") if isinstance(заказы, Mapping) else None
    legacy_games = инвентарь.get("games") if isinstance(инвентарь, Mapping) else None
    raw_mapping = asset_unit_map.get("asset_to_unit") if isinstance(asset_unit_map, Mapping) else None
    if not isinstance(legacy_orders, Mapping) or not isinstance(legacy_games, Mapping) or not isinstance(raw_mapping, Mapping):
        return ОтчётСверкиSQLite(False, 0, 0, 0, 1, ("неподдерживаемая_структура_для_сверки",))

    known_assets: dict[str, tuple[str, str | None]] = {}

    def add_asset(value: Any, state: str, owner: str | None = None) -> None:
        nonlocal mismatches
        asset_id = _идентификатор_актива(value)
        if asset_id is None:
            mismatches += 1
            blockers.append("некорректный_asset_id")
            return
        prior = known_assets.get(asset_id)
        # The top-level consumed list may mirror the same per-order tombstone.
        if (
            prior is not None and prior[0] == state == "consumed"
            and (prior[1] is None or owner is None or prior[1] == owner)
        ):
            if prior[1] is None and owner is not None:
                known_assets[asset_id] = (state, owner)
            return
        if prior is not None:
            mismatches += 1
            blockers.append("дубликат_или_конфликт_legacy_asset_id")
            return
        known_assets[asset_id] = (state, owner)

    for game_cards in legacy_games.values():
        if not isinstance(game_cards, Mapping):
            mismatches += 1
            blockers.append("повреждённая_структура_инвентаря")
            continue
        for card_assets in game_cards.values():
            if not isinstance(card_assets, list):
                mismatches += 1
                blockers.append("повреждённая_структура_инвентаря")
                continue
            for asset_id in card_assets:
                add_asset(asset_id, "available")

    expected_reserved: dict[str, set[str]] = {}
    expected_order_ids = {str(order_id) for order_id in legacy_orders}
    for order_id, record in legacy_orders.items():
        order_key = str(order_id)
        if not isinstance(record, Mapping):
            mismatches += 1
            blockers.append("повреждённая_запись_заказа")
            continue
        status = record.get("status")
        if not isinstance(status, str) or status not in _ИЗВЕСТНЫЕ_СОСТОЯНИЯ:
            mismatches += 1
            blockers.append("неизвестное_состояние_заказа")
        reservation = record.get("reservation")
        if reservation is not None:
            if not isinstance(reservation, Mapping):
                mismatches += 1
                blockers.append("повреждённая_структура_резерва")
            else:
                assets = _список_активов(reservation.get("asset_ids"))
                if assets is None:
                    mismatches += 1
                    blockers.append("некорректный_asset_id")
                else:
                    expected_reserved[order_key] = set(assets)
                    for asset_id in assets:
                        add_asset(asset_id, "reserved", order_key)
        consumed = record.get("consumed_asset_ids", [])
        if not isinstance(consumed, list):
            mismatches += 1
            blockers.append("повреждённый_список_списанных_единиц")
        else:
            for asset_id in consumed:
                add_asset(asset_id, "consumed", order_key)
    global_consumed = заказы.get("consumed_asset_ids", [])
    if not isinstance(global_consumed, list):
        mismatches += 1
        blockers.append("повреждённый_список_списанных_единиц")
    else:
        for asset_id in global_consumed:
            add_asset(asset_id, "consumed")

    normalized_mapping: dict[str, str] = {}
    seen_asset_ids: set[str] = set()
    for raw_asset, raw_unit in raw_mapping.items():
        asset_id = _идентификатор_актива(raw_asset)
        unit_id = raw_unit.strip() if isinstance(raw_unit, str) else ""
        if (
            asset_id is None or asset_id in seen_asset_ids or not unit_id
            or len(unit_id) > 256 or any(ord(char) < 32 or ord(char) == 127 for char in unit_id)
        ):
            mismatches += 1
            blockers.append("некорректная_запись_asset_unit_mapping")
            continue
        seen_asset_ids.add(asset_id)
        normalized_mapping[asset_id] = unit_id
    if len(set(normalized_mapping.values())) != len(normalized_mapping):
        mismatches += 1
        blockers.append("mapping_asset_unit_не_является_взаимно_однозначным")
    missing = set(known_assets) - set(normalized_mapping)
    extra = set(normalized_mapping) - set(known_assets)
    if missing:
        mismatches += len(missing)
        blockers.append("legacy_asset_id_без_mapping")
    if extra:
        mismatches += len(extra)
        blockers.append("mapping_содержит_лишний_asset_id")

    matched_orders = 0
    matched_units = 0
    matched_reservations = 0
    try:
        db_path = Path(sqlite_snapshot).expanduser()
        if not db_path.is_absolute():
            db_path = Path.cwd() / db_path
        if ".." in db_path.parts:
            raise ValueError
        for parent in reversed(db_path.parents):
            if _ссылка_или_точка_перекрепления(parent.lstat()):
                raise ValueError
        path_info = db_path.lstat()
        if (
            _ссылка_или_точка_перекрепления(path_info)
            or not stat.S_ISREG(path_info.st_mode)
            or path_info.st_size > МАКСИМАЛЬНЫЙ_РАЗМЕР_SQLITE_СНИМКА
        ):
            raise ValueError
        resolved_db_path = db_path.resolve(strict=True)
        if resolved_db_path != db_path:
            raise ValueError
        for sidecar in (Path(str(db_path) + "-wal"), Path(str(db_path) + "-shm")):
            try:
                sidecar.lstat()
            except FileNotFoundError:
                continue
            else:
                return ОтчётСверкиSQLite(
                    False, 0, 0, 0, mismatches + 1,
                    tuple(dict.fromkeys([*blockers, "sqlite_snapshot_содержит_wal_или_shm"])),
                )
        if path_info.st_size < 16:
            raise ValueError
        with db_path.open("rb") as snapshot_stream:
            if snapshot_stream.read(16) != b"SQLite format 3\x00":
                raise ValueError
        if _идентичность_файла(path_info) != _идентичность_файла(db_path.lstat()):
            raise ValueError
        uri = resolved_db_path.as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as connection:
            tables = {
                row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            required_tables = {"orders", "inventory_units", "reservations", "reservation_units"}
            if not required_tables.issubset(tables):
                raise ValueError
            sqlite_orders = {
                row[0] for row in connection.execute(
                    "SELECT order_id FROM orders WHERE platform='FunPay'"
                )
            }
            units = {
                row[0]: (row[1], row[2], row[3], row[4])
                for row in connection.execute(
                    "SELECT unit_id, state, reservation_id, order_platform, order_id FROM inventory_units"
                )
            }
            actual_reservations: dict[str, tuple[int, set[str]]] = {}
            for row in connection.execute(
                "SELECT order_id, reservation_id, quantity FROM reservations WHERE order_platform='FunPay'"
            ):
                actual_reservations[row[0]] = (int(row[2]), set())
            for order_id, reservation_id, unit_id in connection.execute(
                """SELECT r.order_id, r.reservation_id, ru.unit_id
                   FROM reservations AS r LEFT JOIN reservation_units AS ru
                     ON ru.reservation_id = r.reservation_id
                   WHERE r.order_platform='FunPay'"""
            ):
                if unit_id is not None and order_id in actual_reservations:
                    actual_reservations[order_id][1].add(unit_id)
            integrity = connection.execute("PRAGMA quick_check").fetchone()[0]
            foreign_key_error = connection.execute("PRAGMA foreign_key_check").fetchone()
        if integrity != "ok":
            mismatches += 1
            blockers.append("sqlite_snapshot_не_прошёл_quick_check")
        if foreign_key_error is not None:
            mismatches += 1
            blockers.append("sqlite_snapshot_нарушает_внешние_ключи")
        if _идентичность_файла(path_info) != _идентичность_файла(db_path.lstat()):
            raise ValueError
        matched_orders = len(expected_order_ids & sqlite_orders)
        if expected_order_ids != sqlite_orders:
            mismatches += len(expected_order_ids ^ sqlite_orders)
            blockers.append("идентификаторы_funpay_заказов_расходятся")

        for asset_id, expected in known_assets.items():
            unit = units.get(normalized_mapping.get(asset_id, ""))
            if unit is None:
                mismatches += 1
                blockers.append("mapping_unit_id_отсутствует_в_sqlite")
                continue
            matched_units += 1
            state, reservation_id, platform, order_id = unit
            expected_state, expected_owner = expected
            if expected_state == "available" and (state != "available" or reservation_id is not None):
                mismatches += 1
                blockers.append("состояние_доступной_единицы_расходится")
            elif expected_state == "reserved" and (
                state not in {"reserved", "manual_review"}
                or platform != "FunPay" or order_id != expected_owner or reservation_id is None
            ):
                mismatches += 1
                blockers.append("владелец_или_состояние_резерва_расходится")
            elif expected_state == "consumed" and state != "consumed":
                mismatches += 1
                blockers.append("состояние_списанной_единицы_расходится")

        expected_reservation_units = {
            order_id: {normalized_mapping[asset_id] for asset_id in assets if asset_id in normalized_mapping}
            for order_id, assets in expected_reserved.items()
        }
        for order_id in expected_reservation_units.keys() | actual_reservations.keys():
            expected_units = expected_reservation_units.get(order_id, set())
            actual = actual_reservations.get(order_id)
            if actual is None:
                actual_units: set[str] = set()
            else:
                quantity, actual_units = actual
                if quantity != len(actual_units):
                    mismatches += 1
                    blockers.append("количество_единиц_резерва_расходится")
            if expected_units == actual_units and order_id in expected_reservation_units:
                matched_reservations += 1
            else:
                mismatches += 1
                blockers.append("состав_резерва_по_unit_id_расходится")
    except (OSError, sqlite3.Error, ValueError, RuntimeError):
        return ОтчётСверкиSQLite(
            False, 0, 0, 0, mismatches + 1,
            tuple(dict.fromkeys([*blockers, "sqlite_snapshot_недоступен_или_неподдерживаем"])),
        )

    # Asset→unit identity does not prove which marketplace product the listing means.
    blockers.append("товарная_идентичность_не_подтверждена")
    blockers.append("sqlite_snapshot_не_подтверждён_как_источник_истины")
    return ОтчётСверкиSQLite(
        True, matched_orders, matched_units, matched_reservations,
        mismatches, tuple(dict.fromkeys(blockers)),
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
    if роль not in {"orders", "inventory", "asset_unit_map", "migration_map"}:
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
    количества_состояний: dict[str, int] = {}
    неизвестных_состояний = 0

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
            неизвестных_состояний += 1
            состояние_известно = False
        else:
            количества_состояний[состояние] = количества_состояний.get(состояние, 0) + 1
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
        состояния_заказов=tuple(sorted(количества_состояний.items())),
        заказов_с_неизвестным_состоянием=неизвестных_состояний,
        препятствия=tuple(dict.fromkeys(препятствия)),
    )
