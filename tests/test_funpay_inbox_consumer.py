"""Изолированные проверки durable inbox FunPay без сети и выдачи."""
from dataclasses import dataclass, replace
from enum import Enum

import pytest

from product_model import Product
from services.digital_marketplace_binding import ПодтверждённаяПокупка
from services.funpay_inbox_consumer import FunPayInboxConsumer, событие_оплаты_funpay
from services.funpay_verified_digital import (
    РезультатПроверкиFunPay, СвязьЗаказаСЛотомFunPay, проверить_цифровой_заказ_funpay,
)
from services.sqlite_task_queue import SQLiteОчередьЗадач
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.sqlite_trading_read_model import прочитать_события_на_проверке
from services.trading_core import СостояниеЗаказа


class Status(Enum):
    PAID = 1
    NEW = 2


@dataclass
class FullOrder:
    id: str
    seller_id: int = 123
    status: Status = Status.PAID
    amount: int = 1


def product(**changes):
    values = dict(
        product_id="key-1", category="keys", name="Ключ", source="local",
        source_product_id="src", purchase_price=1, sale_price=2, currency="RUB",
        quantity=7, delivery_method="key", risk_level="low", catalog_active=True,
        funpay_lot_id="456", funpay_units_per_item=2,
    )
    return Product(**(values | changes))


def verify(order_id, *, status=Status.PAID, source=True):
    return проверить_цифровой_заказ_funpay(
        order_id, FullOrder(order_id, status=status), продавец_id=123,
        тип_полного_заказа=FullOrder, оплаченный_статус=Status.PAID,
        источник_связи=(
            (lambda ident, seller: СвязьЗаказаСЛотомFunPay(ident, seller, "456", 1))
            if source is True else source
        ),
    )


def setup_store(tmp_path, *, clock=None):
    kwargs = {"clock": clock} if clock is not None else {}
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3", **kwargs)
    queue = SQLiteОчередьЗадач(store, namespace="FunPay", retry_base_seconds=0, retry_max_seconds=0)
    return store, queue


def consumer(store, queue, *, check=verify, catalog=None):
    return FunPayInboxConsumer(
        store, очередь=queue, проверить_покупку=check,
        загрузить_каталог=lambda: (product(),) if catalog is None else catalog,
    )


def test_confirmed_payment_reserves_exact_units_once_without_delivery(tmp_path):
    store, queue = setup_store(tmp_path)
    store.добавить_единицы("key-1", ("asset-1", "asset-2", "asset-3"))
    event = событие_оплаты_funpay("ABCD1234")
    assert queue.поставить(event)
    assert not queue.поставить(event)
    result = consumer(store, queue).обработать()
    assert (result.проверено, result.завершено, result.ручная_проверка, result.отложено) == (1, 1, 0, 0)
    assert result.заказы[0].количество == 2
    assert result.заказы[0].состояние is СостояниеЗаказа.ОПЛАЧЕН
    reservation = store.получить_резерв_заказа("FunPay", "ABCD1234")
    assert reservation is not None and len(reservation.единицы) == 2
    assert store.получить_выдачу_заказа("FunPay", "ABCD1234") is None
    assert len(store.свободные_единицы("key-1")) == 1
    assert consumer(store, queue).обработать().проверено == 0


@pytest.mark.parametrize("unavailable", [False, True])
def test_repeated_temporary_failure_moves_to_manual_review(tmp_path, unavailable):
    store, queue = setup_store(tmp_path)
    store.добавить_единицы("key-1", ("asset-1", "asset-2"))
    queue.поставить(событие_оплаты_funpay("ABCD1234"))

    def fail(_):
        if unavailable:
            return РезультатПроверкиFunPay(None, "link_unavailable")
        raise TimeoutError()

    worker = consumer(store, queue, check=fail)
    for _ in range(7):
        result = worker.обработать()
        assert (result.отложено, result.ручная_проверка) == (1, 0)
    result = worker.обработать()
    assert (result.отложено, result.ручная_проверка) == (0, 1)
    assert worker.обработать().проверено == 0
    assert store.получить_резерв_заказа("FunPay", "ABCD1234") is None
    assert queue.сводка()["ручная_проверка"] == 1


@pytest.mark.parametrize("check", [
    lambda ident: verify(ident, status=Status.NEW),
    lambda ident: verify(ident, source=None),
    lambda ident: verify("OTHER123"),
    lambda ident: РезультатПроверкиFunPay(
        ПодтверждённаяПокупка("Playerok", ident, "456", 1, True), None,
    ),
    lambda ident: None,
])
def test_unconfirmed_or_mismatched_payment_goes_to_manual_review(tmp_path, check):
    store, queue = setup_store(tmp_path)
    store.добавить_единицы("key-1", ("asset-1", "asset-2"))
    queue.поставить(событие_оплаты_funpay("ABCD1234"))
    result = consumer(store, queue, check=check).обработать()
    assert (result.завершено, result.ручная_проверка) == (0, 1)
    assert store.получить_резерв_заказа("FunPay", "ABCD1234") is None
    assert queue.сводка()["ручная_проверка"] == 1
    assert прочитать_события_на_проверке(tmp_path / "core.sqlite3", "FunPay")["события"][0]["причина"] == "payment_unconfirmed"


@pytest.mark.parametrize("catalog, stock, reason", [
    ((product(), product(product_id="key-2")), ("asset-1", "asset-2"), "product_mapping_invalid"),
    ((product(),), ("asset-1",), "stock_insufficient"),
])
def test_ambiguous_binding_or_insufficient_stock_requires_review(tmp_path, catalog, stock, reason):
    store, queue = setup_store(tmp_path)
    store.добавить_единицы("key-1", stock)
    queue.поставить(событие_оплаты_funpay("ABCD1234"))
    result = consumer(store, queue, catalog=catalog).обработать()
    assert (result.завершено, result.ручная_проверка) == (0, 1)
    assert store.получить_резерв_заказа("FunPay", "ABCD1234") is None
    assert len(store.свободные_единицы("key-1")) == len(stock)
    assert прочитать_события_на_проверке(tmp_path / "core.sqlite3", "FunPay")["события"][0]["причина"] == reason


def test_temporary_link_failure_retries_without_reservation(tmp_path):
    store, queue = setup_store(tmp_path)
    store.добавить_единицы("key-1", ("asset-1", "asset-2"))
    queue.поставить(событие_оплаты_funpay("ABCD1234"))

    def unavailable(*_):
        raise TimeoutError("synthetic")

    first = consumer(store, queue, check=lambda ident: verify(ident, source=unavailable)).обработать()
    assert (first.отложено, first.ручная_проверка) == (1, 0)
    assert store.получить_резерв_заказа("FunPay", "ABCD1234") is None
    assert consumer(store, queue).обработать().завершено == 1


def test_invalid_event_identity_never_calls_verifier(tmp_path):
    store, queue = setup_store(tmp_path)
    event = replace(событие_оплаты_funpay("ABCD1234"), тип="order_cancelled")
    queue.поставить(event)

    def unexpected(_):
        pytest.fail("Проверка не должна вызываться для некорректного события")

    result = consumer(store, queue, check=unexpected).обработать()
    assert result.ручная_проверка == 1
    assert прочитать_события_на_проверке(tmp_path / "core.sqlite3", "FunPay")["события"][0]["причина"] == "invalid_event"


def test_expired_claim_cannot_reserve_after_verification(tmp_path):
    now = [1000.0]
    store, queue = setup_store(tmp_path, clock=lambda: now[0])
    store.добавить_единицы("key-1", ("asset-1", "asset-2"))
    queue.поставить(событие_оплаты_funpay("ABCD1234"))
    claimed_again = []

    def delayed(ident):
        now[0] += 61
        queue.восстановить_истёкшие()
        claimed_again.extend(queue.забрать(1))
        return verify(ident)

    result = consumer(store, queue, check=delayed).обработать()
    assert (result.завершено, result.отложено) == (0, 1)
    assert len(claimed_again) == 1
    assert store.получить_резерв_заказа("FunPay", "ABCD1234") is None
    assert queue.завершить(claimed_again[0]) is True


def test_ack_failure_replays_without_second_reservation(tmp_path):
    store, _ = setup_store(tmp_path)

    class AckFailingQueue(SQLiteОчередьЗадач):
        fail = True

        def завершить(self, event):
            if self.fail:
                self.fail = False
                raise OSError("synthetic")
            return super().завершить(event)

    queue = AckFailingQueue(store, namespace="FunPay", retry_base_seconds=0, retry_max_seconds=0)
    store.добавить_единицы("key-1", ("asset-1", "asset-2", "asset-3"))
    queue.поставить(событие_оплаты_funpay("ABCD1234"))
    worker = consumer(store, queue)
    assert worker.обработать().отложено == 1
    first = store.получить_резерв_заказа("FunPay", "ABCD1234")
    assert first is not None
    assert worker.обработать().завершено == 1
    assert store.получить_резерв_заказа("FunPay", "ABCD1234") == first
    assert store.аудит_заказа("FunPay", "ABCD1234").count("reservation_created") == 1
    assert len(store.свободные_единицы("key-1")) == 1


@pytest.mark.parametrize("number", ["abcd", "ABC", "../ABCD", "АBCD", " ABCD", "A" * 25])
def test_event_factory_rejects_noncanonical_order_id(number):
    with pytest.raises(ValueError):
        событие_оплаты_funpay(number)
