import http.client
import json
import select
import socket
import threading
import time
import urllib.error
import urllib.request

import pytest


def test_manual_quantity_changes_only_local_budget():
    from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер

    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}"

    def request(path, body, auth=True, origin=None):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {_ДЕМО_ТОКЕН}"
        if origin:
            headers["Origin"] = origin
        with urllib.request.urlopen(urllib.request.Request(base + path, data=json.dumps(body).encode(),
                                                          headers=headers), timeout=5) as response:
            return json.load(response)

    route = "/api/listings/playerok-quantity"
    preview = {"action": "preview", "product_id": "DEMO-CARD-001"}
    attest = {"action": "attest", "product_id": "DEMO-CARD-001", "quantity": 3,
              "reference": "review-123", "revision": 0, "confirm": True}
    item = {"product_id": "DEMO-CARD-001", "platform": "FunPay", "category": "demo-fp",
            "source_category": "Steam", "units_per_lot": 1, "lots": 10, "language": "ru",
            "title": "{name}", "description": "{category} {delivery}"}

    def budget():
        return request("/api/listings/preview", {"items": [item], "include_other": True, "read_steam": True})["rows"][0]["stock_plan"]

    try:
        assert request(route, {"action": "list"}) == {"entries": [], "total": 0}
        with pytest.raises(urllib.error.HTTPError) as error:
            request(route, {"action": "list", "offset": True})
        assert error.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as error:
            request(route, {"action": "list"}, auth=False)
        assert error.value.code == 401
        for kwargs, code in (({"auth": False}, 401), ({"origin": "https://example.com"}, 400)):
            with pytest.raises(urllib.error.HTTPError) as error:
                request(route, preview, **kwargs)
            assert error.value.code == code
        assert request(route, preview)["item_id"] == "demo-item-001"
        with pytest.raises(urllib.error.HTTPError) as error:
            request(route, {**attest, "confirm": False})
        assert error.value.code == 400
        saved = request(route, attest)
        assert saved["entry"]["quantity"] == 3
        register = request(route, {"action": "list"})
        assert register["total"] == 1
        assert register["entries"][0]["state"] == "current"
        assert (budget()["lots"], budget()["other_units"]) == (5, 3)
        with pytest.raises(urllib.error.HTTPError) as error:
            request(route, attest)
        assert error.value.code == 409
        request(route, {"action": "revoke", "product_id": "DEMO-CARD-001",
                        "revision": saved["revision"], "confirm": True})
        assert budget()["lots"] is None
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_rejected_quantity_requests_drain_only_bounded_bodies():
    from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер

    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    host = f"127.0.0.1:{server.server_port}"
    body = b'{"action":"list"}'

    def connect(extra, length):
        client = socket.create_connection(("127.0.0.1", server.server_port), timeout=4)
        headers = (f"POST /api/listings/playerok-quantity HTTP/1.1\r\nHost: {host}\r\n"
                   f"Content-Type: application/json\r\nContent-Length: {length}\r\n"
                   f"{extra}Connection: close\r\n\r\n")
        client.sendall(headers.encode("ascii"))
        return client

    def response_status(client):
        response = http.client.HTTPResponse(client)
        try:
            response.begin()
            response.read()
            return response.status
        finally:
            response.close()

    auth = f"Authorization: Bearer {_ДЕМО_ТОКЕН}\r\n"
    try:
        for headers, status in (("", 401), (auth + "Origin: https://example.com\r\n", 400)):
            with connect(headers, len(body)) as client:
                # Отказ выдаётся после ограниченного чтения тела.
                assert not select.select([client], [], [], 0.2)[0]
                client.sendall(body)
                assert response_status(client) == status

        # Слишком большое тело не читается, а неполное ограничено по времени.
        with connect(auth, 4097) as client:
            assert response_status(client) == 400
        with connect("", len(body)) as client:
            started = time.monotonic()
            assert response_status(client) == 401
            assert time.monotonic() - started < 3.5
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
