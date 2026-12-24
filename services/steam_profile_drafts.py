"""Черновики Steam-профилей в проекте. Не изменяют конфигурацию Steam или ASF."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import threading

from services.asf_log_diagnostics import (
    _каталог_и_родители_обычные, _метаданные_дескриптора_не_менялись,
    _сетевой_путь, _тот_же_файл, _точка_перенаправления,
)
from services.steam_account_service import _reject_duplicate_keys
from services.steam_profile_import import (
    МАКСИМУМ_БАЙТ, МАКСИМУМ_ПРОФИЛЕЙ, ОшибкаИмпорта, ОшибкаПрофилей,
    _профили, _разобрать, метки_для_демо, предпросмотр_импорта_steam,
)


class DraftConflict(ValueError):
    """Черновики изменились или профиль уже существует."""


class DraftInputError(ValueError):
    """Запрос или пакет профилей отклонён."""


class DraftStorageError(ValueError):
    """Хранилище недоступно или повреждено."""


_FIELDS = {"имя", "steam_id", "asf_bot", "display_name", "группа", "роль"}
_FILENAME = "steam-profile-drafts.json"


def _regular(info: os.stat_result) -> bool:
    return (stat.S_ISREG(info.st_mode) and not _точка_перенаправления(info)
            and info.st_nlink == 1 and info.st_size <= МАКСИМУМ_БАЙТ)


def _encode(profiles: list[dict]) -> bytes:
    return (json.dumps({"version": 1, "profiles": profiles}, ensure_ascii=False,
                       separators=(",", ":"), sort_keys=True) + "\n").encode("utf-8")


def _version(raw: bytes | None) -> str:
    return hashlib.sha256(raw if raw is not None else _encode([])).hexdigest()


def _accounts(profiles: list[dict]) -> dict:
    return {"accounts": {row["имя"]: {
        "steam_id": row["steam_id"], "asf_bot": row["asf_bot"], "display_name": row["display_name"],
    } for row in profiles}}


def _validate_document(raw: bytes) -> list[dict]:
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys)
    if (not isinstance(data, dict) or set(data) != {"version", "profiles"}
            or type(data["version"]) is not int or data["version"] != 1
            or not isinstance(data["profiles"], list)
            or len(data["profiles"]) > МАКСИМУМ_ПРОФИЛЕЙ):
        raise ValueError
    profiles = data["profiles"]
    for row in profiles:
        if not isinstance(row, dict) or set(row) != _FIELDS:
            raise ValueError
        labels = метки_для_демо(row["группа"], row["роль"])
        if labels != {"группа": row["группа"], "роль": row["роль"]}:
            raise ValueError
    if len({row["имя"] for row in profiles}) != len(profiles):
        raise ValueError
    if profiles and any(предпросмотр_импорта_steam(
            json.dumps(_accounts(profiles), ensure_ascii=False).encode("utf-8"), None)):
        raise ValueError
    return profiles


class SteamProfileDraftStore:
    """Снимки и атомарные изменения проектного файла черновиков."""

    def __init__(self, project_root: Path):
        self._root = Path(project_root)
        self._directory = self._root / "var"
        self._path = self._directory / _FILENAME
        self._lock = threading.RLock()

    def _directory_ready(self, *, create: bool) -> bool:
        if (not self._root.is_absolute() or ".." in self._root.parts
                or _сетевой_путь(self._root)
                or _каталог_и_родители_обычные(self._root) is not True):
            raise DraftStorageError("Каталог проекта недоступен.")
        state = _каталог_и_родители_обычные(self._directory)
        if state is None and create:
            try:
                self._directory.mkdir(mode=0o700)
            except FileExistsError:
                pass
            state = _каталог_и_родители_обычные(self._directory)
        if state is False:
            raise DraftStorageError("Каталог черновиков задан некорректно.")
        return state is True

    def _read(self) -> tuple[list[dict], bytes | None]:
        if not self._directory_ready(create=False):
            return [], None
        try:
            initial = self._path.lstat()
        except FileNotFoundError:
            if not self._directory_ready(create=False):
                raise DraftStorageError("Каталог черновиков изменился.") from None
            return [], None
        if not _regular(initial):
            raise DraftStorageError("Файл черновиков задан некорректно.")
        flags = (os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
                 | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(os.open(self._path, flags), "rb") as stream:
            before = os.fstat(stream.fileno())
            if not _regular(before) or not _тот_же_файл(initial, before):
                raise DraftStorageError("Файл черновиков изменился.")
            raw = stream.read(МАКСИМУМ_БАЙТ + 1)
            after = os.fstat(stream.fileno())
            final = self._path.lstat()
            if (len(raw) != before.st_size or not _regular(after) or not _regular(final)
                    or not _метаданные_дескриптора_не_менялись(before, after)
                    or not _тот_же_файл(after, final) or not self._directory_ready(create=False)):
                raise DraftStorageError("Файл черновиков изменился.")
        return _validate_document(raw), raw

    @contextmanager
    def _writer_lock(self):
        self._directory_ready(create=True)
        path = self._directory / ("." + _FILENAME + ".lock")
        descriptor = None
        locked = False
        try:
            try:
                initial = path.lstat()
            except FileNotFoundError:
                initial = None
            if initial is not None and not _regular(initial):
                raise DraftStorageError("Файл блокировки задан некорректно.")
            flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
            descriptor = os.open(path, flags, 0o600)
            info = os.fstat(descriptor)
            current = path.lstat()
            if (not _regular(info) or not _regular(current) or not os.path.samestat(info, current)
                    or initial is not None and not os.path.samestat(initial, info)
                    or not self._directory_ready(create=False)):
                raise DraftStorageError("Файл блокировки изменился.")
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(descriptor, msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(descriptor, fcntl.LOCK_EX)
            locked = True
            if not os.path.samestat(info, path.lstat()) or not self._directory_ready(create=False):
                raise DraftStorageError("Файл блокировки изменился.")
            yield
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

    def snapshot(self) -> dict:
        try:
            with self._lock:
                profiles, raw = self._read()
                return {"версия": _version(raw), "профили": profiles}
        except DraftStorageError:
            raise
        except (OSError, ValueError, RecursionError, TypeError):
            raise DraftStorageError("Не удалось прочитать черновики Steam.") from None

    def _change(self, expected: str, action) -> dict:
        if (not isinstance(expected, str) or len(expected) != 64
                or any(c not in "0123456789abcdef" for c in expected)):
            raise DraftInputError("Версия черновиков задана некорректно.")
        try:
            with self._lock, self._writer_lock():
                profiles, original = self._read()
                if _version(original) != expected:
                    raise DraftConflict("Черновики изменились. Обновите список.")
                updated = action(profiles)
                payload = _encode(updated)
                if len(payload) > МАКСИМУМ_БАЙТ:
                    raise DraftInputError("Превышен размер хранилища черновиков.")
                if updated == profiles:
                    return {"версия": _version(original), "профили": profiles}
                _validate_document(payload)
                temp_path = None
                info = None
                try:
                    with tempfile.NamedTemporaryFile(mode="wb", dir=self._directory,
                            prefix=".steam-profile-drafts.", suffix=".tmp", delete=False) as temp:
                        info = os.fstat(temp.fileno())
                        temp_path = Path(temp.name)
                        temp.write(payload)
                        temp.flush()
                        os.fsync(temp.fileno())
                    if self._read()[1] != original:
                        raise DraftConflict("Черновики изменились во время сохранения.")
                    if (not self._directory_ready(create=False) or not _regular(temp_path.lstat())
                            or not os.path.samestat(info, temp_path.lstat())):
                        raise DraftStorageError("Временный файл черновиков изменился.")
                    os.replace(temp_path, self._path)
                    temp_path = None
                finally:
                    if temp_path is not None and info is not None:
                        try:
                            if os.path.samestat(info, temp_path.lstat()):
                                temp_path.unlink()
                        except OSError:
                            pass
                return {"версия": _version(payload), "профили": updated}
        except (DraftConflict, DraftInputError, DraftStorageError):
            raise
        except (OSError, ValueError, RecursionError, TypeError, ImportError):
            raise DraftStorageError("Не удалось сохранить черновики Steam.") from None

    def import_selected(self, raw: bytes, selected: list[int], expected: str,
                        existing: dict | None) -> dict:
        try:
            rows = _профили(_разобрать(raw))
            reasons = предпросмотр_импорта_steam(raw, existing)
        except ОшибкаПрофилей:
            raise DraftStorageError("Не удалось сверить действующие профили.") from None
        except (ОшибкаИмпорта, ValueError, RecursionError, TypeError):
            raise DraftInputError("Недопустимый пакет профилей.") from None
        if (not isinstance(selected, list) or not selected or len(selected) > len(rows)
                or any(type(i) is not int or not 0 <= i < len(rows) for i in selected)
                or len(set(selected)) != len(selected)):
            raise DraftInputError("Выберите корректные записи пакета.")
        # Отдельная проверка отличает ошибки полей от конфликтов с действующими профилями.
        for i in selected:
            if rows[i].ошибки(False):
                raise DraftInputError("Выбранный профиль содержит неверные поля.")
            if reasons[i]:
                raise DraftConflict("Выбранный профиль повторяется или уже используется.")
        additions = [{"имя": rows[i].имя, "steam_id": rows[i].steam_id,
                      "asf_bot": rows[i].бот, "display_name": rows[i].подпись,
                      "группа": "", "роль": ""} for i in sorted(selected)]

        def add(profiles):
            try:
                combined = profiles + additions
                if len(combined) > МАКСИМУМ_ПРОФИЛЕЙ:
                    raise DraftInputError("Превышено число черновиков.")
                # Проверяем также пересечения действующих профилей с уже сохранёнными черновиками.
                draft_reasons = предпросмотр_импорта_steam(raw, _accounts(profiles))
            except ОшибкаПрофилей:
                raise DraftStorageError("Черновики содержат некорректные привязки.") from None
            if any(draft_reasons[i] for i in selected):
                raise DraftConflict("Выбранный профиль уже есть среди черновиков.")
            return combined

        return self._change(expected, add)

    def remove(self, names: list[str], expected: str) -> dict:
        if (not isinstance(names, list) or not names or len(names) > МАКСИМУМ_ПРОФИЛЕЙ
                or any(not isinstance(name, str) or not name for name in names)
                or len(set(names)) != len(names)):
            raise DraftInputError("Выберите корректные черновики.")

        def drop(profiles):
            known = {row["имя"] for row in profiles}
            if not set(names) <= known:
                raise DraftConflict("Выбранный черновик больше не существует.")
            return [row for row in profiles if row["имя"] not in names]

        return self._change(expected, drop)

    def set_labels(self, name: str, group: str, role: str, expected: str) -> dict:
        if not isinstance(name, str) or not name:
            raise DraftInputError("Выберите черновик.")
        try:
            labels = метки_для_демо(group, role)
        except (ValueError, TypeError):
            raise DraftInputError("Недопустимые метки черновика.") from None

        def update(profiles):
            if not any(row["имя"] == name for row in profiles):
                raise DraftConflict("Выбранный черновик больше не существует.")
            return [{**row, **labels} if row["имя"] == name else row for row in profiles]

        return self._change(expected, update)
