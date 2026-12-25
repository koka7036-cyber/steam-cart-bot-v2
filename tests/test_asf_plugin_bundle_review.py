"""Сверка полного резервного ZIP ASF без извлечения и запуска."""
import hashlib
import io
import json
import stat
import threading
import urllib.error
import urllib.request
import warnings
import zipfile

import pytest

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from services.asf_plugin_bundle_review import compare_plugin_backup
from services.asf_plugin_update_plan import _CANDIDATES


def archive(entries, compression=zipfile.ZIP_STORED):
    out = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(out, "w", compression=compression) as z:
            for name, value in entries:
                z.writestr(name, value)
    return out.getvalue()


@pytest.fixture
def reference(monkeypatch):
    data = archive([("plugin/main.dll", b"main"), ("plugin/dependency.dll", b"dependency")])
    key = ("asfenhance", "3.0.0.6")
    candidate = dict(_CANDIDATES[key], sha256=hashlib.sha256(data).hexdigest())
    monkeypatch.setitem(_CANDIDATES, key, candidate)
    return data


def compare(reference, backup):
    return compare_plugin_backup(reference, backup, "ASFEnhance", "3.0.0.6")


def test_recompressed_bundle_matches_without_extraction(reference, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    backup = archive([("plugin/", b""), ("plugin/dependency.dll", b"dependency"),
                      ("plugin/main.dll", b"main")], zipfile.ZIP_DEFLATED)
    result = compare(reference, backup)
    assert result["совпадает"] and result["файлов_в_релизе"] == 2
    assert result["разрешено_исполнение"] is False
    assert "main.dll" not in repr(result) and not list(tmp_path.iterdir())


def test_missing_extra_and_changed_dependencies(reference):
    backup = archive([("plugin/main.dll", b"bad!"), ("plugin/extra.dll", b"extra")])
    result = compare(reference, backup)
    assert not result["совпадает"]
    assert (result["отсутствуют"], result["лишние"], result["изменены"]) == (1, 1, 1)


@pytest.mark.parametrize("name", ["../escape", "C:/secret", "plugin/MAIN.dll", "plugin/main.dll"])
def test_unsafe_or_colliding_entries_rejected(reference, name):
    backup = archive([("plugin/main.dll", b"main"), (name, b"bad")])
    with pytest.raises(ValueError):
        compare(reference, backup)


def test_symlinks_and_corruption_rejected(reference):
    link = zipfile.ZipInfo("plugin/link")
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(ValueError):
        compare(reference, archive([(link, b"target")]))
    corrupted = reference.replace(b"dependency", b"dependencX", 1)
    with pytest.raises(ValueError):
        compare(reference, corrupted)
    with pytest.raises(ValueError):
        compare(reference, b"not zip")
    with pytest.raises(ValueError):
        compare(b"not pinned", reference)


def test_authenticated_http_comparison(reference):
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/steam/asf-plugin-bundle-review"
    def request(body, token=_ДЕМО_ТОКЕН, query=""):
        req = urllib.request.Request(url + query, data=body, headers={
            "Authorization": "Bearer " + token, "Content-Type": "application/octet-stream",
            "X-ASF-Plugin-Name": "ASFEnhance", "X-ASF-Plugin-Version": "3.0.0.6"})
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, None
    body = len(reference).to_bytes(4, "little") + reference + reference
    try:
        assert request(body, token="wrong")[0] == 401
        assert request(body, query="?x=1")[0] == 400
        assert request(b"\0\0\0\0invalid")[0] == 400
        status, result = request(body)
        assert status == 200 and result["совпадает"] and result["разрешено_исполнение"] is False
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_hidden_deflate_bytes_are_rejected(monkeypatch):
    import struct
    import zlib
    reference = archive([("plugin/main.dll", b"good")], zipfile.ZIP_DEFLATED)
    key = ("asfenhance", "3.0.0.6")
    monkeypatch.setitem(_CANDIDATES, key, dict(_CANDIDATES[key], sha256=hashlib.sha256(reference).hexdigest()))
    forged = bytearray(archive([("plugin/main.dll", b"goodHIDDEN_PAYLOAD")], zipfile.ZIP_DEFLATED))
    crc = zlib.crc32(b"good")
    central = forged.index(b"PK\x01\x02")
    struct.pack_into("<I", forged, 14, crc)
    struct.pack_into("<I", forged, 22, 4)
    struct.pack_into("<I", forged, central + 16, crc)
    struct.pack_into("<I", forged, central + 24, 4)
    with pytest.raises(ValueError):
        compare(reference, bytes(forged))


def test_local_directory_name_and_unexpected_directories(reference):
    backup = archive([("empty/", b""), ("plugin/main.dll", b"main"), ("plugin/dependency.dll", b"dependency")])
    assert compare(reference, backup)["каталогов_лишние"] == 1
    assert not compare(reference, backup)["совпадает"]
    forged = backup.replace(b"empty/", b"../xx/", 1)
    with pytest.raises(ValueError):
        compare(reference, forged)


def test_unknown_extra_fields_rejected(reference):
    entry = zipfile.ZipInfo("plugin/main.dll")
    entry.extra = b"\x75\x70\x04\x00evil"
    with pytest.raises(ValueError):
        compare(reference, archive([(entry, b"main")]))


def test_data_descriptor_is_checked(reference):
    class NonSeekable(io.BytesIO):
        def seek(self, *args):
            raise io.UnsupportedOperation()
        def seekable(self):
            return False
    stream = NonSeekable()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("plugin/main.dll", b"main")
        z.writestr("plugin/dependency.dll", b"dependency")
    backup = stream.getvalue()
    assert compare(reference, backup)["совпадает"]
    descriptor = backup.index(b"PK\x07\x08")
    damaged = bytearray(backup)
    damaged[descriptor + 4] ^= 1
    with pytest.raises(ValueError):
        compare(reference, bytes(damaged))


def test_http_rejects_when_review_slots_are_busy(reference):
    from web_dashboard import _ASF_BUNDLE_REVIEW_SLOTS
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/steam/asf-plugin-bundle-review"
    req = urllib.request.Request(url, data=len(reference).to_bytes(4, "little") + reference * 2, headers={
        "Authorization": "Bearer " + _ДЕМО_ТОКЕН, "Content-Type": "application/octet-stream",
        "X-ASF-Plugin-Name": "ASFEnhance", "X-ASF-Plugin-Version": "3.0.0.6"})
    _ASF_BUNDLE_REVIEW_SLOTS.acquire()
    _ASF_BUNDLE_REVIEW_SLOTS.acquire()
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(req, timeout=3)
        assert error.value.code == 503
    finally:
        _ASF_BUNDLE_REVIEW_SLOTS.release()
        _ASF_BUNDLE_REVIEW_SLOTS.release()
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_standard_ntfs_timestamp_is_allowed(reference):
    import struct
    entry = zipfile.ZipInfo("plugin/main.dll")
    entry.extra = struct.pack("<HHIHHQQQ", 0x000a, 32, 0, 1, 24, 1, 2, 3)
    backup = archive([(entry, b"main"), ("plugin/dependency.dll", b"dependency")])
    assert compare(reference, backup)["совпадает"]
    entry.extra = struct.pack("<HHIHHQQQ", 0x000a, 32, 0, 2, 24, 1, 2, 3)
    with pytest.raises(ValueError):
        compare(reference, archive([(entry, b"main")]))


@pytest.mark.parametrize("mode", ["demo", "local"])
def test_rollback_rehearsal_http(reference, tmp_path, mode):
    if mode == "local":
        from dashboard_local import создать_локальный_сервер
        project, data = tmp_path / "project", tmp_path / "data"
        project.mkdir()
        data.mkdir()
        server, token = создать_локальный_сервер(data, порт=0, каталог_проекта=project)
    else:
        project = tmp_path / "project"
        server, token = создать_демо_сервер(порт=0), _ДЕМО_ТОКЕН
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/steam/asf-plugin-rollback-rehearsal"
    def request(backup, auth):
        body = len(reference).to_bytes(4, "little") + reference + backup
        req = urllib.request.Request(url, data=body, headers={
            "Authorization": "Bearer " + auth, "Content-Type": "application/octet-stream",
            "X-ASF-Plugin-Name": "ASFEnhance", "X-ASF-Plugin-Version": "3.0.0.6"})
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, None
    try:
        assert request(reference, "wrong")[0] == 401
        changed = archive([("plugin/main.dll", b"changed")])
        assert request(changed, token)[0] == 400
        status, result = request(reference, token)
        assert status == 200 and result["sha256_подтверждены"] is True
        assert result["файлов_восстановлено"] == 2 and result["разрешено_исполнение"] is False
        assert result["режим"] == ("изолированная папка" if mode == "local" else "демо в памяти")
        lab = project / "var" / "asf-rollback-lab"
        assert not lab.exists() or not list(lab.iterdir())
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
