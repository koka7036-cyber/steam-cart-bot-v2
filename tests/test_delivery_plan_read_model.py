"""Проверки просмотра плана на временной SQLite без изменений данных."""
from dataclasses import replace
from decimal import Decimal
import hashlib
import sqlite3

import pytest

from product_model import Product
from services.delivery_plan_read_model import прочитать_план_выдачи
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_set_product_rules import SteamSetProductRules
from services.trading_core import Заказ, СостояниеЗаказа


def данные(path, method="key", units=("private-unit",)):
    store = SQLiteТорговоеХранилище(path)
    product = Product("product", "Категория", "Товар", "local", "source",
                      Decimal("1"), Decimal("2"), "RUB", 1, method, "low", catalog_active=True)
    order = Заказ("FunPay", "order", "product", 1, СостояниеЗаказа.ОПЛАЧЕН, "private-key")
    store.добавить_единицы("product", units)
    assert store.сохранить_снимок_заказа(order, ожидаемая_ревизия=None)
    store.зарезервировать_точные_единицы(order, "hold", units)
    store.закрыть()
    return product, order


def test_просмотр_не_меняет_базу_и_не_раскрывает_ключи(tmp_path):
    path = tmp_path / "store.sqlite3"
    product, _ = данные(path)
    before = hashlib.sha256(path.read_bytes()).digest()
    result = прочитать_план_выдачи(path, "FunPay", "order", [product])
    assert result == {"способ": "key", "требует_оператора": False, "ревизия_снимка": 1,
                      "количество": 1, "единиц_на_товар": 1}
    assert "private" not in repr(result)
    assert hashlib.sha256(path.read_bytes()).digest() == before


def test_нет_базы_или_заказа(tmp_path):
    path = tmp_path / "store.sqlite3"
    assert прочитать_план_выдачи(path, "FunPay", "order", []) is None
    assert not path.exists()
    product, _ = данные(path)
    assert прочитать_план_выдачи(path, "Playerok", "order", [product]) is None


def test_ручной_способ_и_каталог(tmp_path):
    path = tmp_path / "store.sqlite3"
    product, _ = данные(path, "manual")
    assert прочитать_план_выдачи(path, "FunPay", "order", [product])["требует_оператора"]
    for products in ([], [product, product], [replace(product, catalog_active=False)]):
        with pytest.raises(ValueError):
            прочитать_план_выдачи(path, "FunPay", "order", products)


def test_отмена_блокирует_план(tmp_path):
    path = tmp_path / "store.sqlite3"
    product, order = данные(path)
    store = SQLiteТорговоеХранилище(path)
    assert store.сохранить_снимок_заказа(
        replace(order, состояние=СостояниеЗаказа.ОТМЕНЁН), ожидаемая_ревизия=1,
    )
    store.закрыть()
    with pytest.raises(ValueError, match="Оплата"):
        прочитать_план_выдачи(path, "FunPay", "order", [product])


@pytest.mark.parametrize("sql", [
    "DELETE FROM reservation_units",
    "UPDATE inventory_units SET state='manual_review'",
    "UPDATE inventory_units SET product_id='other'",
    "UPDATE reservations SET unit_count=2",
    "UPDATE reservation_units SET ordinal=5",
    "UPDATE marketplace_order_snapshots SET state='secret-invalid-state'",
])
def test_повреждённый_резерв_и_снимок_не_раскрываются(tmp_path, sql):
    path = tmp_path / "store.sqlite3"
    product, _ = данные(path)
    with sqlite3.connect(path) as db:
        db.execute('PRAGMA ignore_check_constraints=ON')
        db.execute(sql)
    with pytest.raises(ValueError) as error:
        прочитать_план_выдачи(path, "FunPay", "order", [product])
    assert "private" not in str(error.value)
    assert "secret-invalid-state" not in str(error.value)


def test_steam_состав_требует_правила(tmp_path):
    path = tmp_path / "store.sqlite3"
    product, _ = данные(path, "steam_trade", tuple(f"unit-{n}" for n in range(5)))
    with pytest.raises(ValueError, match="правила"):
        прочитать_план_выдачи(path, "FunPay", "order", [product])
    rules = SteamSetProductRules(
        {"version": 1, "products": {"product": [[str(n), "0"] for n in range(10, 15)]}},
        ["product"],
    )
    result = прочитать_план_выдачи(path, "FunPay", "order", [product], rules)
    assert result["единиц_на_товар"] == 5


def test_неверная_схема_и_путь_отклоняются(tmp_path):
    path = tmp_path / "bad.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA user_version=1")
    with pytest.raises(ValueError, match="Версия"):
        прочитать_план_выдачи(path, "FunPay", "order", [])
    with pytest.raises(ValueError, match="Путь"):
        прочитать_план_выдачи(tmp_path, "FunPay", "order", [])
    with pytest.raises(ValueError, match="Идентификатор"):
        прочитать_план_выдачи(path, "FunPay", "order\n", [])
