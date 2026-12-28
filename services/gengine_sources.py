"""Подключение закреплённых снимков G-Engine к сравнению поставщиков."""
from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import threading

from services.gengine_catalog_preview import decode_gengine_snapshot
from services.gengine_catalog_reader import _currency
from services.gengine_snapshot_library import validate_snapshot_name
from services.listing_storage import listing_storage_path


class GEngineSourceConflict(ValueError):
    """Настройки или снимок изменились после просмотра."""


def snapshot_revision(raw):
    return sha256(raw.encode("utf-8")).hexdigest()


def source_name(name):
    return "G-Engine · " + validate_snapshot_name(name)


class GEngineSources:
    """Закрепляет валюту и хеш снимка. Не изменяет исходные файлы или склад."""

    filename = "gengine-sources.sqlite3"
    source_name = staticmethod(source_name)

    def __init__(self, library, project=None):
        self.library = library
        self.project = Path(project) if project is not None else None
        self.memory = []
        self.lock = threading.Lock()

    def _connect(self, write):
        if self.project is None:
            return None
        try:
            path = listing_storage_path(self.project, self.filename, create=write)
        except FileNotFoundError:
            if not write:
                return None
            raise
        if not write and not path.exists():
            return None
        return sqlite3.connect(path.as_uri() + ("?mode=rwc" if write else "?mode=ro"), uri=True, timeout=5)

    def _read(self, db):
        if db is None:
            return list(self.memory) if self.project is None else []
        tables = {r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        if tables - {"sources"}:
            raise ValueError("Неизвестная схема источников G-Engine")
        row = db.execute("SELECT document FROM sources WHERE id=1").fetchone() if tables else None
        if row is None:
            return []
        if not isinstance(row[0], str) or len(row[0]) > 16384:
            raise ValueError("Некорректное хранилище источников")
        rows = json.loads(row[0])
        if not isinstance(rows, list) or len(rows) > 20:
            raise ValueError("Некорректные источники G-Engine")
        seen = set()
        for item in rows:
            if not isinstance(item, dict) or set(item) != {"name", "currency", "snapshot_revision"}:
                raise ValueError("Некорректный источник G-Engine")
            name = validate_snapshot_name(item["name"])
            _currency(item["currency"])
            digest = item["snapshot_revision"]
            if (name in seen or not isinstance(digest, str) or len(digest) != 64
                    or any(c not in "0123456789abcdef" for c in digest)):
                raise ValueError("Некорректная версия источника")
            seen.add(name)
        return sorted(rows, key=lambda item: item["name"])

    @staticmethod
    def _revision(rows):
        return snapshot_revision(json.dumps(rows, sort_keys=True, ensure_ascii=False, separators=(",", ":")))

    def status(self):
        with self.lock:
            db = self._connect(False)
            try:
                rows = self._read(db)
            finally:
                if db is not None:
                    db.close()
        return {"entries": rows, "revision": self._revision(rows)}

    def names(self):
        return [self.source_name(row["name"]) for row in self.status()["entries"]]

    def _offers(self, name, currency, digest):
        raw = self.library.read(name)
        if snapshot_revision(raw) != digest:
            raise GEngineSourceConflict("Снимок изменился. Подключите его заново")
        return decode_gengine_snapshot(raw, currency)

    def read(self, source):
        rows = [r for r in self.status()["entries"] if self.source_name(r["name"]) == source]
        if len(rows) != 1:
            raise ValueError("Источник G-Engine не подключён")
        row = rows[0]
        offers = self._offers(row["name"], row["currency"], row["snapshot_revision"])
        return tuple(replace(offer.как_товар_поставщика(), поставщик=source) for offer in offers
                     if offer.цена is not None and not offer.требуется_активация)

    def _validate_registration(self, name, currency, digest):
        _currency(currency)
        offers = self._offers(name, currency, digest)
        if not any(o.цена is not None and not o.требуется_активация for o in offers):
            raise ValueError("В снимке нет предложений для сравнения")

    def change(self, action, name, revision, *, currency=None, digest=None, confirm=False):
        if confirm is not True or action not in ("register", "remove"):
            raise ValueError("Требуется подтверждение изменения источника")
        validate_snapshot_name(name)
        if action == "register":
            self._validate_registration(name, currency, digest)
        with self.lock:
            db = self._connect(True)
            try:
                if db is not None:
                    db.execute("CREATE TABLE IF NOT EXISTS sources (id INTEGER PRIMARY KEY, document TEXT NOT NULL)")
                    db.commit()
                    db.execute("BEGIN IMMEDIATE")
                rows = self._read(db)
                if revision != self._revision(rows):
                    raise GEngineSourceConflict("Настройки источников изменились. Обновите список")
                rows = [r for r in rows if r["name"] != name]
                if action == "register":
                    rows.append({"name": name, "currency": currency, "snapshot_revision": digest})
                if len(rows) > 20:
                    raise ValueError("Слишком много источников G-Engine")
                rows.sort(key=lambda item: item["name"])
                if db is None:
                    self.memory = rows
                else:
                    db.execute("INSERT OR REPLACE INTO sources VALUES (1, ?)",
                               (json.dumps(rows, ensure_ascii=False, separators=(",", ":")),))
                    db.commit()
            except Exception:
                if db is not None:
                    db.rollback()
                raise
            finally:
                if db is not None:
                    db.close()
        return {"entries": rows, "revision": self._revision(rows)}
