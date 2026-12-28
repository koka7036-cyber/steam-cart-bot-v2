"""Проверки подключения снимков G-Engine к общему сравнению."""
import json
from threading import Thread
import urllib.error
import urllib.request

import pytest

from services.gengine_snapshot_library import GEngineSnapshotLibrary
from services.gengine_sources import GEngineSources, GEngineSourceConflict, snapshot_revision, source_name
from services.supplier_catalog_report import catalog_supplier_report
from services.supplier_catalog_staging import ConfiguredSupplierCatalogs


def snapshot():
    return json.dumps({"total": 1, "offset": 0, "limit": 100, "items": [
        {"id": 1, "name": "Ключ", "denominations": [
            {"id": 2, "amount": "10", "unit": "USD", "activation_required": False,
             "listings": [{"id": 3, "price": "12.5", "stock": 5},
                          {"id": 4, "price": None, "stock": None}]},
            {"id": 5, "amount": "20", "unit": "USD", "activation_required": True,
             "listings": [{"id": 6, "price": "1", "stock": 100}]}]}]}, ensure_ascii=False)


@pytest.fixture
def project(tmp_path):
    (tmp_path / "bot.py").touch()
    folder = tmp_path / "var" / "gengine-snapshots"
    folder.mkdir(parents=True)
    (folder / "catalog.json").write_text(snapshot(), encoding="utf-8")
    return tmp_path


def test_registration_persists_and_comparison_uses_only_eligible_offers(project, monkeypatch):
    library = GEngineSnapshotLibrary(project)
    sources = GEngineSources(library, project)
    assert sources.status()["entries"] == []
    assert not (project / "var" / "gengine-sources.sqlite3").exists()
    revision = sources.status()["revision"]
    digest = snapshot_revision(library.read("catalog.json"))
    sources.change("register", "catalog.json", revision, currency="RUB", digest=digest, confirm=True)
    restored = GEngineSources(library, project)
    name = source_name("catalog.json")
    assert restored.names() == [name]
    catalogs = ConfiguredSupplierCatalogs(restored)
    monkeypatch.setattr(catalogs, "_settings", lambda: ())
    assert catalogs.names() == [name]
    offers = catalogs.read(name)
    assert len(offers) == 1 and offers[0].идентификатор_товара == "1:2:3"
    assert offers[0].валюта == "RUB" and offers[0].доступно == 5
    candidate = dict(catalog_source=name, external_id="1:2:3", sale_price="100",
                     sale_currency="RUB", lead_hours="1", success="0.99", returns="0.01", risk="0.01")
    report = catalog_supplier_report([candidate], catalogs.read, 2)
    assert report["строки"][0]["себестоимость"] == "25.0"
    assert report["строки"][0]["рекомендован"]


def test_changes_require_confirmation_and_pin_snapshot_and_configuration(project):
    library = GEngineSnapshotLibrary(project)
    a, b = GEngineSources(library, project), GEngineSources(library, project)
    revision = a.status()["revision"]
    digest = snapshot_revision(library.read("catalog.json"))
    with pytest.raises(ValueError):
        a.change("register", "catalog.json", revision, currency="RUB", digest=digest)
    a.change("register", "catalog.json", revision, currency="RUB", digest=digest, confirm=True)
    with pytest.raises(GEngineSourceConflict):
        b.change("remove", "catalog.json", revision, confirm=True)
    path = project / "var" / "gengine-snapshots" / "catalog.json"
    path.write_text(snapshot() + " ", encoding="utf-8")
    with pytest.raises(GEngineSourceConflict):
        a.read(source_name("catalog.json"))
    with pytest.raises(GEngineSourceConflict):
        a.change("register", "catalog.json", a.status()["revision"], currency="RUB", digest=digest, confirm=True)
    b.change("remove", "catalog.json", b.status()["revision"], confirm=True)
    assert a.names() == []


def test_demo_api_is_authenticated_and_memory_only():
    from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
    server = создать_демо_сервер(порт=0)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}/api/suppliers/"

    def request(path, body=None, auth=True, origin=None):
        headers = {"Authorization": f"Bearer {_ДЕМО_ТОКЕН}"} if auth else {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if origin:
            headers["Origin"] = origin
        req = urllib.request.Request(base + path, headers=headers,
                                     data=json.dumps(body).encode() if body is not None else None)
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)

    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            request("gengine-sources", auth=False)
        assert error.value.code == 401
        snap = request("gengine-snapshots/demo.json")
        status = request("gengine-sources")
        body = dict(action="register", name="demo.json", revision=status["revision"], confirm=True,
                    currency="RUB", digest=snap["revision"])
        with pytest.raises(urllib.error.HTTPError) as error:
            request("gengine-sources", body, origin="https://example.org")
        assert error.value.code == 400
        saved = request("gengine-sources", body)
        assert saved["entries"][0]["name"] == "demo.json"
        with pytest.raises(urllib.error.HTTPError) as error:
            request("gengine-sources", body)
        assert error.value.code == 409
        mappings = request("mappings")
        assert source_name("demo.json") in mappings["sources"]
        candidate = dict(catalog_source=source_name("demo.json"), external_id="1:2:3", sale_price="100",
                         sale_currency="RUB", lead_hours="1", success="0.99", returns="0.01", risk="0.01")
        result = request("mappings", dict(entries=[candidate], revision=mappings["revision"]))
        assert result["saved"]
        assert request("catalog-report?quantity=2")["строки"][0]["рекомендован"]
        request("gengine-sources", dict(action="remove", name="demo.json", revision=saved["revision"], confirm=True))
        assert source_name("demo.json") not in request("mappings")["sources"]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
