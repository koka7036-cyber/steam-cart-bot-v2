"""Зашифрованные копии проектных хранилищ подготовки лотов."""
from __future__ import annotations

import argparse
from contextlib import ExitStack, closing, contextmanager
import json
from pathlib import Path
import sqlite3

import runtime_backup as backup
from services.listing_storage import listing_storage_path


_SCHEMAS = {
    "buyer-faq-staging.sqlite3": {0: {"draft"}},
    "listing-observations.sqlite3": {1: {"observations"}},
    "listing-draft-journal.sqlite3": {1: {"drafts"}},
    "listing-rules.sqlite3": {1: {"rules"}},
    "supplier-catalog-staging.sqlite3": {1: {"products"}, 2: {"products", "history"}},
    "supplier-listing-drafts.sqlite3": {1: {"drafts"}},
}
_MEMBERS = {"var/" + name for name in _SCHEMAS}


def _validate(name, data):
    backup._validate_sqlite_bytes(data, required=True)
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(data)
        db.execute("PRAGMA trusted_schema = OFF")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        optional = ({"sqlite_sequence", "supplier_metadata"} if name == "supplier-catalog-staging.sqlite3"
                    else {"base"} if name == "buyer-faq-staging.sqlite3" else set())
        if (version not in _SCHEMAS[name] or not _SCHEMAS[name][version].issubset(tables)
                or tables - _SCHEMAS[name][version] - optional):
            raise backup.RuntimeBackupError("Версия или таблицы хранилища лотов не поддерживаются")
        try:
            if name == "buyer-faq-staging.sqlite3":
                from buyer_consultant import BuyerKnowledge, _unique
                for table in ("draft", "base"):
                    if table not in tables:
                        continue
                    rows = db.execute(f"SELECT id,document FROM {table}").fetchall()
                    if len(rows) > 1 or (rows and rows[0][0] != 1):
                        raise ValueError()
                    for _, payload in rows:
                        if not isinstance(payload, str) or len(payload.encode("utf-8")) > 1024 * 1024:
                            raise ValueError()
                        document = json.loads(payload, object_pairs_hook=_unique)
                        ids = [entry["product_id"] for entry in document["entries"]]
                        BuyerKnowledge(document, ids)
                if "base" in tables and db.execute("SELECT COUNT(*) FROM base").fetchone()[0] and not db.execute(
                        "SELECT COUNT(*) FROM draft").fetchone()[0]:
                    raise ValueError()
            elif name == "listing-rules.sqlite3":
                from services.listing_rules import _encoded, validate_rule
                for source, platform, payload, revision in db.execute("SELECT source,platform,payload,revision FROM rules"):
                    if len(payload) > 20000:
                        raise ValueError()
                    rule = validate_rule(json.loads(payload))
                    if (source, platform) != (rule["source_category"], rule["platform"]) or _encoded(rule)[1] != revision:
                        raise ValueError()
            elif name == "listing-draft-journal.sqlite3":
                from services.listing_draft_journal import _payload
                for revision, payload in db.execute("SELECT revision,payload FROM drafts"):
                    if len(payload) > 2 * 1024 * 1024:
                        raise ValueError()
                    _payload({"dry_run": True, "rows": json.loads(payload), "revision": revision})
            elif name == "supplier-catalog-staging.sqlite3":
                from services.supplier_catalog_staging import SupplierCatalogStaging
                metadata = SupplierCatalogStaging._read_metadata(db)
                archived = "archived" if version == 2 else "0"
                for identity, payload, flag in db.execute(f"SELECT id,payload,{archived} FROM products"):
                    SupplierCatalogStaging._decode_record(identity, payload, flag, metadata.get(identity))
                if version == 2:
                    for identity, payload, flag in db.execute("SELECT product_id,payload,archived FROM history"):
                        SupplierCatalogStaging._decode_record(identity, payload, flag)
            elif name == "listing-observations.sqlite3":
                from datetime import datetime
                from services.listing_observations import _row
                for platform, identity, captured, payload in db.execute(
                        "SELECT platform,id,captured_at,payload FROM observations"):
                    if len(payload) > 16000 or datetime.fromisoformat(captured).tzinfo is None:
                        raise ValueError()
                    row = json.loads(payload)
                    if row is not None and _row(platform, row)["id"] != identity:
                        raise ValueError()
        except (ValueError, TypeError, KeyError, RecursionError, sqlite3.Error) as exc:
            raise backup.RuntimeBackupError("Повреждено содержимое хранилища лотов") from exc
        if name == "supplier-listing-drafts.sqlite3":
            from services.supplier_listing_drafts import _payload, draft_revision
            for product, revision, payload in db.execute("SELECT product_id,revision,payload FROM drafts"):
                try:
                    if len(payload) > 65536:
                        raise ValueError()
                    snapshot = json.loads(payload)
                    _payload(snapshot)
                    if snapshot["product_id"] != product or draft_revision(snapshot) != revision:
                        raise ValueError()
                except (ValueError, TypeError, RecursionError) as exc:
                    raise backup.RuntimeBackupError("Повреждён предварительный лот поставщика") from exc


def _paths(project):
    result = {}
    for name in _SCHEMAS:
        try:
            path = listing_storage_path(project, name, create=False)
        except FileNotFoundError:
            continue
        if path.exists():
            result[name] = path
        elif any(path.with_name(name + "-" + suffix).exists() for suffix in ("wal", "shm", "journal")):
            raise backup.RuntimeBackupError("Обнаружен журнал SQLite без базы")
    return result


@contextmanager
def capture(project: Path):
    """Удерживать наблюдателей SQLite до завершения общего снимка."""
    project = project.resolve(strict=True)
    paths = _paths(project)
    if not paths:
        yield []
        if _paths(project):
            raise backup.RuntimeBackupError("Хранилища изменились во время копирования")
        return
    signatures = {name: backup._file_signature(path.lstat()) for name, path in paths.items()}
    files = []
    with ExitStack() as stack:
        observers = []
        for path in paths.values():
            db = stack.enter_context(closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.1)))
            db.execute("PRAGMA query_only = ON")
            observers.append((db, db.execute("PRAGMA data_version").fetchone()[0]))
        deadline = backup._monotonic() + backup._SQLITE_COPY_TIMEOUT_SECONDS
        for name, path in paths.items():
            data, _version = backup._copy_sqlite_bytes(path, deadline)
            _validate(name, data)
            files.append(("var/" + name, data))
        yield files
        if (paths != _paths(project)
                or signatures != {name: backup._file_signature(path.lstat()) for name, path in paths.items()}
                or any(db.execute("PRAGMA data_version").fetchone()[0] != version for db, version in observers)):
            raise backup.RuntimeBackupError("Хранилища изменились во время копирования")


def create(project: Path, output: Path, passphrase: str):
    backup._passphrase_bytes(passphrase)
    output = output.expanduser()
    if output.is_symlink() or output.exists():
        raise backup.RuntimeBackupError("Файл резервной копии уже существует")
    output = output.resolve()
    if output.name in _SCHEMAS or any(output.name == name + "-" + suffix for name in _SCHEMAS
                                       for suffix in ("wal", "shm", "journal")):
        raise backup.RuntimeBackupError("Недопустимое имя резервной копии")
    with capture(project) as files:
        if not files:
            raise backup.RuntimeBackupError("Хранилища лотов отсутствуют")
    result = backup._publish_archive(output, passphrase, backup._archive_contents(files))
    verified = verify(output, passphrase)
    if verified["files"] != result["files"] or verified["source_bytes"] != result["source_bytes"]:
        raise backup.RuntimeBackupError("Проверка резервной копии не совпала со снимком")
    return result


def _validated_files(archive: Path, passphrase: str):
    files, _manifest = backup._archive_members(backup._decrypt_backup(archive, passphrase))
    if not files or any(path not in _MEMBERS for path, _ in files):
        raise backup.RuntimeBackupError("Архив содержит посторонние файлы")
    for path, data in files:
        _validate(path.removeprefix("var/"), data)
    return files


def verify(archive: Path, passphrase: str):
    files = _validated_files(archive, passphrase)
    return {"files": len(files), "source_bytes": sum(len(data) for _, data in files)}


def restore(archive: Path, destination: Path, passphrase: str):
    if destination.is_symlink() or destination.exists():
        raise backup.RuntimeBackupError("Каталог восстановления уже существует или является ссылкой")
    files = _validated_files(archive, passphrase)
    return backup._restore_files(files, destination.resolve())


def main(argv=None):
    parser = argparse.ArgumentParser(description="Резервные копии проектных хранилищ лотов")
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("create", help="создать зашифрованную копию")
    make.add_argument("--project", type=Path, required=True)
    make.add_argument("--output", type=Path, required=True)
    check = commands.add_parser("verify", help="проверить копию")
    check.add_argument("--backup", type=Path, required=True)
    recover = commands.add_parser("restore", help="восстановить в новый каталог")
    recover.add_argument("--backup", type=Path, required=True)
    recover.add_argument("--destination", type=Path, required=True)
    recover.add_argument("--restore-confirmed", action="store_true", required=True)
    args = parser.parse_args(argv)
    try:
        phrase = backup._prompt_passphrase(confirm=args.command == "create")
        if args.command == "create":
            result = create(args.project, args.output, phrase)
        elif args.command == "verify":
            result = verify(args.backup, phrase)
        else:
            result = restore(args.backup, args.destination, phrase)
        print(f"Готово. Файлов: {result['files']}, байт: {result['source_bytes']}.")
        return 0
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"Операция не выполнена: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
