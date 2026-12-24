"""Проверка локального снимка G-Engine без сети и записи данных."""
import json
from threading import Thread
import urllib.error
import urllib.request

import pytest

from services.gengine_catalog_preview import MAX_SNAPSHOT_BYTES, preview_gengine_snapshot
from system_status import собрать_снимок
from web_dashboard import создать_сервер


def snapshot(count=2):
    return {"total": count, "offset": 0, "limit": 100, "items": [
        {"id": i, "name": f"Ключ {i:03}", "denominations": [
            {"id": i + 100, "amount": "10.25", "unit": "USD", "activation_required": i == 2,
             "listings": [{"id": i + 1000, "price": str(count - i + 1), "stock": i if i != 3 else None}]}
        ]} for i in range(1, count + 1)]}


def request_data(payload=None, **changes):
    return {"snapshot": json.dumps(snapshot() if payload is None else payload, ensure_ascii=False),
            "currency": "RUB", "search": "", "offset": 0, **changes}


def test_preview_sorts_filters_and_paginates():
    data = request_data(snapshot(55))
    first = preview_gengine_snapshot(data)
    assert first["total"] == 55 and len(first["items"]) == 50
    assert first["items"][0]["price"] == "1"
    assert len(preview_gengine_snapshot(dict(data, offset=50))["items"]) == 5
    match = preview_gengine_snapshot(dict(data, search="КЛЮЧ 002"))
    assert match["total"] == 1 and match["items"][0]["activation"] is True
    assert preview_gengine_snapshot(dict(data, search="Ключ 003"))["items"][0]["stock"] is None
    with pytest.raises(ValueError):
        preview_gengine_snapshot(dict(data, offset=55))


@pytest.mark.parametrize("changes", [
    {"currency": ""}, {"offset": True}, {"offset": -1}, {"search": "x\n"},
    {"snapshot": '{"total":0,"total":1,"items":[]}'}, {"snapshot": '{"total":NaN,"items":[]}'},
    {"snapshot": "x" * (MAX_SNAPSHOT_BYTES + 1)}, {"extra": True},
])
def test_preview_rejects_bad_input(changes):
    with pytest.raises((ValueError, UnicodeError)):
        preview_gengine_snapshot(request_data(**changes))


def test_http_requires_auth_and_rejects_invalid_requests():
    token = "synthetic-token-00000000000000000"
    server = создать_сервер(lambda: собрать_снимок([]), token, порт=0)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/api/suppliers/gengine-preview"

    def send(data, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer " + token
        with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(data).encode(), headers=headers), timeout=5) as response:
            return json.load(response)
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            send(request_data(), False)
        assert error.value.code == 401
        assert send(request_data())["total"] == 2
        with pytest.raises(urllib.error.HTTPError) as error:
            send(request_data(currency="invalid"))
        assert error.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
