"""Explicit, backup-first migration for the configured Telegram administrator."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from asset_release_transactions import (
    AssetReleaseTransactionError,
    AssetReleaseTransactionJournal,
)
from offline_recovery import OfflineRecoveryError, diagnose_data_directory
from shared_storage_lock import InterProcessFileLock, SharedDataLockError
from steam_accounts import is_account_cache_name


_MIGRATION_VERSION = 1
_MIGRATION_FILES = (
    "asset_release_transactions.json",
    "asset_release_recovery_audit.json",
    "funpay_orders.json",
    ".funpay_orders.json.initialized",
    "vouchers.json",
    ".vouchers.json.initialized",
    "inventory_cache.json",
)
_WAL_TARGETS = {"funpay_orders.json", "inventory_cache.json", "vouchers.json"}


class AdminMigrationError(RuntimeError):
    """Raised when administrator migration cannot be proven safe."""


def _positive_id(value: object) -> int:
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]*", value):
        raise AdminMigrationError(
            "TG_ADMIN_ID должен содержать положительный Telegram user ID."
        )
    return int(value)


def _atomic_backup_file(path: Path, payload: bytes) -> None:
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _create_backup(
    data_dir: Path,
    backup_root: Path,
    *,
    timestamp: int,
    operation_id: str,
) -> Path:
    backup_root.mkdir(parents=True, exist_ok=True)
    backup_dir = backup_root / f"admin-migration-{timestamp}-{operation_id}"
    backup_dir.mkdir()
    files = []
    cache_names = sorted(
        path.name for path in data_dir.iterdir()
        if is_account_cache_name(path.name) or path.name == "steam_accounts.json"
    )
    for name in (*_MIGRATION_FILES, *cache_names):
        source = data_dir / name
        if source.is_symlink():
            raise AdminMigrationError(
                f"Backup отклонён: runtime-файл {name} является ссылкой."
            )
        try:
            payload = source.read_bytes()
        except FileNotFoundError:
            files.append({"name": name, "present": False})
            continue
        destination = backup_dir / name
        _atomic_backup_file(destination, payload)
        try:
            copied = destination.read_bytes()
        except OSError as exc:
            raise AdminMigrationError(
                f"Backup не прошёл проверку чтения файла {name}."
            ) from exc
        if copied != payload:
            raise AdminMigrationError(
                f"Backup не совпадает с исходным файлом {name}."
            )
        files.append(
            {
                "name": name,
                "present": True,
                "size_bytes": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
        )
    manifest = {
        "format_version": 1,
        "purpose": "telegram-admin-migration",
        "created_at": timestamp,
        "operation_id": operation_id,
        "files": files,
    }
    manifest_payload = json.dumps(
        manifest, ensure_ascii=False, indent=2, sort_keys=True
    ).encode("utf-8")
    manifest_path = backup_dir / "manifest.json"
    with manifest_path.open("xb") as handle:
        handle.write(manifest_payload)
        handle.flush()
        os.fsync(handle.fileno())
    if manifest_path.read_bytes() != manifest_payload:
        raise AdminMigrationError("Manifest резервной копии не прошёл проверку.")
    return backup_dir


def _validate_voucher_database(database: object) -> dict[str, Any]:
    if not isinstance(database, dict):
        raise AdminMigrationError("Основная база имеет некорректную структуру.")
    admin_id = database.get("admin_id")
    if (
        not isinstance(admin_id, int)
        or isinstance(admin_id, bool)
        or admin_id <= 0
    ):
        raise AdminMigrationError(
            "Сохранённый admin_id отсутствует или некорректен; требуется ручная проверка."
        )
    vouchers = database.get("vouchers")
    if not isinstance(vouchers, dict) or any(
        not isinstance(record, dict) for record in vouchers.values()
    ):
        raise AdminMigrationError(
            "База voucher-резервов повреждена; изменение запрещено."
        )
    version = database.get("admin_id_migration_version")
    migrated_at = database.get("admin_id_migrated_at")
    if version is not None or migrated_at is not None:
        if (
            version != _MIGRATION_VERSION
            or not isinstance(migrated_at, int)
            or isinstance(migrated_at, bool)
            or migrated_at <= 0
        ):
            raise AdminMigrationError(
                "Маркер миграции администратора повреждён или неизвестен."
            )
    return database


def migrate_admin(
    data_dir: str | os.PathLike[str],
    backup_root: str | os.PathLike[str] | None,
    configured_admin_id: str | None,
    *,
    timestamp: int | None = None,
) -> dict[str, object]:
    """Backup and WAL-record an explicit, matching legacy administrator.

    The operation never assigns or changes ``admin_id``. A missing, invalid, or
    mismatched owner requires manual resolution rather than an inferred identity.
    """
    if backup_root is None:
        raise AdminMigrationError("Для миграции обязательна резервная копия.")
    configured_id = _positive_id(configured_admin_id)
    runtime_path = Path(data_dir).expanduser()
    if runtime_path.is_symlink():
        raise AdminMigrationError("Runtime-каталог не должен быть символической ссылкой.")
    root = runtime_path.resolve()
    if not root.is_dir():
        raise AdminMigrationError("Runtime-каталог отсутствует или недоступен.")
    backup_path = Path(backup_root).expanduser()
    if backup_path.is_symlink():
        raise AdminMigrationError("Каталог backup не должен быть символической ссылкой.")
    resolved_backup = backup_path.resolve()
    if resolved_backup == root or root in resolved_backup.parents:
        raise AdminMigrationError(
            "Каталог backup должен находиться отдельно от runtime-каталога."
        )

    lock_path = root / ".steam-cart-bot.lock"
    if lock_path.is_symlink() or (lock_path.exists() and not lock_path.is_file()):
        raise AdminMigrationError(
            "Runtime lock-файл является ссылкой или не является обычным файлом."
        )
    lock = InterProcessFileLock(lock_path, timeout=5)
    try:
        with lock:
            voucher_path = root / "vouchers.json"
            if voucher_path.is_symlink():
                raise AdminMigrationError(
                    "Основная база является ссылкой; миграция запрещена."
                )
            try:
                with voucher_path.open("r", encoding="utf-8") as handle:
                    database = _validate_voucher_database(json.load(handle))
            except FileNotFoundError as exc:
                raise AdminMigrationError(
                    "Основная база отсутствует; восстановите её вручную из проверенной копии."
                ) from exc
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                raise AdminMigrationError(
                    "Основная база повреждена или недоступна; сохраните оригинал."
                ) from exc

            if database["admin_id"] != configured_id:
                raise AdminMigrationError(
                    "TG_ADMIN_ID не совпадает с сохранённым admin_id; "
                    "автоматическая смена владельца запрещена."
                )

            if database.get("admin_id_migration_version") == _MIGRATION_VERSION:
                return {
                    "status": "already_migrated",
                    "backup_directory": None,
                    "changed": False,
                }

            wal = AssetReleaseTransactionJournal(
                root, allowed_targets=_WAL_TARGETS, lock=lock, allow_account_caches=True
            )
            try:
                diagnosis = diagnose_data_directory(root, lock=lock)
            except (OfflineRecoveryError, AssetReleaseTransactionError, OSError) as exc:
                raise AdminMigrationError(
                    "Хранилище не прошло безопасную диагностику; "
                    "миграция запрещена до ручной проверки."
                ) from exc
            if (
                diagnosis["wal"]["status"] not in {"idle", "completed"}
                or diagnosis["summary"]["highest_risk"] not in {"NONE", "LOW"}
            ):
                raise AdminMigrationError(
                    "Хранилище или WAL имеет незавершённое, повреждённое либо "
                    "неоднозначное состояние; требуется ручное восстановление."
                )

            operation_id = uuid.uuid4().hex
            event_time = int(time.time()) if timestamp is None else timestamp
            if (
                not isinstance(event_time, int)
                or isinstance(event_time, bool)
                or event_time <= 0
            ):
                raise AdminMigrationError("Временная метка миграции некорректна.")
            backup_dir = _create_backup(
                root,
                resolved_backup,
                timestamp=event_time,
                operation_id=operation_id,
            )

            updated = dict(database)
            updated["admin_id_migration_version"] = _MIGRATION_VERSION
            updated["admin_id_migrated_at"] = event_time
            try:
                wal.commit(operation_id, {"vouchers.json": updated})
            except AssetReleaseTransactionError as exc:
                raise AdminMigrationError(
                    "WAL не подтвердил миграцию. Backup сохранён; "
                    "не повторяйте операцию до проверки WAL."
                ) from exc

            return {
                "status": "migrated",
                "backup_directory": str(backup_dir),
                "changed": True,
            }
    except SharedDataLockError as exc:
        raise AdminMigrationError(
            "Не удалось получить общую блокировку runtime; миграция не выполнена."
        ) from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Explicitly verify and migrate the saved Telegram owner. "
            "A matching TG_ADMIN_ID and a successful backup are required."
        )
    )
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--backup-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        result = migrate_admin(
            args.data_dir,
            args.backup_dir,
            os.environ.get("TG_ADMIN_ID"),
        )
    except (AdminMigrationError, OSError) as exc:
        print(
            json.dumps(
                {
                    "status": "FAIL",
                    "problem": str(exc),
                    "manual_intervention": True,
                    "automatic_admin_change": False,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
