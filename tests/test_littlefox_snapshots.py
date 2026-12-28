"""Проверки локальных снимков LittleFox без сетевых обращений."""
import json
from threading import Thread
import urllib.error
import urllib.request

import pytest

from services.gengine_sources import GEngineSourceConflict, snapshot_revision
from services.littlefox_snapshots import (
    LittleFoxSnapshotLibrary, LittleFoxSources, decode_littlefox_snapshot, littlefox_source_name,
)
from services.supplier_catalog_report import catalog_supplier_report
from services.supplier_catalog_staging import ConfiguredSupplierCatalogs


def page(number=1, total=1, limit=1, items=None):
    pages = (total + limit - 1) // limit
    return {"ok": True, "data": {"page": number, "limit": limit, "total": total,
        "pages": pages, "has_more": number < pages, "items": items if items is not None else [
            {"id": number, "name": "Ключ", "price": "12.50", "currency": "RUB",
             "stock": 5, "stock_unlimited": False}]}}


def snapshot():
    return json.dumps([page(1, 2), page(2, 2)], ensure_ascii=False)


@pytest.fixture
def project(tmp_path):
    (tmp_path / "bot.py").touch()
    folder = tmp_path / "var" / "littlefox-snapshots"
    folder.mkdir(parents=True)
    (folder / "catalog.json").write_text(snapshot(), encoding="utf-8")
    return tmp_path


def test_pinned_source_comparison_and_conflicts(project, monkeypatch):
    library = LittleFoxSnapshotLibrary(project)
    source = LittleFoxSources(library, project)
    status = source.status()
    assert not (project / "var" / "littlefox-sources.sqlite3").exists()
    digest = snapshot_revision(library.read("catalog.json"))
    with pytest.raises(ValueError):
        source.change("register", "catalog.json", status["revision"], currency="RUB", digest=digest)
    source.change("register", "catalog.json", status["revision"], currency="RUB", digest=digest, confirm=True)
    restored = LittleFoxSources(library, project)
    catalogs = ConfiguredSupplierCatalogs(littlefox=restored)
    monkeypatch.setattr(catalogs, "_settings", lambda: ())
    name = littlefox_source_name("catalog.json")
    assert catalogs.names() == [name]
    assert [item.идентификатор_товара for item in catalogs.read(name)] == ["1", "2"]
    candidate = dict(catalog_source=name, external_id="1", sale_price="100",
                     sale_currency="RUB", lead_hours="1", success="0.99", returns="0.01", risk="0.01")
    assert catalog_supplier_report([candidate], catalogs.read, 2)["строки"][0]["рекомендован"]
    with pytest.raises(GEngineSourceConflict):
        restored.change("remove", "catalog.json", status["revision"], confirm=True)
    (project / "var" / "littlefox-snapshots" / "catalog.json").write_text(snapshot() + " ", encoding="utf-8")
    with pytest.raises(GEngineSourceConflict):
        restored.read(name)
    restored.change("remove", "catalog.json", restored.status()["revision"], confirm=True)
    assert source.names() == []


@pytest.mark.parametrize("data,currency", [
    (json.dumps([page(1, 2)]), "RUB"),
    (json.dumps([page(1, 2), page(1, 2)]), "RUB"),
    (json.dumps([page(1, 2), page(2, 2, items=page(1)["data"]["items"])]), "RUB"),
    (snapshot(), "USD"),
    ('{"ok":true,"ok":true}', "RUB"),
    ('{"value":NaN}', "RUB"),
])
def test_rejects_incomplete_ambiguous_or_wrong_currency(data, currency):
    with pytest.raises(ValueError):
        decode_littlefox_snapshot(data, currency)


def test_library_rejects_paths(project):
    library = LittleFoxSnapshotLibrary(project)
    assert library.list() == ["catalog.json"]
    for name in ("../catalog.json", "CON.json", "catalog.json/other", "x:secret.json"):
        with pytest.raises(ValueError):
            library.read(name)


def test_source_settings_are_backed_up_and_validated(project, tmp_path):
    from services import listing_backup
    library = LittleFoxSnapshotLibrary(project)
    sources = LittleFoxSources(library, project)
    sources.change("register", "catalog.json", sources.status()["revision"], currency="RUB",
                   digest=snapshot_revision(library.read("catalog.json")), confirm=True)
    with listing_backup.capture(project) as files:
        assert [name for name, _ in files] == ["var/littlefox-sources.sqlite3"]
        listing_backup._validate("littlefox-sources.sqlite3", files[0][1])
    archive = tmp_path / "sources.scbkp"
    phrase = "test-only-passphrase-with-32-characters"
    listing_backup.create(project, archive, phrase)
    restored = tmp_path / "restored"
    listing_backup.restore(archive, restored, phrase)
    (restored / "bot.py").touch()
    assert LittleFoxSources(LittleFoxSnapshotLibrary(restored), restored).names() == [
        littlefox_source_name("catalog.json")]
    with pytest.raises(FileNotFoundError):
        LittleFoxSources(LittleFoxSnapshotLibrary(restored), restored).read(littlefox_source_name("catalog.json"))


def test_demo_api_register_and_compare():
    from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
    server = создать_демо_сервер(порт=0)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}/api/suppliers/"

    def request(path, body=None, auth=True):
        headers = {"Authorization": f"Bearer {_ДЕМО_ТОКЕН}"} if auth else {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(base + path, headers=headers,
            data=json.dumps(body).encode() if body is not None else None)
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)

    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            request("littlefox-snapshots", auth=False)
        assert error.value.code == 401
        assert request("littlefox-snapshots")["names"] == ["demo.json"]
        snap = request("littlefox-snapshots/demo.json")
        status = request("littlefox-sources")
        body = dict(action="register", name="demo.json", revision=status["revision"],
                    currency="RUB", digest=snap["revision"], confirm=True)
        saved = request("littlefox-sources", body)
        with pytest.raises(urllib.error.HTTPError) as error:
            request("littlefox-sources", body)
        assert error.value.code == 409
        name = littlefox_source_name("demo.json")
        mappings = request("mappings")
        assert name in mappings["sources"]
        candidate = dict(catalog_source=name, external_id="123", sale_price="100",
                         sale_currency="RUB", lead_hours="1", success="0.99", returns="0.01", risk="0.01")
        request("mappings", dict(entries=[candidate], revision=mappings["revision"]))
        assert request("catalog-report?quantity=2")["строки"][0]["рекомендован"]
        request("littlefox-sources", dict(action="remove", name="demo.json",
                                          revision=saved["revision"], confirm=True))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
