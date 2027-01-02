"""Зашифрованные копии проектных хранилищ подготовки лотов."""
from __future__ import annotations

import argparse
from contextlib import ExitStack, closing, contextmanager
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sqlite3
import stat

import runtime_backup as backup
from services.listing_storage import listing_storage_path


_SCHEMAS = {
    "seller-builtin-plugins.sqlite3": {0: {"builtin_plugin_state", "builtin_plugin_log"}},
    "seller-supplier-catalog.sqlite3": {0: {"catalogs"}},
    "seller-financial-ledger.sqlite3": {0: {"sales", "history"}},
    "seller-studio.sqlite3": {0: {"proposals", "listing_actions", "sandbox_listings"}},
    "seller-accounts.sqlite3": {0: {"accounts", "account_polling"}},
    "seller-observations.sqlite3": {0: {"observations", "cursors", "official_accounts",
        "order_owners", "official_gaps", "playerok_accounts", "playerok_owners", "playerok_holds"}},
    "pricing-rules.sqlite3": {1: {"rules"}},
    "pricing-schedule.sqlite3": {1: {"schedules", "runs"}, 2: {"schedules", "runs"}},
    "pricing-proposal-history.sqlite3": {1: {"proposals"}},
    "buyer-faq-staging.sqlite3": {0: {"draft"}},
    "funpay-reviewed-bindings.sqlite3": {0: {"attestations"}},
    "playerok-reviewed-quantities.sqlite3": {0: {"attestations"}},
    "playerok-listing-quantities.sqlite3": {0: {"attestations"}},
    "listing-observations.sqlite3": {1: {"observations"}},
    "listing-draft-journal.sqlite3": {1: {"drafts"}},
    "listing-rules.sqlite3": {1: {"rules"}},
    "supplier-catalog-staging.sqlite3": {1: {"products"}, 2: {"products", "history"}},
    "supplier-mappings.sqlite3": {0: {"mappings"}},
    "gengine-sources.sqlite3": {0: {"sources"}},
    "littlefox-sources.sqlite3": {0: {"sources"}},
    "supplier-listing-drafts.sqlite3": {1: {"drafts"}},
}
_LOCAL_AI_MEMBER = "local-ai-settings.sqlite3"
_PLUGIN_EVENTS_MEMBER = "plugin-staging/plugin-events.sqlite3"
_PLUGIN_SETTINGS_MEMBER = "plugin-staging/plugin-settings.sqlite3"
_PLUGIN_REGISTRY_MEMBER = "plugin-staging/plugins.sqlite3"
_PLUGIN_PUBLISHERS_MEMBER = "plugin-staging/trusted-publishers.sqlite3"
_ASF_HISTORY_MEMBER = "desktop-runtime/local/asf-command-history.sqlite3"
_PLUGIN_REGISTRY_TABLES = frozenset({"plugin_current", "plugin_versions", "plugin_audit"})
_PLUGIN_PUBLISHER_TABLES = frozenset({"trusted_publishers", "publisher_audit", "plugin_signatures"})
_PLUGIN_EVENTS_COLUMNS = (
    ("plugin", "TEXT", 1, 1),
    ("version", "TEXT", 1, 2),
    ("source", "TEXT", 1, 3),
    ("audit_id", "INTEGER", 1, 4),
    ("event_key", "TEXT", 1, 0),
    ("state", "TEXT", 1, 0),
    ("started", "REAL", 1, 0),
    ("result_json", "TEXT", 0, 0),
)
_MEMBERS = {"var/" + name for name in _SCHEMAS} | {
    "var/" + _LOCAL_AI_MEMBER,
    "var/" + _PLUGIN_EVENTS_MEMBER,
    "var/" + _PLUGIN_SETTINGS_MEMBER,
    "var/" + _PLUGIN_REGISTRY_MEMBER,
    "var/" + _PLUGIN_PUBLISHERS_MEMBER,
    "var/" + _ASF_HISTORY_MEMBER,
}


def _validate_asf_history(data):
    backup._validate_sqlite_bytes(data, required=True, required_tables={"asf_command_history"})
    try:
        with closing(sqlite3.connect(":memory:")) as db:
            db.deserialize(data)
            db.execute("PRAGMA trusted_schema = OFF")
            objects = set(db.execute(
                "SELECT type,name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"
            ))
            columns = tuple((name, kind.upper(), nullable, pk) for _, name, kind, nullable, _, pk
                            in db.execute("PRAGMA table_info(asf_command_history)"))
            expected = (("id", "INTEGER", 0, 1), ("timestamp", "TEXT", 1, 0),
                        ("command", "TEXT", 1, 0), ("profile", "TEXT", 1, 0),
                        ("outcome", "TEXT", 1, 0), ("summary", "TEXT", 1, 0))
            if (db.execute("PRAGMA user_version").fetchone()[0] != 0
                    or objects != {("table", "asf_command_history")} or columns != expected):
                raise ValueError("unsupported ASF history schema")
            for index, row in enumerate(db.execute(
                    "SELECT id,timestamp,command,profile,outcome,summary FROM asf_command_history"), 1):
                if (index > 1000 or type(row[0]) is not int or row[0] < 1
                        or any(not isinstance(value, str) or len(value) > 65536 for value in row[1:])):
                    raise ValueError("invalid ASF history row")
    except (ValueError, TypeError, sqlite3.Error) as exc:
        raise backup.RuntimeBackupError("Повреждена история команд ASF") from exc


def _validate_local_ai_settings(data):
    backup._validate_sqlite_bytes(data, required=True, required_tables={"settings"})
    try:
        from services.local_ai_settings import LocalAISettings
        with closing(sqlite3.connect(":memory:")) as db:
            db.deserialize(data)
            LocalAISettings._schema(db)
            columns = tuple((name, kind.upper(), nullable, pk) for _, name, kind, nullable, _, pk
                            in db.execute("PRAGMA table_info(settings)"))
            if columns != (("id", "INTEGER", 0, 1), ("model", "TEXT", 0, 0), ("revision", "TEXT", 1, 0)):
                raise ValueError("unsupported local AI settings schema")
            LocalAISettings._current(db)
    except (ValueError, TypeError, UnicodeError, sqlite3.Error) as exc:
        raise backup.RuntimeBackupError("Повреждено хранилище настроек локального AI") from exc


def _validate_plugin_registry(data):
    backup._validate_sqlite_bytes(data, required=True, required_tables=_PLUGIN_REGISTRY_TABLES)
    try:
        with closing(sqlite3.connect(":memory:")) as db:
            db.deserialize(data)
            db.execute("PRAGMA trusted_schema = OFF")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            tables = {
                row[0] for row in db.execute(
                    "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )
            }
            objects = {
                tuple(row) for row in db.execute(
                    "SELECT type,name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"
                )
            }
            if (
                version != 1
                or tables != _PLUGIN_REGISTRY_TABLES
                or objects != {("table", name) for name in _PLUGIN_REGISTRY_TABLES}
            ):
                raise ValueError("unsupported plugin registry schema")
            versions = set()
            from plugin_manager import МАКСИМАЛЬНЫЙ_РАЗМЕР_ПАКЕТА, МенеджерМодулей

            for name, plugin_version, raw, package, checksum, installed_at in db.execute(
                "SELECT name,version,manifest_json,package,package_sha256,installed_at FROM plugin_versions"
            ):
                if (
                    not isinstance(name, str)
                    or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", name) is None
                    or not isinstance(plugin_version, str)
                    or re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", plugin_version) is None
                    or not isinstance(package, bytes)
                    or not package
                    or len(package) > МАКСИМАЛЬНЫЙ_РАЗМЕР_ПАКЕТА
                    or not isinstance(checksum, str)
                    or sha256(package).hexdigest() != checksum
                    or isinstance(installed_at, bool)
                    or not isinstance(installed_at, (int, float))
                    or not math.isfinite(installed_at)
                    or installed_at < 0
                ):
                    raise ValueError("invalid staged plugin package")
                manifest = МенеджерМодулей._manifest_from_json(raw)
                if (
                    manifest.название != name
                    or manifest.версия != plugin_version
                    or manifest.контрольная_сумма.casefold() != checksum
                    or МенеджерМодулей._manifest_json(manifest) != raw
                ):
                    raise ValueError("invalid staged plugin manifest")
                versions.add((name, plugin_version))
            current_count = 0
            for name, plugin_version, enabled, updated_at in db.execute(
                "SELECT name,active_version,enabled,updated_at FROM plugin_current"
            ):
                current_count += 1
                if (
                    (name, plugin_version) not in versions
                    or type(enabled) is not int
                    or enabled not in (0, 1)
                    or isinstance(updated_at, bool)
                    or not isinstance(updated_at, (int, float))
                    or not math.isfinite(updated_at)
                    or updated_at < 0
                ):
                    raise ValueError("invalid active plugin entry")
                if current_count > 10_000:
                    raise ValueError("plugin registry exceeds its row limit")
            if db.execute("SELECT count(*) FROM plugin_audit").fetchone()[0] > 1_000:
                raise ValueError("plugin audit exceeds its row limit")
    except (KeyError, ValueError, TypeError, UnicodeError, sqlite3.Error, OverflowError) as exc:
        raise backup.RuntimeBackupError("Повреждено хранилище подготовленных плагинов") from exc


def _validate_plugin_settings(data):
    backup._validate_sqlite_bytes(data, required=True, required_tables={"settings", "audit"})
    try:
        with closing(sqlite3.connect(":memory:")) as db:
            db.deserialize(data)
            db.execute("PRAGMA trusted_schema = OFF")
            objects = set(db.execute(
                "SELECT type,name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"
            ))
            if db.execute("PRAGMA user_version").fetchone()[0] != 1 or objects != {
                ("table", "settings"), ("table", "audit")
            }:
                raise ValueError("unsupported plugin settings schema")
            schemas = {
                "settings": (("name", "TEXT", 1), ("version", "TEXT", 2),
                             ("checksum", "TEXT", 3), ("revision", "INTEGER", 0),
                             ("values_json", "TEXT", 0), ("updated_at", "REAL", 0)),
                "audit": (("id", "INTEGER", 1), ("name", "TEXT", 0),
                          ("version", "TEXT", 0), ("checksum", "TEXT", 0),
                          ("revision", "INTEGER", 0), ("created_at", "REAL", 0)),
            }
            for table, expected in schemas.items():
                columns = tuple((name, kind.upper(), pk) for _, name, kind, _, _, pk
                                in db.execute(f"PRAGMA table_info({table})"))
                if columns != expected:
                    raise ValueError("unsupported plugin settings columns")

            def identity(name, version, checksum):
                if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", name)
                        or not isinstance(version, str) or not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", version)
                        or not isinstance(checksum, str) or not re.fullmatch(r"[0-9a-f]{64}", checksum)):
                    raise ValueError("invalid plugin settings identity")
                return name, version, checksum

            def timestamp(value):
                if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                    raise ValueError("invalid plugin settings timestamp")

            def unique(pairs):
                result = {}
                for key, value in pairs:
                    if key in result:
                        raise ValueError("duplicate plugin setting")
                    result[key] = value
                return result

            from plugin_registry import (_КЛЮЧ_НАСТРОЙКИ, _СЕКРЕТНЫЕ_ЧАСТИ, _ПРЕДЕЛ_ЦЕЛОГО,
                                         _вариант_настройки)
            current = {}
            for index, row in enumerate(db.execute(
                "SELECT name,version,checksum,revision,values_json,updated_at FROM settings"
            ), 1):
                name, version, checksum, revision, raw, updated = row
                key = identity(name, version, checksum)
                if (index > 1000 or key in current or type(revision) is not int or revision < 1
                        or not isinstance(raw, str) or len(raw.encode("utf-8")) > 4096):
                    raise ValueError("invalid plugin settings row")
                timestamp(updated)
                values = json.loads(raw, object_pairs_hook=unique)
                if (not isinstance(values, dict) or len(values) > 32
                        or json.dumps(values, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False) != raw):
                    raise ValueError("invalid plugin settings values")
                for field, value in values.items():
                    if (not isinstance(field, str) or not _КЛЮЧ_НАСТРОЙКИ.fullmatch(field)
                            or field == "key" or field.startswith("key_") or field.endswith("_key")
                            or any(part in field for part in _СЕКРЕТНЫЕ_ЧАСТИ)
                            or type(value) not in (bool, int, str)
                            or (type(value) is int and abs(value) > _ПРЕДЕЛ_ЦЕЛОГО)
                            or (type(value) is str and not _вариант_настройки(value))):
                        raise ValueError("invalid plugin setting value")
                current[key] = revision
            seen = set()
            for index, row in enumerate(db.execute(
                "SELECT id,name,version,checksum,revision,created_at FROM audit"
            ), 1):
                audit_id, name, version, checksum, revision, created = row
                key = identity(name, version, checksum)
                if (index > 1000 or type(audit_id) is not int or audit_id < 1
                        or type(revision) is not int or revision < 1 or revision > current.get(key, 0)
                        or (key, revision) in seen):
                    raise ValueError("invalid plugin settings audit")
                timestamp(created)
                seen.add((key, revision))
    except (ValueError, TypeError, UnicodeError, RecursionError, sqlite3.Error, OverflowError) as exc:
        raise backup.RuntimeBackupError("Повреждено хранилище настроек плагинов") from exc


def _validate_plugin_events(data):
    backup._validate_sqlite_bytes(data, required=True)
    try:
        with closing(sqlite3.connect(":memory:")) as db:
            db.deserialize(data)
            db.execute("PRAGMA trusted_schema = OFF")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            objects = db.execute(
                "SELECT type,name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name"
            ).fetchall()
            columns = tuple(
                (name, declared_type.upper(), not_null, primary_key)
                for _position, name, declared_type, not_null, _default, primary_key
                in db.execute("PRAGMA table_info(receipts)")
            )
            if version != 0 or objects != [("table", "receipts")] or columns != _PLUGIN_EVENTS_COLUMNS:
                raise ValueError("unsupported plugin event ledger schema")
            rows = db.execute(
                "SELECT plugin,version,source,audit_id,event_key,state,started,result_json FROM receipts"
            )
            for index, row in enumerate(rows, start=1):
                if index > 50_000:
                    raise ValueError("plugin event ledger exceeds its row limit")
                plugin, plugin_version, source, audit_id, event_key, state, started, result_json = row
                if (
                    not isinstance(plugin, str)
                    or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}:[0-9a-f]{64}", plugin) is None
                    or not isinstance(plugin_version, str)
                    or re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", plugin_version) is None
                    or not isinstance(source, str)
                    or re.fullmatch(r"[0-9a-f]{64}", source) is None
                    or type(audit_id) is not int
                    or audit_id < 1
                    or not isinstance(event_key, str)
                    or re.fullmatch(r"[0-9a-f]{64}", event_key) is None
                    or state not in {"running", "review", "done", "skipped"}
                    or isinstance(started, bool)
                    or not isinstance(started, (int, float))
                    or not math.isfinite(started)
                    or started < 0
                ):
                    raise ValueError("invalid plugin event receipt")
                if result_json is not None:
                    if not isinstance(result_json, str) or len(result_json.encode("utf-8")) > 4096:
                        raise ValueError("invalid plugin event result")
                    json.loads(result_json, parse_constant=lambda _value: (_ for _ in ()).throw(ValueError()))
    except (ValueError, TypeError, UnicodeError, sqlite3.Error, OverflowError) as exc:
        raise backup.RuntimeBackupError("Повреждено хранилище событий плагинов") from exc


def _validate_plugin_publishers(data):
    backup._validate_sqlite_bytes(data, required=True, required_tables=_PLUGIN_PUBLISHER_TABLES)
    try:
        with closing(sqlite3.connect(":memory:")) as db:
            db.deserialize(data)
            db.execute("PRAGMA trusted_schema = OFF")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            tables = {row[0] for row in db.execute(
                "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )}
            objects = {tuple(row) for row in db.execute(
                "SELECT type,name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"
            )}
            if (version != 2 or tables != _PLUGIN_PUBLISHER_TABLES
                    or objects != {("table", name) for name in _PLUGIN_PUBLISHER_TABLES}):
                raise ValueError("unsupported publisher trust schema")
            publishers = set()
            for fingerprint, public_key, label, evidence, actor, created, revoked_by, revoked_at in db.execute(
                    "SELECT fingerprint,public_key,label,source_evidence,actor_id,created_at,revoked_by,revoked_at "
                    "FROM trusted_publishers"):
                if (not isinstance(fingerprint, str) or re.fullmatch(r"[0-9a-f]{64}", fingerprint) is None
                        or not isinstance(public_key, bytes) or len(public_key) != 32
                        or sha256(public_key).hexdigest() != fingerprint
                        or not isinstance(label, str) or not label.strip() or len(label) > 120
                        or not isinstance(evidence, str) or not evidence.strip() or len(evidence) > 1000
                        or type(actor) is not int or actor <= 0
                        or isinstance(created, bool) or not isinstance(created, (int, float))
                        or not math.isfinite(created) or created < 0
                        or ((revoked_by is None) != (revoked_at is None))
                        or (revoked_by is not None and (type(revoked_by) is not int or revoked_by <= 0))
                        or (revoked_at is not None and (isinstance(revoked_at, bool)
                            or not isinstance(revoked_at, (int, float)) or not math.isfinite(revoked_at)
                            or revoked_at < 0))):
                    raise ValueError("invalid trusted publisher")
                publishers.add(fingerprint)
                if len(publishers) > 500:
                    raise ValueError("publisher trust store exceeds its row limit")
            signatures = 0
            for name, plugin_version, fingerprint, manifest_hash, package_hash, signature, created in db.execute(
                    "SELECT plugin_name,plugin_version,fingerprint,manifest_sha256,package_sha256,signature,created_at "
                    "FROM plugin_signatures"):
                if (not isinstance(name, str) or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", name) is None
                        or not isinstance(plugin_version, str)
                        or re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", plugin_version) is None
                        or fingerprint not in publishers
                        or not isinstance(manifest_hash, str) or re.fullmatch(r"[0-9a-f]{64}", manifest_hash) is None
                        or not isinstance(package_hash, str) or re.fullmatch(r"[0-9a-f]{64}", package_hash) is None
                        or not isinstance(signature, bytes) or len(signature) != 64
                        or isinstance(created, bool) or not isinstance(created, (int, float))
                        or not math.isfinite(created) or created < 0):
                    raise ValueError("invalid plugin signing evidence")
                signatures += 1
                if signatures > 50_000:
                    raise ValueError("plugin signing evidence exceeds its row limit")
            if db.execute("SELECT count(*) FROM publisher_audit").fetchone()[0] > 1000:
                raise ValueError("publisher audit exceeds its row limit")
            for fingerprint, action, actor, created in db.execute(
                    "SELECT fingerprint,action,actor_id,created_at FROM publisher_audit"):
                if (fingerprint not in publishers or action not in {"доверие добавлено", "доверие отозвано"}
                        or type(actor) is not int or actor <= 0 or isinstance(created, bool)
                        or not isinstance(created, (int, float)) or not math.isfinite(created) or created < 0):
                    raise ValueError("invalid publisher audit entry")
    except (ValueError, TypeError, UnicodeError, sqlite3.Error, OverflowError) as exc:
        raise backup.RuntimeBackupError("Повреждено хранилище доверенных издателей") from exc


def _validate_pricing_schedule(data):
    """Проверить копию без изменения данных или восстановления действующих аренд.

    Любой сохранённый fencing token запрещён, даже если аренда истекла.
    Копию можно повторить после завершения или сброса аренды.
    """
    backup._validate_sqlite_bytes(data, required=True, required_tables={"schedules", "runs"})
    try:
        from services.pricing_schedule import PricingScheduleStore, _config, _identity, _integer, _revision, _ERROR_CODES
        from services.pricing_proposal_history import _decode

        with closing(sqlite3.connect(":memory:")) as db:
            db.deserialize(data)
            db.execute("PRAGMA trusted_schema = OFF")
            objects = set(db.execute("SELECT type,name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"))
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (1, 2) or objects != {
                ("table", "schedules"), ("table", "runs")
            }:
                raise ValueError("unsupported pricing schedule schema")
            with closing(sqlite3.connect(":memory:")) as reference:
                PricingScheduleStore._schema(reference, create=True, target_version=version)
                expected_sql = dict(reference.execute(
                    "SELECT name,sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"
                ))
            actual_sql = dict(db.execute("SELECT name,sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"))
            if actual_sql != expected_sql:
                raise ValueError("unsupported pricing schedule definition")
            schemas = {
                "schedules": (
                    ("id", "INTEGER", 0, None, 1), ("config", "TEXT", 1, None, 0),
                    ("interval_seconds", "INTEGER", 1, None, 0), ("next_due", "INTEGER", 1, None, 0),
                    ("enabled", "INTEGER", 1, None, 0), ("revision", "TEXT", 1, None, 0),
                    ("retry_at", "INTEGER", 1, "0", 0), ("attempts", "INTEGER", 1, "0", 0),
                    ("failures", "INTEGER", 1, "0", 0), ("lease_token", "TEXT", 0, None, 0),
                    ("lease_until", "INTEGER", 0, None, 0)),
                "runs": (
                    ("schedule_id", "INTEGER", 1, None, 1), ("slot", "INTEGER", 1, None, 2),
                    ("completed_at", "INTEGER", 1, None, 0), ("token", "TEXT", 1, None, 0),
                    ("result_revision", "TEXT", 1, None, 0), ("payload", "TEXT", 1, None, 0)),
            }
            if version == 2:
                schemas["schedules"] += (("last_error", "TEXT", 0, None, 0), ("error_at", "INTEGER", 0, None, 0))
            for table, expected in schemas.items():
                columns = tuple((name, kind.upper(), nullable, default, pk)
                                for _, name, kind, nullable, default, pk
                                in db.execute(f"PRAGMA table_info({table})"))
                if columns != expected:
                    raise ValueError("unsupported pricing schedule columns")
            if list(db.execute("PRAGMA foreign_key_list(schedules)")) or list(
                db.execute("PRAGMA foreign_key_list(runs)")
            ) != [(0, 0, "schedules", "schedule_id", "id", "NO ACTION", "NO ACTION", "NONE")]:
                raise ValueError("unsupported pricing schedule relations")
            if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ValueError("invalid pricing schedule relations")
            if version == 2:
                for reason, at, failures in db.execute("SELECT last_error,error_at,failures FROM schedules"):
                    if reason is None:
                        if at is not None:
                            raise ValueError("invalid pricing schedule diagnostic")
                    else:
                        if type(reason) is not str or reason not in _ERROR_CODES or failures < 1:
                            raise ValueError("invalid pricing schedule diagnostic")
                        _integer(at, 0, 253402300799, "invalid pricing schedule diagnostic time")
            schedules = {}
            for row in db.execute(
                "SELECT id,config,interval_seconds,next_due,enabled,revision,retry_at,attempts,failures,"
                "lease_token,lease_until FROM schedules"
            ):
                identity, config, interval, due, enabled, revision, retry_at, attempts, failures, token, until = row
                _identity(identity)
                _integer(interval, 60, 604800, "invalid pricing schedule interval")
                _integer(due, 0, 253402300799, "invalid pricing schedule due")
                _integer(enabled, 0, 1, "invalid pricing schedule state")
                _revision(revision)
                _integer(retry_at, 0, 253402300799, "invalid pricing schedule retry")
                _integer(attempts, 0, 9223372036854775807, "invalid pricing schedule attempts")
                _integer(failures, 0, 9223372036854775807, "invalid pricing schedule failures")
                if (type(config) is not str or _config(config) != config or token is not None or until is not None
                        or (retry_at and (retry_at < due or attempts == 0)) or (not retry_at and attempts != 0)):
                    raise ValueError("invalid pricing schedule or outstanding lease")
                schedules[identity] = due
                if len(schedules) > 100:
                    raise ValueError("too many pricing schedules")
            for identity, slot, completed, token, revision, payload in db.execute(
                "SELECT schedule_id,slot,completed_at,token,result_revision,payload FROM runs"
            ):
                _identity(identity)
                _integer(slot, 0, 253402300799, "invalid pricing schedule slot")
                _integer(completed, slot, 253402300799, "invalid pricing schedule completion")
                _revision(token)
                if (identity not in schedules or schedules[identity] <= slot
                        or type(revision) is not str or not re.fullmatch(r"[0-9a-f]{64}", revision)):
                    raise ValueError("invalid pricing schedule result")
                _decode(payload, revision)
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError, sqlite3.Error, OverflowError) as exc:
        raise backup.RuntimeBackupError(
            "Повреждено расписание цен или в нём осталась аренда. Завершите проверку и повторите копирование"
        ) from exc


def _validate(name, data):
    from services.seller_state_backup import SELLER_FILES, validate_seller_state
    if name in SELLER_FILES:
        validate_seller_state(name, data)
        return
    from services.supplier_snapshot_backup import snapshot_member, validate_snapshot_bytes
    if snapshot_member("var/" + name):
        try:
            validate_snapshot_bytes(data)
        except (ValueError, UnicodeError, RecursionError) as exc:
            raise backup.RuntimeBackupError("Повреждён снимок поставщика") from exc
        return
    if name == _ASF_HISTORY_MEMBER:
        _validate_asf_history(data)
        return
    if name == "pricing-schedule.sqlite3":
        _validate_pricing_schedule(data)
        return
    if name == _LOCAL_AI_MEMBER:
        _validate_local_ai_settings(data)
        return
    if name == _PLUGIN_REGISTRY_MEMBER:
        _validate_plugin_registry(data)
        return
    if name == _PLUGIN_EVENTS_MEMBER:
        _validate_plugin_events(data)
        return
    if name == _PLUGIN_SETTINGS_MEMBER:
        _validate_plugin_settings(data)
        return
    if name == _PLUGIN_PUBLISHERS_MEMBER:
        _validate_plugin_publishers(data)
        return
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
            if name in ("gengine-sources.sqlite3", "littlefox-sources.sqlite3"):
                from services.gengine_sources import GEngineSources
                objects = set(db.execute("SELECT type,name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"))
                rows = db.execute("SELECT id FROM sources").fetchall()
                if objects != {("table", "sources")} or len(rows) > 1 or (rows and rows[0][0] != 1):
                    raise ValueError()
                GEngineSources(None)._read(db)
            elif name == "funpay-reviewed-bindings.sqlite3":
                from services.funpay_reviewed_bindings import validate_history
                validate_history(db)
            elif name == "playerok-reviewed-quantities.sqlite3":
                from services.playerok_reviewed_quantities import validate_history
                validate_history(db)
            elif name == "playerok-listing-quantities.sqlite3":
                from services.playerok_listing_quantities import validate_history
                validate_history(db)
            elif name == "supplier-mappings.sqlite3":
                from buyer_consultant import _unique
                from services.supplier_mapping_store import validate_mappings
                objects = set(db.execute("SELECT type,name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"))
                columns = [(r[1], r[2], r[3], r[5]) for r in db.execute("PRAGMA table_info(mappings)")]
                if objects != {("table", "mappings")} or columns != [
                        ("id", "INTEGER", 0, 1), ("document", "TEXT", 1, 0)]:
                    raise ValueError()
                rows = db.execute("SELECT id,document FROM mappings").fetchall()
                if len(rows) > 1 or (rows and rows[0][0] != 1):
                    raise ValueError()
                for _, payload in rows:
                    if not isinstance(payload, str) or len(payload.encode("utf-8")) > 1024 * 1024:
                        raise ValueError()
                    entries = json.loads(payload, object_pairs_hook=_unique)
                    sources = {item["catalog_source"] for item in entries}
                    validate_mappings(entries, sources)
            elif name == "buyer-faq-staging.sqlite3":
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
            elif name == "pricing-rules.sqlite3":
                from services.pricing_rules import _encode, _valid_revision, validate_pricing_rule
                rows = db.execute("SELECT scope,key,payload,revision,checksum FROM rules").fetchall()
                if len(rows) > 500:
                    raise ValueError()
                for scope, key, payload, revision, checksum in rows:
                    if not isinstance(payload, str) or len(payload) > 4096 or not _valid_revision(revision):
                        raise ValueError()
                    rule = validate_pricing_rule(json.loads(payload))
                    if (scope, key) != (rule["scope"], rule["key"]) or _encode(rule) != (payload, checksum):
                        raise ValueError()
            elif name == "pricing-proposal-history.sqlite3":
                from datetime import datetime
                from services.pricing_proposal_history import _decode, _identity
                rows = db.execute("SELECT id,created_at,revision,payload FROM proposals").fetchall()
                if len(rows) > 1000:
                    raise ValueError()
                for identity, created, revision, payload in rows:
                    _identity(identity)
                    if not isinstance(created, str) or len(created) > 40 or datetime.fromisoformat(created).tzinfo is None:
                        raise ValueError()
                    _decode(payload, revision)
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
    from services.asf_log_diagnostics import (
        _каталог_и_родители_обычные, _сетевой_путь, _точка_перенаправления,
    )
    if _сетевой_путь(project):
        raise backup.RuntimeBackupError("Каталог проекта должен быть локальным")
    history = project / "var" / _ASF_HISTORY_MEMBER
    parent_state = _каталог_и_родители_обычные(history.parent)
    if parent_state is False:
        raise backup.RuntimeBackupError("Недопустимый путь истории ASF")
    if parent_state:
        found = False
        for path in (history, *(history.with_name(history.name + "-" + suffix)
                                for suffix in ("wal", "shm", "journal"))):
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            if _точка_перенаправления(info) or not stat.S_ISREG(info.st_mode):
                raise backup.RuntimeBackupError("Недопустимый файл истории ASF")
            if path == history:
                found = True
        if found:
            result[_ASF_HISTORY_MEMBER] = history
        elif any(history.with_name(history.name + "-" + suffix).exists()
                 for suffix in ("wal", "shm", "journal")):
            raise backup.RuntimeBackupError("Обнаружен журнал истории ASF без базы")
    for name in _SCHEMAS:
        try:
            path = listing_storage_path(project, name, create=False)
        except FileNotFoundError:
            continue
        if name.startswith("seller-"):
            for candidate in (path, *(path.with_name(name + "-" + suffix) for suffix in ("wal", "shm", "journal"))):
                try:
                    info = candidate.lstat()
                except FileNotFoundError:
                    continue
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                        or getattr(info, "st_file_attributes", 0) & 0x400):
                    raise backup.RuntimeBackupError("Недопустимый файл хранилища продавца")
        if path.exists():
            result[name] = path
        elif any(path.with_name(name + "-" + suffix).exists() for suffix in ("wal", "shm", "journal")):
            raise backup.RuntimeBackupError("Обнаружен журнал SQLite без базы")
    ai_path = project / "var" / _LOCAL_AI_MEMBER
    ai_candidates = (ai_path, *(ai_path.with_name(ai_path.name + "-" + suffix)
                                 for suffix in ("wal", "shm", "journal")))
    if any(path.exists() or path.is_symlink() for path in ai_candidates):
        try:
            from services.local_ai_settings import LocalAISettings
            ai_path = LocalAISettings(project)._path()
        except (ValueError, OSError) as exc:
            raise backup.RuntimeBackupError("Хранилище локального AI недоступно") from exc
        if ai_path.exists():
            result[_LOCAL_AI_MEMBER] = ai_path
        else:
            raise backup.RuntimeBackupError("Обнаружен журнал настроек локального AI без базы")
    if (project / "plugin_manager.py").is_file():
        from services.plugin_staging import PluginStaging, _plain

        registry_path = PluginStaging(project)._path()
        if registry_path.exists():
            result[_PLUGIN_REGISTRY_MEMBER] = registry_path
        elif any(registry_path.with_name(registry_path.name + "-" + suffix).exists()
                 for suffix in ("wal", "shm", "journal")):
            raise backup.RuntimeBackupError("Обнаружен журнал хранилища плагинов без базы")
        event_path = registry_path.parent / "plugin-events.sqlite3"
        if event_path.exists() or event_path.is_symlink():
            _plain(event_path)
            if not event_path.is_file():
                raise backup.RuntimeBackupError("Хранилище событий плагинов недоступно")
            result[_PLUGIN_EVENTS_MEMBER] = event_path
        elif any(event_path.with_name(event_path.name + "-" + suffix).exists()
                 for suffix in ("wal", "shm", "journal")):
            raise backup.RuntimeBackupError("Обнаружен журнал хранилища событий без базы")
        settings_path = registry_path.parent / "plugin-settings.sqlite3"
        if settings_path.exists() or settings_path.is_symlink():
            _plain(settings_path)
            if not settings_path.is_file() or settings_path.stat().st_nlink != 1:
                raise backup.RuntimeBackupError("Хранилище настроек плагинов недоступно")
            result[_PLUGIN_SETTINGS_MEMBER] = settings_path
        elif any(settings_path.with_name(settings_path.name + "-" + suffix).exists()
                 for suffix in ("wal", "shm", "journal")):
            raise backup.RuntimeBackupError("Обнаружен журнал настроек плагинов без базы")
        from services.plugin_publisher_trust import PluginPublisherTrustStore

        trust_path = PluginPublisherTrustStore(project)._path()
        if trust_path.exists():
            result[_PLUGIN_PUBLISHERS_MEMBER] = trust_path
        elif any(trust_path.with_name(trust_path.name + "-" + suffix).exists()
                 for suffix in ("wal", "shm", "journal")):
            raise backup.RuntimeBackupError("Обнаружен журнал списка доверенных издателей без базы")
    from services.supplier_snapshot_backup import snapshot_paths
    try:
        result.update(snapshot_paths(project))
    except (ValueError, OSError, UnicodeError, RecursionError, sqlite3.Error) as exc:
        raise backup.RuntimeBackupError("Не удалось проверить закреплённые снимки поставщиков") from exc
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
        from services.supplier_snapshot_backup import snapshot_member, read_snapshot, validate_snapshot_links
        for name, path in paths.items():
            if snapshot_member("var/" + name):
                continue
            db = stack.enter_context(closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.1)))
            db.execute("PRAGMA query_only = ON")
            observers.append((db, db.execute("PRAGMA data_version").fetchone()[0]))
        deadline = backup._monotonic() + backup._SQLITE_COPY_TIMEOUT_SECONDS
        for name, path in paths.items():
            if snapshot_member("var/" + name):
                data = read_snapshot(project, name)
            else:
                data, _version = backup._copy_sqlite_bytes(path, deadline)
            _validate(name, data)
            files.append(("var/" + name, data))
        try:
            validate_snapshot_links(dict(files))
        except (ValueError, TypeError, UnicodeError, RecursionError, sqlite3.Error) as exc:
            raise backup.RuntimeBackupError("Связи снимков поставщиков не подтверждены") from exc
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
    reserved_names = {*_SCHEMAS, _LOCAL_AI_MEMBER, "asf-command-history.sqlite3", "plugin-events.sqlite3", "plugin-settings.sqlite3", "plugins.sqlite3", "trusted-publishers.sqlite3"}
    if output.name in reserved_names or any(output.name == name + "-" + suffix for name in reserved_names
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
    from services.supplier_snapshot_backup import snapshot_member
    files, _manifest = backup._archive_members(backup._decrypt_backup(archive, passphrase))
    if not files or any(path not in _MEMBERS and not snapshot_member(path) for path, _ in files):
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
