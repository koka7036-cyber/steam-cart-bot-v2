"""Read-only aggregate view of the local SQLite trading warehouse."""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import sqlite3

from services.sqlite_trading_store import ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ
from services.trading_core import СостояниеЗаказа


_СТАТУСЫ_ЕДИНИЦ = frozenset({"available", "reserved", "consumed", "manual_review"})


class ОшибкаЧтенияСводкиСклада(RuntimeError):
    """Локальная сводка склада недоступна или её схема не подтверждена."""


@dataclass(frozen=True)
class СводкаСкладаЯдра:
    доступно: int
    зарезервировано: int
    использовано: int
    ручная_проверка: int

    def __post_init__(self) -> None:
        for value in (
            self.доступно, self.зарезервировано,
            self.использовано, self.ручная_проверка,
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError("Счётчики локального склада должны быть неотрицательными целыми")


@dataclass(frozen=True)
class ОстаткиТовараЯдра:
    """Агрегаты одной карточки товара без физических ID складских единиц."""

    товар_id: str
    доступно: int
    зарезервировано: int
    использовано: int
    ручная_проверка: int

    def __post_init__(self) -> None:
        if (
            not isinstance(self.товар_id, str)
            or not self.товар_id.strip()
            or len(self.товар_id) > 256
            or any(ord(char) < 32 or ord(char) == 127 for char in self.товар_id)
        ):
            raise ValueError("Идентификатор товара склада не подтверждён")
        for value in (
            self.доступно, self.зарезервировано,
            self.использовано, self.ручная_проверка,
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError("Счётчики остатков товара должны быть неотрицательными целыми")


@dataclass(frozen=True)
class ЗаписьСнимкаЗаказа:
    """Безопасное представление внешнего снимка без idempotency key и секретов."""

    площадка: str
    заказ_id: str
    товар_id: str
    количество: int
    состояние: str
    ревизия: int

    def __post_init__(self) -> None:
        for value in (self.площадка, self.заказ_id, self.товар_id):
            if (
                not isinstance(value, str)
                or not value.strip()
                or len(value) > 256
                or any(ord(char) < 32 or ord(char) == 127 for char in value)
            ):
                raise ValueError("Идентификаторы снимка заказа не подтверждены")
        if isinstance(self.количество, bool) or not isinstance(self.количество, int) or self.количество < 1:
            raise ValueError("Количество снимка заказа не подтверждено")
        if not isinstance(self.состояние, str) or self.состояние not in {
            state.value for state in СостояниеЗаказа
        }:
            raise ValueError("Состояние снимка заказа не подтверждено")
        if isinstance(self.ревизия, bool) or not isinstance(self.ревизия, int) or self.ревизия < 1:
            raise ValueError("Ревизия снимка заказа не подтверждена")


_МАКС_ЗАКАЗОВ_ПАНЕЛИ = 100
_МАКС_ТОВАРОВ_СКЛАДА_ПАНЕЛИ = 100


def прочитать_снимки_заказов(
    путь: str | Path,
    *,
    лимит: int = 50,
    площадка: str | None = None,
    состояние: str | None = None,
) -> tuple[ЗаписьСнимкаЗаказа, ...] | None:
    """Читает ограниченный список снимков из существующей БД без записи/миграции."""
    if isinstance(лимит, bool) or not isinstance(лимит, int) or not 1 <= лимит <= _МАКС_ЗАКАЗОВ_ПАНЕЛИ:
        raise ValueError("Лимит списка заказов должен быть от 1 до 100")
    for value, label in ((площадка, "Площадка"), (состояние, "Состояние")):
        if value is not None and (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > 256
            or any(ord(char) < 32 or ord(char) == 127 for char in value)
        ):
            raise ValueError(f"Фильтр {label.lower()} задан некорректно")
    if состояние is not None and состояние not in {state.value for state in СостояниеЗаказа}:
        raise ValueError("Фильтр состояния заказа неизвестен")

    try:
        database_path = Path(путь).expanduser()
        if not database_path.exists():
            return None
        if database_path.is_symlink() or not database_path.is_file():
            raise ОшибкаЧтенияСводкиСклада("Путь базы торгового ядра не является обычным файлом")
        uri = f"{database_path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            connection.execute("PRAGMA busy_timeout = 1000")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version != ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                raise ОшибкаЧтенияСводкиСклада("Версия схемы торгового ядра не подтверждена")
            integrity = connection.execute("PRAGMA quick_check").fetchone()
            if integrity is None or integrity[0] != "ok":
                raise ОшибкаЧтенияСводкиСклада("Проверка локальной базы торгового ядра не пройдена")
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ОшибкаЧтенияСводкиСклада("Связи локальной базы торгового ядра повреждены")
            columns = {
                row["name"] for row in connection.execute(
                    "PRAGMA table_info(marketplace_order_snapshots)"
                ).fetchall()
            }
            required = {
                "platform", "order_id", "product_id", "quantity", "state",
                "idempotency_key", "revision",
            }
            if not required.issubset(columns):
                raise ОшибкаЧтенияСводкиСклада("Схема снимков заказов не подтверждена")

            filters = []
            values: list[object] = []
            if площадка is not None:
                filters.append("platform = ?")
                values.append(площадка.strip())
            if состояние is not None:
                filters.append("state = ?")
                values.append(состояние)
            where = " WHERE " + " AND ".join(filters) if filters else ""
            rows = connection.execute(
                "SELECT platform, order_id, product_id, quantity, state, revision "
                "FROM marketplace_order_snapshots" + where +
                " ORDER BY platform, order_id LIMIT ?",
                (*values, лимит),
            ).fetchall()
            try:
                return tuple(
                    ЗаписьСнимкаЗаказа(
                        площадка=row["platform"],
                        заказ_id=row["order_id"],
                        товар_id=row["product_id"],
                        количество=row["quantity"],
                        состояние=row["state"],
                        ревизия=row["revision"],
                    )
                    for row in rows
                )
            except (TypeError, ValueError):
                raise ОшибкаЧтенияСводкиСклада("Снимки заказов содержат неподтверждённые данные") from None
    except ОшибкаЧтенияСводкиСклада:
        raise
    except (OSError, sqlite3.Error, TypeError, ValueError):
        raise ОшибкаЧтенияСводкиСклада(
            "Локальная база торгового ядра недоступна или повреждена"
        ) from None


def прочитать_остатки_склада(
    путь: str | Path,
    *,
    лимит: int = 100,
) -> tuple[ОстаткиТовараЯдра, ...] | None:
    """Читает по товарам агрегаты единиц из существующей БД строго без записи."""
    if (
        isinstance(лимит, bool)
        or not isinstance(лимит, int)
        or not 1 <= лимит <= _МАКС_ТОВАРОВ_СКЛАДА_ПАНЕЛИ
    ):
        raise ValueError("Лимит списка складских товаров должен быть от 1 до 100")

    try:
        database_path = Path(путь).expanduser()
        if not database_path.exists():
            return None
        if database_path.is_symlink() or not database_path.is_file():
            raise ОшибкаЧтенияСводкиСклада("Путь базы торгового ядра не является обычным файлом")
        uri = f"{database_path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            connection.execute("PRAGMA busy_timeout = 1000")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version != ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                raise ОшибкаЧтенияСводкиСклада("Версия схемы торгового ядра не подтверждена")
            integrity = connection.execute("PRAGMA quick_check").fetchone()
            if integrity is None or integrity[0] != "ok":
                raise ОшибкаЧтенияСводкиСклада("Проверка локальной базы торгового ядра не пройдена")
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ОшибкаЧтенияСводкиСклада("Связи локальной базы торгового ядра повреждены")
            rows = connection.execute(
                "WITH selected_products AS ("
                " SELECT product_id FROM inventory_units"
                " GROUP BY product_id ORDER BY product_id LIMIT ?"
                ") "
                "SELECT units.product_id, units.state, COUNT(*) AS quantity "
                "FROM inventory_units AS units "
                "JOIN selected_products AS selected ON selected.product_id = units.product_id "
                "GROUP BY units.product_id, units.state "
                "ORDER BY units.product_id, units.state",
                (лимит,),
            ).fetchall()
            counts: dict[str, dict[str, int]] = {}
            for row in rows:
                product_id = row["product_id"]
                state = row["state"]
                quantity = row["quantity"]
                if (
                    not isinstance(product_id, str)
                    or not product_id.strip()
                    or len(product_id) > 256
                    or any(ord(char) < 32 or ord(char) == 127 for char in product_id)
                    or state not in _СТАТУСЫ_ЕДИНИЦ
                    or type(quantity) is not int
                    or quantity < 1
                ):
                    raise ОшибкаЧтенияСводкиСклада("Остатки склада содержат неподтверждённые данные")
                product_counts = counts.setdefault(
                    product_id,
                    {status: 0 for status in _СТАТУСЫ_ЕДИНИЦ},
                )
                product_counts[state] = quantity
            try:
                return tuple(
                    ОстаткиТовараЯдра(
                        товар_id=product_id,
                        доступно=values["available"],
                        зарезервировано=values["reserved"],
                        использовано=values["consumed"],
                        ручная_проверка=values["manual_review"],
                    )
                    for product_id, values in sorted(counts.items())
                )
            except (TypeError, ValueError):
                raise ОшибкаЧтенияСводкиСклада("Остатки склада содержат неподтверждённые данные") from None
    except ОшибкаЧтенияСводкиСклада:
        raise
    except (OSError, sqlite3.Error, TypeError, ValueError):
        raise ОшибкаЧтенияСводкиСклада(
            "Локальная база торгового ядра недоступна или повреждена"
        ) from None


def прочитать_сводку_склада(путь: str | Path) -> СводкаСкладаЯдра | None:
    """Прочитать только агрегаты из существующей БД, не создавая и не мигрируя её."""
    try:
        path = Path(путь).expanduser()
        if not path.exists():
            return None
        if path.is_symlink() or not path.is_file():
            raise ОшибкаЧтенияСводкиСклада("Путь базы торгового ядра не является обычным файлом")
        uri = f"{path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            connection.execute("PRAGMA busy_timeout = 1000")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version != ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                raise ОшибкаЧтенияСводкиСклада("Версия схемы торгового ядра не подтверждена")
            integrity = connection.execute("PRAGMA quick_check").fetchone()
            if integrity is None or integrity[0] != "ok":
                raise ОшибкаЧтенияСводкиСклада("Проверка локальной базы торгового ядра не пройдена")
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ОшибкаЧтенияСводкиСклада("Связи локальной базы торгового ядра повреждены")
            rows = connection.execute(
                "SELECT state, COUNT(*) AS quantity FROM inventory_units GROUP BY state"
            ).fetchall()
            counts = {state: 0 for state in _СТАТУСЫ_ЕДИНИЦ}
            for row in rows:
                state = row["state"]
                quantity = row["quantity"]
                if state not in counts or type(quantity) is not int or quantity < 0:
                    raise ОшибкаЧтенияСводкиСклада("Состояние локального склада не подтверждено")
                counts[state] = quantity
            return СводкаСкладаЯдра(
                доступно=counts["available"],
                зарезервировано=counts["reserved"],
                использовано=counts["consumed"],
                ручная_проверка=counts["manual_review"],
            )
    except ОшибкаЧтенияСводкиСклада:
        raise
    except (OSError, sqlite3.Error, TypeError, ValueError):
        raise ОшибкаЧтенияСводкиСклада(
            "Локальная база торгового ядра недоступна или повреждена"
        ) from None
