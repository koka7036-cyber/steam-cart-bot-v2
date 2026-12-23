"""Локальные метки профилей Steam, отделённые от конфигурации аккаунтов."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import unicodedata
from pathlib import Path
from typing import Iterable, Any


_VERSION = 1
_MAX_PROFILE_NAME = 80
_MAX_GROUP = 64
_MAX_ROLE = 48


class SteamAccountMetadataStorageError(ValueError):
    """Повреждённое или недоступное локальное хранилище меток."""


class SteamAccountMetadataInputError(ValueError):
    """Неподдерживаемые имя профиля или значение метки."""


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise SteamAccountMetadataStorageError("Локальные группы Steam содержат повторяющийся ключ.")
        result[key] = value
    return result


def _clean_text(value: Any, *, label: str, limit: int, required: bool = False) -> str:
    if not isinstance(value, str):
        raise SteamAccountMetadataInputError(f"Поле «{label}» должно быть текстом.")
    cleaned = value.strip()
    if required and not cleaned:
        raise SteamAccountMetadataInputError("Имя профиля Steam не задано.")
    if len(cleaned) > limit:
        raise SteamAccountMetadataInputError(f"Поле «{label}» слишком длинное.")
    if any(
        ord(char) < 32 or 127 <= ord(char) <= 159 or unicodedata.category(char) == "Cs"
        for char in cleaned
    ):
        raise SteamAccountMetadataInputError(f"Поле «{label}» содержит управляющий символ.")
    return cleaned


def нормализовать_метки(group: str, role: str) -> tuple[str, str]:
    """Общие ограничения на имена групп и ролей без обращения к хранилищу."""
    return (
        _clean_text(group, label="группа", limit=_MAX_GROUP),
        _clean_text(role, label="роль", limit=_MAX_ROLE),
    )


class SteamAccountMetadataStore:
    """Хранит только группу/роль и привязывает их к актуальным профилям."""

    def __init__(self, path: str | Path):
        self._path = Path(path)
        self._lock = threading.RLock()

    def _read_all(self) -> dict[str, dict[str, str]]:
        if self._path.is_symlink():
            raise SteamAccountMetadataStorageError("Файл локальных групп Steam не может быть ссылкой.")
        try:
            raw = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except OSError as error:
            raise SteamAccountMetadataStorageError("Не удалось прочитать локальные группы Steam.") from error
        try:
            data = json.loads(raw, object_pairs_hook=_reject_duplicate_keys)
        except (json.JSONDecodeError, UnicodeDecodeError, SteamAccountMetadataStorageError) as error:
            raise SteamAccountMetadataStorageError("Файл локальных групп Steam повреждён.") from error
        if (
            not isinstance(data, dict)
            or set(data) != {"version", "accounts"}
            or type(data.get("version")) is not int
            or data["version"] != _VERSION
            or not isinstance(data.get("accounts"), dict)
        ):
            raise SteamAccountMetadataStorageError("Файл локальных групп Steam имеет неизвестный формат.")
        result: dict[str, dict[str, str]] = {}
        for raw_name, raw_metadata in data["accounts"].items():
            name = _clean_text(raw_name, label="имя профиля", limit=_MAX_PROFILE_NAME, required=True)
            if not isinstance(raw_metadata, dict) or set(raw_metadata) != {"группа", "роль"}:
                raise SteamAccountMetadataStorageError("Файл локальных групп Steam содержит некорректный профиль.")
            group = _clean_text(raw_metadata["группа"], label="группа", limit=_MAX_GROUP)
            role = _clean_text(raw_metadata["роль"], label="роль", limit=_MAX_ROLE)
            if group or role:
                result[name] = {"группа": group, "роль": role}
        return result

    def read(self, profile_names: Iterable[str]) -> dict[str, dict[str, str]]:
        allowed = {
            _clean_text(name, label="имя профиля", limit=_MAX_PROFILE_NAME, required=True)
            for name in profile_names
        }
        with self._lock:
            return {
                name: metadata
                for name, metadata in self._read_all().items()
                if name in allowed
            }

    def save(
        self,
        profile_name: str,
        group: str,
        role: str,
        allowed_profiles: Iterable[str],
    ) -> dict[str, str]:
        name = _clean_text(
            profile_name, label="имя профиля", limit=_MAX_PROFILE_NAME, required=True,
        )
        cleaned_group, cleaned_role = нормализовать_метки(group, role)
        allowed = {
            _clean_text(item, label="имя профиля", limit=_MAX_PROFILE_NAME, required=True)
            for item in allowed_profiles
        }
        if name not in allowed:
            raise SteamAccountMetadataInputError("Профиль Steam не найден в текущей конфигурации.")

        with self._lock:
            accounts = self.read(allowed)
            if cleaned_group or cleaned_role:
                accounts[name] = {"группа": cleaned_group, "роль": cleaned_role}
            else:
                accounts.pop(name, None)
            if not self._path.parent.is_dir():
                raise SteamAccountMetadataStorageError("Каталог локальных данных недоступен.")
            payload = json.dumps(
                {"version": _VERSION, "accounts": accounts},
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ) + "\n"
            temporary_path: str | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    newline="\n",
                    dir=self._path.parent,
                    prefix=f".{self._path.name}.",
                    suffix=".tmp",
                    delete=False,
                ) as temporary:
                    temporary_path = temporary.name
                    temporary.write(payload)
                    temporary.flush()
                    os.fsync(temporary.fileno())
                os.replace(temporary_path, self._path)
            except OSError as error:
                if temporary_path:
                    try:
                        os.unlink(temporary_path)
                    except OSError:
                        pass
                raise SteamAccountMetadataStorageError("Не удалось сохранить локальные группы Steam.") from error
            return {"группа": cleaned_group, "роль": cleaned_role}
