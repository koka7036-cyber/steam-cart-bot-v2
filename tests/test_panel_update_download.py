import hashlib
import json
from pathlib import Path
import shutil
from threading import Thread
import urllib.error
import urllib.request

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts.windows_update_package import pack
from scripts import update_signatures
from services.panel_update_download import _cdn_url, _download, prepare_panel_update
from services.panel_update_preview import PanelAsset
from system_status import собрать_снимок
from web_dashboard import создать_сервер


@pytest.fixture
def signing_key(monkeypatch):
    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(update_signatures, "TRUSTED_UPDATE_KEYS", (update_signatures.public_bytes(key),))
    return key


@pytest.fixture
def release_bundle(tmp_path, signing_key):
    root = tmp_path / "project"
    (root / "scripts").mkdir(parents=True)
    (root / "services").mkdir()
    (root / "scripts/windows_update_package.py").touch()
    (root / "services/panel_update_preview.py").touch()
    source = tmp_path / "build"
    source.mkdir()
    (source / "SteamCartManager.exe").write_bytes(b"synthetic executable")
    archive = tmp_path / "bundle.zip"
    checksum = pack(source, archive, "3.0.1", "playerok", signing_key=signing_key)
    releases = [{"tag_name": "scm-v3.0.1", "draft": False, "prerelease": False,
                 "assets": [{"name": "SteamCartManager-3.0.1-playerok.zip", "id": 123,
                             "size": archive.stat().st_size, "state": "uploaded",
                             "digest": "sha256:" + checksum}]}]
    return root, archive, checksum, releases


def test_prepares_verified_package_only_inside_project(release_bundle):
    root, archive, checksum, releases = release_bundle
    result = prepare_panel_update(root, "playerok", "3.0.1", checksum,
                                  fetch_releases=lambda: releases,
                                  download=lambda asset, target: shutil.copyfile(archive, target))
    folder = root / result["каталог"]
    assert folder.parent == root / "var/update-staging"
    assert (folder / "app/SteamCartManager.exe").read_bytes() == b"synthetic executable"
    assert hashlib.sha256((folder / result["пакет"]).read_bytes()).hexdigest() == checksum


def test_changed_release_or_corrupt_archive_never_published(release_bundle):
    root, archive, checksum, releases = release_bundle
    with pytest.raises(ValueError):
        prepare_panel_update(root, "playerok", "3.0.1", "0" * 64, fetch_releases=lambda: releases)
    def corrupt(asset, target):
        target.write_bytes(b"corrupt")
    with pytest.raises(ValueError):
        prepare_panel_update(root, "playerok", "3.0.1", checksum,
                             fetch_releases=lambda: releases, download=corrupt)
    assert not list((root / "var/update-staging").iterdir())


def test_manifest_version_must_match_release(release_bundle, tmp_path, signing_key):
    root, archive, checksum, releases = release_bundle
    source = tmp_path / "different-build"
    source.mkdir()
    (source / "SteamCartManager.exe").write_bytes(b"synthetic executable")
    other = tmp_path / "other.zip"
    checksum = pack(source, other, "3.0.2", "playerok", signing_key=signing_key)
    releases[0]["assets"][0]["digest"] = "sha256:" + checksum
    with pytest.raises(ValueError, match="Версия внутри пакета"):
        prepare_panel_update(root, "playerok", "3.0.1", checksum, fetch_releases=lambda: releases,
                             download=lambda asset, target: shutil.copyfile(other, target))
    assert not list((root / "var/update-staging").iterdir())


@pytest.mark.parametrize("location", ["http://release-assets.githubusercontent.com/a",
    "https://evil.example/a", "https://release-assets.githubusercontent.com.evil.example/a",
    "https://user@release-assets.githubusercontent.com/a", "https://127.0.0.1/a",
    "https://release-assets.githubusercontent.com:8443/a"])
def test_rejects_untrusted_redirects(location):
    with pytest.raises(ValueError):
        _cdn_url("https://api.github.com/", location)


def test_stream_download_checks_size_and_digest(tmp_path, monkeypatch):
    data = b"synthetic zip"
    calls = []
    class Response:
        def __init__(self, status, headers=None):
            self.status_code, self.headers = status, headers or {}
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def iter_content(self, size):
            yield data
    def get(url, **kwargs):
        calls.append(url)
        assert kwargs["allow_redirects"] is False
        return (Response(302, {"Location": "https://release-assets.githubusercontent.com/file"})
                if len(calls) == 1 else Response(200))
    monkeypatch.setattr("services.panel_update_download.requests.get", get)
    asset = PanelAsset("3.0.1", "panel.zip", hashlib.sha256(data).hexdigest(), 123, len(data))
    _download(asset, tmp_path / "good.zip")
    assert (tmp_path / "good.zip").read_bytes() == data
    assert calls[0].endswith("/releases/assets/123")
    calls.clear()
    with pytest.raises(ValueError):
        _download(PanelAsset("3.0.1", "panel.zip", "0" * 64, 123, len(data)), tmp_path / "bad.zip")


def test_prepare_endpoint_auth_validation_and_no_demo_download():
    token = "b" * 32
    calls = []
    def prepare(version, sha):
        calls.append((version, sha))
        return {"каталог": "var/update-staging/test"}
    server = создать_сервер(lambda: собрать_снимок([]), token, порт=0,
                            подготовщик_обновления_панели=prepare)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/system/panel-update-prepare"
    def post(data, authorized=True):
        headers = {"Content-Type": "application/json"}
        if authorized:
            headers["Authorization"] = "Bearer " + token
        return urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(data).encode(), headers=headers), timeout=5)
    try:
        payload = {"version": "3.0.1", "sha256": "a" * 64}
        for data, auth, code in [(payload, False, 401), ({**payload, "path": "other"}, True, 400),
                                 ({**payload, "version": "invalid"}, True, 400)]:
            with pytest.raises(urllib.error.HTTPError) as error:
                post(data, auth)
            assert error.value.code == code
        assert not calls
        with post(payload) as response:
            assert json.load(response)["каталог"] == "var/update-staging/test"
        assert calls == [("3.0.1", "a" * 64)]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
