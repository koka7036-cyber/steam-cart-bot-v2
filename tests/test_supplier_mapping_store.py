import json
import threading
import urllib.error
import urllib.request

import pytest

from services.supplier_mapping_store import MappingConflict, SupplierMappingStore, validate_mappings


def mapping(**changes):
    row = dict(catalog_source="A", external_id="123", sale_price="100", sale_currency="RUB",
               sale_fee_rate="0.1", supplier_fee_rate="0.05", lead_hours="2",
               success="0.98", returns="0.02", risk="0.03")
    row.update(changes)
    return row


def test_persistent_store_is_separate_and_rejects_stale_writes(tmp_path):
    (tmp_path / "bot.py").touch()
    initial = [mapping()]
    first = SupplierMappingStore(tmp_path, lambda: ["A"], lambda: initial)
    second = SupplierMappingStore(tmp_path, lambda: ["A"], lambda: initial)
    state = first.status()
    assert not (tmp_path / "var").exists()
    saved = first.save([mapping(external_id="456")], state["revision"])
    assert saved["saved"]
    assert second.status()["entries"][0]["external_id"] == "456"
    with pytest.raises(MappingConflict):
        second.save([], state["revision"])
    assert initial[0]["external_id"] == "123"
    assert first.effective(lambda: pytest.fail("Лишнее чтение файла")) == saved["entries"]
    assert (tmp_path / "var" / "supplier-mappings.sqlite3").is_file()


@pytest.mark.parametrize("entries", [
    [mapping(catalog_source="unknown")], [mapping(), mapping()],
    [mapping(success="1.1")], [mapping(sale_price="0")], [mapping(risk="NaN")],
    [mapping(lead_hours="1e99999")], [mapping(secret="not allowed")],
    [mapping(), mapping(external_id="456", sale_price="101")],
])
def test_invalid_mappings_are_rejected(entries):
    with pytest.raises((ValueError, ArithmeticError)):
        validate_mappings(entries, {"A"})


def test_sale_settings_are_consistent_per_product():
    rows = [mapping(product_id="game-1"), mapping(product_id="game-2", external_id="456", sale_price="200")]
    assert validate_mappings(rows, {"A"}) == rows
    with pytest.raises(ValueError):
        validate_mappings([rows[0], mapping(product_id="game-1", external_id="456", sale_price="200")], {"A"})
    for invalid in ("../game", "game 1", "x" * 101):
        with pytest.raises(ValueError):
            validate_mappings([mapping(product_id=invalid)], {"A"})


def test_demo_api_auth_conflict_and_report_uses_saved_mapping():
    from dashboard_demo import создать_демо_сервер, _ДЕМО_ТОКЕН
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}"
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
            request("/api/suppliers/mappings", auth=False)
        assert error.value.code == 401
        state = request("/api/suppliers/mappings")
        changed = [dict(state["entries"][0], sale_price="200")]
        saved = request("/api/suppliers/mappings", {"entries": changed, "revision": state["revision"]})
        assert saved["saved"]
        report = request("/api/suppliers/catalog-report?quantity=1")
        assert report["цена_продажи"] == "200"
        assert len(report["строки"]) == 1
        with pytest.raises(urllib.error.HTTPError) as error:
            request("/api/suppliers/mappings", {"entries": [], "revision": state["revision"]})
        assert error.value.code == 409
        with pytest.raises(urllib.error.HTTPError) as error:
            request("/api/suppliers/mappings", {"entries": [mapping(secret="x")], "revision": saved["revision"]})
        assert error.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_mapping_backup_roundtrip_and_rejects_corruption(tmp_path):
    import sqlite3
    from contextlib import closing
    from services import listing_backup
    from runtime_backup import RuntimeBackupError

    project = tmp_path / "project"
    project.mkdir()
    (project / "bot.py").touch()
    store = SupplierMappingStore(project, lambda: ["A"])
    state = store.status()
    saved = store.save([mapping()], state["revision"])
    archive = tmp_path / "mappings.scbkp"
    phrase = "synthetic-backup-passphrase-32-characters"
    listing_backup.create(project, archive, phrase)
    restored = tmp_path / "restored"
    listing_backup.restore(archive, restored, phrase)
    (restored / "bot.py").touch()
    assert SupplierMappingStore(restored, lambda: ["A"]).status() == saved
    with closing(sqlite3.connect(project / "var" / "supplier-mappings.sqlite3")) as db, db:
        db.execute("UPDATE mappings SET document='[{}]'")
    with pytest.raises(RuntimeBackupError):
        listing_backup.create(project, tmp_path / "invalid.scbkp", phrase)


def test_failed_initial_save_leaves_valid_empty_backup(tmp_path):
    from services import listing_backup
    project = tmp_path / "project"
    project.mkdir()
    (project / "bot.py").touch()
    store = SupplierMappingStore(project, lambda: ["A"])
    with pytest.raises(MappingConflict):
        store.save([mapping()], "stale")
    archive = tmp_path / "empty.scbkp"
    listing_backup.create(project, archive, "synthetic-backup-passphrase-32-characters")
    assert archive.is_file()
