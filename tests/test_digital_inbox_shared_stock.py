"""Совместный склад двух площадок при конкурирующих подтверждённых оплатах."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from product_model import Product
from services.digital_marketplace_binding import ПодтверждённаяПокупка
from services.funpay_inbox_consumer import FunPayInboxConsumer, событие_оплаты_funpay
from services.funpay_verified_digital import РезультатПроверкиFunPay
from services.playerok_event_adapter import нормализовать_playerok_событие
from services.playerok_inbox_consumer import PlayerokInboxConsumer
from services.playerok_verified_digital import ПодтверждённоеКоличествоPlayerok
from services.sqlite_task_queue import SQLiteОчередьЗадач
from services.sqlite_trading_store import SQLiteТорговоеХранилище


def test_competing_marketplaces_never_oversell_shared_stock(tmp_path):
    path = tmp_path / "core.sqlite3"
    product = Product(
        "shared", "keys", "Тестовый ключ", "local", "src", 1, 2, "RUB", 1,
        "key", "low", catalog_active=True, funpay_lot_id="456",
        funpay_units_per_item=1, playerok_item_id="listing-1", playerok_sets_per_item=1,
    )
    with SQLiteТорговоеХранилище(path) as store:
        store.добавить_единицы("shared", ("synthetic-1",))
        assert store.принять_событие(событие_оплаты_funpay("ABCD1234"))
        event = нормализовать_playerok_событие({
            "deal_id": "deal-1", "event_type": "ITEM_PAID", "status": "paid",
            "item_id": "listing-1", "sets": 1,
        })
        assert event is not None and store.принять_событие(event)

    barrier = Barrier(2)

    def process(platform):
        with SQLiteТорговоеХранилище(path) as store:
            queue = SQLiteОчередьЗадач(
                store, namespace=platform, retry_base_seconds=0, retry_max_seconds=0,
            )
            if platform == "FunPay":
                consumer = FunPayInboxConsumer(
                    store, очередь=queue,
                    проверить_покупку=lambda ident: РезультатПроверкиFunPay(
                        ПодтверждённаяПокупка("FunPay", ident, "456", 1, True), None,
                    ),
                    загрузить_каталог=lambda: (product,),
                )
            else:
                consumer = PlayerokInboxConsumer(
                    store, очередь=queue,
                    загрузить_ledger=lambda: {"orders": {"deal-1": {
                        "deal_id": "deal-1", "item_id": "listing-1", "sets": 1,
                        "platform_status": "paid", "fulfillment_status": "awaiting_trade_url",
                    }}},
                    загрузить_каталог=lambda: (product,),
                    загрузить_количество=lambda ident: ПодтверждённоеКоличествоPlayerok(ident, "listing-1", 1),
                )
            barrier.wait(timeout=10)
            return consumer.обработать(1)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(process, ("FunPay", "Playerok")))

    assert sum(r.завершено for r in results) == 1
    assert sum(r.ручная_проверка for r in results) == 1
    with SQLiteТорговоеХранилище(path) as store:
        reservations = (
            store.получить_резерв_заказа("FunPay", "ABCD1234"),
            store.получить_резерв_заказа("Playerok", "deal-1"),
        )
        assert sum(r is not None for r in reservations) == 1
        assert next(r for r in reservations if r is not None).единицы == ("synthetic-1",)
        assert store.свободные_единицы("shared") == ()
        assert store.получить_выдачу_заказа("FunPay", "ABCD1234") is None
        assert store.получить_выдачу_заказа("Playerok", "deal-1") is None
