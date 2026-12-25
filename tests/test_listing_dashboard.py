import json
import threading
import urllib.error
import urllib.request

import pytest

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер


def test_listing_preview_requires_auth_and_never_publishes():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/listings/preview"
    item = {"product_id": "DEMO-CARD-001", "platform": "FunPay", "category": "test-category",
            "source_category": "Steam", "units_per_lot": 1, "lots": 2, "language": "ru",
            "title": "{name}", "description": "{category} {delivery}"}
    def request(data, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {_ДЕМО_ТОКЕН}"
        return urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(data).encode(), headers=headers), timeout=3)
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            request({"items": [item]}, False)
        assert error.value.code == 401
        with request({"items": [item]}) as response:
            result = json.load(response)
        assert result["dry_run"] and result["rows"][0]["ready"]
        assert result["rows"][0]["snapshot_check"]["state"] == "есть отличия"
        playerok = {**item, "platform": "Playerok", "category": "demo-po"}
        with request({"items": [playerok], "read_playerok": True}) as response:
            result = json.load(response)
        assert result["dry_run"]
        assert result["rows"][0]["snapshot_check"]["unverified"] == ["price", "currency", "quantity"]
        assert result["dry_run"] is True and result["источник_подтвержден"] is False
        assert result["rows"][0]["publication_plan"]["action"] == "ручная проверка"
        with request({"items": [item], "read_funpay": True}) as response:
            result = json.load(response)
        assert result["rows"][0]["snapshot_check"]["unverified"] == ["price", "currency", "quantity"]
        assert result["dry_run"] is True and result["источник_подтвержден"] is False
        assert result["rows"][0]["publication_plan"]["action"] == "ручная проверка"
        with pytest.raises(urllib.error.HTTPError) as error:
            request({"items": [item], "read_funpay": True, "read_playerok": True})
        assert error.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as error:
            request({"items": [playerok], "read_funpay": True})
        assert error.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as error:
            request({"items": [item], "read_playerok": True})
        assert error.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as error:
            request({"items": [playerok], "read_playerok": "true"})
        assert error.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as error:
            request({"items": [{**item, "title": "{name.__class__}"}]})
        assert error.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
