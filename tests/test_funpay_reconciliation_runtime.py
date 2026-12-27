"""Локальная сверка FunPay с поддельным HTTP без торговых операций."""
import json
from threading import Event
from types import SimpleNamespace

from product_model import Product
from services.funpay_inbox_consumer import событие_оплаты_funpay, событие_возврата_funpay
from services.funpay_reconciliation_runtime import (
    FunPayReconciliationRuntime, РЕЖИМ_ПРОВЕРЕННОГО_ЛОТА,
)
from services.sqlite_trading_store import SQLiteТорговоеХранилище


class Response:
    status_code = 200

    def __init__(self, body):
        self.body = body.encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_content(self, size):
        yield self.body


def test_runtime_is_disabled_without_exact_reviewed_mode():
    def forbidden(*args, **kwargs):
        raise AssertionError("База и сеть не должны открываться")

    runtime = FunPayReconciliationRuntime(
        store_factory=forbidden, data_root=None, catalog_loader=forbidden, session_factory=forbidden,
    )
    for mode in (None, "", "true", "1", "reviewed-offer-id "):
        assert runtime.start(mode) is False
    assert runtime.stop()


def test_stopping_runtime_cannot_start_a_second_worker(monkeypatch, tmp_path):
    entered, release = Event(), Event()
    created = []

    class BlockingWorker:
        def __init__(self, process, **kwargs):
            created.append(kwargs["marketplace"])

        def run(self, stop):
            entered.set()
            release.wait(5)

    monkeypatch.setattr("services.funpay_reconciliation_runtime.MarketplaceInboxWorker", BlockingWorker)
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    runtime = FunPayReconciliationRuntime(store_factory=lambda: store, data_root=None,
                                         catalog_loader=lambda: ())
    assert runtime.state() == "stopped"
    try:
        assert runtime.start(РЕЖИМ_ПРОВЕРЕННОГО_ЛОТА)
        assert entered.wait(2)
        assert runtime.state() == "running"
        assert runtime.start(РЕЖИМ_ПРОВЕРЕННОГО_ЛОТА)
        assert not runtime.stop(timeout=0)
        assert runtime.state() == "stopping"
        assert not runtime.start(РЕЖИМ_ПРОВЕРЕННОГО_ЛОТА)
        assert created == ["FunPay"]
    finally:
        release.set()
        assert runtime.stop()
        assert runtime.state() == "stopped"


def test_reviewed_mode_processes_payment_and_refund_without_delivery(tmp_path):
    (tmp_path / "funpay_orders.json").write_text(json.dumps({"orders": {
        "fp-order-ABCD": {"funpay_order_number": "ABCD", "status": "awaiting_input"},
    }}), encoding="utf-8")
    (tmp_path / "funpay_config.json").write_text('{"golden_key":"synthetic-only"}', encoding="utf-8")
    state = {"status": "paid"}
    completed = Event()

    class Session:
        cookies = SimpleNamespace(set=lambda *args, **kwargs: None)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, **kwargs):
            assert url == "https://funpay.com/" and not kwargs["allow_redirects"]
            return Response('<body data-app-data="{&quot;userId&quot;:42}">')

        def post(self, url, **kwargs):
            assert url == "https://funpay.com/api/orders/get" and not kwargs["allow_redirects"]
            row = {"order_uid": "ABCD", "status": state["status"], "seller": {"user_id": 42},
                   "type_data": {"amount": 2, "offer_id": 456}}
            return Response(json.dumps({"status": "SUCCESS", "data": {"ABCD": row}}))

    def guard(fn):
        def wrapped(limit):
            try:
                return fn(limit)
            finally:
                completed.set()
        return wrapped

    product = Product("key-1", "keys", "Ключ", "local", "src", 1, 2, "RUB", 2,
                      "key", "low", catalog_active=True, funpay_lot_id="456", funpay_units_per_item=1)
    with SQLiteТорговоеХранилище(tmp_path / "core.sqlite3") as store:
        store.добавить_единицы("key-1", ("synthetic-1", "synthetic-2"))
        store.принять_событие(событие_оплаты_funpay("ABCD"))
        runtime = FunPayReconciliationRuntime(
            store_factory=lambda: store, data_root=tmp_path, catalog_loader=lambda: (product,),
            session_factory=Session, guard=guard,
        )
        try:
            assert runtime.start(РЕЖИМ_ПРОВЕРЕННОГО_ЛОТА)
            assert completed.wait(5)
        finally:
            assert runtime.stop()
        assert store.получить_резерв_заказа("FunPay", "ABCD") is not None
        assert store.получить_выдачу_заказа("FunPay", "ABCD") is None
        state["status"] = "refunded"
        completed.clear()
        store.принять_событие(событие_возврата_funpay("ABCD"))
        try:
            assert runtime.start(РЕЖИМ_ПРОВЕРЕННОГО_ЛОТА)
            assert completed.wait(5)
        finally:
            assert runtime.stop()
        assert store.получить_выдачу_заказа("FunPay", "ABCD") is None
        assert store.сводка_очереди("FunPay")["завершено"] == 2
