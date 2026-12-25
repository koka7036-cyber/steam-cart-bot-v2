"""Подтверждение полного возврата FunPay на синтетических данных."""
from dataclasses import dataclass, replace
from enum import Enum
import json
from types import SimpleNamespace

import pytest

from services.funpay_order_reader import поставщик_проверки_возврата_funpay
from services.funpay_verified_digital import СвязьЗаказаСЛотомFunPay
from services.funpay_verified_refund import (
    ПодтверждённыйВозвратFunPay, проверить_возврат_funpay,
)


class Status(Enum):
    PAID = 0
    CLOSED = 1
    REFUNDED = 2
    PARTIALLY_REFUNDED = 3


@dataclass
class Order:
    id: str = "ABCD1234"
    seller_id: int = 42
    status: Status = Status.REFUNDED
    amount: int = 3


LINK = СвязьЗаказаСЛотомFunPay("ABCD1234", 42, "12345", 3)


def check(order=None, **options):
    args = dict(продавец_id=42, тип_полного_заказа=Order, возвращённый_статус=Status.REFUNDED,
                источник_связи=lambda *_: LINK)
    args.update(options)
    return проверить_возврат_funpay("ABCD1234", Order() if order is None else order, **args)


def test_confirmed_refund_requires_independent_link():
    result = check()
    assert result.возврат == ПодтверждённыйВозвратFunPay("ABCD1234", "12345", 3)
    assert result.причина is None
    assert check(источник_связи=None).причина == "link_source_missing"


@pytest.mark.parametrize(("order", "reason"), [
    ({"id": "ABCD1234"}, "order_invalid"),
    (Order(id="OTHER123"), "order_mismatch"),
    (Order(seller_id=True), "seller_mismatch"),
    (Order(seller_id=43), "seller_mismatch"),
    (Order(status=Status.PAID), "refund_unconfirmed"),
    (Order(status=Status.CLOSED), "refund_unconfirmed"),
    (Order(status=Status.PARTIALLY_REFUNDED), "refund_unconfirmed"),
    (Order(amount=True), "quantity_invalid"),
    (Order(amount=0), "quantity_invalid"),
    (Order(amount=10001), "quantity_invalid"),
])
def test_unconfirmed_order_never_queries_link(order, reason):
    calls = []
    result = check(order, источник_связи=lambda *args: calls.append(args))
    assert result.причина == reason and result.возврат is None and not calls


@pytest.mark.parametrize(("link", "reason"), [
    (None, "link_missing"), ({"lot_id": "12345"}, "link_invalid"),
    (replace(LINK, заказ_id="OTHER123"), "link_mismatch"),
    (replace(LINK, продавец_id=43), "link_mismatch"),
    (replace(LINK, лот_id="012345"), "link_invalid"),
    (replace(LINK, продаж=True), "link_invalid"),
    (replace(LINK, продаж=2), "quantity_mismatch"),
])
def test_link_must_match_exact_order_seller_and_quantity(link, reason):
    result = check(источник_связи=lambda *_: link)
    assert result.причина == reason and result.возврат is None


def test_bad_sdk_configuration_and_link_error():
    assert check(возвращённый_статус=Status.PARTIALLY_REFUNDED).причина == "sdk_contract_invalid"
    assert check(тип_полного_заказа=None).причина == "sdk_contract_invalid"
    def unavailable(*_):
        raise RuntimeError("private")
    result = check(источник_связи=unavailable)
    assert result.причина == "link_unavailable" and "private" not in result.описание


class Response:
    status_code = 200

    def __init__(self, body):
        self.body = body.encode()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def iter_content(self, size):
        yield self.body


class Session:
    def __init__(self, status="refunded", amount="3"):
        self.status, self.amount, self.calls = status, amount, []
        self.cookies = SimpleNamespace(set=lambda *args, **kwargs: self.calls.append(("cookie",)))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def get(self, url, **kwargs):
        self.calls.append(("get", url, kwargs))
        return Response('<body data-app-data="{&quot;userId&quot;:42}">')

    def post(self, url, **kwargs):
        self.calls.append(("post", url, kwargs))
        row = {"order_uid": "ABCD1234", "status": self.status, "seller": {"user_id": 42},
               "type_data": {"amount": self.amount, "secrets": ["synthetic-private"]}}
        return Response(json.dumps({"status": "SUCCESS", "data": {"ABCD1234": row}}))


def prepare(root):
    (root / "funpay_orders.json").write_text(json.dumps({"orders": {
        "fp-order-ABCD1234": {"funpay_order_number": "ABCD1234", "status": "reserved"}
    }}))
    (root / "funpay_config.json").write_text(json.dumps({"golden_key": "test-only"}))


def test_factory_reads_only_and_returns_no_secrets(tmp_path):
    prepare(tmp_path)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    session = Session()
    calls = []
    def source(*args):
        calls.append(args)
        return LINK
    result = поставщик_проверки_возврата_funpay(
        tmp_path, источник_связи=source, session_factory=lambda: session,
    )("ABCD1234")
    assert result.возврат == ПодтверждённыйВозвратFunPay("ABCD1234", "12345", 3)
    assert calls == [("ABCD1234", 42)]
    assert session.calls[1][0:2] == ("get", "https://funpay.com/")
    assert session.calls[2][0:2] == ("post", "https://funpay.com/api/orders/get")
    assert session.calls[2][2]["json"] == {"order_uids": ["ABCD1234"], "include": ["details", "users"]}
    assert all(not call[2]["allow_redirects"] for call in session.calls[1:])
    assert "synthetic-private" not in repr(result) and "test-only" not in repr(result)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


@pytest.mark.parametrize("status", ["paid", "closed", "partially_refunded", "unpaid", "unknown"])
def test_factory_rejects_non_full_refunds(tmp_path, status):
    prepare(tmp_path)
    def forbidden(*_):
        pytest.fail("Источник связи не должен вызываться")
    result = поставщик_проверки_возврата_funpay(
        tmp_path, источник_связи=forbidden, session_factory=lambda: Session(status),
    )("ABCD1234")
    assert result.причина == "refund_unconfirmed" and result.возврат is None


def test_factory_never_reads_without_source_or_local_order(tmp_path):
    def forbidden():
        pytest.fail("Сеть не должна использоваться")
    assert поставщик_проверки_возврата_funpay(tmp_path, session_factory=forbidden)(
        "ABCD1234").причина == "link_source_missing"
    assert поставщик_проверки_возврата_funpay(
        tmp_path, источник_связи=lambda *_: LINK, session_factory=forbidden,
    )("ABCD1234").причина == "order_invalid"
