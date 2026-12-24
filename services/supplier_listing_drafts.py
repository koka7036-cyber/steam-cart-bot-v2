"""Журнал предварительных лотов поставщиков без права публикации."""
from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import threading

from services.listing_storage import listing_storage_path


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def draft_revision(snapshot):
    return sha256(_encoded(snapshot).encode("utf-8")).hexdigest()


def _payload(snapshot):
    if (not isinstance(snapshot, dict) or set(snapshot) != {"product_id", "product_revision", "options", "rows", "dry_run", "notice"}
            or snapshot["dry_run"] is not True or not isinstance(snapshot["rows"], list)
            or not 1 <= len(snapshot["rows"]) <= 2 or any(
                not isinstance(row, dict) or row.get("product_id") != snapshot["product_id"]
                or row.get("ready") is not False or row.get("binding") is not None
                for row in snapshot["rows"])):
        raise ValueError("Некорректный предварительный лот")
    payload = _encoded(snapshot)
    if len(payload.encode("utf-8")) > 65536:
        raise ValueError("Предварительный лот слишком велик")
    return payload


class SupplierListingDraftJournal:
    def __init__(self, project: Path | None):
        self.project = project
        self._lock = threading.RLock()
        self._memory = sqlite3.connect(":memory:", check_same_thread=False) if project is None else None

    @contextmanager
    def _connection(self, create=False):
        if self._memory is not None:
            with self._lock:
                yield self._memory
            return
        try:
            path = listing_storage_path(self.project, "supplier-listing-drafts.sqlite3", create=create)
        except FileNotFoundError:
            if create:
                raise
            yield None
            return
        if not create and not path.exists():
            yield None
            return
        with closing(sqlite3.connect(path if create else path.as_uri() + "?mode=ro", uri=not create, timeout=5)) as db:
            yield db

    @staticmethod
    def _schema(db, create=False):
        version = db.execute("PRAGMA user_version").fetchone()[0]
        tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        if version == 0 and not tables:
            if not create:
                return False
            db.execute("CREATE TABLE drafts (id INTEGER PRIMARY KEY, product_id TEXT NOT NULL, "
                       "created_at TEXT NOT NULL, revision TEXT NOT NULL UNIQUE, payload TEXT NOT NULL)")
            db.execute("PRAGMA user_version=1")
        elif version != 1 or tables != [("drafts",)]:
            raise ValueError("Версия журнала поставщиков не поддерживается")
        return True

    def save(self, snapshot, expected):
        if expected != draft_revision(snapshot):
            raise ValueError("Предпросмотр изменился")
        return self.save_many([snapshot])[0]

    def save_many(self, snapshots):
        if not isinstance(snapshots, list) or not 1 <= len(snapshots) <= 50:
            raise ValueError("Некорректный пакет предварительных лотов")
        prepared = [(_payload(s), draft_revision(s), s["product_id"]) for s in snapshots]
        if len({r for _, r, _ in prepared}) != len(prepared):
            raise ValueError("Повторный предварительный лот")
        results = []
        with self._connection(create=True) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self._schema(db, create=True)
            for payload, revision, product_id in prepared:
                existing = db.execute("SELECT id,created_at,payload FROM drafts WHERE revision=?", (revision,)).fetchone()
                if existing:
                    if existing[2] != payload:
                        raise ValueError("Повреждённая запись журнала")
                    results.append({"id": existing[0], "created_at": existing[1], "revision": revision, "created": False})
                    continue
                if db.execute("SELECT count(*) FROM drafts").fetchone()[0] >= 1000:
                    raise ValueError("Журнал заполнен")
                created = datetime.now(timezone.utc).isoformat()
                cursor = db.execute("INSERT INTO drafts(product_id,created_at,revision,payload) VALUES (?,?,?,?)",
                                    (product_id, created, revision, payload))
                results.append({"id": cursor.lastrowid, "created_at": created, "revision": revision, "created": True})
        return results

    def list(self, product_id):
        from services.supplier_catalog_staging import _field
        product_id = _field(product_id, 128)
        with self._connection() as db:
            if db is None or not self._schema(db):
                return []
            rows = db.execute("SELECT id,created_at,revision,payload FROM drafts WHERE product_id=? "
                              "ORDER BY id DESC LIMIT 20", (product_id,)).fetchall()
        result = []
        for identity, created, revision, payload in rows:
            if len(payload) > 65536:
                raise ValueError("Повреждённая запись журнала")
            snapshot = json.loads(payload)
            _payload(snapshot)
            if snapshot["product_id"] != product_id or draft_revision(snapshot) != revision:
                raise ValueError("Повреждённая запись журнала")
            result.append({"id": identity, "created_at": created, "revision": revision, "snapshot": snapshot})
        return result
