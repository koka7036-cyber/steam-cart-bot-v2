"""Проверки выбора способа выдачи без доступа к внешним системам."""
from dataclasses import replace
from decimal import Decimal

import pytest

from product_model import Product
from services.delivery_plan import (
    СпособВыдачи,
    составить_план_выдачи,
    проверить_план_выдачи,
)
from services.trading_core import (
    Заказ,
    Резерв,
    СнимокЗаказа,
    СостояниеЗаказа,
    СостояниеРезерва,
)


def данные(способ="key", количество=2, множитель=1):
    product = Product(
        "product", "Категория", "Товар", "local", "source",
        Decimal("1"), Decimal("2"), "RUB", 10, способ, "low", catalog_active=True,
    )
    order = Заказ(
        "FunPay", "order", "product", количество,
        СостояниеЗаказа.РЕЗЕРВ_СОЗДАН, "order-key",
    )
    snapshot = СнимокЗаказа(replace(order, состояние=СостояниеЗаказа.ОПЛАЧЕН), 3)
    reserve = Резерв(
        "reserve", "FunPay:order", "product",
        tuple(f"unit-{n}" for n in range(количество * множитель)),
    )
    return product, order, reserve, snapshot


@pytest.mark.parametrize("method", list(СпособВыдачи))
def test_явные_способы_и_ручная_выдача(method):
    args = данные(method.value)
    plan = составить_план_выдачи(*args)
    assert plan.способ is method
    assert plan.требует_оператора is (method is СпособВыдачи.MANUAL)
    assert plan.ревизия_снимка == 3
    assert проверить_план_выдачи(plan, *args)
    assert "unit-" not in repr(plan)
    assert plan.отпечаток not in repr(plan)


@pytest.mark.parametrize("method", ["unknown", "KEY", " key ", ""])
def test_неизвестный_способ_запрещён(method):
    if not method:
        product, order, reserve, snapshot = данные()
        with pytest.raises(ValueError):
            replace(product, delivery_method=method)
        return
    with pytest.raises(ValueError):
        составить_план_выдачи(*данные(method))


@pytest.mark.parametrize("field,value", [
    ("площадка", "Playerok"),
    ("идентификатор", "other"),
    ("товар_id", "other"),
    ("количество", 3),
    ("ключ_идемпотентности", "other"),
    ("состояние", СостояниеЗаказа.ВОЗВРАТ),
    ("состояние", СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ),
])
def test_оплаченный_снимок_должен_совпасть(field, value):
    product, order, reserve, snapshot = данные()
    bad = replace(snapshot, заказ=replace(snapshot.заказ, **{field: value}))
    with pytest.raises(ValueError):
        составить_план_выдачи(product, order, reserve, bad)


@pytest.mark.parametrize("state", [
    СостояниеЗаказа.ОПЛАЧЕН,
    СостояниеЗаказа.ОТМЕНЁН,
    СостояниеЗаказа.ВЫДАЁТСЯ,
])
def test_заказ_должен_быть_зарезервирован(state):
    product, order, reserve, snapshot = данные()
    with pytest.raises(ValueError):
        составить_план_выдачи(product, replace(order, состояние=state), reserve, snapshot)


@pytest.mark.parametrize("changes", [
    {"заказ_id": "Playerok:order"},
    {"товар_id": "other"},
    {"единицы": ("one",)},
    {"состояние": СостояниеРезерва.ОСВОБОЖДЁН},
    {"состояние": СостояниеРезерва.ИСПОЛЬЗОВАН},
])
def test_резерв_должен_быть_точным_и_активным(changes):
    product, order, reserve, snapshot = данные()
    with pytest.raises(ValueError):
        составить_план_выдачи(product, order, replace(reserve, **changes), snapshot)


def test_нет_снимка_или_товар_отключён():
    product, order, reserve, snapshot = данные()
    with pytest.raises(ValueError):
        составить_план_выдачи(product, order, reserve, None)
    with pytest.raises(ValueError):
        составить_план_выдачи(replace(product, catalog_active=False), order, reserve, snapshot)
    with pytest.raises(ValueError):
        составить_план_выдачи(replace(product, product_id="other"), order, reserve, snapshot)


def test_составной_steam_требует_явного_числа_единиц():
    args = данные("steam_trade", количество=2, множитель=5)
    with pytest.raises(ValueError):
        составить_план_выдачи(*args)
    plan = составить_план_выдачи(*args, единиц_на_товар=5)
    assert проверить_план_выдачи(plan, *args, единиц_на_товар=5)
    assert not проверить_план_выдачи(plan, *args)
    with pytest.raises(ValueError):
        составить_план_выдачи(*данные("key", множитель=5), единиц_на_товар=5)


@pytest.mark.parametrize("count", [True, False, 0, -1, 101, 1.0, "1"])
def test_некорректный_множитель_отклонён(count):
    with pytest.raises(ValueError):
        составить_план_выдачи(*данные("steam_trade"), единиц_на_товар=count)


def test_повторная_проверка_связывает_ревизию_и_состав_резерва():
    product, order, reserve, snapshot = данные()
    plan = составить_план_выдачи(product, order, reserve, snapshot)
    assert not проверить_план_выдачи(
        plan, product, order, reserve, replace(snapshot, ревизия=4),
    )
    assert not проверить_план_выдачи(
        plan, product, order, replace(reserve, единицы=("other-1", "other-2")), snapshot,
    )
    assert not проверить_план_выдачи(
        plan, replace(product, delivery_method="manual"), order, reserve, snapshot,
    )
    assert not проверить_план_выдачи(replace(plan, отпечаток="wrong"), product, order, reserve, snapshot)
    assert not проверить_план_выдачи(None, product, order, reserve, snapshot)

@pytest.mark.parametrize("active", [None, False])
@pytest.mark.parametrize("method", list(СпособВыдачи))
def test_неподтверждённая_активность_блокирует_план(active, method):
    product, order, reserve, snapshot = данные(method.value)
    plan = составить_план_выдачи(product, order, reserve, snapshot)
    product = replace(product, catalog_active=active)
    with pytest.raises(ValueError, match="(?i)активность"):
        составить_план_выдачи(product, order, reserve, snapshot)
    assert not проверить_план_выдачи(plan, product, order, reserve, snapshot)
