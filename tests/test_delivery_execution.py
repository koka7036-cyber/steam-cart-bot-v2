"""Проверки общего исполнителя выдачи на временном SQLite и fake-адаптерах."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event

import pytest

from services.delivery_execution import ИсполнительВыдачи
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import Заказ, СостояниеЗаказа, СостояниеВыдачи


def подготовить(path):
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("product", ["unit"])
    order = Заказ("Fake", "order", "product", 1, СостояниеЗаказа.ОПЛАЧЕН, "order-key")
    return store, order, store.создать(order, 1)


@pytest.mark.parametrize("сбой", ["timeout", "error", "invalid", "foreign", "pending"])
def test_неопределённый_ответ_не_повторяется(tmp_path, сбой):
    path = tmp_path / "store.sqlite3"
    store, order, reserve = подготовить(path)
    calls = []

    def adapter(attempt):
        calls.append(attempt)
        if сбой == "timeout":
            raise TimeoutError("secret")
        if сбой == "error":
            raise RuntimeError("secret")
        if сбой == "invalid":
            return None
        if сбой == "foreign":
            return replace(attempt, идентификатор="foreign", состояние=СостояниеВыдачи.ВЫПОЛНЕНА)
        return attempt

    result, first = ИсполнительВыдачи(store).выполнить(order, reserve, "delivery-key", adapter)
    assert first and result.состояние is СостояниеВыдачи.НЕИЗВЕСТНО
    assert store.свободные_единицы("product") == ()
    assert store.получить_резерв(reserve.идентификатор).состояние.value == "manual_review"
    store.закрыть()
    reopened = SQLiteТорговоеХранилище(path)
    result, first = ИсполнительВыдачи(reopened).выполнить(order, reserve, "delivery-key", adapter)
    assert not first and result.состояние is СостояниеВыдачи.НЕИЗВЕСТНО
    assert len(calls) == 1
    assert reopened.проверить_целостность().здорово
    reopened.закрыть()


def test_подтверждение_списывает_только_один_раз(tmp_path):
    store, order, reserve = подготовить(tmp_path / "store.sqlite3")
    calls = []

    def adapter(attempt):
        calls.append(attempt)
        return replace(attempt, состояние=СостояниеВыдачи.ВЫПОЛНЕНА)

    executor = ИсполнительВыдачи(store)
    result, first = executor.выполнить(order, reserve, "delivery-key", adapter)
    repeated, again = executor.выполнить(order, reserve, "delivery-key", adapter)
    assert first and not again and result == repeated
    assert len(calls) == 1
    assert store.получить_резерв(reserve.идентификатор).состояние.value == "consumed"
    assert store.проверить_целостность().здорово


def test_конкурирующие_вызовы_не_отправляют_дважды(tmp_path):
    path = tmp_path / "store.sqlite3"
    store, order, reserve = подготовить(path)
    other = SQLiteТорговоеХранилище(path)
    entered, finish = Event(), Event()
    calls = []

    def adapter(attempt):
        calls.append(attempt)
        entered.set()
        assert finish.wait(10)
        return replace(attempt, состояние=СостояниеВыдачи.ВЫПОЛНЕНА)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(ИсполнительВыдачи(store).выполнить, order, reserve, "key", adapter)
        try:
            assert entered.wait(10)
            result, first = ИсполнительВыдачи(other).выполнить(order, reserve, "key", adapter)
            assert not first and result.состояние is СостояниеВыдачи.ВЫПОЛНЯЕТСЯ
        finally:
            finish.set()
        result, first = future.result(timeout=10)
    assert first and result.состояние is СостояниеВыдачи.ВЫПОЛНЕНА
    assert len(calls) == 1


def test_аварийный_выход_оставляет_intent_для_recovery(tmp_path):
    store, order, reserve = подготовить(tmp_path / "store.sqlite3")

    def crash(_attempt):
        raise SystemExit("synthetic process exit")

    with pytest.raises(SystemExit):
        ИсполнительВыдачи(store).выполнить(order, reserve, "key", crash)
    assert store.восстановить_прерванные_выдачи() == 1
    result, first = ИсполнительВыдачи(store).выполнить(order, reserve, "key", crash)
    assert not first and result.состояние is СостояниеВыдачи.НЕИЗВЕСТНО


def test_внешняя_ссылка_сохраняется_и_не_передаётся_другому_заказу(tmp_path):
    store, order, reserve = подготовить(tmp_path / "store.sqlite3")
    store.добавить_единицы("product", ["second-unit"])
    second = Заказ("Fake", "second", "product", 1, СостояниеЗаказа.ОПЛАЧЕН, "second-key")
    second_reserve = store.создать(second, 1)

    def adapter(attempt):
        return replace(
            attempt, состояние=СостояниеВыдачи.ВЫПОЛНЕНА,
            внешний_провайдер="fake", внешняя_ссылка="offer-1",
        )

    executor = ИсполнительВыдачи(store)
    first, _ = executor.выполнить(order, reserve, "first", adapter)
    assert first.внешняя_ссылка == "offer-1"
    assert store.получить_выдачу(first.идентификатор) == first
    other, _ = executor.выполнить(second, second_reserve, "second", adapter)
    assert other.состояние is СостояниеВыдачи.НЕИЗВЕСТНО
    assert not other.внешняя_ссылка
    assert store.получить_резерв(second_reserve.идентификатор).состояние.value == "manual_review"
    assert store.проверить_целостность().здорово
