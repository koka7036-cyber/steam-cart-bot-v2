"""Read-only aggregate view of the local SQLite trading warehouse."""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import sqlite3

from services.sqlite_trading_store import ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ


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
