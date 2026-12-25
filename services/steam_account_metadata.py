"""Локальные метки профилей Steam, отделённые от конфигурации аккаунтов."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
import threading
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping


_VERSION = 2
_MAX_PROFILE_NAME = 80
_MAX_GROUP = 64
_MAX_ROLE = 48


class КонфликтМетокSteam(ValueError):
    """Профиль или метки изменились после получения снимка."""


def версия_меток_steam(name: str, account: Mapping[str, Any]) -> str:
    """Версия относится только к привязке аккаунта и его организационным меткам."""
    legacy = account.get("старые_метки", {})
    if not isinstance(legacy, Mapping):
        legacy = {}
    fields = [
        name.strip(), account["steam_id"].strip(), account["asf_bot"].strip(),
        account.get("группа", "").strip(), account.get("роль", "").strip(),
        legacy.get("группа", ""), legacy.get("роль", ""),
    ]
    data = json.dumps(fields, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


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
    """Хранит метки с привязкой к паре SteamID64 и учётной записи ASF."""

    def __init__(self, path: str | Path):
        self._path = Path(path)
        self._lock = threading.RLock()

    @property
    def legacy_backup_path(self) -> Path:
        return self._path.with_name(self._path.name + ".v1-backup")

    @staticmethod
    def _labels(source: Any) -> dict[str, dict[str, str]]:
        if not isinstance(source, dict):
            raise SteamAccountMetadataStorageError("Файл локальных групп Steam содержит некорректный список.")
        result: dict[str, dict[str, str]] = {}
        for raw_name, raw_metadata in source.items():
            try:
                name = _clean_text(raw_name, label="имя профиля", limit=_MAX_PROFILE_NAME, required=True)
                if name in result:
                    raise SteamAccountMetadataStorageError("Имена профилей Steam повторяются после нормализации.")
                if not isinstance(raw_metadata, dict) or set(raw_metadata) != {"группа", "роль"}:
                    raise SteamAccountMetadataStorageError("Файл локальных групп Steam содержит некорректный профиль.")
                group, role = нормализовать_метки(raw_metadata["группа"], raw_metadata["роль"])
            except SteamAccountMetadataInputError as error:
                raise SteamAccountMetadataStorageError("Файл локальных групп Steam содержит некорректное значение.") from error
            result[name] = {"группа": group, "роль": role}
        return result

    @staticmethod
    def _identity(steam_id: str, asf_bot: str) -> str:
        value = json.dumps([steam_id, asf_bot], ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    @staticmethod
    def _bindings(source: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, str]]:
        if not isinstance(source, Mapping):
            raise SteamAccountMetadataInputError("Привязки профилей Steam недоступны.")
        result: dict[str, dict[str, str]] = {}
        identities: set[str] = set()
        for raw_name, account in source.items():
            name = _clean_text(raw_name, label="имя профиля", limit=_MAX_PROFILE_NAME, required=True)
            if name in result:
                raise SteamAccountMetadataInputError("Имена профилей Steam повторяются после нормализации.")
            if not isinstance(account, Mapping):
                raise SteamAccountMetadataInputError("Привязка профиля Steam задана некорректно.")
            steam_id = _clean_text(account.get("steam_id"), label="SteamID64", limit=32, required=True)
            asf_bot = _clean_text(account.get("asf_bot"), label="бот ASF", limit=80, required=True)
            identity = SteamAccountMetadataStore._identity(steam_id, asf_bot)
            if identity in identities:
                raise SteamAccountMetadataInputError("Два профиля Steam используют одну привязку SteamID64 и ASF.")
            identities.add(identity)
            result[name] = {"steam_id": steam_id, "asf_bot": asf_bot}
        return result

    @contextmanager
    def _writer_lock(self):
        lock_path = self._path.with_name(f".{self._path.name}.lock")
        descriptor: int | None = None
        locked = False
        try:
            flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(lock_path, flags, 0o600)
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or not os.path.samestat(info, os.lstat(lock_path)):
                raise SteamAccountMetadataStorageError("Файл блокировки локальных групп Steam задан некорректно.")
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(descriptor, msvcrt.LK_LOCK, 1)
            else:
                import fcntl

                fcntl.flock(descriptor, fcntl.LOCK_EX)
            locked = True
            yield
        except SteamAccountMetadataStorageError:
            raise
        except (ImportError, OSError) as error:
            raise SteamAccountMetadataStorageError("Не удалось заблокировать локальные группы Steam для записи.") from error
        finally:
            if descriptor is not None:
                if locked:
                    try:
                        if os.name == "nt":
                            import msvcrt

                            os.lseek(descriptor, 0, os.SEEK_SET)
                            msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
                        else:
                            import fcntl

                            fcntl.flock(descriptor, fcntl.LOCK_UN)
                    except OSError:
                        pass
                os.close(descriptor)

    def _read_document(self):
        if self._path.is_symlink():
            raise SteamAccountMetadataStorageError("Файл локальных групп Steam не может быть ссылкой.")
        try:
            raw = self._path.read_bytes()
        except FileNotFoundError:
            return _VERSION, {}, {}, None
        except OSError as error:
            raise SteamAccountMetadataStorageError("Не удалось прочитать локальные группы Steam.") from error
        try:
            data = json.loads(raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys)
        except (ValueError, UnicodeDecodeError, RecursionError) as error:
            raise SteamAccountMetadataStorageError("Файл локальных групп Steam повреждён.") from error
        if not isinstance(data, dict) or type(data.get("version")) is not int:
            raise SteamAccountMetadataStorageError("Файл локальных групп Steam имеет неизвестный формат.")
        if data["version"] == 1 and set(data) == {"version", "accounts"}:
            return 1, {}, self._labels(data["accounts"]), raw
        if data["version"] != _VERSION or set(data) != {"version", "accounts", "legacy"}:
            raise SteamAccountMetadataStorageError("Файл локальных групп Steam имеет неизвестный формат.")
        if not isinstance(data["accounts"], dict):
            raise SteamAccountMetadataStorageError("Файл локальных групп Steam содержит некорректные привязки.")

        accounts: dict[str, dict[str, str]] = {}
        identities: set[str] = set()
        for key, row in data["accounts"].items():
            if (
                not isinstance(key, str) or len(key) != 64
                or any(char not in "0123456789abcdef" for char in key)
                or not isinstance(row, dict)
                or set(row) != {"профиль", "steam_id", "asf_bot", "группа", "роль"}
            ):
                raise SteamAccountMetadataStorageError("Файл локальных групп Steam содержит некорректную привязку.")
            try:
                name = _clean_text(row["профиль"], label="имя профиля", limit=_MAX_PROFILE_NAME, required=True)
                steam_id = _clean_text(row["steam_id"], label="SteamID64", limit=32, required=True)
                asf_bot = _clean_text(row["asf_bot"], label="бот ASF", limit=80, required=True)
                group, role = нормализовать_метки(row["группа"], row["роль"])
            except SteamAccountMetadataInputError as error:
                raise SteamAccountMetadataStorageError("Файл локальных групп Steam содержит некорректную привязку.") from error
            identity = self._identity(steam_id, asf_bot)
            if key != identity or identity in identities:
                raise SteamAccountMetadataStorageError("Файл локальных групп Steam содержит неоднозначную привязку.")
            identities.add(identity)
            accounts[key] = {"профиль": name, "steam_id": steam_id, "asf_bot": asf_bot,
                             "группа": group, "роль": role}
        legacy = self._labels(data["legacy"])
        return _VERSION, accounts, legacy, raw

    def read(self, profile_bindings: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
        bindings = self._bindings(profile_bindings)
        with self._lock:
            _, accounts, legacy, _ = self._read_document()
            result: dict[str, dict[str, Any]] = {}
            for name, binding in bindings.items():
                record = accounts.get(self._identity(binding["steam_id"], binding["asf_bot"]))
                group = record["группа"] if record else ""
                role = record["роль"] if record else ""
                old_labels = legacy.get(name)
                if group or role or old_labels and (old_labels["группа"] or old_labels["роль"]):
                    result[name] = {"группа": group, "роль": role}
                    if old_labels and (old_labels["группа"] or old_labels["роль"]):
                        result[name]["старые_метки"] = old_labels
            return result

    def read_legacy(self) -> dict[str, dict[str, str]]:
        """Прочитать неподтверждённые метки по исходным именам без привязки и записи."""
        with self._lock:
            _, _, legacy, _ = self._read_document()
            return {name: dict(labels) for name, labels in legacy.items()}

    def _preserve_v1(self, raw: bytes) -> None:
        backup = self.legacy_backup_path
        if backup.is_symlink():
            raise SteamAccountMetadataStorageError("Резервная копия меток v1 не может быть ссылкой.")
        if backup.exists():
            if backup.read_bytes() == raw:
                return
            raise SteamAccountMetadataStorageError("Уже существует другая резервная копия меток v1.")
        temp_path: str | None = None
        info: os.stat_result | None = None
        try:
            with tempfile.NamedTemporaryFile(mode="wb", dir=self._path.parent,
                    prefix=f".{backup.name}.", suffix=".tmp", delete=False) as temporary:
                info = os.fstat(temporary.fileno())
                temp_path = temporary.name
                temporary.write(raw)
                temporary.flush()
                os.fsync(temporary.fileno())
            try:
                os.link(temp_path, backup)
            except PermissionError:
                # The Windows app sandbox may deny hard links even within one
                # directory. Windows os.rename is still atomic and refuses to
                # replace an existing destination, so it preserves the same
                # no-overwrite guarantee for this fallback.
                if os.name != "nt":
                    raise
                try:
                    os.rename(temp_path, backup)
                except FileExistsError:
                    if backup.is_symlink() or backup.read_bytes() != raw:
                        raise SteamAccountMetadataStorageError(
                            "Уже существует другая резервная копия меток v1."
                        )
                else:
                    temp_path = None
            except FileExistsError:
                if backup.is_symlink() or backup.read_bytes() != raw:
                    raise SteamAccountMetadataStorageError("Уже существует другая резервная копия меток v1.")
        except OSError as error:
            raise SteamAccountMetadataStorageError("Не удалось сохранить исходный файл меток v1.") from error
        finally:
            if temp_path is not None and info is not None:
                try:
                    if os.path.samestat(info, os.lstat(temp_path)):
                        os.unlink(temp_path)
                except OSError:
                    pass

    def save(self, profile_name: str, group: str, role: str,
             profile_bindings: Mapping[str, Mapping[str, Any]], *,
             accept_legacy: bool = False,
             legacy_name: str | None = None,
             expected_legacy: Mapping[str, str] | None = None,
             before_replace: Callable[[], object] | None = None) -> dict[str, str]:
        name = _clean_text(profile_name, label="имя профиля", limit=_MAX_PROFILE_NAME, required=True)
        cleaned_group, cleaned_role = нормализовать_метки(group, role)
        if type(accept_legacy) is not bool:
            raise SteamAccountMetadataInputError("Подтверждение старых меток задано некорректно.")
        if not accept_legacy and (legacy_name is not None or expected_legacy is not None):
            raise SteamAccountMetadataInputError("Источник старых меток требует подтверждения.")
        if legacy_name is not None:
            legacy_name = _clean_text(legacy_name, label="исходное имя профиля", limit=_MAX_PROFILE_NAME, required=True)
            if expected_legacy is None:
                raise SteamAccountMetadataInputError("Нужен снимок исходных старых меток.")
        if expected_legacy is not None:
            if not isinstance(expected_legacy, Mapping) or set(expected_legacy) != {"группа", "роль"}:
                raise SteamAccountMetadataInputError("Снимок старых меток задан некорректно.")
            old_group, old_role = нормализовать_метки(expected_legacy["группа"], expected_legacy["роль"])
            expected_legacy = {"группа": old_group, "роль": old_role}
        bindings = self._bindings(profile_bindings)
        if name not in bindings:
            raise SteamAccountMetadataInputError("Профиль Steam не найден в текущей конфигурации.")

        with self._lock, self._writer_lock():
            version, original_accounts, original_legacy, original_raw = self._read_document()
            accounts, legacy = dict(original_accounts), dict(original_legacy)
            if accept_legacy:
                source_name = legacy_name if legacy_name is not None else name
                if expected_legacy is not None and legacy.get(source_name) != expected_legacy:
                    raise КонфликтМетокSteam("Исходные старые метки изменились. Загрузите их заново.")
                if source_name not in legacy:
                    raise SteamAccountMetadataInputError("Исходные старые метки не найдены.")
                legacy.pop(source_name)
            binding = bindings[name]
            identity = self._identity(binding["steam_id"], binding["asf_bot"])
            if cleaned_group or cleaned_role:
                accounts[identity] = {"профиль": name, **binding,
                                      "группа": cleaned_group, "роль": cleaned_role}
            else:
                accounts.pop(identity, None)
            payload = json.dumps({"version": _VERSION, "accounts": accounts, "legacy": legacy},
                                 ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
            if not self._path.parent.is_dir():
                raise SteamAccountMetadataStorageError("Каталог локальных данных недоступен.")
            temporary_path: str | None = None
            try:
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                        dir=self._path.parent, prefix=f".{self._path.name}.", suffix=".tmp",
                        delete=False) as temporary:
                    info = os.fstat(temporary.fileno())
                    temporary_path = temporary.name
                    temporary.write(payload)
                    temporary.flush()
                    os.fsync(temporary.fileno())
                if before_replace is not None:
                    before_replace()
                if self._read_document()[3] != original_raw:
                    raise КонфликтМетокSteam("Локальные метки изменились во время сохранения.")
                if version == 1 and original_raw is not None:
                    self._preserve_v1(original_raw)
                if not os.path.samestat(info, os.lstat(temporary_path)):
                    raise SteamAccountMetadataStorageError("Временный файл меток был заменён.")
                os.replace(temporary_path, self._path)
                temporary_path = None
            except OSError as error:
                raise SteamAccountMetadataStorageError("Не удалось сохранить локальные группы Steam.") from error
            finally:
                if temporary_path is not None:
                    try:
                        if os.path.samestat(info, os.lstat(temporary_path)):
                            os.unlink(temporary_path)
                    except OSError:
                        pass
        return {"группа": cleaned_group, "роль": cleaned_role}
