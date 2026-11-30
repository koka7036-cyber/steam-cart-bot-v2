"""Автоматические сценарии полного локального fake-магазина без внешнего IO."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.sqlite_task_queue import SQLiteОчередьЗадач
from services.trading_core import Заказ, СостояниеЗаказа, СостояниеВыдачи, ТорговоеСобытие
from tests.fakes.local_shop import (
    ЛокальнаяВыдача,
    ЛокальныйМагазин,
    ЛокальнаяПлощадка,
    СобытиеЗаказа,
)


def событие(order_id: str, kind: str = "paid") -> СобытиеЗаказа:
    order = Заказ("FakeMarket", order_id, "steam-set", 1, СостояниеЗаказа.ОПЛАЧЕН, f"order:{order_id}")
    event = ТорговоеСобытие(
        "FakeMarket", f"event:{order_id}:{kind}", kind, f"event:{order_id}:{kind}", order_id
    )
    return СобытиеЗаказа(event, order)


def магазин(path, *, outcomes=None, clock=None):
    store = (
        SQLiteТорговоеХранилище(path, clock=clock)
        if clock is not None
        else SQLiteТорговоеХранилище(path)
    )
    marketplace = ЛокальнаяПлощадка()
    delivery = ЛокальнаяВыдача(outcomes)
    return store, marketplace, delivery, ЛокальныйМагазин(store, marketplace, delivery)


def test_duplicate_paid_event_delivers_once_and_consumes_reserved_unit(tmp_path):
    store, market, delivery, shop = магазин(tmp_path / "shop.sqlite3")
    assert isinstance(shop.очередь, SQLiteОчередьЗадач)
    store.добавить_единицы("steam-set", ["fake-asset"])
    paid = событие("order-1")
    market.добавить(paid)

    assert shop.обработать_следующее() == "delivered"
    market.повторить(paid)
    assert shop.обработать_следующее() == "повтор_игнорирован"
    assert delivery.вызовы == 1
    assert store.проверить_целостность().здорово is True


def test_cancel_before_reservation_leaves_inventory_available(tmp_path):
    store, market, _, shop = магазин(tmp_path / "shop.sqlite3")
    store.добавить_единицы("steam-set", ["fake-asset"])
    market.добавить(событие("cancelled-order", "cancelled"))

    assert shop.обработать_следующее() == "отмена_без_резерва"
    assert store.свободные_единицы("steam-set") == ("fake-asset",)


def test_confirmed_refund_before_delivery_releases_reservation(tmp_path):
    store, market, _, shop = магазин(tmp_path / "shop.sqlite3")
    store.добавить_единицы("steam-set", ["fake-asset"])
    paid = событие("refund-order")
    reserve = store.создать(paid.заказ, 1)
    market.добавить(событие("refund-order", "refunded"))

    assert shop.обработать_следующее() == "резерв_освобождён"
    assert store.получить_резерв(reserve.идентификатор).состояние.value == "released"
    assert store.свободные_единицы("steam-set") == ("fake-asset",)


def test_cancelled_reservation_is_released_and_late_paid_event_cannot_redeliver(tmp_path):
    store, market, delivery, shop = магазин(tmp_path / "shop.sqlite3")
    store.добавить_единицы("steam-set", ["fake-asset"])
    paid = событие("cancelled-order")
    reserve = store.создать(paid.заказ, 1)
    market.добавить(событие("cancelled-order", "cancelled"))

    assert shop.обработать_следующее() == "резерв_освобождён"
    market.повторить(paid)
    assert shop.обработать_следующее() == "требуется_проверка"
    assert store.получить_резерв(reserve.идентификатор).единицы == ("fake-asset",)
    assert delivery.вызовы == 0


def test_cancellation_after_delivery_intent_keeps_stock_locked(tmp_path):
    store, market, _, shop = магазин(tmp_path / "shop.sqlite3", outcomes=[СостояниеВыдачи.НЕИЗВЕСТНО])
    store.добавить_единицы("steam-set", ["fake-asset"])
    market.добавить(событие("uncertain-order"))
    assert shop.обработать_следующее() == "unknown"
    market.добавить(событие("uncertain-order", "cancelled"))

    assert shop.обработать_следующее() == "требуется_проверка"
    assert store.свободные_единицы("steam-set") == ()


def test_insufficient_inventory_then_replay_after_stock_arrives(tmp_path):
    store, market, delivery, shop = магазин(tmp_path / "shop.sqlite3")
    paid = событие("wait-stock")
    market.добавить(paid)
    assert shop.обработать_следующее() == "недостаточно_товара"
    assert store.получить_заказ("FakeMarket", "wait-stock") is None
    store.добавить_единицы("steam-set", ["fake-asset"])
    market.повторить(paid)

    assert shop.обработать_следующее() == "delivered"
    assert delivery.вызовы == 1


def test_marketplace_timeout_does_not_mutate_order_or_inventory(tmp_path):
    store, market, delivery, shop = магазин(tmp_path / "shop.sqlite3")
    store.добавить_единицы("steam-set", ["fake-asset"])
    market.сорвать_следующий_опрос()

    with pytest.raises(TimeoutError, match="Локальный таймаут"):
        shop.обработать_следующее()
    assert store.свободные_единицы("steam-set") == ("fake-asset",)
    assert delivery.вызовы == 0


def test_unknown_delivery_is_never_retried_after_restart(tmp_path):
    path = tmp_path / "shop.sqlite3"
    store, market, delivery, shop = магазин(path, outcomes=[СостояниеВыдачи.НЕИЗВЕСТНО])
    store.добавить_единицы("steam-set", ["fake-asset"])
    paid = событие("unknown-restart")
    market.добавить(paid)
    assert shop.обработать_следующее() == "unknown"

    restarted_store, restarted_market, restarted_delivery, restarted_shop = магазин(path)
    restarted_store.восстановить_прерванные_выдачи()
    restarted_market.повторить(paid)
    assert restarted_shop.обработать_следующее() == "повтор_игнорирован"
    assert delivery.вызовы == 1
    assert restarted_delivery.вызовы == 0


def test_confirmed_delivery_is_not_repeated_when_queue_ack_is_lost(tmp_path):
    path = tmp_path / "ack-lost.sqlite3"
    now = [100.0]
    store, market, delivery, shop = магазин(path, clock=lambda: now[0])
    store.добавить_единицы("steam-set", ["fake-asset"])
    paid = событие("ack-lost")
    market.добавить(paid)
    acknowledge = shop.очередь.завершить
    shop.очередь.завершить = lambda task: False

    assert shop.обработать_следующее() == "delivered"
    assert delivery.вызовы == 1
    shop.очередь.завершить = acknowledge

    restarted_store, restarted_market, restarted_delivery, restarted_shop = магазин(
        path, clock=lambda: now[0],
    )
    now[0] += 61.0
    restarted_market.повторить(paid)
    assert restarted_shop.очередь.восстановить_истёкшие() == 1

    assert restarted_shop.обработать_следующее() == "повтор_игнорирован"
    assert delivery.вызовы == 1
    assert restarted_delivery.вызовы == 0
    assert restarted_store.проверить_целостность().здорово is True


def test_persisted_unprocessed_marketplace_event_resumes_after_restart(tmp_path):
    path = tmp_path / "shop.sqlite3"
    now = [100.0]
    store, _, _, initial_shop = магазин(path, clock=lambda: now[0])
    store.добавить_единицы("steam-set", ["fake-asset"])
    paid = событие("pending-restart")
    assert initial_shop.очередь.поставить(paid.событие) is True
    (old_claim,) = initial_shop.очередь.забрать(1)
    assert old_claim == paid.событие

    restarted_store, restarted_market, restarted_delivery, restarted_shop = магазин(
        path, clock=lambda: now[0],
    )
    now[0] = 161.0
    assert restarted_shop.очередь.восстановить_истёкшие() == 1
    restarted_market.повторить(paid)

    assert restarted_shop.обработать_следующее() == "delivered"
    assert restarted_delivery.вызовы == 1
    assert restarted_shop.очередь.завершить(old_claim) is False


def test_restart_recovers_event_from_saved_order_without_platform_replay(tmp_path):
    path = tmp_path / "shop.sqlite3"
    now = [100.0]
    store, _, _, initial_shop = магазин(path, clock=lambda: now[0])
    store.добавить_единицы("steam-set", ["fake-asset"])
    paid = событие("order-saved-before-crash")
    store.создать(paid.заказ, 1)
    initial_shop.очередь.поставить(paid.событие)
    (old_claim,) = initial_shop.очередь.забрать()
    assert old_claim == paid.событие

    restarted_store, _, restarted_delivery, restarted_shop = магазин(
        path, clock=lambda: now[0],
    )
    now[0] = 161.0
    restarted_shop.очередь.восстановить_истёкшие()

    assert restarted_shop.обработать_следующее() == "delivered"
    assert restarted_delivery.вызовы == 1


def test_funpay_and_playerok_cannot_reserve_the_same_last_unit_concurrently(tmp_path):
    path = tmp_path / "shared-shop.sqlite3"
    first_store = SQLiteТорговоеХранилище(path)
    second_store = SQLiteТорговоеХранилище(path)
    first_store.добавить_единицы("steam-set", ["shared-fake-asset"])

    shops = []
    for platform, store in (("FunPay", first_store), ("Playerok", second_store)):
        marketplace = ЛокальнаяПлощадка()
        delivery = ЛокальнаяВыдача()
        order_id = f"{platform.lower()}-race"
        order = Заказ(platform, order_id, "steam-set", 1, СостояниеЗаказа.ОПЛАЧЕН,
                      f"order:{platform}:{order_id}")
        event = ТорговоеСобытие(platform, f"event:{order_id}", "paid",
                                f"event:{platform}:{order_id}", order_id)
        marketplace.добавить(СобытиеЗаказа(event, order))
        shops.append((ЛокальныйМагазин(store, marketplace, delivery, namespace=platform), delivery))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda item: item[0].обработать_следующее(), shops))

    assert sorted(results) == ["delivered", "недостаточно_товара"]
    assert sum(delivery.вызовы for _, delivery in shops) == 1
    assert sum(
        first_store.получить_резерв_заказа(platform, f"{platform.lower()}-race") is not None
        for platform in ("FunPay", "Playerok")
    ) == 1
    assert first_store.проверить_целостность().здорово is True
    assert first_store.свободные_единицы("steam-set") == ()
