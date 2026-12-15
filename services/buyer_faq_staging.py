"""Подготовка базы ответов в проекте без изменения рабочей базы."""
from contextlib import closing
from hashlib import sha256
import json
import sqlite3
import threading

from buyer_consultant import BuyerKnowledge
from services.listing_storage import listing_storage_path


class FaqConflict(ValueError):
    """Черновик изменился после загрузки."""


def _encode(document):
    return json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class BuyerFaqStaging:
    def __init__(self, project=None):
        self.project = project
        self.lock = threading.Lock()
        self.memory = sqlite3.connect(":memory:", check_same_thread=False) if project is None else None
        if self.memory is not None:
            self.memory.execute("CREATE TABLE draft (id INTEGER PRIMARY KEY, document TEXT NOT NULL)")
            self.memory.commit()

    def _connection(self, write):
        if self.memory is not None:
            return self.memory, False
        try:
            path = listing_storage_path(self.project, "buyer-faq-staging.sqlite3", create=write)
        except FileNotFoundError:
            if not write:
                return None, False
            raise
        if not write and not path.exists():
            return None, False
        uri = path.as_uri() + ("?mode=rwc" if write else "?mode=ro")
        return sqlite3.connect(uri, uri=True, timeout=5), True

    def operate(self, request, product_ids, baseline=None):
        if not isinstance(request, dict) or request.get("action") not in ("status", "upsert", "delete"):
            raise ValueError("Некорректное действие")
        action = request["action"]
        expected = {"status": {"action"}, "upsert": {"action", "entry", "revision"},
                    "delete": {"action", "id", "revision"}}[action]
        if set(request) != expected:
            raise ValueError("Некорректные поля")
        ids = tuple(product_ids)
        initial = baseline.document() if baseline is not None else {"version": 1, "entries": []}
        with self.lock:
            connection, close = self._connection(action != "status")
            try:
                document = initial
                if connection is not None:
                    if action != "status":
                        connection.execute("BEGIN IMMEDIATE")
                        connection.execute("CREATE TABLE IF NOT EXISTS draft (id INTEGER PRIMARY KEY, document TEXT NOT NULL)")
                    tables = {r[0] for r in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
                    if tables - {"draft"}:
                        raise ValueError("Неизвестная схема черновика")
                    row = connection.execute("SELECT document FROM draft WHERE id=1").fetchone() if "draft" in tables else None
                    if row:
                        if len(row[0].encode("utf-8")) > 1024 * 1024:
                            raise ValueError("Черновик слишком велик")
                        document = json.loads(row[0])
                BuyerKnowledge(document, ids)
                revision = sha256(_encode(document).encode("utf-8")).hexdigest()
                if action != "status":
                    if request["revision"] != revision:
                        raise FaqConflict("Черновик изменился")
                    entries = list(document["entries"])
                    if action == "upsert":
                        entry = request["entry"]
                        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
                            raise ValueError("Некорректная запись")
                        entries = [item for item in entries if item["id"] != entry["id"]] + [entry]
                    else:
                        if not isinstance(request["id"], str) or not any(item["id"] == request["id"] for item in entries):
                            raise ValueError("Запись не найдена")
                        entries = [item for item in entries if item["id"] != request["id"]]
                    document = {"version": 1, "entries": entries}
                    BuyerKnowledge(document, ids)
                    encoded = _encode(document)
                    if len(encoded.encode("utf-8")) > 1024 * 1024:
                        raise ValueError("Черновик слишком велик")
                    connection.execute("INSERT OR REPLACE INTO draft VALUES (1, ?)", (encoded,))
                    connection.commit()
                    revision = sha256(encoded.encode("utf-8")).hexdigest()
                return {"document": document, "revision": revision}
            except Exception:
                if connection is not None:
                    connection.rollback()
                raise
            finally:
                if close:
                    connection.close()
