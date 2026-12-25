"""Проверка резервного ZIP плагина ASF относительно закреплённого архива."""
from __future__ import annotations

import hashlib
import hmac
import io
import stat
import struct
import zipfile
import zlib

from services.asf_plugin_archive_review import (
    MAX_PLUGIN_ARCHIVE_BYTES, _MAX_FILE_BYTES, _MAX_RATIO, _MAX_TOTAL_BYTES,
    _check_directory, _safe_parts, inspect_plugin_archive,
)


def _safe_extra(extra):
    # Разрешаем только стандартную метку времени. Поля альтернативных имён запрещены.
    seen, pos = set(), 0
    while pos < len(extra):
        if pos + 4 > len(extra):
            raise ValueError("Повреждено дополнительное поле ZIP")
        kind, size = struct.unpack_from("<HH", extra, pos)
        pos += 4
        if kind in seen or pos + size > len(extra):
            raise ValueError("Недопустимое дополнительное поле ZIP")
        unix_time = kind == 0x5455 and size in (5, 9, 13) and not extra[pos] & ~7
        ntfs_time = (kind == 0x000a and size == 32 and extra[pos:pos + 4] == bytes(4)
                     and struct.unpack_from("<HH", extra, pos + 4) == (1, 24))
        if not (unix_time or ntfs_time):
            raise ValueError("Недопустимое дополнительное поле ZIP")
        seen.add(kind)
        pos += size


def _content_digest(data, entry, end):
    """Проверить локальный заголовок и весь поток, включая его конец и CRC."""
    offset = entry.header_offset
    if offset < 0 or offset + 30 > end:
        raise ValueError("Некорректный локальный заголовок ZIP")
    (signature, _version, flags, method, _time, _date, crc, compressed, expanded,
     name_length, extra_length) = struct.unpack_from("<4s5H3I2H", data, offset)
    start = offset + 30 + name_length + extra_length
    finish = start + entry.compress_size
    if (signature != b"PK\x03\x04" or flags != entry.flag_bits or method != entry.compress_type
            or start > end or finish > end
            or data[offset + 30:offset + 30 + name_length] != entry.orig_filename.encode("utf-8" if flags & 0x800 else "cp437")):
        raise ValueError("Локальный заголовок ZIP не совпадает с каталогом")
    _safe_extra(data[offset + 30 + name_length:start])
    _safe_extra(entry.extra)
    expected = (entry.CRC, entry.compress_size, entry.file_size)
    if flags & 8:
        if any(actual not in (0, wanted) for actual, wanted in zip((crc, compressed, expanded), expected)):
            raise ValueError("Некорректные размеры ZIP")
        descriptor = struct.pack("<III", *expected)
        if data[finish:end] not in (descriptor, b"PK\x07\x08" + descriptor):
            raise ValueError("Некорректный дескриптор ZIP")
    elif (crc, compressed, expanded) != expected or finish != end:
        raise ValueError("Некорректные размеры или лишние данные ZIP")
    digest, actual_crc, size = hashlib.sha256(), 0, 0
    decoder = zlib.decompressobj(-15) if method == zipfile.ZIP_DEFLATED else None
    for pos in range(start, finish, 65536):
        chunk = data[pos:min(pos + 65536, finish)]
        if decoder is not None:
            chunk = decoder.decompress(chunk, entry.file_size - size + 1)
            if decoder.unconsumed_tail or decoder.unused_data or (decoder.eof and pos + 65536 < finish):
                raise ValueError("Лишние данные в потоке ZIP")
        size += len(chunk)
        if size > entry.file_size:
            raise ValueError("Размер файла ZIP превышен")
        digest.update(chunk)
        actual_crc = zlib.crc32(chunk, actual_crc)
    if (decoder is not None and not decoder.eof) or size != entry.file_size or actual_crc != entry.CRC:
        raise ValueError("Поток или CRC файла ZIP не подтверждены")
    return digest.digest()


def _manifest(data: bytes) -> dict:
    if type(data) is not bytes or not 1 <= len(data) <= MAX_PLUGIN_ARCHIVE_BYTES:
        raise ValueError("Недопустимый размер резервного ZIP")
    count = _check_directory(data)
    files, seen, directories, spellings = {}, set(), set(), {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = sorted(archive.infolist(), key=lambda entry: entry.header_offset)
            if len(entries) != count or entries[0].header_offset != 0:
                raise ValueError("Некорректный каталог ZIP")
            total = 0
            for index, entry in enumerate(entries):
                parts = _safe_parts(entry.filename)
                mode = stat.S_IFMT(entry.external_attr >> 16)
                if (entry.orig_filename != entry.filename or entry.flag_bits & ~(0x800 | 8 | 6)
                        or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                        or mode not in (0, stat.S_IFREG, stat.S_IFDIR)
                        or (mode == stat.S_IFDIR and not entry.is_dir())
                        or (mode == stat.S_IFREG and entry.is_dir())
                        or entry.external_attr & 0x400 or parts in seen
                        or not 0 <= entry.file_size <= _MAX_FILE_BYTES
                        or not 0 <= entry.compress_size <= MAX_PLUGIN_ARCHIVE_BYTES
                        or entry.file_size > max(1, entry.compress_size) * _MAX_RATIO
                        or (entry.is_dir() and entry.file_size)):
                    raise ValueError("Недопустимая запись резервного ZIP")
                seen.add(parts)
                spelling = entry.filename.rstrip("/").split("/")
                for depth in range(1, len(parts) + 1):
                    normalized, original = parts[:depth], tuple(spelling[:depth])
                    if normalized in spellings and spellings[normalized] != original:
                        raise ValueError("Неоднозначное имя каталога ZIP")
                    spellings[normalized] = original
                    if depth < len(parts) or entry.is_dir():
                        directories.add("/".join(original))
                total += entry.file_size
                if total > _MAX_TOTAL_BYTES:
                    raise ValueError("Общий размер ZIP превышает ограничения")
                end = entries[index + 1].header_offset if index + 1 < len(entries) else archive.start_dir
                digest = _content_digest(data, entry, end)
                if not entry.is_dir():
                    files[entry.filename] = (parts, digest)
            file_parts = {parts for parts, _ in files.values()}
            if any(parts[:i] in file_parts for parts in seen for i in range(1, len(parts))):
                raise ValueError("Конфликт путей резервного ZIP")
    except (zipfile.BadZipFile, NotImplementedError, OSError, UnicodeError, struct.error, zlib.error) as exc:
        raise ValueError("Повреждён резервный ZIP") from exc
    return files, directories


def compare_plugin_backup(reference: bytes, backup: bytes, name: str, version: str) -> dict:
    """Сверить файлы резервного ZIP с закреплённым релизом без извлечения.

    Совпадение не доказывает связь с работающим ASF и не разрешает откат.
    """
    info = inspect_plugin_archive(reference, name, version)
    (original, original_dirs), (copied, copied_dirs) = _manifest(reference), _manifest(backup)
    missing = len(original.keys() - copied.keys())
    extra = len(copied.keys() - original.keys())
    changed = sum(not hmac.compare_digest(original[path][1], copied[path][1])
                  for path in original.keys() & copied.keys())
    missing_dirs, extra_dirs = len(original_dirs - copied_dirs), len(copied_dirs - original_dirs)
    return {"название": info["название"], "версия": info["версия"], "файлов_в_релизе": len(original),
            "отсутствуют": missing, "лишние": extra, "изменены": changed,
            "каталогов_отсутствуют": missing_dirs, "каталогов_лишние": extra_dirs,
            "совпадает": not (missing or extra or changed or missing_dirs or extra_dirs), "разрешено_исполнение": False}
