import sqlite3

import pytest

from services.sqlite_trading_read_model import (
    ОшибкаЧтенияСводкиСклада,
    прочитать_снимки_заказов,
)
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import Заказ, СостояниеЗаказа


def _заказ(platform, order_id, product_id, state, quantity=1):
    return Заказ(
        platform, order_id, product_id, quantity, state, f"idempotency:{platform}:{order_id}",
    )


def test_read_only_orders_view_sorts_filters_and_caps_results(tmp_path):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    for order in (
        _заказ("Playerok", "p-2", "product-b", СостояниеЗаказа.ОПЛАЧЕН, 2),
        _заказ("FunPay", "f-1", "product-a", СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА),
        _заказ("Playerok", "p-1", "product-a", СостояниеЗаказа.ОПЛАЧЕН),
    ):
        assert store.сохранить_снимок_заказа(order, ожидаемая_ревизия=None)

    all_orders = прочитать_снимки_заказов(path, лимит=2)
    filtered = прочитать_снимки_заказов(
        path, площадка="Playerok", состояние="paid", лимит=10,
    )

    assert [(row.площадка, row.заказ_id) for row in all_orders] == [
        ("FunPay", "f-1"), ("Playerok", "p-1"),
    ]
    assert [(row.площадка, row.заказ_id) for row in filtered] == [
        ("Playerok", "p-1"), ("Playerok", "p-2"),
    ]
    assert filtered[1].количество == 2
    assert filtered[1].состояние == "paid"
    assert filtered[1].ревизия == 1
    assert not hasattr(filtered[0], "ключ_идемпотентности")


def test_orders_read_model_distinguishes_missing_database_from_empty_database(tmp_path):
    missing = tmp_path / "missing.sqlite3"
    assert прочитать_снимки_заказов(missing) is None

    empty_path = tmp_path / "empty.sqlite3"
    SQLiteТорговоеХранилище(empty_path)
    assert прочитать_снимки_заказов(empty_path) == ()


def test_orders_read_model_rejects_unconfirmed_schema_without_migration(tmp_path):
    path = tmp_path / "future.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA user_version = 999")

    with pytest.raises(ОшибкаЧтенияСводкиСклада):
        прочитать_снимки_заказов(path)
    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 999


@pytest.mark.parametrize("limit", [0, -1, 101, True, "10"])
def test_orders_read_model_rejects_invalid_limit_before_opening_database(tmp_path, limit):
    with pytest.raises(ValueError):
        прочитать_снимки_заказов(tmp_path / "not-created.sqlite3", лимит=limit)


def test_orders_read_model_rejects_unknown_state_before_opening_database(tmp_path):
    with pytest.raises(ValueError, match="неизвестен"):
        прочитать_снимки_заказов(
            tmp_path / "not-created.sqlite3", состояние="unknown",
        )

