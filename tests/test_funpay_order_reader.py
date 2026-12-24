"""Проверка чтения FunPay на поддельном транспорте без доступа к аккаунту."""
import json
from types import SimpleNamespace

import pytest

from services.funpay_order_reader import прочитать_заказ_funpay, проверить_ответ_заказа_funpay


def payload(**changes):
    row = {"order_uid": "ABCD", "status": "paid", "seller": {"user_id": 42},
           "type_data": {"amount": "2", "secrets": ["synthetic-sensitive"]}} | changes
    return {"status": "SUCCESS", "data": {"ABCD": row}}


class Response:
    def __init__(self, body, status=200):
        self.body = body.encode()
        self.status_code = status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_content(self, size):
        yield self.body


class Session:
    def __init__(self, response):
        self.response = response
        self.calls = []
        self.cookies = SimpleNamespace(set=lambda *args, **kwargs: self.calls.append(("cookie",)))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url, **kwargs):
        self.calls.append(("get", url, kwargs))
        return Response('<body data-app-data="{&quot;userId&quot;:42}">')

    def post(self, url, **kwargs):
        self.calls.append(("post", url, kwargs))
        return Response(json.dumps(self.response))


def test_read_only_request_and_no_secret_output(tmp_path):
    (tmp_path / "funpay_orders.json").write_text(json.dumps({"orders": {
        "fp-order-ABCD": {"funpay_order_number": "ABCD", "status": "awaiting_input"}
    }}))
    (tmp_path / "funpay_config.json").write_text(json.dumps({"golden_key": "test-only"}))
    session = Session(payload())
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    result = прочитать_заказ_funpay("ABCD", tmp_path, session_factory=lambda: session)
    assert result["оплата"] and result["продаж"] == 2
    assert "synthetic-sensitive" not in repr(result) and "test-only" not in repr(result)
    assert session.calls[1][0:2] == ("get", "https://funpay.com/")
    assert session.calls[2][0:2] == ("post", "https://funpay.com/api/orders/get")
    assert session.calls[2][2]["json"] == {"order_uids": ["ABCD"], "include": ["details", "users"]}
    assert all(not call[2]["allow_redirects"] for call in session.calls[1:])
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


def test_missing_local_order_never_opens_session(tmp_path):
    def forbidden():
        pytest.fail("Сеть не должна использоваться")
    assert not прочитать_заказ_funpay("ABCD", tmp_path, session_factory=forbidden)["оплата"]


@pytest.mark.parametrize("changes", [
    {"order_uid": "OTHER"}, {"seller": {"user_id": 99}}, {"seller": {"user_id": True}},
    {"type_data": {}}, {"type_data": {"amount": "1.5"}}, {"type_data": {"amount": "NaN"}},
    {"type_data": {"amount": True}}, {"type_data": {"amount": 10001}},
    {"type_data": {"amount": "2e0"}}, {"type_data": {"amount": "2_0"}},
])
def test_unconfirmed_data_is_rejected(changes):
    with pytest.raises(ValueError):
        проверить_ответ_заказа_funpay(payload(**changes), "ABCD", 42)


@pytest.mark.parametrize("status", ["refunded", "partially_refunded", "closed", "unpaid", "unknown"])
def test_nonpaid_order_is_not_confirmed(status):
    result = проверить_ответ_заказа_funpay(payload(status=status), "ABCD", 42)
    assert result["оплата"] is False and result["продаж"] is None


def test_bad_envelope_is_rejected():
    with pytest.raises(ValueError):
        проверить_ответ_заказа_funpay({"status": "ERROR", "data": {}}, "ABCD", 42)
