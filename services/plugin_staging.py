"""Проектное хранилище подготовки расширений. Код расширений не исполняется."""
from __future__ import annotations

from pathlib import Path
import re

from plugin_manager import МенеджерМодулей, прочитать_состояние_модулей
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
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        Ed25519PublicKey.from_public_bytes(public_key).verify(signature, plugin_manifest_message(manifest))
        return True
    except (ValueError, InvalidSignature):
        return False


class PluginStaging:
    def __init__(self, project: Path):
        self.root = project.resolve(strict=True)
        if not (self.root / "plugin_manager.py").is_file():
            raise ValueError("Каталог проекта не подтверждён")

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
        return прочитать_состояние_модулей(self._path())

    def change_state(self, name: str, version: str, enabled: bool, *, actor_id: int = LOCAL_OPERATOR):
        if (not isinstance(name, str) or not _NAME.fullmatch(name)
                or not isinstance(version, str) or not _VERSION.fullmatch(version) or type(enabled) is not bool
                or type(actor_id) is not int or actor_id <= 0):
            raise ValueError("Некорректные параметры модуля")
        path = self._path()
        if not path.is_file() or self.snapshot()["доступность"] != "доступна":
            raise ValueError("Хранилище подготовки отсутствует или повреждено")
        manager = МенеджерМодулей(path, authorize=lambda actor, action, _name: actor == actor_id
                                  and action in {"включение", "отключение"},
                                  verify_source=lambda *_: False)
        change = manager.включить if enabled else manager.отключить
        change(name, actor_id=actor_id, expected_version=version)
        return self.snapshot()

    def import_signed(self, manifest, package: bytes, signature: bytes, public_key: bytes, *, update=False):
        if not _NAME.fullmatch(manifest.название) or not _VERSION.fullmatch(manifest.версия):
            raise ОшибкаМодуля("Некорректное имя или версия модуля подготовки")
        if not verify_plugin_signature(manifest, signature, public_key):
            raise ОшибкаМодуля("Подпись источника не подтверждена")
        path = self._path(create=True)
        manager = МенеджерМодулей(path, authorize=lambda actor, action, _name: actor == LOCAL_OPERATOR
                                  and action in {"установка", "обновление"},
                                  verify_source=lambda item, _: verify_plugin_signature(item, signature, public_key))
        action = manager.обновить if update else manager.установить
        action(manifest, package, actor_id=LOCAL_OPERATOR)
        return self.snapshot()
