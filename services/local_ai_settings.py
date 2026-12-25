"""Настройка локальной модели панели без сетевых запросов и секретов."""
from contextlib import closing
from pathlib import Path
import re
import secrets
import sqlite3

from local_ai import LocalOllamaProvider
from services.listing_storage import _plain

_EMPTY_REVISION = "0" * 64
_REVISION = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)


def _validate_model(model):
    if model is not None:
        LocalOllamaProvider(model)
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*(?::[A-Za-z0-9][A-Za-z0-9._-]*)?", model) is None:
            raise ValueError("Укажите имя локальной модели без адреса сервера")


class LocalAISettingsConflict(ValueError):
    """Настройка изменилась после чтения."""


class LocalAISettings:
    def __init__(self, project: Path):
        self.root = Path(project).resolve(strict=True)
        if not (self.root / "bot.py").is_file():
            raise ValueError("Каталог проекта не подтверждён")

    def _path(self, *, create=False):
        folder = self.root / "var"
        if create:
            folder.mkdir(exist_ok=True)
        if folder.exists() or folder.is_symlink():
            _plain(folder, directory=True)
        path = folder / "local-ai-settings.sqlite3"
        for candidate in (path, Path(str(path) + "-journal"), Path(str(path) + "-wal"), Path(str(path) + "-shm")):
            if candidate.exists() or candidate.is_symlink():
                _plain(candidate)
                if candidate.stat().st_nlink != 1:
                    raise ValueError("Недопустимый файл настроек")
        return path

    @staticmethod
    def _schema(db, *, create=False):
        db.execute("PRAGMA trusted_schema=OFF")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        objects = set(db.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))
        if version == 0 and not objects and create:
            db.execute("CREATE TABLE settings (id INTEGER PRIMARY KEY CHECK(id=1), "
                       "model TEXT, revision TEXT NOT NULL)")
            db.execute("PRAGMA user_version=1")
        elif version != 1 or objects != {("table", "settings")}:
            raise ValueError("Версия настроек локального AI не поддерживается")
        columns = [row[1] for row in db.execute("PRAGMA table_info(settings)")]
        if columns != ["id", "model", "revision"]:
            raise ValueError("Схема настроек локального AI повреждена")

    @staticmethod
    def _current(db):
        rows = db.execute("SELECT id,model,revision FROM settings").fetchall()
        if not rows:
            return {"model": None, "revision": _EMPTY_REVISION}
        if len(rows) != 1:
            raise ValueError("Настройки локального AI повреждены")
        identity, model, revision = rows[0]
        if identity != 1 or not isinstance(revision, str) or not _REVISION.fullmatch(revision):
            raise ValueError("Настройки локального AI повреждены")
        _validate_model(model)
        return {"model": model, "revision": revision}

    def read(self):
        path = self._path()
        if not path.exists():
            return {"model": None, "revision": _EMPTY_REVISION}
        try:
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("BEGIN")
                self._schema(db)
                return self._current(db)
        except sqlite3.Error:
            raise ValueError("Настройки локального AI недоступны") from None

    def save(self, model: str | None, revision: str):
        _validate_model(model)
        if not isinstance(revision, str) or not _REVISION.fullmatch(revision):
            raise ValueError("Некорректная версия настроек")
        if not self._path().exists() and revision != _EMPTY_REVISION:
            raise LocalAISettingsConflict("Настройки изменились. Загрузите их заново.")
        path = self._path(create=True)
        try:
            with closing(sqlite3.connect(path, timeout=5)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                self._schema(db, create=True)
                if self._current(db)["revision"] != revision:
                    raise LocalAISettingsConflict("Настройки изменились. Загрузите их заново.")
                new_revision = secrets.token_hex(32)
                db.execute("INSERT INTO settings(id,model,revision) VALUES(1,?,?) "
                           "ON CONFLICT(id) DO UPDATE SET model=excluded.model,revision=excluded.revision",
                           (model, new_revision))
            return {"model": model, "revision": new_revision}
        except sqlite3.Error:
            raise ValueError("Не удалось сохранить настройки локального AI") from None

    def provider(self):
        model = self.read()["model"]
        return LocalOllamaProvider(model) if model is not None else None
