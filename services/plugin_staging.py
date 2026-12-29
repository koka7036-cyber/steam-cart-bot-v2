"""Проектное хранилище подготовки расширений. Код расширений не исполняется."""
from __future__ import annotations

from pathlib import Path
import re
import sqlite3
import json
from hashlib import sha256
from contextlib import closing

from plugin_manager import МенеджерМодулей, МАКСИМАЛЬНЫЙ_РАЗМЕР_ПАКЕТА
from plugin_registry import ОшибкаМодуля

LOCAL_OPERATOR = 1
_CONTEXT = b"SteamCartManager/plugin-manifest/v1\x00"
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z", re.ASCII)
_VERSION = re.compile(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}\Z", re.ASCII)


def _plain(path: Path) -> None:
    info = path.lstat()
    if path.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError("Ссылки в пути хранилища запрещены")


def plugin_manifest_message(manifest) -> bytes:
    return _CONTEXT + МенеджерМодулей._manifest_json(manifest).encode("utf-8")


def verify_plugin_signature(manifest, signature: bytes, public_key: bytes) -> bool:
    return verify_plugin_signature_message(plugin_manifest_message(manifest), signature, public_key)


def verify_plugin_signature_message(message: bytes, signature: bytes, public_key: bytes) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    if not isinstance(message, bytes) or not isinstance(signature, bytes) or len(signature) != 64:
        return False
    if not isinstance(public_key, bytes) or len(public_key) != 32:
        return False
    try:
        Ed25519PublicKey.from_public_bytes(public_key).verify(signature, message)
        return True
    except (ValueError, InvalidSignature):
        return False


class PluginStaging:
    def __init__(self, project: Path, *, trading_db: Path | None = None):
        self.root = project.resolve(strict=True)
        self.trading_db = Path(trading_db) if trading_db is not None else None
        if not (self.root / "plugin_manager.py").is_file():
            raise ValueError("Каталог проекта не подтверждён")
        from services.plugin_publisher_trust import PluginPublisherTrustStore
        self.publishers = PluginPublisherTrustStore(self.root)

    def _path(self, *, create=False) -> Path:
        path = self.root
        for component in ("var", "plugin-staging"):
            path = path / component
            if create:
                path.mkdir(exist_ok=True)
            if path.exists() or path.is_symlink():
                _plain(path)
                if not path.is_dir():
                    raise ValueError("Некорректный каталог подготовки")
        path = path / "plugins.sqlite3"
        if path.exists() or path.is_symlink():
            _plain(path)
            if not path.is_file():
                raise ValueError("Некорректное хранилище модулей")
        return path

    def snapshot(self):
        path = self._path()
        if not path.is_file():
            return {"доступность": "не настроена", "модули": [], "скрыто": 0,
                    "доверенные_издатели": self.publishers.snapshot()}
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise ValueError("Неподдерживаемая версия хранилища")
            total = db.execute("SELECT count(*) FROM plugin_current").fetchone()[0]
            rows = db.execute(
                "SELECT c.name,c.active_version,c.enabled,v.manifest_json,v.package_sha256,"
                "CASE WHEN length(v.package)<=? THEN v.package ELSE NULL END "
                "FROM plugin_current c LEFT JOIN plugin_versions v ON v.name=c.name AND v.version=c.active_version "
                "ORDER BY c.name LIMIT 30", (МАКСИМАЛЬНЫЙ_РАЗМЕР_ПАКЕТА,),
            )
            modules = []
            for name, version, enabled, raw, checksum, package in rows:
                if not isinstance(name, str) or not _NAME.fullmatch(name) or not isinstance(version, str) or not _VERSION.fullmatch(version):
                    continue
                valid = False
                manifest = None
                try:
                    manifest = json.loads(raw)
                    valid = (isinstance(manifest, dict) and manifest.get("название") == name
                             and manifest.get("версия") == version and type(enabled) is int and enabled in (0, 1)
                             and isinstance(package, bytes) and bool(package) and sha256(package).hexdigest() == checksum
                             and manifest.get("контрольная_сумма", "").lower() == checksum)
                except (TypeError, ValueError, AttributeError):
                    pass
                signature_verified = False
                parsed_manifest = None
                if valid and isinstance(package, bytes):
                    try:
                        parsed_manifest = МенеджерМодулей._manifest_from_json(raw)
                        signature_verified = self.publishers.verify_plugin_signature(
                            name, version, plugin_manifest_message(parsed_manifest), package,
                        )
                    except (ValueError, TypeError):
                        valid = False
                modules.append({"название": name, "версия": version, "включён": enabled == 1,
                                "целостность": "проверена" if valid else "повреждена", "код_исполняется": False,
                                "подпись_издателя": "подтверждена" if signature_verified else "не подтверждена",
                                "события": list(parsed_manifest.события) if signature_verified and parsed_manifest else [],
                                "подписка_запрошена": bool(signature_verified and parsed_manifest
                                                          and "events.subscribe" in parsed_manifest.права),
                                "настройки_доступны": bool(signature_verified and isinstance(manifest, dict)
                                                         and isinstance(manifest.get("настройки"), list)
                                                         and manifest["настройки"]),
                                "подписка_доступна": bool(self.trading_db is not None and self.trading_db.is_file()
                                                         and valid and signature_verified and enabled == 1
                                                         and isinstance(manifest, dict)
                                                         and isinstance(manifest.get("права"), list)
                                                         and "events.subscribe" in manifest["права"] )})
        return {"доступность": "доступна", "модули": modules, "скрыто": total - len(modules),
                "доверенные_издатели": self.publishers.snapshot()}

    def _manager(self, name, version, actor_id, actions):
        if (not isinstance(name, str) or not _NAME.fullmatch(name)
                or not isinstance(version, str) or not _VERSION.fullmatch(version)
                or type(actor_id) is not int or actor_id <= 0):
            raise ValueError("Некорректные параметры модуля")
        path = self._path()
        if not path.is_file():
            raise ValueError("Хранилище подготовки отсутствует")
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise ValueError("Неподдерживаемая версия хранилища")
            db.execute("SELECT name,active_version,enabled FROM plugin_current LIMIT 0")
            db.execute("SELECT name,version,manifest_json,package,package_sha256 FROM plugin_versions LIMIT 0")
        return МенеджерМодулей(path, authorize=lambda actor, action, _name: actor == actor_id and action in actions,
                               verify_source=lambda *_: False)

    def _after_change(self):
        try:
            return self.snapshot()
        except (ValueError, OSError):
            return {"доступность": "неизвестна", "модули": (), "скрыто": 0}

    def change_state(self, name: str, version: str, enabled: bool, *, actor_id: int = LOCAL_OPERATOR):
        if type(enabled) is not bool:
            raise ValueError("Некорректное состояние модуля")
        if enabled:
            with self.publishers.operation_guard():
                self._verified_package(name, version)
                manager = self._manager(name, version, actor_id, {"включение", "отключение"})
                manager.включить(name, actor_id=actor_id, expected_version=version)
        else:
            manager = self._manager(name, version, actor_id, {"включение", "отключение"})
            manager.отключить(name, actor_id=actor_id, expected_version=version)
        return self._after_change()

    def preview(self, name: str, version: str) -> dict:
        """Проверяет только выбранную версию в проектном хранилище."""
        from services.plugin_wasm_runner import run_plugin_preview
        package, workspace, manifest = self._verified_package(name, version, include_manifest=True)
        if manifest.настройки:
            from services.plugin_settings import configured_event
            event = configured_event(self, name, version, package, {"type": "plugin.preview", "payload": {}})
            return run_plugin_preview(package, workspace, event=event)
        return run_plugin_preview(package, workspace)

    def _verify_stored_signature(self, name: str, version: str, raw: str, checksum: str, package: bytes):
        if (not isinstance(name, str) or not _NAME.fullmatch(name)
                or not isinstance(version, str) or not _VERSION.fullmatch(version)):
            raise ValueError("Некорректное имя или версия модуля")
        try:
            manifest = МенеджерМодулей._manifest_from_json(raw)
        except (ValueError, TypeError, KeyError) as exc:
            raise ValueError("Манифест модуля некорректен") from exc
        if (not isinstance(package, bytes) or not package or len(package) > МАКСИМАЛЬНЫЙ_РАЗМЕР_ПАКЕТА
                or sha256(package).hexdigest() != checksum
                or manifest.название != name or manifest.версия != version
                or manifest.контрольная_сумма.lower() != checksum
                or МенеджерМодулей._manifest_json(manifest) != raw):
            raise ValueError("Целостность модуля не подтверждена")
        if not self.publishers.verify_plugin_signature(
                name, version, plugin_manifest_message(manifest), package):
            raise ValueError("Подпись модуля не подтверждена доверенным издателем")
        return manifest

    def _verified_package(self, name: str, version: str, *, subscription=False, include_manifest=False):
        from services.plugin_wasm_worker import MAX_MODULE

        if (not isinstance(name, str) or not _NAME.fullmatch(name)
                or not isinstance(version, str) or not _VERSION.fullmatch(version)):
            raise ValueError("Некорректное имя или версия модуля")
        path = self._path()
        if not path.is_file():
            raise ValueError("Хранилище подготовки отсутствует")
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise ValueError("Неподдерживаемая версия хранилища")
            row = db.execute(
                "SELECT v.manifest_json,v.package_sha256,CASE WHEN length(v.package)<=? THEN v.package END,c.enabled "
                "FROM plugin_current c JOIN plugin_versions v ON v.name=c.name AND v.version=c.active_version "
                "WHERE c.name=? AND c.active_version=?", (MAX_MODULE, name, version),
            ).fetchone()
        if row is None:
            raise ValueError("Версия модуля не найдена")
        raw, checksum, package, enabled = row
        if not isinstance(package, bytes) or len(package) > MAX_MODULE:
            raise ValueError("Размер модуля превышает предел изолированного запуска")
        manifest = self._verify_stored_signature(name, version, raw, checksum, package)
        if subscription and (enabled != 1 or "events.subscribe" not in manifest.права):
            raise ValueError("Модуль не включён или не имеет права подписки")
        return (package, path.parent, manifest) if include_manifest else (package, path.parent)

    def replay_events(self, name: str, version: str, *, limit: int = 3):
        from services.plugin_event_replay import replay_events
        if self.trading_db is None:
            raise ValueError("История ядра не подключена")
        return replay_events(self, name, version, self.trading_db, limit=limit)

    def skip_event(self, name: str, version: str, key: str):
        from services.plugin_event_replay import skip_event
        if self.trading_db is None:
            raise ValueError("История ядра не подключена")
        skip_event(self, name, version, self.trading_db, key)

    def recover(self, name: str, version: str, action: str, *, actor_id: int = LOCAL_OPERATOR):
        if action not in {"rollback", "remove"}:
            raise ValueError("Неизвестное действие")
        if action == "rollback":
            with self.publishers.operation_guard():
                path = self._path()
                if not path.is_file():
                    raise ValueError("Хранилище подготовки отсутствует")
                with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
                    if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                        raise ValueError("Неподдерживаемая версия хранилища")
                    candidate = db.execute(
                        "SELECT v.version,v.manifest_json,v.package_sha256,v.package FROM plugin_current c "
                        "JOIN plugin_versions v ON v.name=c.name WHERE c.name=? AND v.version<>c.active_version "
                        "ORDER BY v.installed_at DESC,v.version DESC LIMIT 1", (name,),
                    ).fetchone()
                if candidate is None:
                    raise ValueError("Нет предыдущей версии для отката")
                self._verify_stored_signature(name, candidate[0], candidate[1], candidate[2], candidate[3])
                manager = self._manager(name, version, actor_id, {"откат"})
                manager.откатить(name, actor_id=actor_id, expected_version=version)
        else:
            manager = self._manager(name, version, actor_id, {"удаление"})
            manager.удалить(name, actor_id=actor_id, expected_version=version)
        return self._after_change()

    def audit(self):
        path = self._path()
        if not path.is_file():
            return []
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise ValueError("Неподдерживаемая версия хранилища")
            rows = db.execute("SELECT plugin_name,action,actor_id,version FROM plugin_audit ORDER BY id DESC LIMIT 50").fetchall()
        return [{"name": name, "action": action, "actor_id": actor, "version": version}
                for name, action, actor, version in rows if isinstance(name, str) and _NAME.fullmatch(name)
                and action in {"установка", "обновление", "включение", "отключение", "откат", "удаление"}
                and type(actor) is int and actor > 0 and isinstance(version, str) and _VERSION.fullmatch(version)]

    def trust_publisher(self, public_key: bytes, *, label: str, source_evidence: str,
                        actor_id: int = LOCAL_OPERATOR, confirm: bool = False) -> dict:
        return self.publishers.add(public_key, label=label, source_evidence=source_evidence,
                                   actor_id=actor_id, confirm=confirm)

    def revoke_publisher(self, fingerprint: str, *, actor_id: int = LOCAL_OPERATOR,
                         confirm: bool = False) -> None:
        self.publishers.revoke(fingerprint, actor_id=actor_id, confirm=confirm)

    def publisher_audit(self):
        return self.publishers.audit()

    def import_signed(self, manifest, package: bytes, signature: bytes, public_key: bytes, *, update=False):
        if not _NAME.fullmatch(manifest.название) or not _VERSION.fullmatch(manifest.версия):
            raise ОшибкаМодуля("Некорректное имя или версия модуля подготовки")
        if not self.publishers.trusts(public_key):
            raise ОшибкаМодуля("Ключ издателя не закреплён в списке доверенных")
        if not verify_plugin_signature(manifest, signature, public_key):
            raise ОшибкаМодуля("Подпись источника не подтверждена")
        path = self._path(create=True)
        manager = МенеджерМодулей(path, authorize=lambda actor, action, _name: actor == LOCAL_OPERATOR
                                  and action in {"установка", "обновление"},
                                  verify_source=lambda item, _: verify_plugin_signature(item, signature, public_key))
        action = manager.обновить if update else manager.установить
        action(manifest, package, actor_id=LOCAL_OPERATOR)
        self.publishers.store_signature(
            manifest.название, manifest.версия, plugin_manifest_message(manifest), package, signature, public_key,
        )
        return self.snapshot()
