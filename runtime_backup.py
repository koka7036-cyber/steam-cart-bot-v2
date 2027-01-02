"""Portable, authenticated, passphrase-encrypted backups of runtime data.

The CLI is deliberately offline/manual. Restore creates a new directory and
never overwrites an existing runtime directory.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager, ExitStack, nullcontext
from datetime import datetime, timezone
import errno
from getpass import GetPassWarning, getpass
import hashlib
import json
import lzma
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
from time import monotonic as _monotonic
import warnings
import zlib
from typing import Callable, ContextManager, Iterable
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from backup_verification import archive_signature, write_verification_record
from runtime.emergency_stop import STOP_CONTENT, STOP_MARKER
from runtime.process_guards import STORE_DATA_LOCK_NAME, STORE_SNAPSHOT_LOCK_NAME


_MAGIC = b"SCBKP\x00\x01"
_SALT_BYTES = 16
_NONCE_BYTES = 12
_KEY_BYTES = 32
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_MIN_PASSPHRASE_CHARS = 32
_MAX_PASSPHRASE_BYTES = 4096
_MAX_BACKUP_BYTES = 128 * 1024 * 1024
_RECOVERY_KEY_MAGIC = b"SCBKR\x00\x01"
_MAX_RECOVERY_KEY_BUNDLE_BYTES = 8192
_SQLITE_COPY_TIMEOUT_SECONDS = 30
_MAX_FILES = 10_000
_MAX_MANIFEST_BYTES = 4 * 1024 * 1024
_MANIFEST_NAME = "__steam_cart_bot_backup_manifest__.json"
_FUNPAY_LEDGER_ARCHIVE_NAME = re.compile(
    r"funpay_orders\.json\.backup_(?P<stamp>[0-9]{8}_[0-9]{6}_[0-9]{6})"
    r"(?:_(?:[1-9][0-9]{0,2}))?\.json\Z",
    re.IGNORECASE,
)
_STORE_DATA_FILES = (
    "funpay_orders.json",
    "playerok_orders.json",
    "vouchers.json",
    "trading_core.sqlite3",
    "plugin_manager.sqlite3",
)
_OPTIONAL_STORE_DATA_FILES = (
    STOP_MARKER,
    "bot_heartbeat.json",
    "catalog_audit.jsonl",
    "financial_records.json",
    "financial_expenses.json",
    "inventory_valuations.json",
    "funpay_config.json",
    "inventory_cache.json",
    "market_history.json",
    "plugins.json",
    "products.json",
    "purchase_candidates.json",
    "steam_account_selection.json",
    "steam_account_metadata.json",
    "steam_accounts.json",
    "steam_inventory_cooldown.json",
    "steam_product_map.json",
    "steam_set_rules.json",
    "buyer_faq.json",
    "listing_snapshots.json",
    "steam_session.json",
    "stock_alert_state.json",
    "stock_thresholds.json",
    "supplier_candidates.json",
    "supplier_health.json",
    "watchdog_restarts.json",
)
_OPTIONAL_STORE_DATABASE_FILES = ("plugin_manager.sqlite3",)
_STORE_JSON_FILES = {
    "financial_expenses.json": dict,
    "inventory_valuations.json": dict,
    "funpay_orders.json": dict,
    "playerok_orders.json": dict,
    "playerok_orders.pending-events.json": dict,
    "vouchers.json": dict,
    "funpay_config.json": dict,
    "inventory_cache.json": dict,
    "products.json": list,
}
_STORE_DATABASE_TABLES = {
    "trading_core.sqlite3": frozenset({
        "orders", "inventory_units", "reservations", "reservation_units", "audit_log",
    }),
    "plugin_manager.sqlite3": frozenset({"plugin_current", "plugin_versions", "plugin_audit"}),
}
_WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


class RuntimeBackupError(ValueError):
    """A backup is invalid, unsafe, or cannot be completed."""


def _passphrase_bytes(passphrase: str) -> bytes:
    if not isinstance(passphrase, str) or len(passphrase) < _MIN_PASSPHRASE_CHARS:
        raise RuntimeBackupError(
            f"backup passphrase must be at least {_MIN_PASSPHRASE_CHARS} characters"
        )
    encoded = passphrase.encode("utf-8")
    if len(encoded) > _MAX_PASSPHRASE_BYTES:
        raise RuntimeBackupError("backup passphrase is too long")
    return encoded


def _derive_key(passphrase: str, salt: bytes) -> bytes:
    return Scrypt(
        salt=salt,
        length=_KEY_BYTES,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
    ).derive(_passphrase_bytes(passphrase))


def encrypt_backup_key_bundle(backup_passphrase: str, recovery_passphrase: str) -> bytes:
    """Encrypt the runtime-backup passphrase for storage outside its Windows profile."""
    plaintext = _passphrase_bytes(backup_passphrase)
    recovery_bytes = _passphrase_bytes(recovery_passphrase)
    if secrets.compare_digest(plaintext, recovery_bytes):
        raise RuntimeBackupError("recovery passphrase must differ from backup passphrase")
    salt = secrets.token_bytes(_SALT_BYTES)
    nonce = secrets.token_bytes(_NONCE_BYTES)
    header = _RECOVERY_KEY_MAGIC + salt + nonce
    ciphertext = AESGCM(_derive_key(recovery_passphrase, salt)).encrypt(
        nonce, plaintext, header,
    )
    bundle = header + ciphertext
    if len(bundle) > _MAX_RECOVERY_KEY_BUNDLE_BYTES:
        raise RuntimeBackupError("recovery key bundle exceeds the supported size")
    return bundle


def decrypt_backup_key_bundle(bundle: bytes, recovery_passphrase: str) -> str:
    """Authenticate and decrypt a portable runtime-backup key bundle."""
    _passphrase_bytes(recovery_passphrase)
    header_size = len(_RECOVERY_KEY_MAGIC) + _SALT_BYTES + _NONCE_BYTES
    if (
        not isinstance(bundle, bytes)
        or len(bundle) > _MAX_RECOVERY_KEY_BUNDLE_BYTES
        or len(bundle) < header_size + _MIN_PASSPHRASE_CHARS + 16
        or not bundle.startswith(_RECOVERY_KEY_MAGIC)
    ):
        raise RuntimeBackupError("backup authentication failed")
    salt_start = len(_RECOVERY_KEY_MAGIC)
    salt = bundle[salt_start:salt_start + _SALT_BYTES]
    nonce_start = salt_start + _SALT_BYTES
    nonce = bundle[nonce_start:nonce_start + _NONCE_BYTES]
    header = bundle[:header_size]
    try:
        plaintext = AESGCM(_derive_key(recovery_passphrase, salt)).decrypt(
            nonce, bundle[header_size:], header,
        )
        passphrase = plaintext.decode("utf-8")
        backup_bytes = _passphrase_bytes(passphrase)
        if secrets.compare_digest(backup_bytes, _passphrase_bytes(recovery_passphrase)):
            raise RuntimeBackupError("backup authentication failed")
    except (InvalidTag, UnicodeDecodeError, RuntimeBackupError, ValueError):
        raise RuntimeBackupError("backup authentication failed") from None
    return passphrase


def _validated_relative_path(value: object) -> str:
    if not isinstance(value, str) or not value or "\\" in value or "\x00" in value:
        raise RuntimeBackupError("backup contains an unsafe path")
    path = PurePosixPath(value)
    if path.is_absolute() or not path.parts or path.as_posix() != value:
        raise RuntimeBackupError("backup contains an unsafe path")
    for part in path.parts:
        if (
            part in {"", ".", ".."}
            or ":" in part
            or any(char in part for char in '<>*?\"|')
            or part.endswith((".", " "))
            or part.split(".", 1)[0].upper() in _WINDOWS_RESERVED_NAMES
        ):
            raise RuntimeBackupError("backup contains an unsafe path")
    if value == _MANIFEST_NAME:
        raise RuntimeBackupError("runtime data collides with the reserved backup manifest")
    return value


def _is_funpay_ledger_archive_name(name: str) -> bool:
    match = _FUNPAY_LEDGER_ARCHIVE_NAME.fullmatch(name)
    if match is None:
        return False
    try:
        datetime.strptime(match.group("stamp"), "%Y%m%d_%H%M%S_%f")
    except ValueError:
        return False
    return True


def _source_files(root: Path) -> dict[str, tuple[int, ...]]:
    if not root.exists() or not root.is_dir() or root.is_symlink():
        raise RuntimeBackupError("runtime data directory is unavailable")
    entries: dict[str, tuple[int, ...]] = {}
    seen_casefold: set[str] = set()

    def report_walk_error(exc: OSError) -> None:
        raise RuntimeBackupError("runtime data could not be inspected") from exc

    for current, directory_names, file_names in os.walk(
        root, followlinks=False, onerror=report_walk_error,
    ):
        directory = Path(current)
        for name in directory_names:
            if (directory / name).is_symlink():
                raise RuntimeBackupError("runtime data contains a symbolic link")
        for name in file_names:
            if directory == root and name.casefold() in {
                STORE_DATA_LOCK_NAME, STORE_SNAPSHOT_LOCK_NAME,
            }:
                continue
            if name.casefold().endswith(("-wal", "-shm", "-journal")):
                raise RuntimeBackupError(
                    "Обнаружен SQLite WAL/журнал; обычная копия работающей базы небезопасна"
                )
            candidate = directory / name
            try:
                info = candidate.lstat()
            except OSError as exc:
                raise RuntimeBackupError("runtime data could not be inspected") from exc
            if not stat.S_ISREG(info.st_mode):
                raise RuntimeBackupError("runtime data contains a non-regular file")
            relative = candidate.relative_to(root).as_posix()
            _validated_relative_path(relative)
            folded = relative.casefold()
            if folded in seen_casefold:
                raise RuntimeBackupError("runtime data contains case-colliding paths")
            seen_casefold.add(folded)
            entries[relative] = _file_signature(info)
            if len(entries) > _MAX_FILES:
                raise RuntimeBackupError("runtime data has too many files")
    if not entries:
        raise RuntimeBackupError("runtime data directory is empty")
    return entries


def _file_signature(info: os.stat_result) -> tuple[int, ...]:
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _read_stable_file(path: Path) -> bytes:
    try:
        before = path.stat(follow_symlinks=False)
        if (
            not stat.S_ISREG(before.st_mode)
            or getattr(before, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or before.st_size > _MAX_BACKUP_BYTES
        ):
            raise RuntimeBackupError("runtime file exceeds the backup limit")
        with path.open("rb") as stream:
            data = stream.read(_MAX_BACKUP_BYTES + 1)
        after = path.stat(follow_symlinks=False)
    except OSError as exc:
        raise RuntimeBackupError("runtime file could not be read") from exc
    if (
        len(data) != before.st_size
        or _file_signature(before) != _file_signature(after)
    ):
        raise RuntimeBackupError("runtime data changed during backup")
    return data


def _build_archive(root: Path, required_files: Iterable[str] = ()) -> tuple[bytes, int, int]:
    root = root.resolve(strict=True)
    before = _source_files(root)
    _check_required_files(before, required_files)

    link_files = {}
    def checked_files() -> Iterable[tuple[str, bytes]]:
        for name in sorted(before, key=str.casefold):
            data = _read_stable_file(root / name)
            _validate_backup_member(name, data)
            if name.casefold() in ("funpay_orders.json", "playerok_orders.json", "trading_core.sqlite3"):
                link_files[name.casefold()] = data
            yield name, data

    archive = _archive_contents(checked_files())
    _validate_store_order_links(link_files)
    if _source_files(root) != before:
        raise RuntimeBackupError("runtime data changed during backup")
    return archive


def _archive_contents(files: Iterable[tuple[str, bytes]]) -> tuple[bytes, int, int]:
    records: list[dict[str, object]] = []
    contents: list[tuple[str, bytes]] = []
    total_size = 0
    for relative, data in files:
        total_size += len(data)
        if total_size > _MAX_BACKUP_BYTES:
            raise RuntimeBackupError("runtime data exceeds the backup size limit")
        records.append({
            "path": relative,
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        })
        contents.append((relative, data))

    manifest = json.dumps(
        {
            "format_version": 1,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "files": records,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    if len(manifest) > _MAX_MANIFEST_BYTES:
        raise RuntimeBackupError("backup manifest exceeds the supported size")

    from io import BytesIO

    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
        archive.writestr(_MANIFEST_NAME, manifest)
        for relative, data in contents:
            archive.writestr(relative, data)
    payload = buffer.getvalue()
    if len(payload) > _MAX_BACKUP_BYTES:
        raise RuntimeBackupError("compressed backup exceeds the supported size")
    return payload, len(contents), total_size


def _output_not_inside(
    source_dir: Path,
    output: Path,
    message: str = "backup file must be outside the runtime data directory",
) -> None:
    try:
        output.resolve().relative_to(source_dir.resolve())
    except ValueError:
        return
    raise RuntimeBackupError(message)


def create_backup(
    data_dir: str | Path, output_file: str | Path, passphrase: str, *,
    required_files: Iterable[str] = (),
) -> dict[str, int]:
    """Create an authenticated encrypted backup without overwriting a file."""
    _passphrase_bytes(passphrase)
    source_input = Path(data_dir).expanduser()
    output_input = Path(output_file).expanduser()
    if source_input.is_symlink():
        raise RuntimeBackupError("runtime data directory is unavailable")
    if output_input.is_symlink():
        raise RuntimeBackupError("backup destination already exists")
    source = source_input.resolve()
    output = output_input.resolve()
    _output_not_inside(source, output)
    _output_not_inside(
        Path(__file__).resolve().parent, output,
        "backup file must be outside project directory",
    )
    if output.exists():
        raise RuntimeBackupError("backup destination already exists")

    snapshot = _build_archive(source, required_files)
    return _publish_archive(output, passphrase, snapshot)


def _publish_archive(
    output: Path, passphrase: str, snapshot: tuple[bytes, int, int],
    verify_required_files: Iterable[str] | None = None,
) -> dict[str, int]:
    archive, file_count, source_bytes = snapshot
    salt = secrets.token_bytes(_SALT_BYTES)
    nonce = secrets.token_bytes(_NONCE_BYTES)
    header = _MAGIC + salt + nonce
    ciphertext = AESGCM(_derive_key(passphrase, salt)).encrypt(nonce, archive, header)
    encrypted = header + ciphertext
    if len(encrypted) > _MAX_BACKUP_BYTES:
        raise RuntimeBackupError("encrypted backup exceeds the supported size")

    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".scbkp-", suffix=".tmp", dir=output.parent)
    temporary = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encrypted)
            stream.flush()
            os.fsync(stream.fileno())
        if verify_required_files is not None:
            verified = verify_backup(temporary, passphrase, required_files=verify_required_files)
            if verified["files"] != file_count or verified["source_bytes"] != source_bytes:
                raise RuntimeBackupError("backup verification did not match its snapshot")
        with temporary.open("rb") as stream:
            written_digest = hashlib.file_digest(stream, "sha256").digest()
        if written_digest != hashlib.sha256(encrypted).digest():
            raise RuntimeBackupError("backup write verification failed")
        try:
            os.link(temporary, output)
        except FileExistsError as exc:
            raise RuntimeBackupError("backup destination already exists") from exc
        except OSError as exc:
            raise RuntimeBackupError("backup destination could not be created safely") from exc
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass
    return {"files": file_count, "source_bytes": source_bytes, "backup_bytes": len(encrypted)}


def create_sqlite_backup(
    database_file: str | Path,
    output_file: str | Path,
    passphrase: str,
) -> dict[str, int]:
    """Create an encrypted, transactionally consistent snapshot of a live SQLite file."""
    _passphrase_bytes(passphrase)
    source_input = Path(database_file).expanduser()
    output_input = Path(output_file).expanduser()
    if source_input.is_symlink() or output_input.is_symlink():
        raise RuntimeBackupError("SQLite backup source or destination is unavailable")
    if output_input.exists():
        raise RuntimeBackupError("backup destination already exists")
    try:
        source = source_input.resolve(strict=True)
    except OSError as exc:
        raise RuntimeBackupError("SQLite backup source is unavailable") from exc
    output = output_input.resolve()
    _output_not_inside(
        Path(__file__).resolve().parent, output,
        "backup file must be outside project directory",
    )
    if not source.is_file() or source == output:
        raise RuntimeBackupError("SQLite backup source or destination is invalid")
    snapshot, schema_version = _copy_sqlite_bytes(source, _monotonic() + _SQLITE_COPY_TIMEOUT_SECONDS)
    _validate_sqlite_bytes(snapshot)
    result = _publish_archive(
        output, passphrase, _archive_contents([("trading.sqlite3", snapshot)]),
    )
    verified = verify_backup(output, passphrase)
    if verified["files"] != 1 or verified["source_bytes"] != result["source_bytes"]:
        raise RuntimeBackupError("SQLite backup verification did not match its snapshot")
    return {**result, "schema_version": schema_version}


def _copy_sqlite_bytes(source: Path, deadline: float) -> tuple[bytes, int]:
    try:
        source_info = source.lstat()
        if (
            not stat.S_ISREG(source_info.st_mode)
            or getattr(source_info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise RuntimeBackupError("SQLite backup source or destination is invalid")
        with source.open("rb") as stream:
            header = stream.read(16)
    except OSError as exc:
        raise RuntimeBackupError("SQLite backup source could not be read") from exc
    if header != b"SQLite format 3\x00":
        raise RuntimeBackupError("SQLite backup source is not a supported database")
    if source_info.st_size > _MAX_BACKUP_BYTES:
        raise RuntimeBackupError("SQLite backup source exceeds the supported size")

    try:
        # Keep individual busy waits short so the backup callback can enforce
        # the overall copy deadline even if SQLite keeps retrying.
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=0.1)) as source_connection:
            source_connection.execute("PRAGMA query_only = ON")
            page_size = source_connection.execute("PRAGMA page_size").fetchone()[0]

            def check_progress(_status: int, _remaining: int, total: int) -> None:
                if _monotonic() >= deadline:
                    raise RuntimeBackupError("При копировании SQLite истекло время ожидания")
                if total * page_size > _MAX_BACKUP_BYTES:
                    raise RuntimeBackupError("SQLite snapshot exceeds the supported size")

            with closing(sqlite3.connect(":memory:")) as snapshot_connection:
                snapshot_connection.execute("PRAGMA temp_store = MEMORY")
                snapshot_connection.execute("PRAGMA trusted_schema = OFF")
                source_connection.backup(
                    snapshot_connection, pages=256, progress=check_progress, sleep=0.1,
                )
                schema_version = snapshot_connection.execute("PRAGMA user_version").fetchone()[0]
                snapshot = snapshot_connection.serialize()
                # The backup API has already copied committed WAL pages. Normalize
                # the serialized SQLite read/write format bytes for standalone use.
                if snapshot[18:20] == b"\x02\x02":
                    snapshot = snapshot[:18] + b"\x01\x01" + snapshot[20:]
    except RuntimeBackupError:
        raise
    except (sqlite3.Error, OSError, ValueError) as exc:
        raise RuntimeBackupError("SQLite backup could not be completed") from exc

    return snapshot, schema_version


def _store_state_signatures(root: Path) -> dict[str, tuple[int, ...]]:
    """Inventory state files, excluding SQLite sidecars and lock files."""
    result = {}
    inspected = 0

    def walk_error(exc: OSError) -> None:
        raise RuntimeBackupError("каталог данных магазина недоступен") from exc

    try:
        for directory, directories, names in os.walk(root, followlinks=False, onerror=walk_error):
            base = Path(directory)
            inspected += len(directories) + len(names)
            if inspected > _MAX_FILES:
                raise RuntimeBackupError("слишком много файлов в каталоге магазина")
            for name in directories:
                info = (base / name).lstat()
                if stat.S_ISLNK(info.st_mode) or (
                    getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                ):
                    raise RuntimeBackupError("каталог данных магазина содержит ссылку")
            for name in names:
                is_stop_marker = base == root and name.casefold() == STOP_MARKER.casefold()
                if not is_stop_marker and not name.casefold().endswith((".json", ".jsonl", ".sqlite", ".sqlite3", ".db")):
                    continue
                path = base / name
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode) or (
                    getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                ):
                    raise RuntimeBackupError("файл данных магазина недоступен")
                result[path.relative_to(root).as_posix()] = _file_signature(info)
    except OSError as exc:
        raise RuntimeBackupError("каталог данных магазина недоступен") from exc
    return result


@contextmanager
def _observe_store_changes(root: Path):
    """Reject changes during capture, including commits made to SQLite WAL."""
    before = _store_state_signatures(root)
    with ExitStack() as stack:
        observers = []
        try:
            for name in _STORE_DATABASE_TABLES:
                if name not in before:
                    continue
                connection = stack.enter_context(closing(sqlite3.connect(
                    (root / name).as_uri() + "?mode=ro", uri=True, timeout=0.1,
                )))
                connection.execute("PRAGMA query_only = ON")
                version = connection.execute("PRAGMA data_version").fetchone()[0]
                observers.append((connection, version))
            yield
            if before != _store_state_signatures(root) or any(
                connection.execute("PRAGMA data_version").fetchone()[0] != version
                for connection, version in observers
            ):
                raise RuntimeBackupError("данные магазина изменились во время копирования")
        except sqlite3.Error as exc:
            raise RuntimeBackupError("не удалось проверить состояние SQLite") from exc


_WORKSPACE_PREFIX = "seller-workspace/"
_WORKSPACE_FILES = frozenset({"trading_core.sqlite3", "products.json", "financial_records.json", "workspace.json"})


def _workspace_member_allowed(name):
    from services.listing_backup import _MEMBERS
    from services.supplier_snapshot_backup import snapshot_member
    return name in _WORKSPACE_FILES or name in _MEMBERS or snapshot_member(name)


@contextmanager
def _capture_seller_workspace(root: Path):
    """Снимок явно выбранного профиля без ключей и маркера запуска."""
    from services.listing_backup import capture
    with _observe_store_changes(root), capture(root) as listing:
        known = dict(listing)
        signatures = _store_state_signatures(root)
        unknown = set(signatures) - set(known) - _WORKSPACE_FILES
        if unknown:
            raise RuntimeBackupError("В профиле продавца есть неподдерживаемые файлы состояния")
        if "trading_core.sqlite3" not in signatures:
            raise RuntimeBackupError("База профиля продавца отсутствует")
        deadline = _monotonic() + _SQLITE_COPY_TIMEOUT_SECONDS
        for name in sorted(set(signatures) & _WORKSPACE_FILES):
            path = root / name
            info = path.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or getattr(info, "st_file_attributes", 0) & 0x400):
                raise RuntimeBackupError("Недопустимый файл профиля продавца")
            data = _copy_sqlite_bytes(path, deadline)[0] if name.endswith(".sqlite3") else _read_stable_file(path)
            _validate_backup_member(name, data)
            known[name] = data
        yield list(known.items())


def create_coordinated_store_backup(
    data_dir: str | Path,
    output_file: str | Path,
    passphrase: str,
    pause_writers: Callable[[], ContextManager[None]],
    *, project_dir: str | Path | None = None, workspace_dir: str | Path | None = None,
    verify_before_publish: bool = False,
) -> dict[str, int]:
    """Capture store files while the caller has paused all their writers."""
    from integrations.funpay_cardinal.steam_cart_bridge import ORDER_ID_RE, read_order_event
    from playerok_orders import event_spool_path_for_ledger
    from supplier_health import _прочитать as read_supplier_health

    _passphrase_bytes(passphrase)
    source_input = Path(data_dir).expanduser()
    output_input = Path(output_file).expanduser()
    if source_input.is_symlink() or output_input.is_symlink():
        raise RuntimeBackupError("backup source or destination is unavailable")
    source = source_input.resolve()
    output = output_input.resolve()
    _output_not_inside(source, output)
    if output.exists():
        raise RuntimeBackupError("backup destination already exists")

    if project_dir is not None:
        from services.listing_backup import capture
        project = Path(project_dir).expanduser().resolve(strict=True)
        if project == source or source in project.parents or project in source.parents:
            raise RuntimeBackupError("каталоги проекта и данных должны быть раздельными")
        _output_not_inside(project, output, "файл архива должен находиться вне каталога проекта")
        listing_capture = capture(project)
    else:
        listing_capture = nullcontext([])
    workspace_capture = nullcontext([])
    workspace_is_source = False
    if workspace_dir is not None:
        from services.listing_backup import capture
        from services.seller_workspace import _plain
        from services.asf_log_diagnostics import _сетевой_путь
        workspace_input = Path(workspace_dir).expanduser()
        try:
            if _сетевой_путь(workspace_input):
                raise ValueError()
            _plain(workspace_input.absolute())
        except (ValueError, OSError) as exc:
            raise RuntimeBackupError("Профиль продавца недоступен") from exc
        workspace = workspace_input.resolve(strict=True)
        marker = workspace / ".steam-cart-workspace"
        if _read_stable_file(marker) not in (
            b"steam-cart-workspace-v1", b"steam-cart-workspace-sandbox-v1"
        ):
            raise RuntimeBackupError("Профиль продавца не подтверждён")
        _output_not_inside(workspace, output, "Архив должен находиться вне профиля продавца")
        workspace_is_source = workspace == source
        if not workspace_is_source and (workspace in source.parents or source in workspace.parents):
            raise RuntimeBackupError("Профиль продавца и данные должны быть разделены")
        if project_dir is not None and workspace != project and (
            workspace in project.parents or project in workspace.parents
        ):
            raise RuntimeBackupError("Профиль продавца и проект должны быть разделены")
        if project_dir is not None and workspace == project:
            listing_capture = nullcontext([])
        workspace_capture = capture(workspace) if workspace_is_source else _capture_seller_workspace(workspace)
    _output_not_inside(
        Path(__file__).resolve().parent, output,
        "backup file must be outside project directory",
    )

    files = []
    total = 0
    with pause_writers(), _observe_store_changes(source), listing_capture as listing_files, workspace_capture as workspace_files:
        deadline = _monotonic() + _SQLITE_COPY_TIMEOUT_SECONDS
        spool = event_spool_path_for_ledger(source / "playerok_orders.json")
        funpay_ledger_archives = []
        try:
            with os.scandir(source) as entries:
                for entry in entries:
                    if _is_funpay_ledger_archive_name(entry.name):
                        funpay_ledger_archives.append(entry.name)
                        if len(funpay_ledger_archives) > _MAX_FILES:
                            raise RuntimeBackupError("слишком много файлов журнала FunPay")
        except OSError as exc:
            raise RuntimeBackupError("каталог данных магазина недоступен") from exc
        required_store_files = tuple(
            name for name in _STORE_DATA_FILES if name not in _OPTIONAL_STORE_DATABASE_FILES
        )
        optional_names = (
            *_OPTIONAL_STORE_DATA_FILES,
            *_OPTIONAL_STORE_DATABASE_FILES,
            spool.name,
            *funpay_ledger_archives,
        )
        covered = {
            name.casefold()
            for name in (
                *required_store_files, *optional_names,
                STORE_DATA_LOCK_NAME, STORE_SNAPSHOT_LOCK_NAME,
            )
        }
        workspace_members = {name.casefold() for name, _ in workspace_files} if workspace_is_source else set()
        workspace_members |= {name + "-" + suffix for name in tuple(workspace_members)
                              if name.endswith(".sqlite3") for suffix in ("wal", "shm", "journal")}
        for database in _STORE_DATABASE_TABLES:
            covered.update(f"{database}-{suffix}" for suffix in ("wal", "shm", "journal"))
        state_suffixes = (".json", ".jsonl", ".sqlite", ".sqlite3", ".db")
        def walk_error(exc: OSError) -> None:
            raise RuntimeBackupError("каталог данных магазина недоступен") from exc

        inspected = 0
        for current, directory_names, file_names in os.walk(source, followlinks=False, onerror=walk_error):
            directory = Path(current)
            if directory == source:
                directory_names[:] = [name for name in directory_names
                                      if name not in {"funpay_cardinal_inbox", "supplier_health"}]
            inspected += len(directory_names) + len(file_names)
            if inspected > _MAX_FILES:
                raise RuntimeBackupError("слишком много файлов в каталоге магазина")
            for name in directory_names:
                try:
                    info = (directory / name).lstat()
                except OSError as exc:
                    raise RuntimeBackupError("каталог данных магазина недоступен") from exc
                if (stat.S_ISLNK(info.st_mode)
                        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                    raise RuntimeBackupError("каталог данных магазина содержит ссылку")
            for file_name in file_names:
                name = file_name.casefold()
                relative_name = (directory / file_name).relative_to(source).as_posix().casefold()
                if (directory == source and name in covered) or relative_name in workspace_members:
                    continue
                if (name.endswith(state_suffixes)
                        or any(name.endswith(suffix + ".tmp") for suffix in state_suffixes)
                        or any(name.endswith(suffix + "-" + sidecar)
                               for suffix in state_suffixes for sidecar in ("wal", "shm", "journal"))):
                    raise RuntimeBackupError("неизвестный файл состояния магазина")
        for name in (*required_store_files, *optional_names):
            path = source / name
            if name in optional_names:
                try:
                    path.lstat()
                except FileNotFoundError:
                    if name in _OPTIONAL_STORE_DATABASE_FILES:
                        for suffix in ("wal", "shm", "journal"):
                            try:
                                (source / f"{name}-{suffix}").lstat()
                            except FileNotFoundError:
                                continue
                            raise RuntimeBackupError(
                                "обнаружен SQLite-журнал без основной базы данных"
                            )
                    continue
            if name in _STORE_DATABASE_TABLES:
                data, _version = _copy_sqlite_bytes(path, deadline)
            else:
                data = _read_stable_file(path)
            total += len(data)
            if total > _MAX_BACKUP_BYTES:
                raise RuntimeBackupError("runtime data exceeds the backup size limit")
            files.append((name, data))
        inbox = source / "funpay_cardinal_inbox"
        if inbox.exists() or inbox.is_symlink():
            if inbox.is_symlink() or not inbox.is_dir():
                raise RuntimeBackupError("FunPay inbox is invalid")
            seen_names: set[str] = set()
            for path in sorted(inbox.iterdir(), key=lambda item: item.name.casefold()):
                name = path.name
                if not name.endswith(".json") or ORDER_ID_RE.fullmatch(name[:-5]) is None:
                    raise RuntimeBackupError("FunPay inbox contains an unexpected file")
                relative = _validated_relative_path(f"funpay_cardinal_inbox/{name}")
                if relative.casefold() in seen_names:
                    raise RuntimeBackupError("FunPay inbox contains duplicate names")
                seen_names.add(relative.casefold())
                data = _read_stable_file(path)
                try:
                    event = json.loads(data.decode("utf-8"), object_pairs_hook=_reject_duplicate_json_keys)
                    if event != read_order_event(inbox, name[:-5]):
                        raise ValueError("FunPay event changed during backup")
                except (UnicodeError, ValueError, OSError) as exc:
                    raise RuntimeBackupError("FunPay inbox event is invalid") from exc
                total += len(data)
                if total > _MAX_BACKUP_BYTES or len(files) >= _MAX_FILES:
                    raise RuntimeBackupError("runtime data exceeds the backup limit")
                files.append((relative, data))
        health_dir = source / "supplier_health"
        if health_dir.exists() or health_dir.is_symlink():
            if health_dir.is_symlink() or not health_dir.is_dir():
                raise RuntimeBackupError("supplier health directory is invalid")
            for path in sorted(health_dir.iterdir(), key=lambda item: item.name.casefold()):
                if re.fullmatch(r"[0-9a-f]{64}\.json", path.name) is None:
                    raise RuntimeBackupError("supplier health directory contains an unexpected file")
                relative = _validated_relative_path(f"supplier_health/{path.name}")
                data = _read_stable_file(path)
                try:
                    parsed = json.loads(data.decode("utf-8"), object_pairs_hook=_reject_duplicate_json_keys)
                    if parsed != read_supplier_health(path):
                        raise ValueError("supplier health changed during backup")
                except (UnicodeError, ValueError, OSError) as exc:
                    raise RuntimeBackupError("supplier health state is invalid") from exc
                total += len(data)
                if total > _MAX_BACKUP_BYTES or len(files) >= _MAX_FILES:
                    raise RuntimeBackupError("runtime data exceeds the backup limit")
                files.append((relative, data))
        if not workspace_is_source:
            workspace_files = [(_WORKSPACE_PREFIX + name, data) for name, data in workspace_files]
        listing_names = {name.casefold() for name, _ in listing_files}
        if any(name.casefold() in listing_names for name, _ in workspace_files):
            raise RuntimeBackupError("Хранилища проекта и профиля имеют совпадающие имена")
        for name, data in (*listing_files, *workspace_files):
            total += len(data)
            if total > _MAX_BACKUP_BYTES or len(files) >= _MAX_FILES:
                raise RuntimeBackupError("runtime data exceeds the backup limit")
            files.append((name, data))

    for name, data in files:
        _validate_backup_member(name, data)
    _validate_store_order_links(dict(files))
    snapshot = _archive_contents(files)
    if verify_before_publish:
        required = tuple(name for name in _STORE_DATA_FILES if name not in _OPTIONAL_STORE_DATABASE_FILES)
        return _publish_archive(output, passphrase, snapshot, required)
    return _publish_archive(output, passphrase, snapshot)


def _decrypt_backup(backup_file: str | Path, passphrase: str) -> bytes:
    _passphrase_bytes(passphrase)
    backup_input = Path(backup_file).expanduser()
    if backup_input.is_symlink():
        raise RuntimeBackupError("backup file is unavailable")
    backup = backup_input.resolve(strict=True)
    if backup.is_symlink() or not backup.is_file():
        raise RuntimeBackupError("backup file is unavailable")
    try:
        size = backup.stat().st_size
        if size < len(_MAGIC) + _SALT_BYTES + _NONCE_BYTES + 16 or size > _MAX_BACKUP_BYTES:
            raise RuntimeBackupError("backup file has an unsupported size")
        with backup.open("rb") as stream:
            encrypted = stream.read(_MAX_BACKUP_BYTES + 1)
        if len(encrypted) > _MAX_BACKUP_BYTES:
            raise RuntimeBackupError("backup file has an unsupported size")
    except OSError as exc:
        raise RuntimeBackupError("backup file could not be read") from exc
    header_size = len(_MAGIC) + _SALT_BYTES + _NONCE_BYTES
    header = encrypted[:header_size]
    if len(header) != header_size or not header.startswith(_MAGIC):
        raise RuntimeBackupError("backup format is unsupported")
    salt = encrypted[len(_MAGIC):len(_MAGIC) + _SALT_BYTES]
    nonce = encrypted[len(_MAGIC) + _SALT_BYTES:header_size]
    try:
        return AESGCM(_derive_key(passphrase, salt)).decrypt(nonce, encrypted[header_size:], header)
    except InvalidTag as exc:
        raise RuntimeBackupError("backup authentication failed") from exc


def _read_bounded(member, max_size: int) -> bytes:
    data = member.read(max_size + 1)
    if len(data) > max_size:
        raise RuntimeBackupError("backup archive exceeds the supported size")
    return data


def _read_archive_member(archive: ZipFile, info, max_size: int) -> bytes:
    """Normalize malformed or unsupported ZIP member errors for the CLI."""
    try:
        with archive.open(info, "r") as member:
            return _read_bounded(member, max_size)
    except (
        BadZipFile,
        OSError,
        EOFError,
        RuntimeError,
        NotImplementedError,
        lzma.LZMAError,
        zlib.error,
    ) as exc:
        raise RuntimeBackupError("backup archive content is invalid") from exc


def _archive_members(payload: bytes) -> tuple[list[tuple[str, bytes]], dict[str, object]]:
    from io import BytesIO

    try:
        archive = ZipFile(BytesIO(payload), "r")
    except (BadZipFile, OSError) as exc:
        raise RuntimeBackupError("backup archive is invalid") from exc
    with archive:
        infos = archive.infolist()
        if len(infos) < 2 or len(infos) > _MAX_FILES + 1:
            raise RuntimeBackupError("backup archive has an unsupported file count")
        names: set[str] = set()
        folded_names: set[str] = set()
        info_by_name = {}
        declared_total = 0
        for info in infos:
            name = info.filename
            folded_name = name.casefold()
            if name in names or folded_name in folded_names:
                raise RuntimeBackupError("backup archive contains duplicate paths")
            names.add(name)
            folded_names.add(folded_name)
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode) or info.is_dir():
                raise RuntimeBackupError("backup archive contains an unsafe entry")
            if name != _MANIFEST_NAME:
                _validated_relative_path(name)
                declared_total += info.file_size
                if info.file_size < 0 or declared_total > _MAX_BACKUP_BYTES:
                    raise RuntimeBackupError("backup archive exceeds the supported size")
            elif info.file_size > _MAX_MANIFEST_BYTES:
                raise RuntimeBackupError("backup manifest exceeds the supported size")
            info_by_name[name] = info
        if _MANIFEST_NAME not in info_by_name:
            raise RuntimeBackupError("backup manifest is missing")

        try:
            manifest_raw = _read_archive_member(
                archive, info_by_name[_MANIFEST_NAME], _MAX_MANIFEST_BYTES
            )
            manifest = json.loads(
                manifest_raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_json_keys
            )
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            raise RuntimeBackupError("backup manifest is invalid") from exc
        format_version = manifest.get("format_version") if isinstance(manifest, dict) else None
        if (
            not isinstance(manifest, dict)
            or not isinstance(format_version, int)
            or isinstance(format_version, bool)
            or format_version != 1
            or not isinstance(manifest.get("files"), list)
        ):
            raise RuntimeBackupError("backup manifest is unsupported")

        expected: dict[str, tuple[int, str]] = {}
        expected_casefold: set[str] = set()
        for record in manifest["files"]:
            if not isinstance(record, dict) or set(record) != {"path", "size", "sha256"}:
                raise RuntimeBackupError("backup manifest entry is invalid")
            relative = _validated_relative_path(record["path"])
            size = record["size"]
            digest = record["sha256"]
            if (
                relative in expected
                or relative.casefold() in expected_casefold
                or not isinstance(size, int)
                or isinstance(size, bool)
                or size < 0
                or not isinstance(digest, str)
                or len(digest) != 64
                or any(char not in "0123456789abcdef" for char in digest)
            ):
                raise RuntimeBackupError("backup manifest entry is invalid")
            expected[relative] = (size, digest)
            expected_casefold.add(relative.casefold())

        if set(expected) != set(info_by_name) - {_MANIFEST_NAME}:
            raise RuntimeBackupError("backup manifest does not match archive entries")
        restored: list[tuple[str, bytes]] = []
        actual_total = 0
        for relative, (expected_size, expected_digest) in expected.items():
            if info_by_name[relative].file_size != expected_size:
                raise RuntimeBackupError("backup file size does not match its manifest")
            data = _read_archive_member(
                archive,
                info_by_name[relative],
                min(_MAX_BACKUP_BYTES - actual_total, expected_size),
            )
            actual_total += len(data)
            if len(data) != expected_size or hashlib.sha256(data).hexdigest() != expected_digest:
                raise RuntimeBackupError("backup file integrity check failed")
            _validate_backup_member(relative, data)
            restored.append((relative, data))
        _validate_store_order_links(dict(restored))
        return restored, manifest


def verify_backup(
    backup_file: str | Path, passphrase: str, *, required_files: Iterable[str] = (),
    record_verification: bool = False,
) -> dict[str, int]:
    """Authenticate and validate a backup without writing restored data."""
    archive = Path(backup_file).expanduser()
    before = archive.lstat() if record_verification else None
    payload = _decrypt_backup(backup_file, passphrase)
    files, _manifest = _archive_members(payload)
    _check_required_files((relative for relative, _ in files), required_files)
    if before is not None:
        after = archive.lstat()
        if not stat.S_ISREG(after.st_mode) or archive_signature(before) != archive_signature(after):
            raise RuntimeBackupError("backup changed during verification")
        write_verification_record(archive, after)
    return {"files": len(files), "source_bytes": sum(len(data) for _, data in files)}


def _check_required_files(paths: Iterable[str], required_files: Iterable[str]) -> None:
    required = {_validated_relative_path(path) for path in required_files}
    if required and not required.issubset(paths):
        raise RuntimeBackupError("backup is missing required files")


def _rename_directory_no_replace(source: Path, destination: Path) -> None:
    """Publish a completed restore directory without replacing a raced target."""
    if os.name == "nt":
        # Windows os.rename fails if the destination already exists.
        os.rename(source, destination)
        return

    import ctypes
    import ctypes.util

    libc_name = ctypes.util.find_library("c")
    if not libc_name:
        raise RuntimeBackupError("safe no-replace directory publication is unavailable")
    libc = ctypes.CDLL(libc_name, use_errno=True)
    encoded_source = os.fsencode(source)
    encoded_destination = os.fsencode(destination)
    if hasattr(libc, "renameat2"):
        rename = libc.renameat2
        rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        rename.restype = ctypes.c_int
        result = rename(-100, encoded_source, -100, encoded_destination, 1)  # AT_FDCWD, RENAME_NOREPLACE
    elif hasattr(libc, "renamex_np"):
        rename = libc.renamex_np
        rename.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        rename.restype = ctypes.c_int
        result = rename(encoded_source, encoded_destination, 0x4)  # RENAME_EXCL
    else:
        raise RuntimeBackupError("safe no-replace directory publication is unavailable")
    if result != 0:
        error = ctypes.get_errno()
        if error == errno.EEXIST:
            raise FileExistsError(error, os.strerror(error), str(destination))
        raise OSError(error, os.strerror(error), str(destination))


def _reject_duplicate_json_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _validate_store_order_links(files: dict[str, bytes]) -> None:
    from services.supplier_snapshot_backup import validate_snapshot_links
    try:
        validate_snapshot_links(files)
    except (ValueError, TypeError, UnicodeError, RecursionError, sqlite3.Error) as exc:
        raise RuntimeBackupError("Связи снимков поставщиков не подтверждены") from exc
    files = {name.casefold(): data for name, data in files.items()}
    playerok = files.get("playerok_orders.json")
    core = files.get("trading_core.sqlite3")
    if playerok is not None and core is not None:
        from services.backup_order_links import проверить_ссылки_playerok
        try:
            ledger = json.loads(playerok.decode("utf-8"), object_pairs_hook=_reject_duplicate_json_keys)
            if not isinstance(ledger, dict):
                raise ValueError("Некорректный журнал Playerok")
            проверить_ссылки_playerok(ledger, core)
        except (ValueError, TypeError, UnicodeError, RecursionError, sqlite3.Error) as exc:
            raise RuntimeBackupError("Связи заказов Playerok с ядром не подтверждены") from exc
    raw = files.get("funpay_orders.json")
    if raw is None:
        return
    from services.backup_order_links import проверить_ссылки_funpay
    try:
        ledger = json.loads(raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_json_keys)
        if not isinstance(ledger, dict):
            raise ValueError("Некорректный журнал FunPay")
        проверить_ссылки_funpay(ledger, files.get("trading_core.sqlite3"))
    except (ValueError, TypeError, UnicodeError, RecursionError, sqlite3.Error) as exc:
        raise RuntimeBackupError("Связи заказов FunPay с ядром не подтверждены") from exc


def _validate_backup_member(relative: str, data: bytes) -> None:
    name = relative.casefold()
    if name.startswith(_WORKSPACE_PREFIX):
        inner = relative[len(_WORKSPACE_PREFIX):]
        if not _workspace_member_allowed(inner):
            raise RuntimeBackupError("Архив содержит посторонний файл профиля продавца")
        _validate_backup_member(inner, data)
        return
    if name == "workspace.json":
        from services.seller_workspace import SellerWorkspace
        try:
            parsed = json.loads(data.decode("utf-8"), object_pairs_hook=_reject_duplicate_json_keys)
            if (len(data) > 8192 or not isinstance(parsed, dict) or set(parsed) not in (
                {"name", "currency", "configured"}, {"name", "currency", "configured", "admin_id"}
            ) or parsed["configured"] is not True):
                raise ValueError()
            SellerWorkspace._validate_settings(parsed["name"], parsed["currency"])
            SellerWorkspace._validate_admin(parsed.get("admin_id"))
        except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
            raise RuntimeBackupError("Настройки профиля продавца повреждены") from exc
        return
    if name == STOP_MARKER and data != STOP_CONTENT:
        raise RuntimeBackupError("Маркер аварийной остановки повреждён")
    if name.startswith("var/"):
        from services.listing_backup import _MEMBERS, _validate
        from services.supplier_snapshot_backup import snapshot_member
        if name in _MEMBERS:
            _validate(name.removeprefix("var/"), data)
        elif snapshot_member(relative):
            _validate(relative.removeprefix("var/"), data)
    json_type = _STORE_JSON_FILES.get(name)
    if json_type is None and name in _OPTIONAL_STORE_DATA_FILES and name.endswith(".json"):
        json_type = object
    if json_type is None and _is_funpay_ledger_archive_name(relative):
        json_type = dict
    if json_type is None and name.startswith("supplier_health/") and name.endswith(".json"):
        json_type = dict
    if json_type is not None:
        try:
            parsed = json.loads(data.decode("utf-8"), object_pairs_hook=_reject_duplicate_json_keys)
        except (UnicodeError, ValueError, RecursionError) as exc:
            raise RuntimeBackupError("store JSON is invalid") from exc
        if not isinstance(parsed, json_type):
            raise RuntimeBackupError("store JSON is invalid")
        if name == "playerok_orders.json":
            from playerok_orders import normalize_orders_for_reading

            try:
                if normalize_orders_for_reading(parsed) != parsed:
                    raise ValueError("Playerok order ledger would change when loaded")
            except (ValueError, TypeError, RecursionError) as exc:
                raise RuntimeBackupError("Playerok order ledger is invalid") from exc
        if name == "playerok_orders.pending-events.json":
            from playerok_orders import normalize_orders_for_reading

            try:
                if normalize_orders_for_reading(parsed) != parsed:
                    raise ValueError("Playerok event spool would change when loaded")
            except (ValueError, TypeError, RecursionError) as exc:
                raise RuntimeBackupError("Playerok event spool is invalid") from exc
    _validate_sqlite_bytes(
        data,
        required=PurePosixPath(relative).suffix.casefold() in {".sqlite", ".sqlite3"},
        required_tables=_STORE_DATABASE_TABLES.get(relative.casefold(), frozenset()),
        plugin_snapshot=name == "plugin_manager.sqlite3",
    )


def _validate_sqlite_bytes(
    data: bytes, *, required: bool = False, required_tables: frozenset[str] = frozenset(),
    plugin_snapshot: bool = False,
) -> None:
    """Проверить SQLite-содержимое архива без открытия БД на запись."""
    if not data.startswith(b"SQLite format 3\x00"):
        if required:
            raise RuntimeBackupError("restored SQLite database failed integrity checks: invalid header")
        return
    connection = sqlite3.connect(":memory:")
    try:
        connection.deserialize(data)
        connection.execute("PRAGMA query_only = ON")
        connection.execute("PRAGMA trusted_schema = OFF")
        rows = connection.execute("PRAGMA integrity_check").fetchmany(2)
        if rows != [("ok",)]:
            raise RuntimeBackupError("restored SQLite database failed integrity checks")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise RuntimeBackupError("restored SQLite database failed integrity checks")
        if required_tables:
            tables = {
                row[0] for row in connection.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")
            }
            if not required_tables.issubset(tables):
                raise RuntimeBackupError("SQLite is missing required store database tables")
        if plugin_snapshot:
            from plugin_manager import проверить_снимок_модулей

            try:
                проверить_снимок_модулей(connection)
            except (ValueError, TypeError, UnicodeError) as exc:
                raise RuntimeBackupError("plugin store integrity checks failed") from exc
        core_tables = connection.execute(
            "SELECT count(*) FROM sqlite_schema WHERE type = 'table' "
            "AND name IN ('reservations', 'reservation_units', 'inventory_units')",
        ).fetchone()[0]
        if core_tables == 3:
            from services.sqlite_trading_store import (
                ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ,
                проверить_связи_торгового_ядра, проверить_миграцию_снимка_ядра,
                ОшибкаТорговогоХранилища, проверить_объекты_снимка_ядра,
            )

            версия_схемы = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if версия_схемы > ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                raise RuntimeBackupError("версия схемы SQLite новее поддерживаемой")
            try:
                if версия_схемы < ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                    проверить_миграцию_снимка_ядра(connection)
                else:
                    проверить_объекты_снимка_ядра(connection)
                    connection.row_factory = sqlite3.Row
                    if проверить_связи_торгового_ядра(connection):
                        raise RuntimeBackupError("trading core integrity checks failed")
            except ОшибкаТорговогоХранилища as exc:
                raise RuntimeBackupError("trading core integrity checks failed") from exc
    except RuntimeBackupError:
        raise
    except (sqlite3.Error, ValueError) as exc:
        raise RuntimeBackupError("restored SQLite database failed integrity checks") from exc
    finally:
        connection.close()


def _restored_file_signatures(directory: str | Path) -> dict[str, tuple[int, ...]]:
    """Inspect an isolated restore without following links or opening files for writing."""
    root = Path(os.path.abspath(os.fspath(Path(directory).expanduser())))

    def plain(info):
        return not (stat.S_ISLNK(info.st_mode) or
                    getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)

    def failed(exc):
        raise RuntimeBackupError("restored directory is unavailable or unsafe") from exc

    try:
        for path in reversed((root, *root.parents)):
            info = path.lstat()
            if not plain(info) or not stat.S_ISDIR(info.st_mode):
                raise RuntimeBackupError("restored directory is unavailable or unsafe")
        entries = {}
        folded = set()
        total = 0
        inspected = 0
        for current, dirs, names in os.walk(root, followlinks=False, onerror=failed):
            current = Path(current)
            inspected += len(dirs) + len(names)
            if inspected > _MAX_FILES:
                raise RuntimeBackupError("restored directory is unavailable or unsafe")
            for name in dirs:
                info = (current / name).lstat()
                if not plain(info) or not stat.S_ISDIR(info.st_mode):
                    raise RuntimeBackupError("restored directory is unavailable or unsafe")
            for name in names:
                path = current / name
                info = path.lstat()
                if not plain(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise RuntimeBackupError("restored directory is unavailable or unsafe")
                relative = _validated_relative_path(path.relative_to(root).as_posix())
                if relative.casefold() in folded:
                    raise RuntimeBackupError("restored directory is unavailable or unsafe")
                folded.add(relative.casefold())
                total += info.st_size
                if total > _MAX_BACKUP_BYTES:
                    raise RuntimeBackupError("restored directory is unavailable or unsafe")
                entries[relative] = _file_signature(info)
        return entries
    except OSError as exc:
        failed(exc)


def verify_restored_backup(
    backup_file: str | Path, directory: str | Path, passphrase: str, *, required_files: Iterable[str] = (),
) -> dict[str, int]:
    """Independently verify the exact on-disk contents of a separately restored directory."""
    files, _manifest = _archive_members(_decrypt_backup(backup_file, passphrase))
    _check_required_files((name for name, _ in files), required_files)
    before = _restored_file_signatures(directory)
    if set(before) != {name for name, _ in files}:
        raise RuntimeBackupError("restored files do not match backup")
    root = Path(os.path.abspath(os.fspath(Path(directory).expanduser())))
    for name, expected in files:
        actual = _read_stable_file(root.joinpath(*PurePosixPath(name).parts))
        if len(actual) != len(expected) or hashlib.sha256(actual).digest() != hashlib.sha256(expected).digest():
            raise RuntimeBackupError("restored files do not match backup")
        _validate_backup_member(name, actual)
    if _restored_file_signatures(directory) != before:
        raise RuntimeBackupError("restored files do not match backup")
    return {"files": len(files), "source_bytes": sum(len(data) for _, data in files)}


def rehearse_restore_with_key(
    backup_file: str | Path, bundle_file: str | Path, work_directory: str | Path,
    recovery_passphrase: str, *, required_files: Iterable[str] = (),
) -> dict[str, int]:
    """Restore into a private temporary directory and verify it using a portable key."""
    root = Path(os.path.abspath(os.fspath(Path(work_directory).expanduser())))
    try:
        for path in reversed((root, *root.parents)):
            info = path.lstat()
            if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise RuntimeBackupError("restore drill directory is unsafe")
    except OSError as exc:
        raise RuntimeBackupError("restore drill directory is unsafe") from exc
    passphrase = decrypt_backup_key_bundle(_read_recovery_key_bundle(bundle_file), recovery_passphrase)
    required = tuple(required_files)
    temporary = tempfile.TemporaryDirectory(prefix="steam-cart-restore-drill-", dir=root)
    try:
        destination = Path(temporary.name) / "restored"
        restore_backup(backup_file, destination, passphrase, required_files=required)
        return verify_restored_backup(backup_file, destination, passphrase, required_files=required)
    finally:
        try:
            temporary.cleanup()
        except OSError as exc:
            raise RuntimeBackupError("restore drill cleanup failed") from exc


def restore_backup(
    backup_file: str | Path,
    destination_dir: str | Path,
    passphrase: str,
    *,
    required_files: Iterable[str] = (), seller_sandbox: bool = False,
) -> dict[str, int]:
    """Restore only into a new destination; never overwrite existing files."""
    backup_input = Path(backup_file).expanduser()
    if backup_input.is_symlink():
        raise RuntimeBackupError("backup file is unavailable")
    backup = backup_input.resolve(strict=True)
    destination_input = Path(destination_dir).expanduser()
    if destination_input.is_symlink():
        raise RuntimeBackupError("restore destination cannot be a symbolic link")
    from services.seller_workspace import _plain
    from services.asf_log_diagnostics import _сетевой_путь
    try:
        if _сетевой_путь(destination_input):
            raise ValueError()
        _plain(destination_input.absolute())
    except (ValueError, OSError) as exc:
        raise RuntimeBackupError("restore destination contains a link or is not local") from exc
    destination = destination_input.resolve()
    if destination.exists():
        raise RuntimeBackupError("restore destination already exists")
    try:
        backup.relative_to(destination)
    except ValueError:
        pass
    else:
        raise RuntimeBackupError("backup file cannot be inside the restore destination")

    payload = _decrypt_backup(backup, passphrase)
    files, _manifest = _archive_members(payload)
    _check_required_files((relative for relative, _ in files), required_files)
    if seller_sandbox:
        # Только явный тестовый профиль. Маркер и отключение опроса создаются в новой копии.
        if not any(name == _WORKSPACE_PREFIX + "trading_core.sqlite3" for name, _ in files):
            raise RuntimeBackupError("В архиве отсутствует отдельный профиль продавца")
        prepared = []
        for name, data in files:
            if name == _WORKSPACE_PREFIX + "var/seller-accounts.sqlite3":
                with closing(sqlite3.connect(":memory:")) as db:
                    db.deserialize(data)
                    db.execute("DELETE FROM account_polling")
                    db.commit()
                    data = db.serialize()
                _validate_backup_member(name, data)
            prepared.append((name, data))
        prepared.append((_WORKSPACE_PREFIX + ".steam-cart-workspace", b"steam-cart-workspace-sandbox-v1"))
        files = prepared
    return _restore_files(files, destination)


def _restore_files(files: list[tuple[str, bytes]], destination: Path) -> dict[str, int]:
    """Publish already authenticated and validated files into a new directory."""
    parent = destination.parent
    parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".scbkp-restore-", dir=parent))
    try:
        if hasattr(os, "chmod"):
            try:
                os.chmod(stage, 0o700)
            except OSError:
                pass
        for relative, data in files:
            target = stage.joinpath(*PurePosixPath(relative).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            fd = os.open(target, flags, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
        if destination.exists():
            raise RuntimeBackupError("restore destination already exists")
        try:
            _rename_directory_no_replace(stage, destination)
        except FileExistsError as exc:
            raise RuntimeBackupError("restore destination already exists") from exc
        except OSError as exc:
            raise RuntimeBackupError("restore destination could not be created safely") from exc
        stage = None  # type: ignore[assignment]
    finally:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)
    return {"files": len(files), "source_bytes": sum(len(data) for _, data in files)}


def _prompt_passphrase(confirm: bool) -> str:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            first = getpass("Парольная фраза резервной копии (не менее 32 случайных символов): ")
            encoded = _passphrase_bytes(first)
            if confirm:
                second = getpass("Повторите парольную фразу резервной копии: ")
                if not secrets.compare_digest(encoded, second.encode("utf-8")):
                    raise RuntimeBackupError("backup passphrases do not match")
    except (GetPassWarning, EOFError) as exc:
        raise RuntimeBackupError("secure passphrase input is unavailable") from exc
    return first


def _read_windows_backup_passphrase() -> str:
    from services.supplier_delivery_vault import _создать_windows_credential_backend

    try:
        backend = _создать_windows_credential_backend()
        credential = backend.get_credential("SteamCartManager/RuntimeBackup", "backup")
        if credential is None or credential.username != "backup":
            raise ValueError
        passphrase = credential.password
        _passphrase_bytes(passphrase)
    except Exception:
        raise RuntimeBackupError("Windows backup credential is unavailable") from None
    return passphrase


def _write_recovery_key_bundle(
    output_file: str | Path, backup_passphrase: str, recovery_passphrase: str,
) -> int:
    output_input = Path(output_file).expanduser()
    if output_input.is_symlink():
        raise RuntimeBackupError("backup destination already exists")
    output = output_input.resolve()
    project_root = Path(__file__).resolve().parent
    try:
        output.relative_to(project_root)
    except ValueError:
        pass
    else:
        raise RuntimeBackupError("recovery key bundle must be outside project directory")
    if output.exists():
        raise RuntimeBackupError("backup destination already exists")
    encrypted = encrypt_backup_key_bundle(backup_passphrase, recovery_passphrase)
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".scbkr-", suffix=".tmp", dir=output.parent)
    temporary = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encrypted)
            stream.flush()
            os.fsync(stream.fileno())
        written = _read_stable_file(temporary)
        restored = decrypt_backup_key_bundle(written, recovery_passphrase)
        if (
            hashlib.sha256(written).digest() != hashlib.sha256(encrypted).digest()
            or not secrets.compare_digest(
                _passphrase_bytes(restored), _passphrase_bytes(backup_passphrase),
            )
        ):
            raise RuntimeBackupError("backup write verification failed")
        try:
            os.link(temporary, output)
        except FileExistsError as exc:
            raise RuntimeBackupError("backup destination already exists") from exc
        except OSError as exc:
            raise RuntimeBackupError("backup destination could not be created safely") from exc
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass
    return len(encrypted)


def _read_recovery_key_bundle(bundle_file: str | Path) -> bytes:
    try:
        path = Path(bundle_file).expanduser()
        if path.is_symlink():
            raise RuntimeBackupError("backup authentication failed")
        before = path.stat(follow_symlinks=False)
        if (
            not stat.S_ISREG(before.st_mode)
            or getattr(before, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or before.st_size > _MAX_RECOVERY_KEY_BUNDLE_BYTES
        ):
            raise RuntimeBackupError("backup authentication failed")
        with path.open("rb") as stream:
            data = stream.read(_MAX_RECOVERY_KEY_BUNDLE_BYTES + 1)
        after = path.stat(follow_symlinks=False)
    except OSError as exc:
        raise RuntimeBackupError("backup authentication failed") from exc
    if (
        len(data) != before.st_size
        or len(data) > _MAX_RECOVERY_KEY_BUNDLE_BYTES
        or _file_signature(before) != _file_signature(after)
    ):
        raise RuntimeBackupError("backup authentication failed")
    return data


@contextmanager
def _backup_key_import_guard(lock_directory: str | Path | None = None):
    directory = (
        Path(tempfile.gettempdir()) / "steam-cart-runtime-backup-key-import"
        if lock_directory is None else Path(lock_directory).expanduser()
    )
    try:
        directory.mkdir(parents=True, exist_ok=True)
        info = directory.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise RuntimeBackupError("backup key import lock is unavailable")
        from runtime.process_guards import acquire_backup_key_import_lock

        lock = acquire_backup_key_import_lock(directory)
    except RuntimeBackupError:
        raise
    except OSError:
        raise RuntimeBackupError("backup key import lock is unavailable") from None
    if lock is None:
        raise RuntimeBackupError("backup key import is busy")
    try:
        yield
    finally:
        lock.close()


def _store_windows_backup_passphrase(
    passphrase: str, backend=None, *, lock_directory: str | Path | None = None,
) -> None:
    """Restore a recovery key without replacing a different Credential Manager entry."""
    _passphrase_bytes(passphrase)
    with _backup_key_import_guard(lock_directory):
        _store_windows_backup_passphrase_locked(passphrase, backend)


def _write_systemd_user_backup_credential(output_file: str | Path, passphrase: str) -> None:
    """Создать новый зашифрованный credential для текущего пользователя Linux."""
    if sys.platform != "linux":
        raise RuntimeBackupError("systemd backup credential could not be stored")
    from runtime.backup_recovery_proof import _plain_path

    raw = _passphrase_bytes(passphrase)
    output = Path(output_file).expanduser()
    _plain_path(output)
    project = Path(__file__).resolve().parent
    if output == project or project in output.parents:
        raise RuntimeBackupError("recovery key bundle must be outside project directory")
    if output.exists() or output.is_symlink():
        raise RuntimeBackupError("backup destination already exists")
    parent = output.parent.stat()
    if parent.st_uid != os.geteuid() or parent.st_mode & 0o022:
        raise RuntimeBackupError("systemd backup credential could not be stored")
    executable = shutil.which("systemd-creds")
    if not executable:
        raise RuntimeBackupError("systemd backup credential could not be stored")

    def transform(action: str, data: bytes) -> bytes:
        command = [executable, action, "--user", "--name=steam-cart-runtime-backup"]
        if action == "decrypt":
            command.append("--newline=no")
        command.extend(("-", "-"))
        try:
            result = subprocess.run(command, input=data, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=30, check=False)
        except (OSError, subprocess.SubprocessError):
            raise RuntimeBackupError("systemd backup credential could not be stored") from None
        if result.returncode or not result.stdout or len(result.stdout) > 65536:
            raise RuntimeBackupError("systemd backup credential could not be stored")
        return result.stdout

    encrypted = transform("encrypt", raw)
    if not secrets.compare_digest(transform("decrypt", encrypted), raw):
        raise RuntimeBackupError("systemd backup credential verification failed")
    fd, temp_name = tempfile.mkstemp(prefix=".scbcred-", dir=output.parent)
    temporary = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encrypted)
            stream.flush()
            os.fsync(stream.fileno())
        if not secrets.compare_digest(_read_stable_file(temporary), encrypted):
            raise RuntimeBackupError("systemd backup credential verification failed")
        try:
            os.link(temporary, output)
        except FileExistsError:
            raise RuntimeBackupError("backup destination already exists") from None
        except OSError:
            raise RuntimeBackupError("systemd backup credential could not be stored") from None
    finally:
        temporary.unlink(missing_ok=True)


def _store_windows_backup_passphrase_locked(passphrase: str, backend=None) -> None:
    if backend is None:
        from services.supplier_delivery_vault import _создать_windows_credential_backend

        try:
            backend = _создать_windows_credential_backend()
        except Exception:
            raise RuntimeBackupError("Windows backup credential could not be stored") from None

    service = "SteamCartManager/RuntimeBackup"
    username = "backup"
    try:
        existing_default = backend.get_credential(service, "")
        existing = backend.get_credential(service, username)
        already_stored = False
        for credential in (existing_default, existing):
            if credential is None:
                continue
            same_credential = (
                getattr(credential, "username", None) == username
                and isinstance(getattr(credential, "password", None), str)
                and secrets.compare_digest(
                    _passphrase_bytes(credential.password), _passphrase_bytes(passphrase),
                )
            )
            if not same_credential:
                raise RuntimeBackupError("Windows backup credential conflict")
            already_stored = True
        if already_stored:
            return

        backend.persist = "local machine"
        backend.set_password(service, username, passphrase)
        stored = backend.get_credential(service, username)
    except RuntimeBackupError:
        raise
    except Exception:
        raise RuntimeBackupError("Windows backup credential could not be stored") from None
    if (
        stored is None
        or getattr(stored, "username", None) != username
        or not isinstance(getattr(stored, "password", None), str)
        or not secrets.compare_digest(
            _passphrase_bytes(stored.password), _passphrase_bytes(passphrase),
        )
    ):
        raise RuntimeBackupError("Windows backup credential verification failed")


def _prompt_recovery_passphrase(confirm: bool) -> str:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            first = getpass(
                "Независимая парольная фраза восстановления (не менее 32 случайных символов): "
            )
            encoded = _passphrase_bytes(first)
            if confirm:
                second = getpass("Повторите парольную фразу восстановления: ")
                if not secrets.compare_digest(encoded, second.encode("utf-8")):
                    raise RuntimeBackupError("recovery passphrases do not match")
    except (GetPassWarning, EOFError) as exc:
        raise RuntimeBackupError("secure passphrase input is unavailable") from exc
    return first


def _read_systemd_backup_passphrase() -> str:
    from services.supplier_systemd_credentials import прочитать_systemd_credential

    try:
        contents = прочитать_systemd_credential("steam-cart-runtime-backup")
        passphrase = contents.decode("utf-8").removesuffix("\n").removesuffix("\r")
        _passphrase_bytes(passphrase)
    except ValueError:
        raise RuntimeBackupError("systemd backup credential is unavailable") from None
    return passphrase


def _backup_passphrase(args: argparse.Namespace, *, confirm: bool) -> str:
    if args.windows_credential:
        return _read_windows_backup_passphrase()
    if args.systemd_credential:
        return _read_systemd_backup_passphrase()
    return _prompt_passphrase(confirm=confirm)


_CLI_BACKUP_ERRORS = {
    "automatic backup paths overlap": "Для автоматической копии разделите каталоги проекта, данных и архивов.",
    "automatic backup recovery proof invalid": "Подтверждение восстановления отсутствует или не соответствует текущему ключу.",
    "backup changed during verification": "Архив изменился во время проверки. Отметка проверки не записана.",
    "systemd backup credential is unavailable":
        "Парольная фраза резервной копии недоступна в systemd credentials.",
    "Windows backup credential is unavailable":
        "Парольная фраза резервной копии недоступна в Windows Credential Manager.",
    "store data lock is busy": "Каталог магазина занят другим процессом.",
    "store snapshot lock is busy":
        "Нельзя создать копию: локальная панель сохраняет метки профиля Steam.",
    "secure passphrase input is unavailable": "Скрытый ввод парольной фразы недоступен. Откройте интерактивный терминал.",
    "store JSON is invalid": "Один из JSON-файлов магазина повреждён или имеет неверный формат.",
    "backup passphrases do not match": "Парольные фразы резервной копии не совпадают.",
    "SQLite is missing required store database tables":
        "В базе SQLite отсутствуют обязательные таблицы магазина.",
    "Telegram polling guard is busy": "Нельзя создать копию: бот удерживает блокировку запуска.",
    "backup write verification failed": "Записанная копия повреждена. Архив не опубликован.",
    "backup is missing required files": "В архиве отсутствуют обязательные файлы.",
    "restored directory is unavailable or unsafe": "Каталог восстановления недоступен или содержит небезопасные файлы.",
    "restored files do not match backup": "Восстановленные файлы не совпадают с архивом или изменились во время проверки.",
    "restore drill directory is unsafe": "Рабочая папка репетиции недоступна или содержит ссылку.",
    "restore drill cleanup failed": "Не удалось удалить временную папку репетиции. Проверьте защищённую рабочую папку вручную.",
    "trading core integrity checks failed": "В базе торгового ядра нарушена согласованность данных.",
    "остановите бота и watchdog, затем укажите --offline-confirmed":
        "Остановите процессы, которые пишут в каталог данных, затем укажите --offline-confirmed.",
    "для онлайн-снимка SQLite укажите --online-confirmed":
        "Для онлайн-снимка SQLite укажите --online-confirmed.",
    "для восстановления укажите --restore-confirmed":
        "Для восстановления в новый каталог укажите --restore-confirmed.",
    "restored SQLite database failed integrity checks":
        "SQLite не прошла проверку целостности.",
    "restored SQLite database failed integrity checks: invalid header":
        "SQLite не прошла проверку целостности: неверный заголовок.",
    "backup authentication failed":
        "Не удалось подтвердить подлинность архива. Проверьте парольную фразу и файл.",
    "backup destination already exists": "Файл архива уже существует.",
    "backup destination could not be created safely":
        "Не удалось безопасно создать переносимую копию ключа.",
    "backup file must be outside runtime data directory":
        "Файл архива должен храниться вне каталога данных магазина.",
    "backup file must be outside project directory":
        "Файл архива должен храниться вне каталога проекта.",
    "recovery key bundle must be outside project directory":
        "Храните переносимую копию ключа вне папки проекта.",
    "recovery passphrases do not match": "Парольные фразы восстановления не совпадают.",
    "recovery passphrase must differ from backup passphrase":
        "Парольная фраза восстановления должна отличаться от ключа архива.",
    "Windows backup credential conflict":
        "В Windows Credential Manager уже сохранён другой ключ резервной копии; он не изменён.",
    "systemd backup credential conflict":
        "Переносимый ключ не совпадает с ключом текущей службы systemd.",
    "systemd backup credential could not be stored":
        "Не удалось безопасно создать зашифрованный credential systemd пользователя.",
    "systemd backup credential verification failed":
        "Проверка зашифрованного credential systemd не пройдена.",
    "для подтверждения требуется сверка ключа":
        "Для подтверждения укажите источник системного ключа.",
    "Windows backup credential could not be stored":
        "Не удалось сохранить ключ в Windows Credential Manager.",
    "Windows backup credential verification failed":
        "Windows Credential Manager не подтвердил сохранённый ключ.",
    "backup key import is busy": "Импорт ключа уже выполняется в другом процессе.",
    "backup key import lock is unavailable": "Не удалось получить блокировку импорта ключа.",
    "restore destination already exists": "Каталог восстановления уже существует.",
    "restore destination could not be created safely":
        "Не удалось опубликовать каталог восстановления без перезаписи. Проверьте права и поддержку атомарного переименования файловой системой.",
    "safe no-replace directory publication is unavailable":
        "На этой системе недоступна публикация каталога восстановления без перезаписи.",
    "runtime data changed during backup": "Данные изменились во время копирования.",
    "При копировании SQLite истекло время ожидания": "При копировании SQLite истекло время ожидания.",
}


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Утилита зашифрованного резервного копирования Steam Cart Bot",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="создать копию остановленного runtime")
    create_store = commands.add_parser("create-store", help="создать снимок хранилищ остановленного магазина")
    create.add_argument("--output", required=True, type=Path)
    store_output = create_store.add_mutually_exclusive_group(required=True)
    store_output.add_argument("--output", type=Path, help="имя файла нового архива")
    store_output.add_argument("--output-dir", type=Path, help="каталог для архива с уникальным именем")
    create_store.add_argument("--project-dir", type=Path,
                              help="включить проектные хранилища лотов из отдельного каталога проекта")
    create_store.add_argument("--workspace-dir", type=Path,
                              help="явно включить локальный профиль продавца без учётных данных Windows")
    create_store.add_argument("--verify-after-create", action="store_true",
                              help="проверить архив и записать отметку проверки после создания")
    create_store.add_argument("--recovery-proof", type=Path,
                              help="подтверждение переносимого ключа для автоматической копии")
    for command in (create, create_store):
        command.add_argument("--data-dir", required=True, type=Path)
        command.add_argument(
            "--offline-confirmed", action="store_true",
            help="подтвердить остановку бота, watchdog и других писателей",
        )
    create_sqlite = commands.add_parser(
        "create-sqlite", help="создать согласованную зашифрованную копию работающей SQLite-базы",
    )
    create_sqlite.add_argument("--database", required=True, type=Path)
    create_sqlite.add_argument("--output", required=True, type=Path)
    create_sqlite.add_argument("--online-confirmed", action="store_true", help="подтвердить создание снимка указанной базы")
    verify = commands.add_parser("verify", help="проверить копию без восстановления")
    verify.add_argument("--backup", required=True, type=Path)
    verify.add_argument("--record-verification", action="store_true", help="сохранить локальную отметку проверки для панели")
    verify_restored = commands.add_parser(
        "verify-restored", help="сверить восстановленный каталог с зашифрованным архивом без записи",
    )
    verify_restored.add_argument("--backup", required=True, type=Path)
    verify_restored.add_argument("--directory", required=True, type=Path,
                                 help="отдельный каталог, полученный командой restore")
    restore = commands.add_parser("restore", help="восстановить в новый каталог")
    restore.add_argument("--backup", required=True, type=Path)
    restore.add_argument("--destination", required=True, type=Path)
    restore.add_argument("--restore-confirmed", action="store_true", help="подтвердить создание нового каталога восстановления")
    restore.add_argument("--seller-sandbox", action="store_true",
                         help="создать отдельный тестовый профиль продавца без опроса площадок")
    export_key = commands.add_parser(
        "export-key", help="зашифровать ключ runtime backup для независимого хранения",
    )
    export_key.add_argument("--output", required=True, type=Path)
    export_key.add_argument("--systemd-credential", action="store_true",
                            help="прочитать ключ из credential текущей службы systemd вместо Windows")
    import_key = commands.add_parser(
        "import-key", help="восстановить ключ runtime backup в системное хранилище",
    )
    import_key.add_argument("--bundle", required=True, type=Path)
    import_key.add_argument("--systemd-user-output", type=Path,
                            help="создать новый зашифрованный credential для systemd пользователя")
    verify_key = commands.add_parser("verify-key", help="проверить переносимую копию ключа без записи credentials")
    verify_key.add_argument("--bundle", required=True, type=Path)
    verify_key.add_argument("--backup", type=Path, help="также проверить архив полученным ключом")
    verify_key.add_argument("--restored-directory", type=Path,
                            help="сверить отдельно восстановленный каталог с архивом")
    verify_key.add_argument("--require-store-data", action="store_true",
                            help="требовать основные данные магазина в проверяемом архиве")
    match_credential = verify_key.add_mutually_exclusive_group()
    match_credential.add_argument("--match-windows-credential", action="store_true",
                                  help="сверить ключ с записью Windows Credential Manager")
    match_credential.add_argument("--match-systemd-credential", action="store_true",
                                  help="сверить ключ с credential текущей службы systemd")
    verify_key.add_argument("--record-recovery-proof", type=Path,
                            help="записать новое подтверждение проверки ключа Windows")
    drill = commands.add_parser(
        "rehearse-restore", help="проверить восстановление во временной папке с переносимым ключом",
    )
    drill.add_argument("--bundle", required=True, type=Path)
    drill.add_argument("--backup", required=True, type=Path)
    drill.add_argument("--work-dir", required=True, type=Path,
                       help="существующая защищённая папка для временных открытых данных")
    drill.add_argument("--restore-confirmed", action="store_true",
                       help="подтвердить временное восстановление и удаление его папки")
    for command in (create_store, verify, verify_restored, restore):
        passphrase_options = command.add_mutually_exclusive_group()
        passphrase_options.add_argument(
            "--windows-credential", action="store_true",
            help="прочитать парольную фразу из записи SteamCartManager/RuntimeBackup",
        )
        passphrase_options.add_argument(
            "--systemd-credential", action="store_true",
            help="прочитать парольную фразу из systemd credential steam-cart-runtime-backup",
        )
    for command in (create, verify, verify_restored, restore, drill):
        command.add_argument(
            "--require-store-data", action="store_true",
            help="требовать журналы FunPay и Playerok, ваучеры и базы ядра и плагинов",
        )
        command.add_argument(
            "--require-file", action="append", default=[],
            help="проверить наличие файла по относительному пути в архиве (можно повторять)",
        )

    args = parser.parse_args(argv)
    if args.command == "create-store" and args.recovery_proof:
        if (not (args.windows_credential or args.systemd_credential) or not args.verify_after_create
                or not args.output_dir or not args.project_dir):
            parser.error("для автоматической копии нужны системный ключ, каталог проекта, каталог архивов и проверка")
    if args.command == "verify-key" and (args.restored_directory or args.require_store_data) and not args.backup:
        parser.error("для сверки каталога или данных магазина укажите --backup")
    if args.command in {"create", "verify", "verify-restored", "restore", "rehearse-restore"} and args.require_store_data:
        args.require_file.extend(_STORE_DATA_FILES)
    scheduled_status_dir = None
    scheduled_status_written = False
    try:
        if args.command == "export-key":
            backup_passphrase = (_read_systemd_backup_passphrase() if args.systemd_credential
                                 else _read_windows_backup_passphrase())
            recovery_passphrase = _prompt_recovery_passphrase(confirm=True)
            _write_recovery_key_bundle(
                args.output, backup_passphrase, recovery_passphrase,
            )
            print("Создана переносимая зашифрованная копия ключа.")
            return 0
        if args.command == "rehearse-restore":
            if not args.restore_confirmed:
                raise RuntimeBackupError("для восстановления укажите --restore-confirmed")
            result = rehearse_restore_with_key(
                args.backup, args.bundle, args.work_dir, _prompt_recovery_passphrase(confirm=False),
                required_files=args.require_file,
            )
            print(f"Репетиция восстановления пройдена: файлов — {result['files']}, данных — {result['source_bytes']} байт.")
            return 0
        if args.command == "import-key":
            recovery_passphrase = _prompt_recovery_passphrase(confirm=False)
            backup_passphrase = decrypt_backup_key_bundle(
                _read_recovery_key_bundle(args.bundle), recovery_passphrase,
            )
            if args.systemd_user_output:
                _write_systemd_user_backup_credential(args.systemd_user_output, backup_passphrase)
                print("Создан новый зашифрованный credential systemd пользователя.")
            else:
                _store_windows_backup_passphrase(backup_passphrase)
                print("Ключ резервной копии восстановлен в Windows Credential Manager.")
            return 0
        if args.command == "verify-key":
            if args.record_recovery_proof and not (args.match_windows_credential or args.match_systemd_credential):
                raise RuntimeBackupError("для подтверждения требуется сверка ключа")
            recovery_passphrase = _prompt_recovery_passphrase(confirm=False)
            bundle = _read_recovery_key_bundle(args.bundle)
            backup_passphrase = decrypt_backup_key_bundle(bundle, recovery_passphrase)
            if args.match_windows_credential and not secrets.compare_digest(
                _passphrase_bytes(backup_passphrase), _passphrase_bytes(_read_windows_backup_passphrase()),
            ):
                raise RuntimeBackupError("Windows backup credential conflict")
            if args.match_systemd_credential and not secrets.compare_digest(
                _passphrase_bytes(backup_passphrase), _passphrase_bytes(_read_systemd_backup_passphrase()),
            ):
                raise RuntimeBackupError("systemd backup credential conflict")
            required = _STORE_DATA_FILES if args.require_store_data else ()
            if args.restored_directory:
                verify_restored_backup(args.backup, args.restored_directory, backup_passphrase,
                                       required_files=required)
            elif args.backup:
                verify_backup(args.backup, backup_passphrase, required_files=required)
            if args.record_recovery_proof:
                from runtime.backup_recovery_proof import record_recovery_proof
                record_recovery_proof(args.record_recovery_proof, bundle, backup_passphrase)
                print("Подтверждение проверки ключа записано.")
            print("Переносимая копия ключа проверена.")
            return 0
        if args.command in {"create", "create-store"}:
            if not args.offline_confirmed:
                raise RuntimeBackupError("остановите бота и watchdog, затем укажите --offline-confirmed")
            verified_passphrase = None
            if args.command == "create-store" and args.recovery_proof:
                from runtime.backup_recovery_proof import _plain_path, verify_recovery_proof

                # Для расписания архивы и данные должны находиться отдельно от проекта.
                roots = (args.data_dir, args.project_dir, args.output_dir)
                for root in roots:
                    _plain_path(root / ".check")
                    if not root.is_dir():
                        raise ValueError("Каталог автоматической копии недоступен.")
                data, project, output = (root.resolve(strict=True) for root in roots)
                if any(a == b or a in b.parents or b in a.parents
                       for a, b in ((data, project), (data, output), (project, output))):
                    raise RuntimeBackupError("automatic backup paths overlap")
                scheduled_status_dir = output
                _plain_path(args.recovery_proof)
                proof = args.recovery_proof.resolve(strict=False)
                if proof == data or data in proof.parents:
                    raise RuntimeBackupError("automatic backup paths overlap")
                verified_passphrase = _backup_passphrase(args, confirm=False)
                try:
                    verify_recovery_proof(args.recovery_proof, verified_passphrase)
                except (OSError, ValueError):
                    raise RuntimeBackupError("automatic backup recovery proof invalid") from None
            from runtime.process_guards import (
                acquire_polling_guard,
                acquire_store_data_lock,
                acquire_store_snapshot_guard,
            )

            with acquire_polling_guard(Path(__file__).resolve().parent) as acquired:
                if not acquired:
                    raise RuntimeBackupError("Telegram polling guard is busy")
                if args.command == "create-store":
                    store_lock = acquire_store_data_lock(args.data_dir)
                    if store_lock is None:
                        raise RuntimeBackupError("store data lock is busy")
                    with store_lock:
                        snapshot_lock = acquire_store_snapshot_guard(args.data_dir)
                        if snapshot_lock is None:
                            raise RuntimeBackupError("store snapshot lock is busy")
                        passphrase = (verified_passphrase if verified_passphrase is not None
                                      else _backup_passphrase(args, confirm=True))
                        output = args.output
                        if args.output_dir is not None:
                            timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                            output = args.output_dir / f"store-{timestamp}-{secrets.token_hex(4)}.scbkp"
                        with snapshot_lock:
                            result = create_coordinated_store_backup(
                                args.data_dir, output, passphrase, nullcontext, project_dir=args.project_dir,
                                workspace_dir=args.workspace_dir,
                                verify_before_publish=args.verify_after_create,
                            )
                        if args.verify_after_create:
                            verify_backup(output, passphrase, required_files=(
                                name for name in _STORE_DATA_FILES if name not in _OPTIONAL_STORE_DATABASE_FILES
                            ), record_verification=True)
                        if args.output_dir is not None:
                            print(f"Имя архива: {output.name}")
                else:
                    store_lock = acquire_store_data_lock(args.data_dir)
                    if store_lock is None:
                        raise RuntimeBackupError("store data lock is busy")
                    with store_lock:
                        snapshot_lock = acquire_store_snapshot_guard(args.data_dir)
                        if snapshot_lock is None:
                            raise RuntimeBackupError("store snapshot lock is busy")
                        passphrase = _prompt_passphrase(confirm=True)
                        with snapshot_lock:
                            result = create_backup(
                                args.data_dir, args.output, passphrase,
                                required_files=args.require_file,
                            )
            print(f"Создана зашифрованная копия: файлов — {result['files']}, данных — {result['source_bytes']} байт.")
        elif args.command == "create-sqlite":
            if not args.online_confirmed:
                raise RuntimeBackupError("для онлайн-снимка SQLite укажите --online-confirmed")
            result = create_sqlite_backup(
                args.database, args.output, _prompt_passphrase(confirm=True),
            )
            print(
                "Создана зашифрованная SQLite-копия: "
                f"версия схемы — {result['schema_version']}, "
                f"размер — {result['source_bytes']} байт."
            )
        elif args.command == "verify-restored":
            result = verify_restored_backup(
                args.backup, args.directory, _backup_passphrase(args, confirm=False),
                required_files=args.require_file,
            )
            print(f"Восстановленный каталог проверен: файлов — {result['files']}, данных — {result['source_bytes']} байт.")
        elif args.command == "verify":
            result = verify_backup(
                args.backup, _backup_passphrase(args, confirm=False),
                required_files=args.require_file,
                record_verification=args.record_verification,
            )
            print(f"Копия проверена: файлов — {result['files']}, данных — {result['source_bytes']} байт.")
        else:
            if not args.restore_confirmed:
                raise RuntimeBackupError("для восстановления укажите --restore-confirmed")
            result = restore_backup(
                args.backup, args.destination, _backup_passphrase(args, confirm=False),
                required_files=args.require_file,
                seller_sandbox=args.seller_sandbox,
            )
            print(f"Копия восстановлена в новый каталог: файлов — {result['files']}.")
        if scheduled_status_dir is not None:
            from runtime.backup_run_status import write_backup_run_status
            write_backup_run_status(scheduled_status_dir, verified=True)
            scheduled_status_written = True
        return 0
    except (OSError, ValueError) as exc:
        # Show only fixed messages. Raw exceptions may contain private paths.
        explanation = _CLI_BACKUP_ERRORS.get(str(exc)) if isinstance(exc, RuntimeBackupError) else None
        print(explanation or f"Операция резервного копирования не выполнена ({type(exc).__name__}).")
        return 1
    finally:
        if scheduled_status_dir is not None and not scheduled_status_written:
            from runtime.backup_run_status import write_backup_run_status
            try:
                write_backup_run_status(scheduled_status_dir, verified=False)
            except (OSError, ValueError):
                print("Не удалось записать состояние автоматической копии.")


if __name__ == "__main__":
    raise SystemExit(main())
