"""Проверки HTTP-границы изолированной песочницы."""
from contextlib import contextmanager
from http.client import HTTPConnection
import json
from threading import Thread

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from web_dashboard import создать_сервер


@contextmanager
def running(server):
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def request(port, body, *, token=_ДЕМО_ТОКЕН, path="/api/demo/shop-playground", origin=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if origin:
        headers["Origin"] = origin
    client = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        client.request("POST", path, body=body, headers=headers)
        response = client.getresponse()
        return response.status, response.read()
    finally:
        client.close()


def test_demo_playground_replays_without_shared_state():
    with running(создать_демо_сервер(порт=0)) as port:
        status, body = request(port, json.dumps({"actions": [{"type": "stock", "quantity": 3}]}))
        assert status == 200 and json.loads(body)["stock"]["available"] == 3
        status, body = request(port, json.dumps({"actions": []}))
        assert status == 200 and json.loads(body)["stock"]["available"] == 0


def test_demo_playground_backup_and_failed_update_are_memory_only():
    actions = [{"type": "stock", "quantity": 2}, {"type": "backup"},
               {"type": "stock", "quantity": 3}, {"type": "update_failure"}, {"type": "restore"}]
    with running(создать_демо_сервер(порт=0)) as port:
        status, body = request(port, json.dumps({"actions": actions}))
        result = json.loads(body)
        assert status == 200 and result["stock"]["available"] == 2
        assert "обновления" in result["steps"][3]
        assert "восстановлены" in result["steps"][4]
        assert request(port, '{"actions":[{"type":"restore","path":"x"}]}')[0] == 400


def test_demo_playground_payment_failure_and_retry():
    actions = [{"type": "stock", "quantity": 1}] + [
        {"type": kind, "platform": "Playerok", "id": "1", **({"quantity": 1} if kind == "order" else {})}
        for kind in ("order", "process", "payment_fail", "process", "pay", "process")
    ]
    with running(создать_демо_сервер(порт=0)) as port:
        status, body = request(port, json.dumps({"actions": actions}))
        result = json.loads(body)
        assert status == 200 and result["stock"]["consumed"] == 1
        assert "Оплата не прошла" in result["steps"][4]
        assert result["orders"][0]["status"] == "Выдан"


def test_demo_supplier_comparison_is_read_only():
    actions = [{"type": "supplier_timeout", "supplier": "A"},
               {"type": "supplier_compare", "quantity": 2}]
    with running(создать_демо_сервер(порт=0)) as port:
        status, body = request(port, json.dumps({"actions": actions}))
        result = json.loads(body)
        assert status == 200 and result["stock"]["available"] == 0
        assert result["suppliers"][0]["status"] == "Таймаут каталога"
        assert result["suppliers"][1]["recommended"]
        assert request(port, '{"actions":[{"type":"supplier_compare","quantity":0}]}')[0] == 400


def test_playground_rejects_unauthorized_and_invalid_requests():
    with running(создать_демо_сервер(порт=0)) as port:
        assert request(port, '{"actions":[]}', token=None)[0] == 401
        assert request(port, '{"actions":[]}', origin="http://example.invalid")[0] == 400
        assert request(port, '{"actions":[],"actions":[]}')[0] == 400
        assert request(port, '{"actions":[{"type":"external"}]}')[0] == 400
        assert request(port, '{"actions":[]}', path="/api/demo/shop-playground?x=1")[0] == 404


def test_local_mode_never_runs_playground():
    with running(создать_сервер(lambda: None, "test-token-012345678901234567890123456789", порт=0)) as port:
        assert request(port, '{"actions":[]}', token="test-token-012345678901234567890123456789")[0] == 404
