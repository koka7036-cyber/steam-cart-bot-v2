"""Настройки подписанного WebAssembly-модуля в проектном хранилище."""
from __future__ import annotations

from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
import json
import re
import sqlite3
import time

from plugin_registry import проверить_настройки
from services.plugin_staging import _plain

_MAX_BYTES = 4096
_MAX_AUDIT = 1000


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повторный ключ настроек")
        result[key] = value
    return result


def _encoded(values):
    raw = json.dumps(values, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)
    if len(raw.encode("utf-8")) > _MAX_BYTES:
        raise ValueError("Настройки слишком велики")
    return raw


def _revision(name, version, checksum, revision, values):
    raw = json.dumps([name, version, checksum, revision, values], ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(raw.encode()).hexdigest()


def _path(staging):
    path = staging._path().parent / "plugin-settings.sqlite3"
    if path.exists() or path.is_symlink():
        _plain(path)
        if not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("Недопустимый файл настроек")
    return path


def _schema(db, create=False):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    objects = set(db.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))
    if version == 0 and not objects and create:
        db.execute("CREATE TABLE settings(name TEXT NOT NULL,version TEXT NOT NULL,checksum TEXT NOT NULL,"
                   "revision INTEGER NOT NULL,values_json TEXT NOT NULL,updated_at REAL NOT NULL,"
                   "PRIMARY KEY(name,version,checksum))")
        db.execute("CREATE TABLE audit(id INTEGER PRIMARY KEY,name TEXT NOT NULL,version TEXT NOT NULL,"
                   "checksum TEXT NOT NULL,revision INTEGER NOT NULL,created_at REAL NOT NULL)")
        db.execute("PRAGMA user_version=1")
    elif version != 1 or objects != {("table", "settings"), ("table", "audit")}:
        raise ValueError("Неподдерживаемая схема настроек")


def _current(db, manifest, checksum):
    row = db.execute("SELECT revision,values_json FROM settings WHERE name=? AND version=? AND checksum=?",
                     (manifest.название, manifest.версия, checksum)).fetchone()
    if row is None:
        return 0, проверить_настройки(manifest, {})
    revision, raw = row
    if type(revision) is not int or revision < 1 or not isinstance(raw, str) or len(raw) > _MAX_BYTES:
        raise ValueError("Повреждены сохранённые настройки")
    try:
        values = json.loads(raw, object_pairs_hook=_unique)
        normalized = проверить_настройки(manifest, values)
        if _encoded(normalized) != raw:
            raise ValueError()
    except (ValueError, TypeError, RecursionError):
        raise ValueError("Повреждены сохранённые настройки") from None
    return revision, normalized


def _identity(staging, name, version, expected_package=None):
    package, _, manifest = staging._verified_package(name, version, include_manifest=True)
    checksum = sha256(package).hexdigest()
    if expected_package is not None and checksum != sha256(expected_package).hexdigest():
        raise ValueError("Пакет расширения изменился")
    return manifest, checksum


def configured_event(staging, name, version, package, event):
    """Добавить только объявленные подписанным манифестом параметры."""
    settings = read_settings(staging, name, version, expected_package=package)
    if settings["поля"]:
        event = dict(event, settings=settings["значения"])
    raw = json.dumps(event, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(raw) > 8192:
        raise ValueError("Событие расширения превышает лимит")
    return raw


def read_settings(staging, name, version, *, expected_package=None):
    manifest, checksum = _identity(staging, name, version, expected_package)
    path = _path(staging)
    revision, values = 0, проверить_настройки(manifest, {})
    if path.exists():
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            db.execute("PRAGMA query_only=ON")
            _schema(db)
            revision, values = _current(db, manifest, checksum)
    return {"поля": [asdict(field) for field in manifest.настройки], "значения": values,
            "версия": _revision(name, version, checksum, revision, values)}


def save_settings(staging, name, version, values, revision):
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{64}", revision, re.ASCII):
        raise ValueError("Некорректная версия настроек")
    manifest, checksum = _identity(staging, name, version)
    if not manifest.настройки:
        raise ValueError("Расширение не объявило настройки")
    normalized = проверить_настройки(manifest, values)
    encoded = _encoded(normalized)
    path = _path(staging)
    with closing(sqlite3.connect(path, timeout=5)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
            _schema(db, create=True)
            seq, current = _current(db, manifest, checksum)
            if revision != _revision(name, version, checksum, seq, current):
                raise ValueError("Настройки изменились. Загрузите их заново.")
            if seq == 0 and db.execute("SELECT count(*) FROM settings").fetchone()[0] >= 1000:
                raise ValueError("Достигнут предел записей настроек")
            now = time.time()
            seq += 1
            db.execute("INSERT OR REPLACE INTO settings VALUES(?,?,?,?,?,?)",
                       (name, version, checksum, seq, encoded, now))
            db.execute("INSERT INTO audit(name,version,checksum,revision,created_at) VALUES(?,?,?,?,?)",
                       (name, version, checksum, seq, now))
            db.execute("DELETE FROM audit WHERE id NOT IN (SELECT id FROM audit ORDER BY id DESC LIMIT ?)", (_MAX_AUDIT,))
            db.commit()
        except Exception:
            db.rollback()
            raise
    return {"поля": [asdict(field) for field in manifest.настройки], "значения": normalized,
            "версия": _revision(name, version, checksum, seq, normalized)}
