"""Явный список доверенных ключей издателей подготовленных плагинов."""
from __future__ import annotations

from contextlib import closing, contextmanager
from hashlib import sha256
import math
from pathlib import Path
import re
import sqlite3
import time

from log_redaction import redact_text


_FINGERPRINT = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_MAX_AUDIT = 1000
_PLUGIN_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z", re.ASCII)
_PLUGIN_VERSION = re.compile(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}\Z", re.ASCII)


def _plain(path: Path) -> None:
    info = path.lstat()
    if path.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError("Ссылки в хранилище доверенных издателей запрещены")


class PluginPublisherTrustStore:
    """Хранит открытые ключи, подтверждённые локальным оператором.

    Запись ключа требует отдельного явного подтверждения. Подпись пакета
    сама по себе не добавляет издателя в список доверенных.
    """

    def __init__(self, project: Path, *, clock=time.time):
        self.root = Path(project).resolve(strict=True)
        if not (self.root / "plugin_manager.py").is_file():
            raise ValueError("Каталог проекта не подтверждён")
        if not callable(clock):
            raise ValueError("Некорректные часы")
        self._clock = clock

    def _path(self, *, create=False) -> Path:
        path = self.root
        for component in ("var", "plugin-staging"):
            path = path / component
            if create:
                path.mkdir(exist_ok=True)
            if path.exists() or path.is_symlink():
                _plain(path)
                if not path.is_dir():
                    raise ValueError("Некорректный каталог доверенных издателей")
        path = path / "trusted-publishers.sqlite3"
        if path.exists() or path.is_symlink():
            _plain(path)
            if not path.is_file():
                raise ValueError("Некорректное хранилище доверенных издателей")
        return path

    @staticmethod
    def fingerprint(public_key: bytes) -> str:
        if not isinstance(public_key, bytes) or len(public_key) != 32:
            raise ValueError("Открытый ключ Ed25519 должен содержать 32 байта")
        return sha256(public_key).hexdigest()

    @staticmethod
    def _operator(actor_id: int) -> None:
        if isinstance(actor_id, bool) or not isinstance(actor_id, int) or actor_id <= 0:
            raise ValueError("Требуется подтверждённый оператор")

    @staticmethod
    def _text(value: str, field: str, max_length: int) -> str:
        if (not isinstance(value, str) or not value.strip() or len(value) > max_length
                or any(ord(char) < 32 or ord(char) == 127 for char in value)):
            raise ValueError(f"Некорректное поле: {field}")
        return value.strip()

    def _connect(self, *, create=False) -> sqlite3.Connection:
        path = self._path(create=create)
        if not create and not path.is_file():
            raise FileNotFoundError("Список доверенных издателей ещё не создан")
        db = sqlite3.connect(path, timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=5000")
        if create:
            version = int(db.execute("PRAGMA user_version").fetchone()[0])
            objects = {tuple(row) for row in db.execute(
                "SELECT type,name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"
            )}
            if version == 0:
                if objects:
                    db.close()
                    raise ValueError("Неподдерживаемая пустая база доверенных издателей")
                db.executescript(
                    """
                    BEGIN IMMEDIATE;
                    CREATE TABLE trusted_publishers (
                        fingerprint TEXT PRIMARY KEY CHECK(length(fingerprint)=64),
                        public_key BLOB NOT NULL CHECK(length(public_key)=32),
                        label TEXT NOT NULL CHECK(length(label) BETWEEN 1 AND 120),
                        source_evidence TEXT NOT NULL CHECK(length(source_evidence) BETWEEN 1 AND 1000),
                        actor_id INTEGER NOT NULL CHECK(actor_id > 0),
                        created_at REAL NOT NULL CHECK(created_at >= 0),
                        revoked_by INTEGER CHECK(revoked_by IS NULL OR revoked_by > 0),
                        revoked_at REAL CHECK(revoked_at IS NULL OR revoked_at >= 0),
                        CHECK((revoked_by IS NULL) = (revoked_at IS NULL))
                    );
                    CREATE TABLE publisher_audit (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        fingerprint TEXT NOT NULL CHECK(length(fingerprint)=64),
                        action TEXT NOT NULL CHECK(action IN ('доверие добавлено','доверие отозвано')),
                        actor_id INTEGER NOT NULL CHECK(actor_id > 0),
                        created_at REAL NOT NULL CHECK(created_at >= 0)
                    );
                    CREATE TABLE plugin_signatures (
                        plugin_name TEXT NOT NULL CHECK(length(plugin_name) BETWEEN 1 AND 64),
                        plugin_version TEXT NOT NULL CHECK(length(plugin_version) BETWEEN 5 AND 20),
                        fingerprint TEXT NOT NULL CHECK(length(fingerprint)=64),
                        manifest_sha256 TEXT NOT NULL CHECK(length(manifest_sha256)=64),
                        package_sha256 TEXT NOT NULL CHECK(length(package_sha256)=64),
                        signature BLOB NOT NULL CHECK(length(signature)=64),
                        created_at REAL NOT NULL CHECK(created_at >= 0),
                        PRIMARY KEY(plugin_name,plugin_version),
                        FOREIGN KEY(fingerprint) REFERENCES trusted_publishers(fingerprint)
                    );
                    PRAGMA user_version=2;
                    COMMIT;
                    """
                )
            elif version == 1:
                expected_v1 = {("table", "trusted_publishers"), ("table", "publisher_audit")}
                if objects != expected_v1:
                    db.close()
                    raise ValueError("Неподдерживаемая схема доверенных издателей")
                db.executescript(
                    """
                    BEGIN IMMEDIATE;
                    CREATE TABLE plugin_signatures (
                        plugin_name TEXT NOT NULL CHECK(length(plugin_name) BETWEEN 1 AND 64),
                        plugin_version TEXT NOT NULL CHECK(length(plugin_version) BETWEEN 5 AND 20),
                        fingerprint TEXT NOT NULL CHECK(length(fingerprint)=64),
                        manifest_sha256 TEXT NOT NULL CHECK(length(manifest_sha256)=64),
                        package_sha256 TEXT NOT NULL CHECK(length(package_sha256)=64),
                        signature BLOB NOT NULL CHECK(length(signature)=64),
                        created_at REAL NOT NULL CHECK(created_at >= 0),
                        PRIMARY KEY(plugin_name,plugin_version),
                        FOREIGN KEY(fingerprint) REFERENCES trusted_publishers(fingerprint)
                    );
                    PRAGMA user_version=2;
                    COMMIT;
                    """
                )
            elif version != 2:
                db.close()
                raise ValueError("Неподдерживаемая версия списка доверенных издателей")
            objects = {tuple(row) for row in db.execute(
                "SELECT type,name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"
            )}
            if objects != {("table", "trusted_publishers"), ("table", "publisher_audit"),
                           ("table", "plugin_signatures")}:
                db.close()
                raise ValueError("Некорректная схема списка доверенных издателей")
        else:
            version = int(db.execute("PRAGMA user_version").fetchone()[0])
            if version != 2:
                db.close()
                raise ValueError("Неподдерживаемая версия списка доверенных издателей")
            objects = {tuple(row) for row in db.execute(
                "SELECT type,name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"
            )}
            if objects != {("table", "trusted_publishers"), ("table", "publisher_audit"),
                           ("table", "plugin_signatures")}:
                db.close()
                raise ValueError("Некорректная схема списка доверенных издателей")
        return db

    def _record(self, db: sqlite3.Connection, fingerprint: str, action: str, actor_id: int) -> None:
        timestamp = float(self._clock())
        if not math.isfinite(timestamp) or timestamp < 0:
            raise ValueError("Некорректное время аудита")
        db.execute(
            "INSERT INTO publisher_audit(fingerprint,action,actor_id,created_at) VALUES(?,?,?,?)",
            (fingerprint, action, actor_id, timestamp),
        )
        db.execute(
            "DELETE FROM publisher_audit WHERE id < (SELECT id FROM publisher_audit "
            "ORDER BY id DESC LIMIT 1 OFFSET ?)", (_MAX_AUDIT - 1,),
        )

    @contextmanager
    def operation_guard(self):
        """Сериализует проверку доверия и смену состояния с отзывом ключа.

        SQLite удерживает write reservation до выхода из блока, поэтому отзыв
        из другого процесса не вклинится между проверкой подписи и изменением
        реестра модулей.
        """
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield
                db.execute("COMMIT")
            except Exception:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def add(self, public_key: bytes, *, label: str, source_evidence: str,
            actor_id: int, confirm: bool) -> dict:
        self._operator(actor_id)
        if confirm is not True:
            raise ValueError("Добавление издателя требует явного подтверждения")
        fingerprint = self.fingerprint(public_key)
        label = self._text(label, "название издателя", 120)
        source_evidence = self._text(redact_text(source_evidence), "сведения о проверке источника", 1000)
        with closing(self._connect(create=True)) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                existing = db.execute(
                    "SELECT revoked_at FROM trusted_publishers WHERE fingerprint=?", (fingerprint,),
                ).fetchone()
                if existing is not None:
                    raise ValueError("Этот ключ уже зарегистрирован; отозванный ключ повторно включить нельзя")
                if db.execute("SELECT count(*) FROM trusted_publishers").fetchone()[0] >= 500:
                    raise ValueError("Достигнут лимит в 500 издателей")
                timestamp = float(self._clock())
                if not math.isfinite(timestamp) or timestamp < 0:
                    raise ValueError("Некорректное время доверия")
                db.execute(
                    "INSERT INTO trusted_publishers(fingerprint,public_key,label,source_evidence,actor_id,created_at) "
                    "VALUES(?,?,?,?,?,?)",
                    (fingerprint, public_key, label, source_evidence, actor_id, timestamp),
                )
                self._record(db, fingerprint, "доверие добавлено", actor_id)
                db.execute("COMMIT")
            except Exception:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
        return {"отпечаток": fingerprint, "название": label, "источник_проверен": source_evidence}

    def revoke(self, fingerprint: str, *, actor_id: int, confirm: bool) -> None:
        self._operator(actor_id)
        if confirm is not True:
            raise ValueError("Отзыв ключа требует явного подтверждения")
        if not isinstance(fingerprint, str) or not _FINGERPRINT.fullmatch(fingerprint):
            raise ValueError("Некорректный отпечаток ключа")
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute(
                    "SELECT revoked_at FROM trusted_publishers WHERE fingerprint=?", (fingerprint,),
                ).fetchone()
                if row is None:
                    raise ValueError("Издатель не найден")
                if row["revoked_at"] is not None:
                    raise ValueError("Доверие к этому ключу уже отозвано")
                timestamp = float(self._clock())
                if not math.isfinite(timestamp) or timestamp < 0:
                    raise ValueError("Некорректное время аудита")
                db.execute(
                    "UPDATE trusted_publishers SET revoked_by=?,revoked_at=? WHERE fingerprint=?",
                    (actor_id, timestamp, fingerprint),
                )
                self._record(db, fingerprint, "доверие отозвано", actor_id)
                db.execute("COMMIT")
            except Exception:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def trusts(self, public_key: bytes) -> bool:
        fingerprint = self.fingerprint(public_key)
        path = self._path()
        if not path.is_file():
            return False
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] != 2:
                raise ValueError("Неподдерживаемая версия списка доверенных издателей")
            row = db.execute(
                "SELECT public_key FROM trusted_publishers WHERE fingerprint=? AND revoked_at IS NULL",
                (fingerprint,),
            ).fetchone()
        return row is not None and bytes(row[0]) == public_key

    def store_signature(self, name: str, version: str, manifest_message: bytes, package: bytes,
                        signature: bytes, public_key: bytes) -> None:
        """Сохранить проверенную подпись рядом с доверием, не раскрывая пакет."""
        from services.plugin_staging import verify_plugin_signature_message

        if not isinstance(name, str) or not _PLUGIN_NAME.fullmatch(name):
            raise ValueError("Некорректное имя модуля")
        if not isinstance(version, str) or not _PLUGIN_VERSION.fullmatch(version):
            raise ValueError("Некорректная версия модуля")
        fingerprint = self.fingerprint(public_key)
        if (not self.trusts(public_key) or not isinstance(package, bytes) or not package
                or not isinstance(manifest_message, bytes) or not isinstance(signature, bytes)
                or len(signature) != 64 or not verify_plugin_signature_message(manifest_message, signature, public_key)):
            raise ValueError("Подпись и доверие издателя должны быть подтверждены")
        manifest_hash = sha256(manifest_message).hexdigest()
        package_hash = sha256(package).hexdigest()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                key = db.execute(
                    "SELECT public_key,revoked_at FROM trusted_publishers WHERE fingerprint=?", (fingerprint,),
                ).fetchone()
                if key is None or key["revoked_at"] is not None or bytes(key["public_key"]) != public_key:
                    raise ValueError("Доверие к издателю отозвано")
                existing = db.execute(
                    "SELECT fingerprint,manifest_sha256,package_sha256,signature FROM plugin_signatures "
                    "WHERE plugin_name=? AND plugin_version=?", (name, version),
                ).fetchone()
                if existing is not None and (
                    existing["fingerprint"] != fingerprint or existing["manifest_sha256"] != manifest_hash
                    or existing["package_sha256"] != package_hash or bytes(existing["signature"]) != signature
                ):
                    raise ValueError("Для этой версии уже сохранено другое доказательство подписи")
                if existing is None and db.execute("SELECT count(*) FROM plugin_signatures").fetchone()[0] >= 50_000:
                    raise ValueError("Достигнут лимит доказательств подписи")
                timestamp = float(self._clock())
                if not math.isfinite(timestamp) or timestamp < 0:
                    raise ValueError("Некорректное время подписи")
                db.execute(
                    "INSERT OR IGNORE INTO plugin_signatures(plugin_name,plugin_version,fingerprint,manifest_sha256,"
                    "package_sha256,signature,created_at) VALUES(?,?,?,?,?,?,?)",
                    (name, version, fingerprint, manifest_hash, package_hash, signature, timestamp),
                )
                db.execute("COMMIT")
            except Exception:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def verify_plugin_signature(self, name: str, version: str, manifest_message: bytes,
                                package: bytes) -> bool:
        from services.plugin_staging import verify_plugin_signature_message

        if not isinstance(name, str) or not _PLUGIN_NAME.fullmatch(name):
            return False
        if not isinstance(version, str) or not _PLUGIN_VERSION.fullmatch(version):
            return False
        path = self._path()
        if not path.is_file():
            return False
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] != 2:
                raise ValueError("Неподдерживаемая версия списка доверенных издателей")
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT p.fingerprint,p.public_key,p.revoked_at,s.manifest_sha256,s.package_sha256,s.signature "
                "FROM plugin_signatures s JOIN trusted_publishers p ON p.fingerprint=s.fingerprint "
                "WHERE s.plugin_name=? AND s.plugin_version=?", (name, version),
            ).fetchone()
        return bool(
            row is not None and row["revoked_at"] is None and isinstance(package, bytes)
            and isinstance(manifest_message, bytes)
            and sha256(manifest_message).hexdigest() == row["manifest_sha256"]
            and sha256(package).hexdigest() == row["package_sha256"]
            and sha256(bytes(row["public_key"])).hexdigest() == row["fingerprint"]
            and verify_plugin_signature_message(manifest_message, bytes(row["signature"]), bytes(row["public_key"]))
        )

    def snapshot(self) -> list[dict]:
        path = self._path()
        if not path.is_file():
            return []
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            if db.execute("PRAGMA user_version").fetchone()[0] != 2:
                raise ValueError("Неподдерживаемая версия списка доверенных издателей")
            rows = db.execute(
                "SELECT fingerprint,label,source_evidence,actor_id,created_at,revoked_by,revoked_at "
                "FROM trusted_publishers ORDER BY created_at DESC,fingerprint LIMIT 500"
            ).fetchall()
        return [
            {"отпечаток": row["fingerprint"], "название": row["label"],
             "основание_проверки": row["source_evidence"], "оператор": row["actor_id"],
             "добавлен": row["created_at"], "отозван": row["revoked_at"] is not None}
            for row in rows
            if isinstance(row["fingerprint"], str) and _FINGERPRINT.fullmatch(row["fingerprint"])
            and isinstance(row["label"], str) and isinstance(row["source_evidence"], str)
        ]

    def audit(self, *, limit: int = 100) -> list[dict]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= _MAX_AUDIT:
            raise ValueError("Некорректный размер аудита")
        path = self._path()
        if not path.is_file():
            return []
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            if db.execute("PRAGMA user_version").fetchone()[0] != 2:
                raise ValueError("Неподдерживаемая версия списка доверенных издателей")
            rows = db.execute(
                "SELECT fingerprint,action,actor_id,created_at FROM publisher_audit ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows
                if isinstance(row["fingerprint"], str) and _FINGERPRINT.fullmatch(row["fingerprint"])
                and row["action"] in {"доверие добавлено", "доверие отозвано"}
                and type(row["actor_id"]) is int and row["actor_id"] > 0]
