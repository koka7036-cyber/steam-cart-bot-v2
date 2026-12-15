"""Локальный журнал проверенных планов лотов без публикации на площадках."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import stat


def _plain(path: Path, directory: bool = False) -> None:
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
            or not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))):
        raise ValueError("Недопустимый путь журнала")


def _path(project: Path, create: bool) -> Path:
    root = project.resolve(strict=True)
    if not (root / "listing_snapshots.py").is_file():
        raise ValueError("Каталог проекта не подтверждён")
    folder = root / "var"
    if create:
        folder.mkdir(exist_ok=True)
    _plain(folder, directory=True)
    path = folder / "listing-draft-journal.sqlite3"
    if path.exists() or path.is_symlink():
        _plain(path)
    return path


def _payload(preview: dict) -> str:
    rows = preview.get("rows")
    if (preview.get("dry_run") is not True or not isinstance(rows, list) or not 1 <= len(rows) <= 100
            or any(not isinstance(row, dict) or row.get("ready") is not True for row in rows)):
        raise ValueError("Сохранить можно только проверенный локальный пакет")
    encoded = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > 2 * 1024 * 1024:
        raise ValueError("Пакет превышает допустимый размер")
    if sha256(encoded.encode("utf-8")).hexdigest() != preview.get("revision"):
        raise ValueError("Версия пакета не совпадает")
    return encoded


def _changes(previous: list[dict], current: list[dict]) -> list[dict]:
    def index(rows):
        return {(row["platform"], row["product_id"]): row for row in rows}

    before, after = index(previous), index(current)
    result = []
    for platform, product in sorted(before.keys() | after.keys()):
        key = (platform, product)
        if key not in before or key not in after:
            result.append({"platform": platform, "product_id": product,
                           "action": "добавлен" if key in after else "удалён", "fields": []})
        else:
            fields = sorted(field for field in before[key].keys() | after[key].keys()
                            if before[key].get(field) != after[key].get(field))
            if fields:
                result.append({"platform": platform, "product_id": product, "action": "изменён", "fields": fields})
    return result


def save_listing_draft(project: Path, preview: dict, expected_revision: str) -> dict:
    payload = _payload(preview)
    if expected_revision != preview["revision"]:
        raise ValueError("Предпросмотр устарел. Проверьте пакет заново.")
    path = _path(project, create=True)
    with closing(sqlite3.connect(path, timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        if version == 0 and not tables:
            db.execute("CREATE TABLE drafts (id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, "
                       "revision TEXT NOT NULL, payload TEXT NOT NULL)")
            db.execute("PRAGMA user_version=1")
        elif version != 1 or tables != [("drafts",)]:
            raise ValueError("Версия журнала не поддерживается")
        last = db.execute("SELECT id,created_at,revision FROM drafts ORDER BY id DESC LIMIT 1").fetchone()
        if last and last[2] == expected_revision:
            return {"id": last[0], "created_at": last[1], "revision": last[2], "created": False}
        if db.execute("SELECT count(*) FROM drafts").fetchone()[0] >= 1000:
            raise ValueError("Журнал заполнен")
        created_at = datetime.now(timezone.utc).isoformat()
        cursor = db.execute("INSERT INTO drafts(created_at,revision,payload) VALUES (?,?,?)",
                            (created_at, expected_revision, payload))
        return {"id": cursor.lastrowid, "created_at": created_at, "revision": expected_revision, "created": True}


def read_listing_drafts(project: Path, identity: int | None = None) -> list[dict]:
    if identity is not None and (type(identity) is not int or not 1 <= identity <= 1000):
        raise ValueError("Некорректный номер записи")
    try:
        path = _path(project, create=False)
    except FileNotFoundError:
        return []
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        if db.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("Версия журнала не поддерживается")
        if identity is None:
            records = db.execute("SELECT id,created_at,revision FROM drafts ORDER BY id DESC LIMIT 50").fetchall()
            return [{"id": i, "created_at": t, "revision": r} for i, t, r in records]
        record = db.execute("SELECT id,created_at,revision,payload FROM drafts WHERE id=?", (identity,)).fetchone()
        if record is None:
            return []
        rows = json.loads(record[3])
        _payload({"dry_run": True, "rows": rows, "revision": record[2]})
        previous = db.execute("SELECT revision,payload FROM drafts WHERE id < ? ORDER BY id DESC LIMIT 1", (identity,)).fetchone()
        old_rows = []
        if previous:
            old_rows = json.loads(previous[1])
            _payload({"dry_run": True, "rows": old_rows, "revision": previous[0]})
        return [{"id": record[0], "created_at": record[1], "revision": record[2],
                 "rows": rows, "changes": _changes(old_rows, rows)}]
