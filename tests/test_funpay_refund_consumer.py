"""Сверка возвратов FunPay на изолированном складе без выдачи."""
import pytest

from product_model import Product
from services.digital_marketplace_binding import ПодтверждённаяПокупка
from services.funpay_inbox_consumer import (
    FunPayInboxConsumer, событие_возврата_funpay, событие_оплаты_funpay,
)
from services.funpay_verified_digital import РезультатПроверкиFunPay
from services.funpay_verified_refund import (
    ПодтверждённыйВозвратFunPay, РезультатПроверкиВозвратаFunPay,
)
from services.sqlite_task_queue import SQLiteОчередьЗадач
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import СостояниеЗаказа, СостояниеРезерва


def product():
    return Product(product_id="key-1", category="keys", name="Ключ", source="local",
                   source_product_id="src", purchase_price=1, sale_price=2, currency="RUB",
                   quantity=3, delivery_method="key", risk_level="low", catalog_active=True,
                   funpay_lot_id="456", funpay_units_per_item=2)


def setup(tmp_path, *, clock=None):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3", **({"clock": clock} if clock else {}))
    store.добавить_единицы("key-1", ("a", "b", "c"))
    queue = SQLiteОчередьЗадач(store, namespace="FunPay", retry_base_seconds=0, retry_max_seconds=0)
    return store, queue


def refund(ident):
    return РезультатПроверкиВозвратаFunPay(ПодтверждённыйВозвратFunPay(ident, "456", 1), None)


def worker(store, queue, check=refund):
    return FunPayInboxConsumer(
        store, очередь=queue, загрузить_каталог=lambda: (product(),),
        проверить_покупку=lambda ident: РезультатПроверкиFunPay(
            ПодтверждённаяПокупка("FunPay", ident, "456", 1, True), None),
        проверить_возврат=check,
    )


def test_confirmed_refund_releases_only_once(tmp_path):
    store, queue = setup(tmp_path)
    queue.поставить(событие_оплаты_funpay("ABCD"))
    assert worker(store, queue).обработать().завершено == 1
    event = событие_возврата_funpay("ABCD")
    assert queue.поставить(event) and not queue.поставить(event)
    result = worker(store, queue).обработать()
    assert result.завершено == 1 and result.заказы[0].состояние is СостояниеЗаказа.ВОЗВРАТ
    assert store.получить_резерв_заказа("FunPay", "ABCD").состояние is СостояниеРезерва.ОСВОБОЖДЁН
    assert len(store.свободные_единицы("key-1")) == 3
    assert worker(store, queue).обработать().проверено == 0


def test_refund_before_paid_blocks_late_reservation(tmp_path):
    store, queue = setup(tmp_path)
    queue.поставить(событие_возврата_funpay("ABCD"))
    assert worker(store, queue).обработать().завершено == 1
    assert store.получить_снимок_заказа("FunPay", "ABCD").заказ.состояние is СостояниеЗаказа.ВОЗВРАТ
    queue.поставить(событие_оплаты_funpay("ABCD"))
    assert worker(store, queue).обработать().ручная_проверка == 1
    assert store.получить_резерв_заказа("FunPay", "ABCD") is None


@pytest.mark.parametrize("check", [
    None,
    lambda ident: refund("OTHER"),
    lambda ident: РезультатПроверкиВозвратаFunPay(ПодтверждённыйВозвратFunPay(ident, "999", 1), None),
    lambda ident: None,
])
def test_unconfirmed_or_mismatched_refund_keeps_reservation(tmp_path, check):
    from services.sqlite_trading_read_model import прочитать_события_на_проверке

    store, queue = setup(tmp_path)
    queue.поставить(событие_оплаты_funpay("ABCD"))
    worker(store, queue).обработать()
    queue.поставить(событие_возврата_funpay("ABCD"))
    assert worker(store, queue, check).обработать().ручная_проверка == 1
    assert len(store.свободные_единицы("key-1")) == 1
    assert store.получить_снимок_заказа("FunPay", "ABCD").заказ.состояние is СостояниеЗаказа.ОПЛАЧЕН
    row, = прочитать_события_на_проверке(tmp_path / "core.sqlite3", "FunPay")["события"]
    assert row["причина"] == "refund_unconfirmed"


def test_expired_refund_claim_does_not_release_stock(tmp_path):
    now = [1000.0]
    store, queue = setup(tmp_path, clock=lambda: now[0])
    queue.поставить(событие_оплаты_funpay("ABCD"))
    worker(store, queue).обработать()
    queue.поставить(событие_возврата_funpay("ABCD"))
    reclaimed = []

    def delayed(ident):
        now[0] += 61
        queue.восстановить_истёкшие()
        reclaimed.extend(queue.забрать(1))
        return refund(ident)

    assert worker(store, queue, delayed).обработать().отложено == 1
    assert len(store.свободные_единицы("key-1")) == 1
    assert len(reclaimed) == 1 and queue.завершить(reclaimed[0])


def test_transient_refund_evidence_retries(tmp_path):
    store, queue = setup(tmp_path)
    queue.поставить(событие_оплаты_funpay("ABCD"))
    worker(store, queue).обработать()
    queue.поставить(событие_возврата_funpay("ABCD"))
    unavailable = lambda ident: РезультатПроверкиВозвратаFunPay(None, "link_unavailable")
    assert worker(store, queue, unavailable).обработать().отложено == 1
    assert len(store.свободные_единицы("key-1")) == 1
    assert worker(store, queue).обработать().завершено == 1


def test_refund_replay_after_commit_before_ack_is_idempotent(tmp_path):
    store, _ = setup(tmp_path)

    class AckFailingQueue(SQLiteОчередьЗадач):
        fail = True

        def завершить(self, event):
            if event.тип == "order_refunded" and self.fail:
                self.fail = False
                raise OSError("synthetic")
            return super().завершить(event)

    queue = AckFailingQueue(store, namespace="FunPay", retry_base_seconds=0, retry_max_seconds=0)
    queue.поставить(событие_оплаты_funpay("ABCD"))
    assert worker(store, queue).обработать().завершено == 1
    queue.поставить(событие_возврата_funpay("ABCD"))
    assert worker(store, queue).обработать().отложено == 1
    first = store.аудит_заказа("FunPay", "ABCD")
    assert len(store.свободные_единицы("key-1")) == 3
    assert worker(store, queue).обработать().завершено == 1
    assert store.аудит_заказа("FunPay", "ABCD") == first
    assert len(store.свободные_единицы("key-1")) == 3
    assert store.проверить_целостность().здорово
