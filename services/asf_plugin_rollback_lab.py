"""Изолированная репетиция восстановления закреплённого комплекта ASF."""
from __future__ import annotations

import hashlib
import hmac
import io
import os
from pathlib import Path
import stat
import tempfile
import zipfile

from services.asf_log_diagnostics import (
    _каталог_и_родители_обычные, _сетевой_путь, _точка_перенаправления,
)
from services.asf_plugin_archive_review import _MAX_FILE_BYTES
from services.asf_plugin_bundle_review import _manifest, compare_plugin_backup


def _lab_directory(project_root):
    root = Path(project_root)
    if (not root.is_absolute() or ".." in root.parts or _сетевой_путь(root)
            or _каталог_и_родители_обычные(root) is not True):
        raise ValueError("Каталог проекта недоступен для изолированной проверки")
    current = root
    for part in ("var", "asf-rollback-lab"):
        current = current / part
        # Создаём только фиксированные подкаталоги доверенного корня.
        try:
            current.mkdir()
        except FileExistsError:
            pass
        if _каталог_и_родители_обычные(current) is not True:
            raise ValueError("Недопустимый каталог изолированной проверки")
    return current


def _write_rehearsal_file(archive, name, target, created_files):
    """Запомнить identity сразу после создания, до первой записи."""
    if _каталог_и_родители_обычные(target.parent) is not True:
        raise ValueError("Недопустимый каталог восстановления")
    with archive.open(name) as source, target.open("xb") as destination:
        created_files[target] = os.fstat(destination.fileno())
        while chunk := source.read(65536):
            destination.write(chunk)


def _read_rehearsal_file(path):
    if _каталог_и_родители_обычные(path.parent) is not True:
        raise ValueError("Недопустимый каталог восстановления")
    before = path.lstat()
    if (_точка_перенаправления(before) or not stat.S_ISREG(before.st_mode)
            or before.st_nlink != 1 or not 0 <= before.st_size <= _MAX_FILE_BYTES):
        raise ValueError("Недопустимый восстановленный файл")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    digest, size = hashlib.sha256(), 0
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(before, opened):
            raise ValueError("Восстановленный файл изменился")
        while chunk := stream.read(65536):
            size += len(chunk)
            if size > before.st_size:
                raise ValueError("Восстановленный файл изменился")
            digest.update(chunk)
        after = os.fstat(stream.fileno())
    if (size != before.st_size or not os.path.samestat(before, after)
            or before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns
            or not os.path.samestat(after, path.lstat())
            or _каталог_и_родители_обычные(path.parent) is not True):
        raise ValueError("Восстановленный файл изменился")
    return digest.digest(), size


def _clean_rehearsal(directory, created_dirs, created_files):
    """Удалить только созданные сервисом объекты с прежней identity.

    Неизвестные файлы и каталоги сохраняются. rmdir не удаляет их рекурсивно.
    """
    def same_directory(path):
        expected = created_dirs.get(path)
        if expected is None or _каталог_и_родители_обычные(path) is not True:
            return False
        return os.path.samestat(expected, path.lstat())

    def same_parents(path):
        current = path
        while current != directory:
            if current not in created_dirs or not same_directory(current):
                return False
            current = current.parent
        return same_directory(directory)

    if not same_directory(directory):
        raise ValueError("Каталог проверки изменился; автоматическая очистка остановлена")
    incomplete = False
    for path, identity in created_files.items():
        try:
            if not same_parents(path.parent):
                raise ValueError()
            current = path.lstat()
            if (_точка_перенаправления(current) or not stat.S_ISREG(current.st_mode)
                    or current.st_nlink != 1 or not os.path.samestat(identity, current)):
                raise ValueError()
            path.unlink()
        except (OSError, ValueError):
            incomplete = True
    for path in sorted(created_dirs, key=lambda item: len(item.parts), reverse=True):
        try:
            if not same_directory(path) or (path != directory and not same_parents(path.parent)):
                raise ValueError()
            path.rmdir()
        except (OSError, ValueError):
            incomplete = True
    if incomplete:
        raise ValueError("Не удалось полностью очистить каталог проверки; неизвестные файлы сохранены")


def rehearse_plugin_rollback(reference: bytes, backup: bytes, name: str, version: str,
                             project_root: Path) -> dict:
    """Восстановить проверенный ZIP только в новой временной папке проекта.

    project_root задаётся приложением. Функция не принимает путь установки,
    не связывается с ASF и не разрешает выполнение или установку.
    """
    comparison = compare_plugin_backup(reference, backup, name, version)
    if not comparison["совпадает"]:
        raise ValueError("Резервный комплект не совпадает с закреплённым релизом")
    (files, directories) = _manifest(backup)
    directory = None
    created_dirs, created_files = {}, {}
    try:
        lab = _lab_directory(project_root)
        directory = Path(tempfile.mkdtemp(prefix="rehearsal-", dir=lab))
        created_dirs[directory] = directory.lstat()
        if _каталог_и_родители_обычные(directory) is not True:
            raise ValueError("Недопустимый каталог проверки")
        for name_in_zip in sorted(directories, key=lambda value: (value.count("/"), value)):
            target = directory.joinpath(*name_in_zip.split("/"))
            if _каталог_и_родители_обычные(target.parent) is not True:
                raise ValueError("Недопустимый каталог восстановления")
            target.mkdir()
            created_dirs[target] = target.lstat()
        with zipfile.ZipFile(io.BytesIO(backup)) as archive:
            for name_in_zip in sorted(files):
                target = directory.joinpath(*name_in_zip.split("/"))
                _write_rehearsal_file(archive, name_in_zip, target, created_files)

        actual, actual_dirs = set(), set()
        for parent, subdirs, names in os.walk(directory, followlinks=False):
            parent = Path(parent)
            if _каталог_и_родители_обычные(parent) is not True:
                raise ValueError("Недопустимый каталог восстановления")
            for subdir in subdirs:
                if _каталог_и_родители_обычные(parent / subdir) is not True:
                    raise ValueError("Недопустимый каталог восстановления")
                actual_dirs.add((parent / subdir).relative_to(directory).as_posix())
            actual.update((parent / item).relative_to(directory).as_posix() for item in names)
        if actual != set(files) or actual_dirs != directories:
            raise ValueError("Состав восстановленного комплекта изменился")
        total = 0
        for name_in_zip, (_, expected) in files.items():
            digest, size = _read_rehearsal_file(directory.joinpath(*name_in_zip.split("/")))
            if not hmac.compare_digest(digest, expected):
                raise ValueError("SHA-256 восстановленного файла не совпадает")
            total += size
        result = {
            "название": comparison["название"], "версия": comparison["версия"],
            "файлов_восстановлено": len(files), "байт_восстановлено": total,
            "sha256_подтверждены": True, "разрешено_исполнение": False,
        }
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        raise ValueError("Не удалось выполнить изолированное восстановление") from exc
    finally:
        if directory is not None and directory in created_dirs:
            _clean_rehearsal(directory, created_dirs, created_files)
    return result
