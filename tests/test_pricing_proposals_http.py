"""HTTP-граница истории пробных цен."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер

QUERY = "mode=safe&margin=0.1&supplier_fee=0&max_change=100&funpay_fee=0.05&playerok_fee=0.06"


def test_preview_confirmation_staleness_and_isolation():
    servers = [создать_демо_сервер(порт=0) for _ in range(2)]
    threads = [threading.Thread(target=s.serve_forever, daemon=True) for s in servers]
    for thread in threads:
        thread.start()

    def request(index, path, body=None, etag=None, auth=True):
        headers = {"Authorization": "Bearer " + _ДЕМО_ТОКЕН} if auth else {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if etag is not None:
            headers["If-Match"] = etag
        req = urllib.request.Request(
            f"http://127.0.0.1:{servers[index].server_port}" + path,
            data=json.dumps(body).encode() if body is not None else None, headers=headers)
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response), response.headers

    try:
        _, headers = request(0, "/api/platform-pricing-preview?" + QUERY)
        etag = headers["ETag"]
        body = {"query": QUERY, "confirm": True}
        for payload, version, auth, status in (
            (body, etag, False, 401),
            (body, None, True, 400),
            (body | {"confirm": False}, etag, True, 400),
            (body | {"query": QUERY + "&price=1"}, etag, True, 400),
            (body | {"query": QUERY.replace("margin=0.1", "margin=0.2")}, etag, True, 412),
        ):
            with pytest.raises(urllib.error.HTTPError) as error:
                request(0, "/api/pricing-proposals", payload, version, auth)
            assert error.value.code == status
        saved, _ = request(0, "/api/pricing-proposals", body, etag)
        assert saved["created"] is True
        repeated, _ = request(0, "/api/pricing-proposals", body, etag)
        assert repeated["created"] is False
        detail, _ = request(0, "/api/pricing-proposals/" + str(saved["id"]))
        assert len(detail["rows"]) == saved["row_count"] and detail["changes"]
        assert request(1, "/api/pricing-proposals")[0]["entries"] == []
        with pytest.raises(urllib.error.HTTPError) as error:
            request(1, "/api/pricing-proposals/1")
        assert error.value.code == 404
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
        for thread in threads:
            thread.join(timeout=2)
