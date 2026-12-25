"""Проверка локального ZIP ASF-плагина в памяти без извлечения и установки."""
from __future__ import annotations

import hashlib
import hmac
import io
import re
import stat
import struct
import unicodedata
import zipfile
import zlib

from services.asf_plugin_update_plan import _CANDIDATES, _name, _version


MAX_PLUGIN_ARCHIVE_BYTES = 32 * 1024 * 1024
_MAX_ENTRIES = 256
_MAX_DIRECTORY_BYTES = 1024 * 1024
_MAX_FILE_BYTES = 32 * 1024 * 1024
_MAX_TOTAL_BYTES = 128 * 1024 * 1024
_MAX_RATIO = 200
_FORBIDDEN = frozenset('<>:"\\|?*')
_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|CLOCK\$|COM[0-9¹²³]|LPT[0-9¹²³])", re.IGNORECASE)


def _check_directory(data: bytes) -> int:
    """Ограничить центральный каталог до создания ZipFile."""
    end = data.rfind(b"PK\x05\x06", max(0, len(data) - 65557))
    if end < 0 or end + 22 > len(data):
        raise ValueError("Некорректный ZIP ASF")
    _, disk, directory_disk, disk_count, count, size, offset, comment = struct.unpack_from(
        "<4s4H2LH", data, end,
    )
    if (disk or directory_disk or disk_count != count or not 1 <= count <= _MAX_ENTRIES
            or size > _MAX_DIRECTORY_BYTES or offset + size != end
            or end + 22 + comment != len(data)):
        raise ValueError("Неподдерживаемый каталог ZIP ASF")
    pos = offset
    for _ in range(count):
        if pos + 46 > end or data[pos:pos + 4] != b"PK\x01\x02":
            raise ValueError("Повреждён каталог ZIP ASF")
        compressed, expanded = struct.unpack_from("<LL", data, pos + 20)
        name_len, extra_len, comment_len, entry_disk = struct.unpack_from("<4H", data, pos + 28)
        local_offset = struct.unpack_from("<L", data, pos + 42)[0]
        if (entry_disk or compressed == 0xffffffff or expanded == 0xffffffff
                or local_offset == 0xffffffff or not name_len):
            raise ValueError("Неподдерживаемая запись ZIP ASF")
        pos += 46 + name_len + extra_len + comment_len
        if pos > end:
            raise ValueError("Повреждён каталог ZIP ASF")
    if pos != end:
        raise ValueError("Число записей ZIP ASF не совпадает")
    return count


def _safe_parts(name: str) -> tuple[str, ...]:
    if (not name or len(name) > 240 or "\\" in name or "\x00" in name
            or name.startswith("/")):
        raise ValueError("Недопустимый путь ZIP ASF")
    parts = name.removesuffix("/").split("/")
    if not 1 <= len(parts) <= 16:
        raise ValueError("Недопустимая глубина пути ZIP ASF")
    normalized = []
    for part in parts:
        norm = unicodedata.normalize("NFKC", part)
        for value in (part, norm):
            if (not value or value in (".", "..") or len(value) > 120
                    or value[-1] in ". " or "/" in value or any(
                        c in _FORBIDDEN or unicodedata.category(c) in {"Cc", "Cf", "Cs"}
                        for c in value
                    ) or _DEVICE.fullmatch(value.split(".", 1)[0].rstrip(" "))):
                raise ValueError("Недопустимое имя в ZIP ASF")
        normalized.append(norm.casefold())
    return tuple(normalized)


def inspect_plugin_archive(data: bytes, name: str, candidate_version: str) -> dict:
    """Сверить ZIP с известным кандидатом. Установка всегда запрещена."""
    name, version = _name(name), _version(candidate_version)
    candidate = _CANDIDATES.get((name.casefold(), version))
    if candidate is None:
        raise ValueError("Кандидат отсутствует в локальных протоколах")
    if type(data) is not bytes or not 1 <= len(data) <= MAX_PLUGIN_ARCHIVE_BYTES:
        raise ValueError("Размер ZIP ASF превышает ограничения или данные отсутствуют")
    digest = hashlib.sha256(data).hexdigest()
    if not hmac.compare_digest(digest, candidate["sha256"]):
        raise ValueError("SHA-256 архива ASF не совпадает с локальным протоколом")
    count = _check_directory(data)
    files = directories = expanded = 0
    explicit = set()
    kinds = {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) != count:
                raise ValueError("Число записей ZIP ASF не совпадает")
            for entry in entries:
                if entry.orig_filename != entry.filename or entry.flag_bits & (1 | 0x40 | 0x2000):
                    raise ValueError("Зашифрованная или некорректная запись ZIP ASF")
                if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise ValueError("Метод сжатия ZIP ASF не поддерживается")
                parts = _safe_parts(entry.filename)
                is_dir = entry.is_dir()
                mode = stat.S_IFMT(entry.external_attr >> 16)
                if (mode not in (0, stat.S_IFREG, stat.S_IFDIR)
                        or mode == stat.S_IFDIR and not is_dir
                        or mode == stat.S_IFREG and is_dir
                        or entry.external_attr & 0x400):
                    raise ValueError("Ссылки и специальные файлы ZIP ASF запрещены")
                if parts in explicit:
                    raise ValueError("Повторное имя в ZIP ASF")
                explicit.add(parts)
                for depth in range(1, len(parts)):
                    parent = parts[:depth]
                    if kinds.get(parent) == "file":
                        raise ValueError("Конфликт путей ZIP ASF")
                    kinds[parent] = "dir"
                if parts in kinds and (not is_dir or kinds[parts] != "dir"):
                    raise ValueError("Конфликт путей ZIP ASF")
                kinds[parts] = "dir" if is_dir else "file"
                if is_dir:
                    if entry.file_size:
                        raise ValueError("Каталог ZIP ASF содержит данные")
                    directories += 1
                    continue
                files += 1
                if (not 0 <= entry.file_size <= _MAX_FILE_BYTES
                        or not 0 <= entry.compress_size <= MAX_PLUGIN_ARCHIVE_BYTES
                        or entry.file_size > max(1, entry.compress_size) * _MAX_RATIO):
                    raise ValueError("Размер записи ZIP ASF превышает ограничения")
                expanded += entry.file_size
                if expanded > _MAX_TOTAL_BYTES:
                    raise ValueError("Общий размер ZIP ASF превышает ограничения")
            if not files:
                raise ValueError("ZIP ASF не содержит файлов")
            # Читаем ограниченными блоками, чтобы проверить целостность и CRC без извлечения.
            for entry in entries:
                if entry.is_dir():
                    continue
                read = 0
                with archive.open(entry) as stream:
                    while chunk := stream.read(65536):
                        read += len(chunk)
                        if read > entry.file_size:
                            raise ValueError("Размер записи ZIP ASF не совпадает")
                if read != entry.file_size:
                    raise ValueError("Размер записи ZIP ASF не совпадает")
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError, EOFError, UnicodeError, zlib.error) as exc:
        raise ValueError("Повреждён или не поддерживается ZIP ASF") from exc
    return {
        "название": candidate["название"], "версия": version, "sha256": digest,
        "источник": candidate["источник"], "лицензия": candidate["лицензия"],
        "хеш_издателя": candidate["digest_издателя"], "файлов": files,
        "каталогов": directories, "распаковано_байт": expanded,
        "разрешено_исполнение": False,
    }
