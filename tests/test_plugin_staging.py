import base64
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from hashlib import sha256
from threading import Thread
import urllib.error
import urllib.request

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from plugin_manager import МенеджерМодулей
from plugin_registry import МанифестМодуля, ОшибкаМодуля
from services.plugin_staging import PluginStaging, plugin_manifest_message
from system_status import собрать_снимок
from web_dashboard import создать_сервер


@pytest.fixture
def staging(tmp_path):
    (tmp_path / "plugin_manager.py").touch()
    return PluginStaging(tmp_path)


def signed_plugin(name="catalog", dependencies=()):
    package = b"synthetic opaque package"
    manifest = МанифестМодуля(name, "1.0.0", "test publisher", sha256(package).hexdigest(),
                             зависимости=dependencies, лицензия="MIT", совместимая_версия_проекта="3.0.0")
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return manifest, package, key.sign(plugin_manifest_message(manifest)), public


def test_staging_requires_signature_and_never_touches_runtime(staging, tmp_path):
    manifest, package, signature, public = signed_plugin()
    assert staging.snapshot()["доступность"] == "не настроена"
    with pytest.raises(ОшибкаМодуля):
        staging.import_signed(manifest, package, b"x" * 64, public)
    assert not (tmp_path / "var").exists()
    staging.import_signed(manifest, package, signature, public)
    assert staging.snapshot()["модули"][0]["включён"] is False
    assert staging.change_state("catalog", "1.0.0", True)["модули"][0]["включён"] is True
    with pytest.raises(ValueError):
        staging.change_state("catalog", "2.0.0", False)
    assert staging.change_state("catalog", "1.0.0", False)["модули"][0]["включён"] is False
    assert not (tmp_path / "plugin_manager.sqlite3").exists()


def test_corrupt_package_cannot_be_enabled(staging, tmp_path):
    staging.import_signed(*signed_plugin())
    db = tmp_path / "var/plugin-staging/plugins.sqlite3"
    with sqlite3.connect(db) as connection:
        connection.execute("UPDATE plugin_versions SET package=?", (b"corrupt",))
    with pytest.raises(ValueError):
        staging.change_state("catalog", "1.0.0", True)
    assert staging.snapshot()["модули"][0]["целостность"] == "повреждена"


def test_corrupt_active_package_can_be_rolled_back(staging, tmp_path):
    from dataclasses import replace
    manifest, package, signature, public = signed_plugin()
    staging.import_signed(manifest, package, signature, public)
    newer = replace(manifest, версия="2.0.0")
    key = Ed25519PrivateKey.generate()
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    staging.import_signed(newer, package, key.sign(plugin_manifest_message(newer)), pub, update=True)
    with sqlite3.connect(tmp_path / "var/plugin-staging/plugins.sqlite3") as connection:
        connection.execute("UPDATE plugin_versions SET package=? WHERE version=?", (b"corrupt", "2.0.0"))
    assert staging.snapshot()["модули"][0]["целостность"] == "повреждена"
    assert staging.recover("catalog", "2.0.0", "rollback")["модули"][0]["целостность"] == "проверена"


def test_staged_dependencies_must_be_enabled_first(staging):
    staging.import_signed(*signed_plugin("base"))
    staging.import_signed(*signed_plugin("child", ("base",)))
    with pytest.raises(ОшибкаМодуля, match="зависим"):
        staging.change_state("child", "1.0.0", True)
    staging.change_state("base", "1.0.0", True)
    staging.change_state("child", "1.0.0", True)
    with pytest.raises(ОшибкаМодуля, match="зависим"):
        staging.change_state("base", "1.0.0", False)


def test_enabled_update_cannot_add_disabled_dependency(staging):
    staging.import_signed(*signed_plugin("base"))
    staging.import_signed(*signed_plugin("child"))
    staging.change_state("child", "1.0.0", True)
    manifest, package, _, _ = signed_plugin("child", ("base",))
    from dataclasses import replace
    manifest = replace(manifest, версия="2.0.0")
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    with pytest.raises(ОшибкаМодуля, match="зависимости"):
        staging.import_signed(manifest, package, key.sign(plugin_manifest_message(manifest)), public, update=True)
    assert next(m for m in staging.snapshot()["модули"] if m["название"] == "child")["версия"] == "1.0.0"


def test_recovery_checks_version_and_records_actor(staging):
    from dataclasses import replace
    manifest, package, signature, public = signed_plugin()
    staging.import_signed(manifest, package, signature, public)
    newer = replace(manifest, версия="2.0.0")
    key = Ed25519PrivateKey.generate()
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    staging.import_signed(newer, package, key.sign(plugin_manifest_message(newer)), pub, update=True)
    with pytest.raises(ValueError, match="версия"):
        staging.recover("catalog", "1.0.0", "remove", actor_id=42)
    state = staging.recover("catalog", "2.0.0", "rollback", actor_id=42)
    assert state["модули"][0]["версия"] == "1.0.0"
    assert staging.audit()[0] == {"name": "catalog", "version": "1.0.0", "action": "откат", "actor_id": 42}
    assert staging.recover("catalog", "1.0.0", "remove", actor_id=42)["модули"] == []
    assert staging.audit()[0]["action"] == "удаление"


def test_signed_cli_import(staging, tmp_path):
    manifest, package, signature, public = signed_plugin()
    manifest_file, package_file, signature_file = (tmp_path / name for name in ("manifest.json", "package.bin", "signature.bin"))
    manifest_file.write_text(МенеджерМодулей._manifest_json(manifest), encoding="utf-8")
    package_file.write_bytes(package)
    signature_file.write_bytes(signature)
    script = Path(__file__).resolve().parents[1] / "scripts/stage_plugin.py"
    command = [sys.executable, str(script), "--project-dir", str(tmp_path), "--manifest", str(manifest_file),
               "--package", str(package_file), "--signature", str(signature_file), "--publisher-public-key", public.hex()]
    result = subprocess.run(command, capture_output=True, timeout=15)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert staging.snapshot()["модули"][0]["название"] == "catalog"
    signature_file.write_bytes(b"x" * 64)
    assert subprocess.run(command, capture_output=True, timeout=15).returncode != 0


def test_staging_http_requires_auth_and_rejects_bad_requests(staging):
    staging.import_signed(*signed_plugin())
    token = "x" * 32
    server = создать_сервер(lambda: собрать_снимок([]), token, порт=0, хранилище_модулей=lambda: staging)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/system/plugin-staging"
    def request(data=None, authorized=True):
        headers = {"Content-Type": "application/json"}
        if authorized:
            headers["Authorization"] = "Bearer " + token
        return urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(data).encode() if data else None,
                                                            headers=headers), timeout=5)
    try:
        for data, auth, status in [(None, False, 401), ({"name": "catalog", "version": "1.0.0", "enabled": True}, False, 401),
                                   ({"name": "../other", "version": "1.0.0", "enabled": True}, True, 409)]:
            with pytest.raises(urllib.error.HTTPError) as error:
                request(data, auth)
            assert error.value.code == status
        manifest, package, signature, public = signed_plugin("web-catalog")
        import_request = {
            "action": "import",
            "manifest": json.loads(МенеджерМодулей._manifest_json(manifest)),
            "package_base64": base64.b64encode(package).decode("ascii"),
            "signature_base64": base64.b64encode(signature).decode("ascii"),
            "public_key_hex": public.hex(),
            "update": False,
        }
        with pytest.raises(urllib.error.HTTPError) as error:
            request(import_request, False)
        assert error.value.code == 401
        with request(import_request) as response:
            imported = json.load(response)
        assert any(module["название"] == "web-catalog" and module["целостность"] == "проверена"
                   for module in imported["модули"])
        invalid_signature_request = {**import_request, "manifest": {
            **import_request["manifest"], "название": "tampered-catalog"},
            "signature_base64": base64.b64encode(signature).decode("ascii")}
        with pytest.raises(urllib.error.HTTPError) as error:
            request(invalid_signature_request)
        assert error.value.code == 409
        assert all(module["название"] != "tampered-catalog" for module in staging.snapshot()["модули"])
        with request({"name": "catalog", "version": "1.0.0", "enabled": True}) as response:
            assert json.load(response)["модули"][0]["включён"] is True
        with pytest.raises(urllib.error.HTTPError) as error:
            request({"name": "catalog", "version": "1.0.0", "action": "preview"}, False)
        assert error.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as error:
            request({"name": "catalog", "version": "1.0.0", "action": "preview"})
        assert error.value.code == 409
        with pytest.raises(urllib.error.HTTPError) as error:
            request({"name": "catalog", "version": "2.0.0", "action": "remove"})
        assert error.value.code == 409
        audit_url = url + "-audit"
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(audit_url, timeout=5)
        assert error.value.code == 401
        with urllib.request.urlopen(urllib.request.Request(audit_url, headers={"Authorization": "Bearer " + token}), timeout=5) as response:
            assert json.load(response)[0]["action"] == "включение"
        with request({"name": "catalog", "version": "1.0.0", "action": "remove"}) as response:
            assert [module["название"] for module in json.load(response)["модули"]] == ["web-catalog"]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_plugin_import_json_rejects_duplicate_fields():
    from web_dashboard import _json_unique_object
    with pytest.raises(ValueError, match="Повторяющееся поле"):
        json.loads('{"action":"import","action":"preview"}', object_pairs_hook=_json_unique_object)
