"""Проверки авторизованной подготовки LittleFox без сетевых поставщиков."""
from dataclasses import replace
from decimal import Decimal
import json
from threading import Thread
from types import SimpleNamespace
import urllib.error
import urllib.request

import pytest

from services.supplier_catalog_staging import ConfiguredSupplierCatalogs, SupplierCatalogStaging
from supplier_model import СтупеньОптовойЦены, ТоварПоставщика
from web_dashboard import создать_сервер


def item(source="Поставщик A"):
    return ТоварПоставщика(source, "42", "Тестовый товар", Decimal("19.99"), "RUB", 9,
                           (СтупеньОптовойЦены(5, Decimal("17.25"), "RUB", 1725),))


def mapping():
    return {"product_id": "local-42", "category": "Ключи", "sale_price": "30",
            "currency": "RUB", "delivery_method": "key", "risk_level": "manual"}


def test_littlefox_detection_uses_adapter_type_not_name(monkeypatch):
    providers = ConfiguredSupplierCatalogs()
    monkeypatch.setattr(providers, "_settings", lambda: (
        SimpleNamespace(имя="Поставщик A", adapter_type="littlefox"),
        SimpleNamespace(имя="LittleFox", adapter_type="generic"),
    ))
    assert providers.littlefox_names() == ["Поставщик A"]


def test_api_rechecks_catalog_and_rejects_bypass(tmp_path):
    (tmp_path / "listing_snapshots.py").touch()
    products = [item()]
    reads = []

    def read(source):
        reads.append(source)
        return tuple(p for p in products if p.поставщик == source)

    staging = SupplierCatalogStaging(
        tmp_path, read, lambda: (), source_names=lambda: ["Поставщик A", "Other"],
        littlefox_sources=lambda: ["Поставщик A"],
    )
    token = "synthetic-token-000000000000000000"
    server = создать_сервер(lambda: None, token, порт=0, хранилище_поставщиков=staging)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/suppliers/staging"

    def request(data, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request(url, data=json.dumps(data).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)

    def rejected(data, code, auth=True):
        with pytest.raises(urllib.error.HTTPError) as error:
            request(data, auth)
        assert error.value.code == code

    try:
        assert request({"action": "status"})["littlefox_sources"] == ["Поставщик A"]
        payload = {"action": "littlefox_preview", "source": "Поставщик A",
                   "external_id": "42", "mapping": mapping(), "quantity": 5}
        rejected(payload, 401, auth=False)
        rejected(dict(payload, source="Other"), 400)
        rejected(dict(payload, quantity=True), 400)
        generic = {k: v for k, v in payload.items() if k != "quantity"}
        rejected(dict(generic, action="preview"), 400)
        rejected({"action": "preview_batch", "source": "Поставщик A",
                  "entries": [{"external_id": "42", "mapping": mapping()}]}, 400)
        assert reads == []
        preview = request(payload)
        assert preview["quote"]["total_kopeks"] == 8625
        save = dict(payload, action="littlefox_save", revision=preview["revision"], confirm=True)
        rejected(dict(save, confirm=False), 400)
        assert len(reads) == 1
        products[0] = replace(products[0], цена_единицы=Decimal("20.00"))
        rejected(save, 409)
        assert staging.records() == []
        products[0] = item()
        saved = request(save)
        assert saved["product"]["quantity"] == 0
        assert staging.records()[0]["product"]["product_id"] == "local-42"
        assert len(reads) == 3
        rejected(save, 409)
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
