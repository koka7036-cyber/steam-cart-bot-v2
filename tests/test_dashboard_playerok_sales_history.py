"""История продаж Playerok в панели без сетевых операций."""
from contextlib import contextmanager
from http.client import HTTPConnection
import json
from threading import Thread

import pytest

from system_status import собрать_снимок
from web_dashboard import создать_сервер

TOKEN = "playerok-history-test-" + "a" * 40


@contextmanager
def dashboard(provider=None, mode="local_read_only"):
    server = создать_сервер(
        lambda: собрать_снимок([]), TOKEN, порт=0, режим_панели=mode,
        поставщик_истории_продаж_playerok=provider,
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
    connection = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request("GET", "/api/playerok/sales-history" + query,
                           headers={"Authorization": "Bearer " + token} if token else {})
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def page():
    return {"сделки": [{"сделка_id": "D1", "лот_id": "L1", "статус": "PAID",
                        "название_статуса": "не доверять", "спор": False,
                        "создана": "2026-12-01T10:00:00", "завершена": None,
                        "покупатель": "secret-private"}],
            "есть_ещё": True, "следующий_курсор": "opaque-cursor", "секрет": "secret-private"}


def test_auth_validation_and_provider_boundary():
    calls = []

    def provider(cursor, limit):
        calls.append((cursor, limit))
        return page()

    with dashboard(provider) as port:
        assert request(port, token=None)[0] == 401
        for query in ("?limit=0", "?limit=25", "?limit=-1", "?limit=1&limit=2",
                      "?cursor=", "?cursor=%00", "?other=1", "?limit=1&cursor=x&extra=y"):
            assert request(port, query)[0] == 400
        assert calls == []
        status, body = request(port, "?limit=2&cursor=previous")
        assert status == 200 and calls == [("previous", 2)]
        result = json.loads(body)
        assert b"secret-private" not in body
        assert result["сделки"][0]["название_статуса"] == "Оплачена"
        assert set(result["сделки"][0]) == {
            "сделка_id", "лот_id", "статус", "название_статуса", "спор", "создана", "завершена",
        }


@pytest.mark.parametrize("mutate", [
    lambda p: p.update(есть_ещё=1),
    lambda p: p.update(следующий_курсор="previous"),
    lambda p: p.update(следующий_курсор="bad cursor"),
    lambda p: p["сделки"].append(p["сделки"][0]),
    lambda p: p["сделки"][0].update(статус="UNKNOWN"),
    lambda p: p["сделки"][0].update(сделка_id="<script>"),
    lambda p: p["сделки"][0].update(создана="not a date"),
])
def test_invalid_provider_response_is_sanitized(mutate):
    result = page()
    mutate(result)
    with dashboard(lambda cursor, limit: result) as port:
        status, body = request(port, "?cursor=previous")
        assert status == 503
        assert b"secret-private" not in body


def test_provider_failure_and_missing_provider():
    def fail(cursor, limit):
        raise RuntimeError("secret-private")

    for provider in (None, fail):
        with dashboard(provider) as port:
            status, body = request(port)
            assert status == 503 and b"secret-private" not in body


def test_quantity_is_explicit_and_validated():
    result = page()
    result["сделки"][0]["количество"] = {"значение": 5, "единица": "единиц"}
    with dashboard(lambda cursor, limit: result) as port:
        status, body = request(port)
        assert status == 200
        assert json.loads(body)["сделки"][0]["количество"] == {"значение": 5, "единица": "единиц"}
        result["сделки"][0]["количество"]["значение"] = True
        assert request(port)[0] == 503


def test_demo_is_paginated_and_never_uses_real_provider():
    def forbidden(cursor, limit):
        raise AssertionError("Сеть в демонстрации запрещена")

    with dashboard(forbidden, "demo") as port:
        status, body = request(port, "?limit=2")
        assert status == 200
        first = json.loads(body)
        assert len(first["сделки"]) == 2 and first["есть_ещё"]
        status, body = request(port, "?limit=2&cursor=" + first["следующий_курсор"])
        assert status == 200
        second = json.loads(body)
        assert not {x["сделка_id"] for x in first["сделки"]} & {
            x["сделка_id"] for x in second["сделки"]
        }
        assert request(port, "?cursor=unknown")[0] == 400
