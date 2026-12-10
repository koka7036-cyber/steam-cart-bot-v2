"""Блокировка торгового контура на время локальной операции ASF."""

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from runtime.process_guards import acquire_polling_guard, acquire_store_data_lock
from services.trading_core import СостояниеВыдачи, СостояниеЗаказа


_STABLE_ORDER_STATES = (
    СостояниеЗаказа.НОВЫЙ, СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ,
    СостояниеЗаказа.ОПЛАЧЕН, СостояниеЗаказа.ВЫДАН, СостояниеЗаказа.ЗАВЕРШЁН,
    СостояниеЗаказа.ОТМЕНЁН, СостояниеЗаказа.ВОЗВРАТ,
)


def _trade_state_is_idle(database: Path) -> bool:
    placeholders = ", ".join(["?"] * len(_STABLE_ORDER_STATES))
    try:
        uri = f"{database.resolve(strict=True).as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1)) as connection:
            order = connection.execute(
                f"SELECT 1 FROM orders WHERE state NOT IN ({placeholders}) LIMIT 1",
                _STABLE_ORDER_STATES,
            ).fetchone()
            delivery = connection.execute(
                "SELECT 1 FROM delivery_attempts WHERE state NOT IN (?, ?) LIMIT 1",
                (СостояниеВыдачи.ВЫПОЛНЕНА, СостояниеВыдачи.ОШИБКА),
            ).fetchone()
    except (OSError, sqlite3.Error):
        return False
    return order is None and delivery is None


@contextmanager
def asf_maintenance(project_dir: Path, data_dir: Path):
    """Использовать порядок блокировок автономного резервного копирования."""
    with acquire_polling_guard(project_dir) as polling_acquired:
        if not polling_acquired:
            yield False
            return
        try:
            store_lock = acquire_store_data_lock(data_dir)
        except OSError:
            store_lock = None
        if store_lock is None:
            yield False
            return
        with store_lock:
            yield _trade_state_is_idle(data_dir / "trading_core.sqlite3")
