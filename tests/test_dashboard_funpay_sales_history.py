"""Авторизация и границы истории FunPay в панели без сети."""
from contextlib import contextmanager
from http.client import HTTPConnection
import json
from threading import Thread

import pytest

from system_status import собрать_снимок
from web_dashboard import создать_сервер

TOKEN = "funpay-history-test-" + "a" * 40


@contextmanager
def dashboard(provider=None, mode="local_read_only"):
    server = создать_сервер(
        lambda: собрать_снимок([]), TOKEN, порт=0, режим_панели=mode,
        поставщик_истории_продаж_funpay=provider,
    )
    thread = Thread(target=lambda: server.serve_forever(poll_interval=0.02), daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def request(port, query="", token=TOKEN):
    client = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        client.request("GET", "/api/funpay/sales-history" + query,
                       headers={"Authorization": "Bearer " + token} if token else {})
        response = client.getresponse()
        return response.status, response.read()
    finally:
        client.close()


def page():
    return {"заказы": [{"заказ_id": "ABCD1234", "статус": "paid", "название_статуса": "не доверять",
                        "дата": "24.12.2026 10:00", "сумма": "150.00", "валюта": "RUB",
                        "покупатель": "secret-private"}],
            "есть_ещё": True, "следующий_курсор": "NEXT1234", "секрет": "secret-private"}


def test_authorization_and_query_validation():
    calls = []
    def provider(cursor):
        calls.append(cursor)
        return page()
    with dashboard(provider) as port:
        assert request(port, token=None)[0] == 401
        for query in ("?cursor=", "?cursor=bad", "?cursor=../ABC", "?cursor=ABCD&cursor=EFGH",
                      "?other=ABCD", "?cursor=%00", "?cursor=" + "A" * 25):
            assert request(port, query)[0] == 400
        assert calls == []
        status, body = request(port, "?cursor=ABCD1234")
        assert status == 200 and calls == ["ABCD1234"]
        assert b"secret-private" not in body
        result = json.loads(body)
        assert result["заказы"][0]["название_статуса"] == "Оплачен"
        assert result["следующий_курсор"] == "NEXT1234"


@pytest.mark.parametrize("changes", [
    {"заказ_id": "../ABCD"}, {"статус": "unknown"}, {"дата": chr(0)},
    {"сумма": "1e9"}, {"сумма": 15}, {"валюта": "UNKNOWN"},
])
def test_invalid_rows_do_not_reach_panel(changes):
    def provider(cursor):
        data = page()
        data["заказы"][0].update(changes)
        return data
    with dashboard(provider) as port:
        status, body = request(port)
        assert status == 503 and b"secret-private" not in body


def test_bad_pagination_and_provider_failure_are_hidden():
    def provider(cursor):
        if cursor == "ABCD1234":
            raise RuntimeError("secret-private")
        data = page()
        data["следующий_курсор"] = "ABCD"
        return data
    with dashboard(provider) as port:
        assert request(port, "?cursor=ABCD")[0] == 503
        status, body = request(port, "?cursor=ABCD1234")
        assert status == 503 and b"secret-private" not in body
    with dashboard() as port:
        assert request(port)[0] == 503


def test_demo_never_calls_real_provider():
    def forbidden(*args):
        pytest.fail("Демо не должно обращаться к источнику")
    with dashboard(forbidden, mode="demo") as port:
        status, body = request(port)
        assert status == 200
        first = json.loads(body)
        assert len(first["заказы"]) == 24 and first["есть_ещё"]
        status, body = request(port, "?cursor=" + first["следующий_курсор"])
        assert status == 200 and not json.loads(body)["есть_ещё"]
        assert request(port, "?cursor=ABCD")[0] == 400
