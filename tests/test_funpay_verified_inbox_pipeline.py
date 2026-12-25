"""Сквозная сверка FunPay через поддельный авторизованный транспорт."""
import json
from types import SimpleNamespace

import pytest

from product_model import Product
from services.funpay_inbox_consumer import FunPayInboxConsumer, событие_оплаты_funpay
from services.funpay_order_reader import поставщик_цифровой_проверки_funpay
from services.funpay_verified_digital import СвязьЗаказаСЛотомFunPay
from services.sqlite_task_queue import SQLiteОчередьЗадач
from services.sqlite_trading_store import SQLiteТорговоеХранилище


class Response:
    def __init__(self, value):
        self.body = value.encode("utf-8")
        self.status_code = 200

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_content(self, size):
        yield self.body


class Session:
    def __init__(self, payload, calls):
        self.payload, self.calls = payload, calls
        self.cookies = SimpleNamespace(set=lambda *args, **kwargs: None)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url, **kwargs):
        self.calls.append(("GET", url))
        return Response('<body data-app-data="{&quot;userId&quot;:42}">')

    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs["json"]))
        return Response(json.dumps(self.payload))


@pytest.fixture
def root(tmp_path):
    (tmp_path / "funpay_orders.json").write_text(json.dumps({"orders": {
        "fp-order-ABCD": {"funpay_order_number": "ABCD", "status": "awaiting_input"},
    }}), encoding="utf-8")
    (tmp_path / "funpay_config.json").write_text(json.dumps({"golden_key": "test-only"}), encoding="utf-8")
    return tmp_path


def payload(status="paid", seller=42):
    return {"status": "SUCCESS", "data": {"ABCD": {
        "order_uid": "ABCD", "status": status, "seller": {"user_id": seller},
        "type_data": {"amount": "2", "secrets": ["synthetic-sensitive"]},
    }}}


def test_verified_transport_to_atomic_reservation_without_delivery(root):
    calls, links = [], []
    def link(order, seller):
        links.append((order, seller))
        return СвязьЗаказаСЛотомFunPay(order, seller, "456", 2)

    check = поставщик_цифровой_проверки_funpay(
        root, источник_связи=link, session_factory=lambda: Session(payload(), calls),
    )
    product = Product("key-1", "keys", "Ключ", "local", "src", 1, 2, "RUB", 2,
                      "key", "low", catalog_active=True, funpay_lot_id="456",
                      funpay_units_per_item=1)
    with SQLiteТорговоеХранилище(root / "core.sqlite3") as store:
        store.добавить_единицы("key-1", ("synthetic-1", "synthetic-2"))
        queue = SQLiteОчередьЗадач(store, namespace="FunPay")
        assert queue.поставить(событие_оплаты_funpay("ABCD"))
        consumer = FunPayInboxConsumer(store, очередь=queue, проверить_покупку=check,
                                       загрузить_каталог=lambda: (product,))
        result = consumer.обработать(1)
        assert result.завершено == 1 and result.заказы[0].количество == 2
        assert store.получить_резерв_заказа("FunPay", "ABCD") is not None
        assert store.получить_выдачу_заказа("FunPay", "ABCD") is None
        assert consumer.обработать(1).проверено == 0
    assert links == [("ABCD", 42)]
    assert calls == [("GET", "https://funpay.com/"),
                     ("POST", "https://funpay.com/api/orders/get",
                      {"order_uids": ["ABCD"], "include": ["details", "users"]})]
    assert "synthetic-sensitive" not in repr(result)


def test_missing_link_source_never_opens_transport(root):
    def forbidden():
        pytest.fail("Запрос без независимого источника запрещён")
    check = поставщик_цифровой_проверки_funpay(root, session_factory=forbidden)
    assert check("ABCD").причина == "link_source_missing"
    assert check("../bad").причина == "order_id_invalid"


def test_unpaid_or_wrong_seller_never_queries_link(root):
    def forbidden(*args):
        pytest.fail("Нельзя проверять связь неподтверждённой оплаты")
    check = поставщик_цифровой_проверки_funpay(
        root, источник_связи=forbidden, session_factory=lambda: Session(payload("refunded"), []),
    )
    assert check("ABCD").причина == "payment_unconfirmed"
    check = поставщик_цифровой_проверки_funpay(
        root, источник_связи=forbidden, session_factory=lambda: Session(payload(seller=99), []),
    )
    with pytest.raises(ValueError, match="Продавец"):
        check("ABCD")


@pytest.mark.parametrize("link,reason", [
    (СвязьЗаказаСЛотомFunPay("OTHER", 42, "456", 2), "link_mismatch"),
    (СвязьЗаказаСЛотомFunPay("ABCD", 42, "456", 1), "quantity_mismatch"),
    (None, "link_missing"),
])
def test_independent_link_must_match_paid_order(root, link, reason):
    check = поставщик_цифровой_проверки_funpay(
        root, источник_связи=lambda *_: link, session_factory=lambda: Session(payload(), []),
    )
    result = check("ABCD")
    assert result.покупка is None and result.причина == reason


def test_link_source_outage_retries_without_reserving(root):
    attempts = []
    def link(order, seller):
        attempts.append(order)
        if len(attempts) == 1:
            raise OSError("synthetic private detail")
        return СвязьЗаказаСЛотомFunPay(order, seller, "456", 2)

    check = поставщик_цифровой_проверки_funpay(
        root, источник_связи=link, session_factory=lambda: Session(payload(), []),
    )
    product = Product("key-1", "keys", "Ключ", "local", "src", 1, 2, "RUB", 2,
                      "key", "low", catalog_active=True, funpay_lot_id="456",
                      funpay_units_per_item=1)
    with SQLiteТорговоеХранилище(root / "core.sqlite3") as store:
        store.добавить_единицы("key-1", ("synthetic-1", "synthetic-2"))
        queue = SQLiteОчередьЗадач(store, namespace="FunPay", retry_base_seconds=0, retry_max_seconds=0)
        queue.поставить(событие_оплаты_funpay("ABCD"))
        consumer = FunPayInboxConsumer(store, очередь=queue, проверить_покупку=check,
                                       загрузить_каталог=lambda: (product,))
        first = consumer.обработать(1)
        assert first.отложено == 1 and store.получить_резерв_заказа("FunPay", "ABCD") is None
        second = consumer.обработать(1)
        assert second.завершено == 1 and store.получить_резерв_заказа("FunPay", "ABCD") is not None
        assert store.аудит_заказа("FunPay", "ABCD").count("reservation_created") == 1
    assert attempts == ["ABCD", "ABCD"]
