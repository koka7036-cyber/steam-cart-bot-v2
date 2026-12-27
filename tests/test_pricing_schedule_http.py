"""Проверка изолированного расписания цен через HTTP панели."""
import json
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер

QUERY = "mode=safe&margin=0.15&supplier_fee=0&max_change=10&funpay_fee=0.1&playerok_fee=0.15&limit=50"


def test_schedule_http_save_run_history_and_conflict():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}/api/automation/pricing-schedules"

    def request(path="", data=None, authorized=True):
        headers = {"Authorization": f"Bearer {_ДЕМО_ТОКЕН}"} if authorized else {}
        if data is not None:
            headers["Content-Type"] = "application/json"
        raw = None if data is None else json.dumps(data).encode()
        with urlopen(Request(base + path, data=raw, headers=headers), timeout=5) as response:
            return json.load(response)

    try:
        for data in (None, {"action": "run"}):
            with pytest.raises(HTTPError) as error:
                request(data=data, authorized=False)
            assert error.value.code == 401
        assert request()["schedules"] == []
        assert request()["worker"] == {"state": "unknown", "fresh": 0, "last_seen": None}
        form = {"action": "save", "id": None, "config": QUERY, "interval_seconds": 60,
                "next_due": int(time.time()) - 1, "enabled": True, "expected_revision": None}
        saved = request(data=form)["result"]
        assert request()["summary"]["due"] == 1
        assert request(data={"action": "run"})["result"]["status"] == "completed"
        assert request(data={"action": "run"})["result"] is None
        history = request()["history"]
        assert len(history) == 1
        result = request(f"/{history[0]['id']}/{history[0]['slot']}")
        assert result["preview"]["строки"]
        with pytest.raises(HTTPError) as error:
            request(data={**form, "id": saved["id"], "expected_revision": saved["revision"]})
        assert error.value.code == 409
        with pytest.raises(HTTPError) as error:
            request(data={**form, "config": QUERY + "&token=secret"})
        assert error.value.code == 400
        assert request()["summary"]["completed"] == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
