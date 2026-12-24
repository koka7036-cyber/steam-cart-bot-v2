"""Подготовка предложений G-Engine в изолированном каталоге."""
import json
from threading import Thread
import urllib.error
import urllib.request

import pytest

from services.gengine_catalog_staging import prepare_gengine_staging, save_gengine_staging
from services.supplier_catalog_staging import SupplierCatalogStaging, StagingConflict
from system_status import собрать_снимок
from web_dashboard import создать_сервер


def snapshot(*, activation=False, price="12.50"):
    return json.dumps({"total": 1, "offset": 0, "items": [
        {"id": 1, "name": "Ключ", "denominations": [
            {"id": 2, "amount": "10", "unit": "USD", "activation_required": activation,
             "listings": [{"id": 3, "price": price, "stock": 7}]}]}]}, ensure_ascii=False)


def mapping(**changes):
    return {"product_id": "local-1", "category": "Ключи", "sale_price": "20",
            "currency": "RUB", "delivery_method": "Ручная проверка", "risk_level": "Требует проверки", **changes}


@pytest.fixture
def staging(tmp_path):
    (tmp_path / "listing_snapshots.py").touch()
    return SupplierCatalogStaging(tmp_path, lambda _: (), lambda: ())


def test_preview_then_save_only_staged_and_reject_duplicates(staging, tmp_path):
    raw = snapshot()
    preview = prepare_gengine_staging(staging, raw, "RUB", "1:2:3", mapping())
    assert preview["product"]["quantity"] == 0
    assert preview["product"]["source"] == "G-Engine (локальный снимок)"
    assert preview["supplier_available"] == 7
    assert not (tmp_path / "var").exists()
    with pytest.raises(ValueError):
        save_gengine_staging(staging, raw, "RUB", "1:2:3", mapping(), preview["revision"], confirm=False)
    with pytest.raises(StagingConflict):
        save_gengine_staging(staging, raw + " ", "RUB", "1:2:3", mapping(), preview["revision"], confirm=True)
    with pytest.raises(StagingConflict):
        save_gengine_staging(staging, raw, "RUB", "1:2:3", mapping(sale_price="21"), preview["revision"], confirm=True)
    saved = save_gengine_staging(staging, raw, "RUB", "1:2:3", mapping(), preview["revision"], confirm=True)
    assert saved == preview and staging.records()[0]["product"] == preview["product"]
    assert {p.name for p in (tmp_path / "var").iterdir()} == {"supplier-catalog-staging.sqlite3"}
    with pytest.raises(StagingConflict):
        prepare_gengine_staging(staging, raw, "RUB", "1:2:3", mapping())


@pytest.mark.parametrize("raw,identity,fields", [
    (snapshot(activation=True), "1:2:3", mapping()),
    (snapshot(price=None), "1:2:3", mapping()),
    (snapshot(), "1:2:4", mapping()),
    (snapshot(), "01:2:3", mapping()),
    (snapshot(), "1:2:3", mapping(currency="USD")),
])
def test_unconfirmed_or_invalid_offers_cannot_be_staged(staging, raw, identity, fields):
    with pytest.raises(ValueError):
        prepare_gengine_staging(staging, raw, "RUB", identity, fields)
    assert staging.records() == []


def test_http_requires_auth_and_confirmation(staging):
    token = "synthetic-token-00000000000000000"
    server = создать_сервер(lambda: собрать_снимок([]), token, порт=0, хранилище_поставщиков=staging)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/suppliers/gengine-staging"
    data = {"action": "preview", "snapshot": snapshot(), "currency": "RUB", "external_id": "1:2:3", "mapping": mapping()}

    def send(payload, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer " + token
        with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers), timeout=5) as response:
            return json.load(response)
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            send(data, False)
        assert error.value.code == 401
        result = send(data)
        save = dict(data, action="save", revision=result["revision"], confirm=False)
        with pytest.raises(urllib.error.HTTPError):
            send(save)
        assert staging.records() == []
        assert send(dict(save, confirm=True))["product"]["quantity"] == 0
        assert len(staging.records()) == 1
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
