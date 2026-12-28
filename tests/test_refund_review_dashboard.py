"""Повтор проверки возврата через локальную панель без внешних операций."""
from contextlib import contextmanager
import json
import threading
import urllib.error
import urllib.request

import pytest

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from dashboard_local import создать_локальный_сервер
from runtime.process_guards import acquire_store_snapshot_guard
from services.funpay_inbox_consumer import событие_возврата_funpay
from services.sqlite_task_queue import SQLiteОчередьЗадач
from services.sqlite_trading_store import SQLiteТорговоеХранилище


@contextmanager
def serving(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def request(base, path, *, token=_ДЕМО_ТОКЕН, body=None, raw=None, origin=None):
    headers = {"Authorization": "Bearer " + token}
    if body is not None or raw is not None:
        headers["Content-Type"] = "application/json"
    if origin:
        headers["Origin"] = origin
    data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, headers=headers, data=data)
    try:
        response = urllib.request.urlopen(req, timeout=5)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        return response.status, response.read()


@pytest.mark.parametrize("source", ["funpay", "playerok"])
def test_demo_retry_requires_auth_confirmation_and_exact_review(source):
    with serving(создать_демо_сервер(порт=0)) as base:
        route = f"/api/queues/{source}"
        status, raw = request(base, route + "/review")
        data = json.loads(raw)
        assert status == 200 and data["повтор_доступен"] is True
        row, = [r for r in data["события"] if r["причина"] == "refund_unconfirmed"]
        body = {"номер": row["номер"], "confirm": True}
        assert request(base, route + "/retry-refund", token="wrong", body=body)[0] == 401
        assert request(base, route + "/retry-refund", body=body, origin="http://example.test")[0] == 400
        assert request(base, route + "/retry-refund", body=body | {"confirm": False})[0] == 400
        assert request(base, route + "/retry-refund", body=body | {"номер": True})[0] == 400
        assert request(base, route + "/retry-refund", raw=b'{"confirm":true,"confirm":true}')[0] == 400
        status, raw = request(base, route + "/retry-refund", body=body)
        assert status == 200 and json.loads(raw)["повторно_поставлено"] is True
        assert request(base, route + "/retry-refund", body=body)[0] == 409
        _, raw = request(base, route + "/review")
        assert all(r["номер"] != row["номер"] for r in json.loads(raw)["события"])
        _, raw = request(base, route + "/events?state=ready")
        assert any(r["номер"] == row["номер"] and r["попытки"] == 0 for r in json.loads(raw)["события"])


def test_local_dashboard_retries_existing_database_without_migration(tmp_path):
    path = tmp_path / "trading_core.sqlite3"
    with SQLiteТорговоеХранилище(path) as store:
        queue = SQLiteОчередьЗадач(store, namespace="FunPay")
        queue.поставить(событие_возврата_funpay("DEMO1234"))
        queue.отправить_на_проверку(queue.забрать(1)[0], причина="refund_unconfirmed")
    server, token = создать_локальный_сервер(tmp_path, порт=0, каталог_проекта=tmp_path)
    with serving(server) as base:
        _, raw = request(base, "/api/queues/funpay/review", token=token)
        row, = json.loads(raw)["события"]
        guard = acquire_store_snapshot_guard(tmp_path)
        assert guard is not None
        try:
            assert request(base, "/api/queues/funpay/retry-refund", token=token,
                           body={"номер": row["номер"], "confirm": True})[0] == 503
        finally:
            guard.close()
        status, _ = request(base, "/api/queues/funpay/retry-refund", token=token,
                            body={"номер": row["номер"], "confirm": True})
        assert status == 200
    with SQLiteТорговоеХранилище(path, без_миграций=True, только_чтение=True) as store:
        assert store.сводка_очереди("FunPay")["готово"] == 1


def test_local_dashboard_without_project_cannot_retry(tmp_path):
    SQLiteТорговоеХранилище(tmp_path / "trading_core.sqlite3")
    server, token = создать_локальный_сервер(tmp_path, порт=0)
    with serving(server) as base:
        status, raw = request(base, "/api/queues/funpay/review", token=token)
        assert status == 200 and json.loads(raw)["повтор_доступен"] is False
        assert request(base, "/api/queues/funpay/retry-refund", token=token,
                       body={"номер": 1, "confirm": True})[0] == 503
