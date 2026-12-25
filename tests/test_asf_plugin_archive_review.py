"""Проверки архивов ASF без сети, извлечения и установки."""
import hashlib
import io
import stat
import struct
import warnings
import zipfile

import pytest

from services.asf_plugin_archive_review import MAX_PLUGIN_ARCHIVE_BYTES, inspect_plugin_archive
from services.asf_plugin_update_plan import _CANDIDATES


def archive(entries=(("plugin.dll", b"PAYLOAD"),), *, compression=zipfile.ZIP_STORED):
    stream = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(stream, "w", compression=compression) as result:
            for name, content in entries:
                result.writestr(name, content)
    return stream.getvalue()


def pin(monkeypatch, data, *, publisher=True):
    key = ("asfenhance", "3.0.0.6")
    candidate = dict(_CANDIDATES[key])
    candidate.update(sha256=hashlib.sha256(data).hexdigest())
    candidate["digest_издателя"] = publisher
    monkeypatch.setitem(_CANDIDATES, key, candidate)


def inspect(data):
    return inspect_plugin_archive(data, "ASFEnhance", "3.0.0.6")


def test_pinned_archive_returns_only_metadata_without_extraction(monkeypatch, tmp_path):
    data = archive((("plugin/", b""), ("plugin/main.dll", b"PAYLOAD"),
                    ("plugin/readme.txt", b"readme")), compression=zipfile.ZIP_DEFLATED)
    pin(monkeypatch, data)
    monkeypatch.chdir(tmp_path)
    result = inspect(data)
    assert result["название"] == "ASFEnhance"
    assert result["sha256"] == hashlib.sha256(data).hexdigest()
    assert result["файлов"] == 2 and result["каталогов"] == 1
    assert result["распаковано_байт"] == 13
    assert result["хеш_издателя"] is True and result["разрешено_исполнение"] is False
    assert "main.dll" not in repr(result)
    assert not list(tmp_path.iterdir())


def test_unconfirmed_publisher_digest_is_not_promoted(monkeypatch):
    data = archive()
    pin(monkeypatch, data, publisher=False)
    assert inspect(data)["хеш_издателя"] is False


def test_rejects_unknown_digest_candidate_and_size(monkeypatch):
    data = archive()
    with pytest.raises(ValueError):
        inspect(data)
    with pytest.raises(ValueError):
        inspect_plugin_archive(data, "Unknown", "1.0")
    with pytest.raises(ValueError):
        inspect_plugin_archive(bytearray(data), "ASFEnhance", "3.0.0.6")
    assert MAX_PLUGIN_ARCHIVE_BYTES == 32 * 1024 * 1024
    monkeypatch.setattr("services.asf_plugin_archive_review.MAX_PLUGIN_ARCHIVE_BYTES", len(data) - 1)
    pin(monkeypatch, data)
    with pytest.raises(ValueError):
        inspect(data)


@pytest.mark.parametrize("name", [
    "../evil.dll", "/absolute.dll", "C:/evil.dll", "a//b.dll",
    "a/./b.dll", "a/../b.dll", "a/CON.txt", "a/lpt1.dll", "NUL",
    "a/name. ", "a/name.", "a/x:stream", "a/\x01bad", "a/\u202ebad",
    "a/\uff0e\uff0e/b", "a/\uff0f/b",
])
def test_rejects_unsafe_windows_paths(monkeypatch, name):
    data = archive(((name, b"x"),))
    pin(monkeypatch, data)
    with pytest.raises(ValueError):
        inspect(data)


@pytest.mark.parametrize("names", [
    ("a.dll", "A.DLL"), ("a", "a/b.dll"), ("a/b.dll", "a"),
    ("é.dll", "e\u0301.dll"), ("a/", "a/"),
])
def test_rejects_colliding_paths(monkeypatch, names):
    data = archive(tuple((name, b"" if name.endswith("/") else b"x") for name in names))
    pin(monkeypatch, data)
    with pytest.raises(ValueError):
        inspect(data)


@pytest.mark.parametrize("mode", [stat.S_IFLNK, stat.S_IFIFO, stat.S_IFSOCK, stat.S_IFCHR])
def test_rejects_special_files(monkeypatch, mode):
    info = zipfile.ZipInfo("plugin.dll")
    info.create_system = 3
    info.external_attr = (mode | 0o777) << 16
    data = archive(((info, b"target"),))
    pin(monkeypatch, data)
    with pytest.raises(ValueError):
        inspect(data)


def test_rejects_encrypted_entries(monkeypatch):
    data = bytearray(archive())
    central = data.index(b"PK\x01\x02")
    struct.pack_into("<H", data, central + 8, 1)
    struct.pack_into("<H", data, 6, 1)
    data = bytes(data)
    pin(monkeypatch, data)
    with pytest.raises(ValueError):
        inspect(data)


def test_rejects_corruption_even_if_digest_is_pinned(monkeypatch):
    data = archive().replace(b"PAYLOAD", b"PAYLOAE", 1)
    pin(monkeypatch, data)
    with pytest.raises(ValueError):
        inspect(data)


def test_rejects_bombs_excess_entries_and_trailing_data(monkeypatch):
    cases = [
        archive((("bomb.dll", b"0" * 100000),), compression=zipfile.ZIP_DEFLATED),
        archive(tuple((f"{i}.dll", b"x") for i in range(257))),
        archive() + b"trailing",
        b"not a zip",
        archive((("empty/", b""),)),
    ]
    for data in cases:
        pin(monkeypatch, data)
        with pytest.raises(ValueError):
            inspect(data)


def test_rejects_multi_disk_and_false_entry_count(monkeypatch):
    original = archive()
    end = original.rfind(b"PK\x05\x06")
    for field, value in ((4, 1), (8, 2), (10, 2)):
        data = bytearray(original)
        struct.pack_into("<H", data, end + field, value)
        data = bytes(data)
        pin(monkeypatch, data)
        with pytest.raises(ValueError):
            inspect(data)


def test_rejects_backslash_even_on_windows(monkeypatch):
    data = archive((("a/evil.dll", b"x"),)).replace(b"a/evil.dll", b"a\\evil.dll")
    pin(monkeypatch, data)
    with pytest.raises(ValueError):
        inspect(data)
