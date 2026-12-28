"""Проверки восстановления магазина без рабочих данных и внешних сервисов."""
from contextlib import nullcontext
import json
import os
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

import runtime_backup as backup
from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from plugin_manager import МенеджерМодулей
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.store_restore_panel import DemoStoreRestorePanel, StoreRestorePanel

PHRASE = "synthetic-restore-check-01234567890123456789"


@pytest.fixture
def setup_store(tmp_path, monkeypatch):
    project, data, archives, work = (tmp_path / name for name in ("project", "data", "archives", "work"))
    for directory in (project, data, archives, work):
        directory.mkdir()
    (project / "listing_snapshots.py").touch()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (data / name).write_text(json.dumps({"orders": {}}), encoding="utf-8")
    SQLiteТорговоеХранилище(data / "trading_core.sqlite3").закрыть()
    МенеджерМодулей(data / "plugin_manager.sqlite3", authorize=lambda *_: False, verify_source=lambda *_: False)
    archive = archives / "store-20261229T010000Z-12345678.scbkp"
    backup.create_coordinated_store_backup(data, archive, PHRASE, nullcontext, project_dir=project)
    monkeypatch.setattr("services.store_restore_panel.tempfile.gettempdir", lambda: str(work))
    return StoreRestorePanel(archives, project, data), archive, work, data


def test_full_restore_check_preserves_source_and_cleans_temporary_files(setup_store):
    panel, archive, work, data = setup_store
    original = {p.name: p.read_bytes() for p in data.iterdir() if p.is_file()}
    result = panel.rehearse(PHRASE)
    assert result["files"] == 5 and not result["demo"]
    assert not list(work.iterdir())
    assert original == {p.name: p.read_bytes() for p in data.iterdir() if p.is_file()}
    assert archive.is_file()
    with pytest.raises(ValueError):
        panel.rehearse("incorrect-restore-check-01234567890123456789")
    assert not list(work.iterdir())


def test_latest_incomplete_archive_is_not_silently_replaced_by_older_one(setup_store):
    panel, archive, work, _ = setup_store
    newer = archive.with_name("store-20261229T020000Z-12345678.scbkp")
    newer.write_bytes(b"corrupt")
    with pytest.raises(ValueError):
        panel.rehearse(PHRASE)
    assert not list(work.iterdir())


def test_linked_archive_and_overlapping_directories_are_rejected(setup_store):
    panel, archive, _, data = setup_store
    try:
        os.link(archive, archive.with_name("linked"))
    except OSError:
        pytest.skip("Жёсткие ссылки недоступны")
    with pytest.raises(ValueError):
        panel.rehearse(PHRASE)
    with pytest.raises(ValueError):
        StoreRestorePanel(data, panel.project_directory, data).rehearse(PHRASE)


def test_demo_route_requires_auth_and_confirmation():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/system/store-restore-check"
    try:
        for token, body, expected in ((None, {"phrase": PHRASE, "confirm": True}, 401),
                                      (_ДЕМО_ТОКЕН, {"phrase": PHRASE, "confirm": False}, 400),
                                      (_ДЕМО_ТОКЕН, {"phrase": "short", "confirm": True}, 409)):
            headers = {"Content-Type": "application/json"}
            if token:
                headers["Authorization"] = "Bearer " + token
            with pytest.raises(HTTPError) as error:
                urlopen(Request(url, json.dumps(body).encode(), headers, method="POST"), timeout=5)
            assert error.value.code == expected
        request = Request(url, json.dumps({"phrase": PHRASE, "confirm": True}).encode(),
                          {"Content-Type": "application/json", "Authorization": "Bearer " + _ДЕМО_ТОКЕН}, method="POST")
        with urlopen(request, timeout=5) as response:
            result = json.load(response)
        assert result["demo"] and result["files"] == 5
        assert DemoStoreRestorePanel().rehearse(PHRASE)["demo"]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_changed_archive_is_rejected_and_plaintext_is_removed(setup_store, monkeypatch):
    panel, archive, work, _ = setup_store
    verify = backup.verify_restored_backup

    def verify_then_change(*args, **kwargs):
        result = verify(*args, **kwargs)
        with archive.open("ab") as stream:
            stream.write(b"changed")
        return result

    monkeypatch.setattr(backup, "verify_restored_backup", verify_then_change)
    with pytest.raises(ValueError):
        panel.rehearse(PHRASE)
    assert not list(work.iterdir())


def test_busy_check_and_unconfigured_directory_are_rejected(setup_store):
    panel, _, work, _ = setup_store
    assert panel._lock.acquire(blocking=False)
    try:
        with pytest.raises(ValueError):
            panel.rehearse(PHRASE)
    finally:
        panel._lock.release()
    with pytest.raises(ValueError):
        StoreRestorePanel(None, panel.project_directory, panel.data_directory).rehearse(PHRASE)
    assert not list(work.iterdir())


def test_demo_route_rejects_foreign_origin_and_extra_fields():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/system/store-restore-check"
    try:
        for origin, body in (("http://example.invalid", {"phrase": PHRASE, "confirm": True}),
                             (None, {"phrase": PHRASE, "confirm": True, "path": "elsewhere"})):
            headers = {"Content-Type": "application/json", "Authorization": "Bearer " + _ДЕМО_ТОКЕН}
            if origin:
                headers["Origin"] = origin
            with pytest.raises(HTTPError) as error:
                urlopen(Request(url, json.dumps(body).encode(), headers, method="POST"), timeout=5)
            assert error.value.code == 400
            assert PHRASE not in error.value.read().decode()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_local_dashboard_uses_configured_archive_without_changing_store(setup_store, monkeypatch):
    from dashboard_local import создать_локальный_сервер

    panel, archive, work, data = setup_store
    monkeypatch.setenv("SCM_LIVE_BACKUP_DIRECTORY", str(archive.parent))
    monkeypatch.setenv("CARDBOT_BACKUP_DIR", str(archive.parent / "wrong"))
    server, token = создать_локальный_сервер(
        data, порт=0, токен="synthetic-restore-dashboard-token", каталог_проекта=panel.project_directory,
    )
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/api/system/store-restore-check"
        request = Request(url, json.dumps({"phrase": PHRASE, "confirm": True}).encode(),
                          {"Content-Type": "application/json", "Authorization": "Bearer " + token}, method="POST")
        with urlopen(request, timeout=10) as response:
            result = json.load(response)
        assert result["files"] == 5 and not result["demo"]
        assert str(archive) not in json.dumps(result) and PHRASE not in json.dumps(result)
        assert not list(work.iterdir())
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_saved_status_survives_restart_and_tracks_latest_archive(setup_store):
    panel, archive, work, _ = setup_store
    assert panel.status()["state"] == "never"
    result = panel.rehearse(PHRASE)
    assert result["status_saved"]
    restarted = StoreRestorePanel(panel.backup_directory, panel.project_directory, panel.data_directory)
    status = restarted.status()
    assert status["state"] == "verified" and status["files"] == 5
    assert status["checked_at"] == result["checked_at"]
    assert PHRASE not in json.dumps(status) and str(archive) not in json.dumps(status)
    with pytest.raises(ValueError):
        restarted.rehearse("incorrect-restore-check-01234567890123456789")
    assert panel.status()["state"] == "failed"
    newer = archive.with_name("store-20261229T020000Z-12345678.scbkp")
    newer.write_bytes(archive.read_bytes())
    assert panel.status()["state"] == "new_archive"
    assert not list(work.iterdir())


def test_unknown_status_file_is_never_overwritten(setup_store):
    panel, _, _, _ = setup_store
    path = panel.project_directory / "var" / "store-restore-check.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text('{"unknown":true}', encoding="utf-8")
    assert panel.status()["state"] == "unavailable"
    assert not panel.rehearse(PHRASE)["status_saved"]
    assert path.read_text(encoding="utf-8") == '{"unknown":true}'


def test_status_route_is_authenticated_and_demo_remembers_result():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}"
    headers = {"Authorization": "Bearer " + _ДЕМО_ТОКЕН}
    try:
        with pytest.raises(HTTPError) as error:
            urlopen(base + "/api/system/store-restore-status", timeout=5)
        assert error.value.code == 401
        request = Request(base + "/api/system/store-restore-status", headers=headers)
        with urlopen(request, timeout=5) as response:
            assert json.load(response)["state"] == "never"
        action = Request(base + "/api/system/store-restore-check", json.dumps({"phrase": PHRASE, "confirm": True}).encode(),
                         {**headers, "Content-Type": "application/json"}, method="POST")
        with urlopen(action, timeout=5) as response:
            assert json.load(response)["status_saved"]
        with urlopen(request, timeout=5) as response:
            status = json.load(response)
            assert status["state"] == "verified" and status["demo"]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
