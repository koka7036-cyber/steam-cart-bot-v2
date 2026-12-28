"""Проверки проектной библиотеки снимков без сети поставщика."""
import json
import os
from threading import Thread
import urllib.error
import urllib.request

import pytest

from services.gengine_snapshot_library import (
    DemoGEngineSnapshotLibrary, GEngineSnapshotLibrary, validate_snapshot_name,
)
from system_status import собрать_снимок
from web_dashboard import создать_сервер


def test_library_reads_only_explicit_project_snapshots(tmp_path):
    library = GEngineSnapshotLibrary(tmp_path)
    assert library.list() == []
    folder = tmp_path / "var" / "gengine-snapshots"
    folder.mkdir(parents=True)
    (folder / "catalog-001.json").write_text('{"total":0}', encoding="utf-8")
    (folder / "bad.txt").write_text("private", encoding="utf-8")
    (folder / "large.json").write_bytes(b"x" * (2 * 1024 * 1024 + 1))
    (folder / "invalid.json").write_bytes(b"\xff")
    (folder / "directory.json").mkdir()
    assert library.list() == ["invalid.json", "catalog-001.json"]
    assert library.read("catalog-001.json") == '{"total":0}'
    for name in ("../bad.txt", "large.json", "directory.json", "invalid.json", "CON.json"):
        with pytest.raises((ValueError, OSError, UnicodeError)):
            library.read(name)


@pytest.mark.parametrize("name", ["../x.json", "a/b.json", "a\\b.json", "NUL.json", "com1.json", "x.json:stream", ".json"])
def test_name_rejected(name):
    with pytest.raises(ValueError):
        validate_snapshot_name(name)


def test_hardlinked_file_is_not_exposed(tmp_path):
    folder = tmp_path / "var" / "gengine-snapshots"
    folder.mkdir(parents=True)
    outside = tmp_path / "outside.txt"
    outside.write_text("private", encoding="utf-8")
    try:
        os.link(outside, folder / "linked.json")
    except OSError:
        pytest.skip("Файловая система не поддерживает жёсткие ссылки")
    library = GEngineSnapshotLibrary(tmp_path)
    assert library.list() == []
    with pytest.raises(ValueError):
        library.read("linked.json")


def test_library_endpoint_requires_auth_and_rejects_paths():
    token = "synthetic-token-00000000000000000"
    server = создать_сервер(lambda: собрать_снимок([]), token, библиотека_gengine=DemoGEngineSnapshotLibrary(), порт=0)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}/api/suppliers/gengine-snapshots"

    def get(suffix="", auth=True):
        headers = {"Authorization": "Bearer " + token} if auth else {}
        with urllib.request.urlopen(urllib.request.Request(base + suffix, headers=headers), timeout=5) as response:
            return json.load(response)

    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            get(auth=False)
        assert error.value.code == 401
        assert get() == {"names": ["demo.json"]}
        assert json.loads(get("/demo.json")["snapshot"])["total"] == 1
        for suffix in ("/other.json", "/..%2Fsecret.json", "?path=x"):
            with pytest.raises(urllib.error.HTTPError):
                get(suffix)
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
