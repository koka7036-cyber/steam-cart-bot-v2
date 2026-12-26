"""Проверка связи с лотом из полного ответа FunPay без сети."""
import json
from types import SimpleNamespace

import pytest

from product_model import Product
from services.funpay_inbox_consumer import FunPayInboxConsumer, событие_оплаты_funpay
from services.funpay_order_reader import (
    поставщик_цифровой_проверки_funpay, поставщик_проверки_возврата_funpay,
)
from services.sqlite_task_queue import SQLiteОчередьЗадач
from services.sqlite_trading_store import SQLiteТорговоеХранилище


class Response:
    status_code = 200

    def __init__(self, value):
        self.body = value.encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_content(self, size):
        yield self.body


class Session:
    def __init__(self, row):
        self.row = row
        self.cookies = SimpleNamespace(set=lambda *args, **kwargs: None)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url, **kwargs):
        assert url == "https://funpay.com/" and not kwargs["allow_redirects"]
        return Response('<body data-app-data="{&quot;userId&quot;:42}">')

    def post(self, url, **kwargs):
        assert url == "https://funpay.com/api/orders/get" and not kwargs["allow_redirects"]
        return Response(json.dumps({"status": "SUCCESS", "data": {"ABCD": self.row}}))


@pytest.fixture
def root(tmp_path):
    (tmp_path / "funpay_orders.json").write_text(json.dumps({"orders": {
        "fp-order-ABCD": {"funpay_order_number": "ABCD", "status": "awaiting_input"},
    }}), encoding="utf-8")
    (tmp_path / "funpay_config.json").write_text(json.dumps({"golden_key": "test-only"}), encoding="utf-8")
    return tmp_path


def row(offer_id=456, status="paid", seller=42):
    return {"order_uid": "ABCD", "status": status, "seller": {"user_id": seller},
            "type_data": {"amount": "2", "offer_id": offer_id, "secrets": ["synthetic-private"]}}


def factory(value):
    return lambda: Session(value)


def test_confirmed_offer_reserves_only_matching_catalog_product(root):
    check = поставщик_цифровой_проверки_funpay(root, использовать_поле_лота=True,
                                             session_factory=factory(row()))
    product = Product("key-1", "keys", "Ключ", "local", "src", 1, 2, "RUB", 2,
                      "key", "low", catalog_active=True, funpay_lot_id="456",
                      funpay_units_per_item=1)
    with SQLiteТорговоеХранилище(root / "core.sqlite3") as store:
        store.добавить_единицы("key-1", ("synthetic-1", "synthetic-2"))
        queue = SQLiteОчередьЗадач(store, namespace="FunPay")
        queue.поставить(событие_оплаты_funpay("ABCD"))
        consumer = FunPayInboxConsumer(store, очередь=queue, проверить_покупку=check,
                                       загрузить_каталог=lambda: (product,))
        result = consumer.обработать(1)
        assert result.завершено == 1
        assert store.получить_резерв_заказа("FunPay", "ABCD") is not None
        assert store.получить_выдачу_заказа("FunPay", "ABCD") is None
        assert consumer.обработать(1).проверено == 0
    assert "synthetic-private" not in repr(result)


@pytest.mark.parametrize("offer_id", [None, False, True, 0, -1, 1.5, "0456", " 456", "４５６", "1e2", "9" * 33, {}])
def test_invalid_offer_never_confirms_purchase_or_refund(root, offer_id):
    for make, status in ((поставщик_цифровой_проверки_funpay, "paid"),
                         (поставщик_проверки_возврата_funpay, "refunded")):
        result = make(root, использовать_поле_лота=True,
                      session_factory=factory(row(offer_id, status)))("ABCD")
        assert result.причина == ("link_missing" if offer_id is None else "link_invalid")
        assert "synthetic-private" not in repr(result)


@pytest.mark.parametrize("make,status", [
    (поставщик_цифровой_проверки_funpay, "paid"),
    (поставщик_проверки_возврата_funpay, "refunded"),
])
def test_absent_offer_is_distinct_from_malformed(root, make, status):
    data = row(status=status)
    del data["type_data"]["offer_id"]
    result = make(root, использовать_поле_лота=True, session_factory=factory(data))("ABCD")
    assert result.причина == "link_missing"


@pytest.mark.parametrize("offer_id", [456, "456"])
def test_full_refund_uses_exact_offer(root, offer_id):
    result = поставщик_проверки_возврата_funpay(
        root, использовать_поле_лота=True, session_factory=factory(row(offer_id, "refunded")),
    )("ABCD")
    assert result.возврат.лот_id == "456" and result.возврат.продаж == 2


def test_seller_and_status_are_checked_before_offer(root):
    check = поставщик_цифровой_проверки_funpay(root, использовать_поле_лота=True,
                                             session_factory=factory(row(seller=99)))
    with pytest.raises(ValueError, match="Продавец"):
        check("ABCD")
    check = поставщик_цифровой_проверки_funpay(root, использовать_поле_лота=True,
                                             session_factory=factory(row(status="refunded")))
    assert check("ABCD").причина == "payment_unconfirmed"


@pytest.mark.parametrize("make", [поставщик_цифровой_проверки_funpay, поставщик_проверки_возврата_funpay])
def test_source_selection_must_be_explicit_and_unambiguous(root, make):
    with pytest.raises(ValueError):
        make(root, источник_связи=lambda *_: None, использовать_поле_лота=True)
    with pytest.raises(TypeError):
        make(root, использовать_поле_лота=1)
