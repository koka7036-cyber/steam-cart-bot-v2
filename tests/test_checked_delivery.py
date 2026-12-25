"""Проверки шлюза выдачи на временном SQLite и fake-адаптерах."""
from dataclasses import replace
from decimal import Decimal

import pytest

from product_model import Product
from services.checked_delivery import ШлюзПровереннойВыдачи
from services.delivery_plan import СпособВыдачи
from services.sqlite_trading_store import КонфликтРезервирования, SQLiteТорговоеХранилище
from services.trading_core import Заказ, СостояниеЗаказа, СостояниеВыдачи


def подготовить(tmp_path, method="key"):
    store = SQLiteТорговоеХранилище(tmp_path / "store.sqlite3")
    product = Product(
        "product", "Ключи", "Тест", "local", "source", Decimal("1"), Decimal("2"),
        "RUB", 1, method, "low", catalog_active=True,
    )
    order = Заказ("Fake", "order", "product", 1, СостояниеЗаказа.ОПЛАЧЕН, "order-key")
    store.добавить_единицы("product", ["unit"])
    assert store.сохранить_снимок_заказа(order, ожидаемая_ревизия=None)
    store.создать(order, 1)
    return store, product, order


def test_по_умолчанию_исполнение_запрещено(tmp_path):
    store, product, _ = подготовить(tmp_path)
    calls = []
    gateway = ШлюзПровереннойВыдачи(
        store, lambda _: product, адаптеры={СпособВыдачи.KEY: calls.append},
    )
    plan = gateway.составить("Fake", "order")
    with pytest.raises(PermissionError):
        gateway.выполнить(plan)
    assert not calls and store.получить_выдачу_заказа("Fake", "order") is None


def test_выбор_адаптера_и_защита_от_повтора(tmp_path):
    store, product, _ = подготовить(tmp_path)
    calls = []

    def deliver(attempt):
        calls.append(attempt)
        return replace(attempt, состояние=СостояниеВыдачи.ВЫПОЛНЕНА)

    gateway = ШлюзПровереннойВыдачи(
        store, lambda _: product, адаптеры={СпособВыдачи.KEY: deliver},
        разрешить_исполнение=True,
    )
    plan = gateway.составить("Fake", "order")
    result, first = gateway.выполнить(plan)
    assert first and result.состояние is СостояниеВыдачи.ВЫПОЛНЕНА
    with pytest.raises(ValueError):
        gateway.выполнить(plan)
    assert len(calls) == 1 and store.проверить_целостность().здорово


def test_смена_товара_или_способа_блокирует_старый_план(tmp_path):
    store, product, _ = подготовить(tmp_path)
    current = [product]
    gateway = ШлюзПровереннойВыдачи(
        store, lambda _: current[0], адаптеры={СпособВыдачи.KEY: lambda _: pytest.fail()},
        разрешить_исполнение=True,
    )
    plan = gateway.составить("Fake", "order")
    for changed in (replace(product, product_id="other"), replace(product, delivery_method="manual")):
        current[0] = changed
        with pytest.raises(ValueError):
            gateway.выполнить(plan)
    assert store.получить_выдачу_заказа("Fake", "order") is None


def test_отмена_между_проверкой_и_попыткой_блокирует_адаптер(tmp_path, monkeypatch):
    store, product, order = подготовить(tmp_path)
    gateway = ШлюзПровереннойВыдачи(
        store, lambda _: product, адаптеры={СпособВыдачи.KEY: lambda _: pytest.fail()},
        разрешить_исполнение=True,
    )
    plan = gateway.составить("Fake", "order")
    start = store.начать_выдачу

    def cancel_before_start(*args, **kwargs):
        assert store.сохранить_снимок_заказа(
            replace(order, состояние=СостояниеЗаказа.ОТМЕНЁН), ожидаемая_ревизия=1,
        )
        return start(*args, **kwargs)

    monkeypatch.setattr(store, "начать_выдачу", cancel_before_start)
    with pytest.raises(КонфликтРезервирования):
        gateway.выполнить(plan)
    assert store.получить_выдачу_заказа("Fake", "order") is None
    assert store.свободные_единицы("product") == ()


def test_ручной_способ_и_отсутствующий_адаптер_не_создают_попытку(tmp_path):
    store, product, _ = подготовить(tmp_path, "manual")
    gateway = ШлюзПровереннойВыдачи(store, lambda _: product, разрешить_исполнение=True)
    with pytest.raises(ValueError):
        gateway.выполнить(gateway.составить("Fake", "order"))
    product = replace(product, delivery_method="key")
    with pytest.raises(ValueError):
        gateway.выполнить(gateway.составить("Fake", "order"))
    with pytest.raises(ValueError):
        ШлюзПровереннойВыдачи(store, lambda _: product, адаптеры={СпособВыдачи.MANUAL: lambda _: None})
    assert store.получить_выдачу_заказа("Fake", "order") is None


def test_steam_требует_правила_состава(tmp_path):
    store, product, _ = подготовить(tmp_path, "steam_trade")
    gateway = ШлюзПровереннойВыдачи(store, lambda _: product)
    with pytest.raises(ValueError, match="правила"):
        gateway.составить("Fake", "order")


def test_steam_состав_берётся_из_правил_и_сверяется_с_резервом(tmp_path):
    from services.steam_set_product_rules import SteamSetProductRules

    store = SQLiteТорговоеХранилище(tmp_path / "steam.sqlite3")
    product = Product(
        "set", "Steam", "Набор", "local", "source", Decimal("1"), Decimal("2"),
        "RUB", 1, "steam_trade", "low", catalog_active=True,
    )
    order = Заказ("Fake", "steam-order", "set", 1, СостояниеЗаказа.ОПЛАЧЕН, "steam-key")
    units = tuple(f"unit-{n}" for n in range(5))
    store.добавить_единицы("set", units)
    assert store.сохранить_снимок_заказа(order, ожидаемая_ревизия=None)
    store.зарезервировать_точные_единицы(order, "hold", units)
    rules = SteamSetProductRules(
        {"version": 1, "products": {"set": [[str(n), "0"] for n in range(10, 15)]}},
        ["set"],
    )
    calls = []

    def deliver(attempt):
        calls.append(attempt)
        return replace(attempt, состояние=СостояниеВыдачи.ВЫПОЛНЕНА)

    gateway = ШлюзПровереннойВыдачи(
        store, lambda _: product, правила_steam=rules,
        адаптеры={СпособВыдачи.STEAM_TRADE: deliver}, разрешить_исполнение=True,
    )
    plan = gateway.составить("Fake", "steam-order")
    assert plan.единиц_на_товар == 5
    result, first = gateway.выполнить(plan)
    assert first and result.состояние is СостояниеВыдачи.ВЫПОЛНЕНА
    assert len(calls) == 1 and store.проверить_целостность().здорово

@pytest.mark.parametrize("active", [None, False])
def test_отключение_или_неизвестная_активность_после_плана_блокирует_выдачу(tmp_path, active):
    store, product, _ = подготовить(tmp_path)
    current, calls = [product], []
    gateway = ШлюзПровереннойВыдачи(
        store, lambda _: current[0], адаптеры={СпособВыдачи.KEY: calls.append},
        разрешить_исполнение=True,
    )
    plan = gateway.составить("Fake", "order")
    current[0] = replace(product, catalog_active=active)
    with pytest.raises(ValueError, match="устарел"):
        gateway.выполнить(plan)
    assert not calls and store.получить_выдачу_заказа("Fake", "order") is None
