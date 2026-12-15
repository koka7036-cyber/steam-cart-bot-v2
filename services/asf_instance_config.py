"""Загрузка явной конфигурации локальных ASF для управления по запросу."""

from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path
from typing import Callable

from runtime.asf_maintenance import asf_maintenance
from services.asf_lifecycle import AsfControlRegistry, AsfControlSession, AsfLifecycle
from services.asf_log_diagnostics import _каталог_и_родители_обычные, _сетевой_путь, _точка_перенаправления
from services.asf_windows_host import WindowsAsfProcessHost


_LIMIT_BYTES = 64 * 1024
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z", re.ASCII)
_SHA256 = re.compile(r"[a-fA-F0-9]{64}\Z", re.ASCII)
_INSTANCE_KEYS = {"id", "название", "исполняемый_файл", "рабочий_каталог", "sha256"}


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("В конфигурации ASF обнаружены повторяющиеся поля.")
        result[key] = value
    return result


def _read_config(path: str | Path) -> dict[str, object]:
    target = Path(path).expanduser().absolute()
    if _сетевой_путь(target) or _каталог_и_родители_обычные(target.parent) is not True:
        raise ValueError("Конфигурация ASF должна находиться в обычном локальном каталоге.")
    before = target.lstat()
    if not stat.S_ISREG(before.st_mode) or _точка_перенаправления(before) or before.st_size > _LIMIT_BYTES:
        raise ValueError("Конфигурация ASF не является обычным файлом допустимого размера.")
    with target.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(before, opened):
            raise ValueError("Файл конфигурации ASF изменился во время чтения.")
        contents = stream.read(_LIMIT_BYTES + 1)
        after = target.lstat()
    if (
        len(contents) > _LIMIT_BYTES
        or not os.path.samestat(opened, after)
        or before.st_size != after.st_size
        or before.st_mtime_ns != after.st_mtime_ns
    ):
        raise ValueError("Файл конфигурации ASF изменился или превышает допустимый размер.")
    try:
        document = json.loads(contents.decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("Конфигурация ASF должна быть корректным UTF-8 JSON.") from None
    if not isinstance(document, dict) or set(document) != {"экземпляры"}:
        raise ValueError("Конфигурация ASF содержит неизвестные или отсутствующие разделы.")
    return document


def загрузить_реестр_экземпляров_asf(
    config_path: str | Path,
    *,
    project_dir: str | Path,
    data_dir: str | Path,
    host_factory: Callable[[Path, Path, str], object] = WindowsAsfProcessHost,
    maintenance_factory: Callable[[Path, Path], object] = asf_maintenance,
) -> AsfControlRegistry:
    """Проверить локальные пути и SHA-256, не запуская ASF и не читая ASF-конфигурации."""
    document = _read_config(config_path)
    instances = document["экземпляры"]
    if not isinstance(instances, list) or not 1 <= len(instances) <= 16:
        raise ValueError("Нужно указать от 1 до 16 локальных экземпляров ASF.")

    normalized: list[tuple[str, str, Path, Path, str]] = []
    ids: set[str] = set()
    names: set[str] = set()
    executables: dict[str, str] = {}
    work_dirs: set[str] = set()
    for item in instances:
        if not isinstance(item, dict) or set(item) != _INSTANCE_KEYS:
            raise ValueError("Запись ASF содержит неизвестные или отсутствующие поля.")
        instance_id = item["id"]
        name = item["название"]
        executable = item["исполняемый_файл"]
        work_dir = item["рабочий_каталог"]
        digest = item["sha256"]
        if not isinstance(instance_id, str) or not _ID.fullmatch(instance_id):
            raise ValueError("Некорректный идентификатор экземпляра ASF.")
        if instance_id in ids:
            raise ValueError("Идентификатор экземпляра ASF повторяется.")
        if (
            not isinstance(name, str)
            or not name.strip()
            or len(name) > 80
            or any(ord(char) < 32 or ord(char) == 127 for char in name)
        ):
            raise ValueError("Некорректное название экземпляра ASF.")
        if name.casefold() in names:
            raise ValueError("Название экземпляра ASF повторяется.")
        if not isinstance(executable, str) or not executable or len(executable) > 2048:
            raise ValueError("Некорректный путь к ASF.")
        if not isinstance(work_dir, str) or not work_dir or len(work_dir) > 2048:
            raise ValueError("Некорректный рабочий каталог ASF.")
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise ValueError("Для каждой сборки ASF требуется точный SHA-256.")
        executable_path = Path(executable).expanduser()
        work_path = Path(work_dir).expanduser()
        if not executable_path.is_absolute() or not work_path.is_absolute():
            raise ValueError("Пути к ASF должны быть абсолютными.")
        executable_key = os.path.normcase(os.path.realpath(executable_path))
        work_key = os.path.normcase(os.path.realpath(work_path))
        if executable_key in executables and executables[executable_key] != digest.lower():
            raise ValueError("Для общего исполняемого файла ASF указаны разные SHA-256.")
        if work_key in work_dirs:
            raise ValueError("Рабочий каталог экземпляра ASF повторяется.")
        ids.add(instance_id)
        names.add(name.casefold())
        executables[executable_key] = digest.lower()
        work_dirs.add(work_key)
        normalized.append((instance_id, name.strip(), executable_path, work_path, digest.lower()))

    project_root = Path(project_dir).expanduser().resolve(strict=True)
    data_root = Path(data_dir).expanduser().resolve(strict=True)
    maintenance = lambda: maintenance_factory(project_root, data_root)
    registered = []
    for instance_id, name, executable, work_dir, digest in normalized:
        host = host_factory(executable, work_dir, digest)
        session = AsfControlSession(AsfLifecycle(host, maintenance), name)
        registered.append((instance_id, name, session))
    return AsfControlRegistry(registered)
