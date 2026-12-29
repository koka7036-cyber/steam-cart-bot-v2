from dataclasses import replace
import json
import threading
import urllib.error
import urllib.request

import pytest


def test_saving_rechecks_other_listing_demand(monkeypatch):
    import dashboard_demo

    original = dashboard_demo.создать_сервер
    quantity, saved = [1], []

    def create_server(*args, **kwargs):
        source = kwargs["поставщик_снимков_лотов"]

        def snapshots():
            return tuple(replace(snapshot, listings=tuple({**row, "quantity": quantity[0]}
                          for row in snapshot.listings)) if snapshot.platform == "Playerok" else snapshot
                         for snapshot in source())

        kwargs["поставщик_снимков_лотов"] = snapshots
        kwargs["сохранитель_черновиков"] = lambda value, revision: saved.append(revision) or {"id": 1}
        return original(*args, **kwargs)

    monkeypatch.setattr(dashboard_demo, "создать_сервер", create_server)
    server = dashboard_demo.создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    item = {"product_id": "DEMO-CARD-001", "platform": "FunPay", "category": "demo-fp",
            "source_category": "Steam", "units_per_lot": 1, "lots": 7, "language": "ru",
            "title": "{name}", "description": "{category} {delivery}"}

    def request(**flags):
        body = json.dumps({"items": [item], "include_other": True, "read_steam": True, **flags}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/api/listings/preview", data=body,
                                    headers={"Content-Type": "application/json",
                                             "Authorization": f"Bearer {dashboard_demo._ДЕМО_ТОКЕН}"})
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)

    try:
        preview = request()
        assert preview["rows"][0]["ready"]
        quantity[0] = 2
        with pytest.raises(urllib.error.HTTPError) as error:
            request(save_draft_revision=preview["plan_revision"])
        assert error.value.code == 409 and not saved
        quantity[0] = 1
        assert request(save_draft_revision=preview["plan_revision"])["saved_draft"]["id"] == 1
        assert saved == [preview["plan_revision"]]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
