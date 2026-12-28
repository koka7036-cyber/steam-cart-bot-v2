"""Состояние восстановления в общей диагностике."""
import json
import threading
from urllib.request import Request, urlopen

import pytest

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from local_system_status import компонент_проверки_восстановления
from system_status import Состояние


@pytest.mark.parametrize("state,expected", [
    ("verified", Состояние.ОК), ("failed", Состояние.ОШИБКА),
    ("new_archive", Состояние.ПРЕДУПРЕЖДЕНИЕ), ("never", Состояние.ПРЕДУПРЕЖДЕНИЕ),
    ("unavailable", Состояние.НЕИЗВЕСТНО), ("unexpected", Состояние.НЕИЗВЕСТНО),
])
def test_restore_health_states(state, expected):
    component = компонент_проверки_восстановления({"state": state, "checked_at": "2026-12-29T00:00:00+00:00"})
    assert component.состояние is expected
    assert component.имя == "Восстановление копии магазина"


def test_demo_health_reflects_explicit_restore_check():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}"
    headers = {"Authorization": "Bearer " + _ДЕМО_ТОКЕН}

    def health():
        with urlopen(Request(base + "/api/status", headers=headers), timeout=5) as response:
            snapshot = json.load(response)
        return next(item for item in snapshot["компоненты"] if item["имя"] == "Восстановление копии магазина")

    try:
        assert health()["состояние"] == "неизвестно"
        request = Request(base + "/api/system/store-restore-check",
                          json.dumps({"phrase": "synthetic-health-01234567890123456789", "confirm": True}).encode(),
                          {**headers, "Content-Type": "application/json"}, method="POST")
        with urlopen(request, timeout=5) as response:
            assert json.load(response)["demo"]
        assert health()["состояние"] == "ок"
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
