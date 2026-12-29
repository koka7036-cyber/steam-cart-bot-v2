"""Явная обработка обезличенной истории ядра расширением WebAssembly."""
from __future__ import annotations

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import time

from services.plugin_staging import _plain
from services.plugin_wasm_runner import run_plugin_preview

_ACTIONS = {
    "marketplace_snapshot_created": "order.created",
    "marketplace_snapshot_updated": "order.updated",
    "reservation_created": "inventory.reserved",
    "reservation_released": "inventory.released",
    "delivery_confirmed": "delivery.confirmed",
    "delivery_uncertain": "delivery.uncertain",
    "delivery_manual_review": "delivery.review",
}
_LIMIT = 3


def _plugin_id(name, package, manifest):
    digest = sha256(package).hexdigest()
    if manifest.события:
        # Разные подписанные области подписки получают отдельные курсоры.
        from services.plugin_staging import plugin_manifest_message
        digest = sha256(b"scoped-events-v1\0" + bytes.fromhex(digest)
                        + plugin_manifest_message(manifest)).hexdigest()
    return f"{name}:{digest}"


def _event_key(source: str, row) -> str:
    audit_id, action, created = row
    if type(audit_id) is not int or audit_id < 1 or action not in _ACTIONS or not isinstance(created, str) or len(created) > 64:
        raise ValueError("Некорректная запись истории ядра")
    return sha256(f"{source}\0{audit_id}\0{action}\0{created}".encode()).hexdigest()


def _open_receipts(folder: Path):
    path = folder / "plugin-events.sqlite3"
    if path.exists() or path.is_symlink():
        _plain(path)
        if not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("Некорректное хранилище событий")
    db = sqlite3.connect(path, timeout=5, isolation_level=None)
    db.execute("""CREATE TABLE IF NOT EXISTS receipts (
        plugin TEXT NOT NULL, version TEXT NOT NULL, source TEXT NOT NULL, audit_id INTEGER NOT NULL,
        event_key TEXT NOT NULL, state TEXT NOT NULL, started REAL NOT NULL, result_json TEXT,
        PRIMARY KEY(plugin,version,source,audit_id))""")
    return db


def _finish_receipt(db, identity, state, result=None):
    plugin, version, source, audit_id, key, started = identity
    changed = db.execute(
        "UPDATE receipts SET state=?,result_json=? WHERE plugin=? AND version=? AND source=? "
        "AND audit_id=? AND event_key=? AND started=? AND state='running'",
        (state, result, plugin, version, source, audit_id, key, started),
    ).rowcount
    if changed != 1:
        raise ValueError("Отметка события изменилась во время обработки")


def replay_events(staging, name: str, version: str, trading_db: Path, *, limit: int = _LIMIT) -> dict:
    if type(limit) is not int or not 1 <= limit <= _LIMIT:
        raise ValueError("Некорректный размер пакета событий")
    initial_package, folder, initial_manifest = staging._verified_package(
        name, version, subscription=True, include_manifest=True,
    )
    requested = frozenset(initial_manifest.события)
    actions = tuple(action for action, event in _ACTIONS.items() if not requested or event in requested)
    if not actions:
        raise ValueError("Нет поддерживаемых событий подписки")
    package_hash = sha256(initial_package).hexdigest()
    plugin_id = _plugin_id(name, initial_package, initial_manifest)
    path = Path(trading_db)
    _plain(path)
    if not path.is_file():
        raise ValueError("История ядра отсутствует")
    path = path.resolve(strict=True)
    source = sha256(str(path).casefold().encode()).hexdigest()
    count = 0
    last_result = None
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as history, closing(_open_receipts(folder)) as receipts:
        history.execute("PRAGMA query_only=ON")
        for _ in range(limit):
            receipts.execute("BEGIN IMMEDIATE")
            try:
                last = receipts.execute(
                    "SELECT audit_id,event_key,state FROM receipts WHERE plugin=? AND version=? AND source=? "
                    "ORDER BY audit_id DESC LIMIT 1", (plugin_id, version, source),
                ).fetchone()
                cursor = 0
                if last:
                    cursor, key, state = last
                    anchor = history.execute("SELECT audit_id,action,created_at FROM audit_log WHERE audit_id=?", (cursor,)).fetchone()
                    if not anchor or anchor[1] not in actions or _event_key(source, anchor) != key:
                        raise ValueError("История ядра изменилась после обработки")
                    if state not in {"done", "skipped"}:
                        receipts.execute("COMMIT")
                        return {"обработано": count, "состояние": "требуется проверка", "событие": key}
                marks = ",".join("?" for _ in actions)
                row = history.execute(
                    f"SELECT audit_id,action,created_at FROM audit_log WHERE audit_id>? AND action IN ({marks}) "
                    "ORDER BY audit_id LIMIT 1", (cursor, *actions),
                ).fetchone()
                if not row:
                    receipts.execute("COMMIT")
                    return {"обработано": count, "состояние": "актуально", "результат": last_result}
                key = _event_key(source, row)
                started = time.time()
                identity = (plugin_id, version, source, row[0], key, started)
                receipts.execute("INSERT INTO receipts(plugin,version,source,audit_id,event_key,state,started) VALUES (?,?,?,?,?,?,?)",
                                 (plugin_id, version, source, row[0], key, "running", started))
                receipts.execute("COMMIT")
            except Exception:
                if receipts.in_transaction:
                    receipts.execute("ROLLBACK")
                raise
            try:
                package, _, manifest = staging._verified_package(name, version, subscription=True, include_manifest=True)
                if sha256(package).hexdigest() != package_hash or manifest != initial_manifest:
                    raise ValueError("Пакет расширения изменился")
                from services.plugin_settings import configured_event
                from services.plugin_event_projection import project_plugin_event
                payload = {"event_id": key, **project_plugin_event(path, row, manifest.права)}
                event = configured_event(staging, name, version, package,
                                         {"type": _ACTIONS[row[1]], "payload": payload})
                result = run_plugin_preview(package, folder, event=event)
                encoded = json.dumps(result, ensure_ascii=False, allow_nan=False)
                last_result = result if len(encoded.encode()) <= 4096 else {"сообщение": "Результат превышает лимит журнала"}
            except (OSError, ValueError, sqlite3.Error):
                _finish_receipt(receipts, identity, "review")
                return {"обработано": count, "состояние": "требуется проверка", "событие": key}
            _finish_receipt(receipts, identity, "done", json.dumps(last_result, ensure_ascii=False))
            count += 1
    return {"обработано": count, "состояние": "пакет завершён", "результат": last_result}


def skip_event(staging, name: str, version: str, trading_db: Path, key: str) -> None:
    """Явно пропустить неопределённое событие после проверки оператором."""
    package, folder, manifest = staging._verified_package(name, version, subscription=True, include_manifest=True)
    plugin_id = _plugin_id(name, package, manifest)
    if not isinstance(key, str) or len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
        raise ValueError("Некорректный идентификатор события")
    source = sha256(str(Path(trading_db).resolve(strict=True)).casefold().encode()).hexdigest()
    with closing(_open_receipts(folder)) as db:
        changed = db.execute(
            "UPDATE receipts SET state='skipped' WHERE plugin=? AND version=? AND source=? AND event_key=? "
            "AND (state='review' OR (state='running' AND started<?))",
            (plugin_id, version, source, key, time.time() - 120),
        ).rowcount
        if changed != 1:
            raise ValueError("Событие отсутствует или ещё выполняется")
