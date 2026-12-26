import os
import ast
import json
import threading
import urllib.request
from pathlib import Path
from types import SimpleNamespace

from runtime.emergency_stop import остановка_активна, включить_аварийную_остановку


def test_stop_persists_and_is_idempotent(tmp_path):
    assert not остановка_активна(tmp_path)
    включить_аварийную_остановку(tmp_path)
    marker = tmp_path / ".automation-stop"
    original = marker.read_bytes()
    assert остановка_активна(tmp_path)
    включить_аварийную_остановку(tmp_path)
    assert marker.read_bytes() == original
    assert остановка_активна(tmp_path)


def test_missing_directory_and_unreadable_marker_fail_closed(tmp_path, monkeypatch):
    assert остановка_активна(tmp_path / "missing")
    original = type(tmp_path).lstat

    def denied(path, *args, **kwargs):
        if path.name == ".automation-stop":
            raise PermissionError()
        return original(path, *args, **kwargs)

    monkeypatch.setattr(type(tmp_path), "lstat", denied)
    assert остановка_активна(tmp_path)


def test_failed_write_leaves_stop_latched(tmp_path, monkeypatch):
    def failed_sync(_fd):
        raise OSError("synthetic")

    monkeypatch.setattr(os, "fsync", failed_sync)
    try:
        включить_аварийную_остановку(tmp_path)
    except OSError:
        pass
    else:
        raise AssertionError("Ожидалась ошибка записи")
    assert остановка_активна(tmp_path)


def test_telegram_stop_requires_private_admin(tmp_path):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(node for node in ast.parse(source).body
                    if isinstance(node, ast.FunctionDef) and node.name == "automation_stop_cmd")
    function.decorator_list = []
    messages = []
    namespace = {
        "load_json": lambda *_: {"admin_id": 42}, "DB_FILE": "unused", "DATA_DIR": tmp_path,
        "включить_аварийную_остановку": включить_аварийную_остановку,
        "bot": SimpleNamespace(send_message=lambda _id, text: messages.append(text)),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    for chat_id, user_id, kind in ((7, 7, "private"), (42, 7, "private"), (42, 42, "group")):
        namespace["automation_stop_cmd"](SimpleNamespace(
            chat=SimpleNamespace(id=chat_id, type=kind), from_user=SimpleNamespace(id=user_id),
        ))
        assert not остановка_активна(tmp_path)
    namespace["automation_stop_cmd"](SimpleNamespace(
        chat=SimpleNamespace(id=42, type="private"), from_user=SimpleNamespace(id=42),
    ))
    assert остановка_активна(tmp_path) and len(messages) == 1


def test_local_dashboard_reads_stop_without_changing_store(tmp_path):
    from dashboard_local import создать_локальный_сервер

    server, token = создать_локальный_сервер(tmp_path, порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/automation/stop-status",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            assert json.load(response) == {"активна": False}
        assert not (tmp_path / ".automation-stop").exists()
        включить_аварийную_остановку(tmp_path)
        with urllib.request.urlopen(request, timeout=5) as response:
            assert json.load(response) == {"активна": True}
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_coordinated_backup_preserves_stop(tmp_path):
    from contextlib import nullcontext
    import runtime_backup as backup
    from services.sqlite_trading_store import SQLiteТорговоеХранилище

    source = tmp_path / "source"
    source.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (source / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    with SQLiteТорговоеХранилище(source / "trading_core.sqlite3"):
        pass
    включить_аварийную_остановку(source)
    archive = tmp_path / "backup.scbkp"
    password = "synthetic-test-backup-passphrase-0123456789"
    backup.create_coordinated_store_backup(source, archive, password, nullcontext)
    destination = tmp_path / "restored"
    backup.restore_backup(archive, destination, password)
    assert остановка_активна(destination)
    assert (destination / ".automation-stop").read_bytes() == (source / ".automation-stop").read_bytes()


def test_backup_rejects_damaged_stop_marker():
    import pytest
    import runtime_backup as backup

    with pytest.raises(backup.RuntimeBackupError, match="Маркер"):
        backup._validate_backup_member(".automation-stop", b"")
