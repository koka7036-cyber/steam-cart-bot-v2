import json
import threading
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

import services.playerok_steam_preview as preview
from services.playerok_event_adapter import нормализовать_playerok_событие
from services.playerok_verified_digital import ПодтверждённоеКоличествоPlayerok
from services.sqlite_trading_store import SQLiteТорговоеХранилище


def подготовить(tmp_path):
    record = {"deal_id": "deal-1", "item_id": "item-1", "platform_status": "paid",
              "fulfillment_status": "needs_review", "sets": None}
    (tmp_path / "playerok_orders.json").write_text(json.dumps({"orders": {"deal-1": record}}), encoding="utf-8")
    event = нормализовать_playerok_событие({"deal_id": "deal-1", "item_id": "item-1",
                                           "event_type": "ITEM_PAID", "status": "paid", "sets": None})
    with SQLiteТорговоеХранилище(tmp_path / "trading_core.sqlite3") as store:
        store.принять_событие(event)
    return ПодтверждённоеКоличествоPlayerok("deal-1", "item-1", 2)


def test_предпросмотр_читает_без_резерва(tmp_path, monkeypatch):
    quantity = подготовить(tmp_path)
    database = tmp_path / "trading_core.sqlite3"
    original = database.read_bytes()

    def factory(root, project, store):
        assert store._только_чтение
        def plan(record, event, proof, catalog):
            assert record["deal_id"] == event.заказ_id == "deal-1"
            assert proof == quantity and catalog == ("catalog",)
            return SimpleNamespace(заказ=SimpleNamespace(товар_id="set", количество=2), единицы=("a", "b"))
        return plan

    monkeypatch.setattr(preview, "создать_планировщик_steam_playerok", factory)
    result = preview.предпросмотреть_резерв_steam_playerok(
        tmp_path, tmp_path, "deal-1", lambda: ("catalog",), lambda _: quantity,
    )
    assert result == {"заказ": "deal-1", "товар": "set", "наборов": 2, "карт": 2,
                      "есть_резерв": False, "резерв_создан": False}
    assert database.read_bytes() == original


def test_без_подтверждения_планировщик_не_вызывается(tmp_path, monkeypatch):
    подготовить(tmp_path)
    monkeypatch.setattr(preview, "создать_планировщик_steam_playerok",
                        lambda *args: pytest.fail("Планировщик не должен вызываться"))
    with pytest.raises(ValueError):
        preview.предпросмотреть_резерв_steam_playerok(tmp_path, tmp_path, "deal-1", lambda: (), lambda _: None)


def test_изменение_журнала_во_время_проверки_отклоняется(tmp_path, monkeypatch):
    quantity = подготовить(tmp_path)
    def factory(*args):
        def plan(*args):
            path = tmp_path / "playerok_orders.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["orders"]["deal-1"]["platform_status"] = "rolled_back"
            path.write_text(json.dumps(data), encoding="utf-8")
            return SimpleNamespace(заказ=SimpleNamespace(товар_id="set", количество=1), единицы=("a",))
        return plan
    monkeypatch.setattr(preview, "создать_планировщик_steam_playerok", factory)
    with pytest.raises(ValueError, match="изменились"):
        preview.предпросмотреть_резерв_steam_playerok(tmp_path, tmp_path, "deal-1", lambda: (), lambda _: quantity)


def test_запрос_требует_токен_и_корректный_источник():
    from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер

    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/playerok/steam-reservation-preview"
    try:
        for body, headers, expected in (
            (b'{"number":"DEMO-STEAM-01"}', {}, 401),
            (b'{"number":"DEMO-STEAM-01"}', {"Authorization": "Bearer " + _ДЕМО_ТОКЕН,
                                          "Origin": "http://example.org"}, 400),
            (b'{"number":"a","number":"b"}',
             {"Authorization": "Bearer " + _ДЕМО_ТОКЕН}, 400),
        ):
            request = Request(url, data=body, headers={"Content-Type": "application/json", **headers}, method="POST")
            with pytest.raises(HTTPError) as error:
                urlopen(request, timeout=5)
            assert error.value.code == expected
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
