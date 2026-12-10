"""Local verification records for encrypted runtime archives."""
from __future__ import annotations

import json
import os
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path


_RECORD_LIMIT = 1024


def archive_signature(info: os.stat_result) -> list[int]:
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def _record_path(archive: Path) -> Path:
    return archive.with_name(archive.name + ".verified.json")


def write_verification_record(archive: Path, info: os.stat_result) -> None:
    record = {
        "version": 1,
        "archive": archive_signature(info),
        "verified_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    fd, temporary = tempfile.mkstemp(prefix=".scbkp-verification-", dir=archive.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(record, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, _record_path(archive))
    finally:
        Path(temporary).unlink(missing_ok=True)


def read_verification_time(archive: Path, info: os.stat_result) -> datetime | None:
    path = _record_path(archive)
    try:
        metadata = path.lstat()
        if (
            not stat.S_ISREG(metadata.st_mode)
            or getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or metadata.st_size > _RECORD_LIMIT
        ):
            return None
        with path.open("rb") as stream:
            opened = archive_signature(os.fstat(stream.fileno()))
            # Windows may report creation time by path and change time by handle.
            if opened[:-1] != archive_signature(metadata)[:-1]:
                return None
            raw = stream.read(_RECORD_LIMIT + 1)
            if archive_signature(os.fstat(stream.fileno())) != opened:
                return None
        if len(raw) > _RECORD_LIMIT:
            return None
        record = json.loads(raw.decode("utf-8"))
        if (
            not isinstance(record, dict)
            or set(record) != {"version", "archive", "verified_at"}
            or type(record["version"]) is not int
            or record["version"] != 1
            or record["archive"] != archive_signature(info)
        ):
            return None
        verified = datetime.fromisoformat(record["verified_at"])
        if verified.utcoffset() is None or verified > datetime.now(timezone.utc):
            return None
        return verified.astimezone(timezone.utc)
    except (OSError, ValueError, TypeError, RecursionError):
        return None
