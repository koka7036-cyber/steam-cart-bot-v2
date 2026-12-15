from hashlib import sha256
import json
import sqlite3
import threading
import urllib.error
import urllib.request

import pytest

from services.listing_draft_journal import read_listing_drafts, save_listing_draft


@pytest.fixture
def project(tmp_path):
    (tmp_path / "listing_snapshots.py").touch()
    return tmp_path


def plan(title="Карты", ready=True):
    rows = [{"platform": "FunPay", "product_id": "p1", "title": title, "ready": ready}]
    revision = sha256(json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"dry_run": True, "rows": rows, "revision": revision}


def test_journal_records_changes_and_is_idempotent(project):
    assert read_listing_drafts(project) == []
    assert not (project / "var").exists()
    first, second = plan(), plan("Наборы")
    saved = save_listing_draft(project, first, first["revision"])
    assert saved["created"] and saved["id"] == 1
    assert not save_listing_draft(project, first, first["revision"])["created"]
    assert save_listing_draft(project, second, second["revision"])["id"] == 2
    assert save_listing_draft(project, first, first["revision"])["id"] == 3
    assert [entry["id"] for entry in read_listing_drafts(project)] == [3, 2, 1]
    assert read_listing_drafts(project, 2)[0]["rows"] == second["rows"]
    assert read_listing_drafts(project, 1)[0]["changes"][0]["action"] == "добавлен"
    assert read_listing_drafts(project, 2)[0]["changes"][0]["fields"] == ["title"]
    assert read_listing_drafts(project, 3)[0]["changes"][0]["fields"] == ["title"]
    assert read_listing_drafts(project, 99) == []


def test_rejects_stale_invalid_and_tampered_plans(project):
    valid, invalid = plan(), plan(ready=False)
    for candidate, revision in ((valid, "0" * 64), (invalid, invalid["revision"]),
                                ({**valid, "rows": plan("Другой")["rows"]}, valid["revision"])):
        with pytest.raises(ValueError):
            save_listing_draft(project, candidate, revision)
    assert not (project / "var").exists()
    with pytest.raises(ValueError):
        read_listing_drafts(project, True)


def test_corrupt_journal_is_preserved(project):
    folder = project / "var"
    folder.mkdir()
    path = folder / "listing-draft-journal.sqlite3"
    path.write_bytes(b"broken")
    item = plan()
    with pytest.raises(sqlite3.DatabaseError):
        save_listing_draft(project, item, item["revision"])
    with pytest.raises(sqlite3.DatabaseError):
        read_listing_drafts(project)
    assert path.read_bytes() == b"broken"


def test_dashboard_journal_requires_auth_and_current_preview(project, monkeypatch):
    import dashboard_demo

    original = dashboard_demo.создать_сервер

    def create_server(*args, **kwargs):
        kwargs["поставщик_журнала_черновиков"] = lambda identity: read_listing_drafts(project, identity)
        kwargs["сохранитель_черновиков"] = lambda value, revision: save_listing_draft(project, value, revision)
        return original(*args, **kwargs)

    monkeypatch.setattr(dashboard_demo, "создать_сервер", create_server)
    server = dashboard_demo.создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}"
    item = {"product_id": "DEMO-CARD-001", "platform": "FunPay", "category": "demo-fp",
            "source_category": "Steam", "units_per_lot": 1, "lots": 1, "language": "ru",
            "title": "{name}", "description": "{category} {delivery}"}

    def request(path, data=None, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {dashboard_demo._ДЕМО_ТОКЕН}"
        body = json.dumps(data).encode() if data is not None else None
        with urllib.request.urlopen(urllib.request.Request(base + path, data=body, headers=headers), timeout=3) as response:
            return json.load(response)

    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            request("/api/listings/drafts", auth=False)
        assert error.value.code == 401
        preview = request("/api/listings/preview", {"items": [item]})
        assert request("/api/listings/drafts")["entries"] == []
        assert not (project / "var").exists()
        with pytest.raises(urllib.error.HTTPError) as error:
            request("/api/listings/preview", {"items": [item], "save_draft_revision": "0" * 64})
        assert error.value.code == 409
        saved = request("/api/listings/preview", {"items": [item], "save_draft_revision": preview["plan_revision"]})
        assert saved["saved_draft"]["id"] == 1
        assert request("/api/listings/drafts/1")["entries"][0]["rows"][0]["product_id"] == item["product_id"]
        with pytest.raises(urllib.error.HTTPError) as error:
            request("/api/listings/drafts/2")
        assert error.value.code == 404
        with pytest.raises(urllib.error.HTTPError) as error:
            request("/api/listings/preview", {"items": [item], "save_draft_revision": preview["plan_revision"], "read_funpay": True})
        assert error.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
