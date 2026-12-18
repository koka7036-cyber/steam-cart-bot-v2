import base64
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from hashlib import sha256
from threading import Event, Thread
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


def import_trusted(staging, signed, *, update=False):
    manifest, package, signature, public = signed
    if not staging.publishers.trusts(public):
        staging.trust_publisher(public, label="Тестовый издатель", source_evidence="синтетический ключ теста",
                                confirm=True)
    return staging.import_signed(manifest, package, signature, public, update=update)


def test_staging_requires_signature_and_never_touches_runtime(staging, tmp_path):
    manifest, package, signature, public = signed_plugin()
    assert staging.snapshot()["доступность"] == "не настроена"
    with pytest.raises(ОшибкаМодуля, match="не закреплён"):
        staging.import_signed(manifest, package, signature, public)
    staging.trust_publisher(public, label="Тестовый издатель", source_evidence="синтетический ключ теста",
                            confirm=True)
    with pytest.raises(ОшибкаМодуля):
        staging.import_signed(manifest, package, b"x" * 64, public)
    assert not (tmp_path / "var/plugin-staging/plugins.sqlite3").exists()
    staging.import_signed(manifest, package, signature, public)
    assert staging.snapshot()["модули"][0]["включён"] is False
    assert staging.change_state("catalog", "1.0.0", True)["модули"][0]["включён"] is True
    with pytest.raises(ValueError):
        staging.change_state("catalog", "2.0.0", False)
    assert staging.change_state("catalog", "1.0.0", False)["модули"][0]["включён"] is False
    assert not (tmp_path / "plugin_manager.sqlite3").exists()


def test_publisher_trust_requires_explicit_confirmation_and_revocation_blocks_use(staging):
    manifest, package, signature, public = signed_plugin()
    with pytest.raises(ValueError, match="подтверждения"):
        staging.trust_publisher(public, label="Тест", source_evidence="синтетический ключ", confirm=False)
    synthetic_token = "bot123456:" + "ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890"
    staging.trust_publisher(public, label="Тест",
                            source_evidence="https://api.telegram.org/" + synthetic_token,
                            confirm=True)
    assert synthetic_token not in staging.publishers.snapshot()[0]["основание_проверки"]
    staging.import_signed(manifest, package, signature, public)
    row = staging.snapshot()["модули"][0]
    assert row["подпись_издателя"] == "подтверждена"
    fingerprint = sha256(public).hexdigest()
    staging.revoke_publisher(fingerprint, confirm=True)
    row = staging.snapshot()["модули"][0]
    assert row["подпись_издателя"] == "не подтверждена"
    assert staging.publishers.snapshot()[0]["отозван"] is True
    with pytest.raises(ValueError, match="Подпись модуля"):
        staging.change_state("catalog", "1.0.0", True)
    with pytest.raises(ОшибкаМодуля, match="не закреплён"):
        staging.import_signed(manifest, package, signature, public)
    with pytest.raises(ValueError, match="повторно включить"):
        staging.trust_publisher(public, label="Тест", source_evidence="новая проверка", confirm=True)


def test_publisher_trust_refuses_newer_schema_without_downgrade(staging, tmp_path):
    _manifest, _package, _signature, public = signed_plugin()
    staging.trust_publisher(public, label="Тест", source_evidence="синтетический ключ", confirm=True)
    database = tmp_path / "var/plugin-staging/trusted-publishers.sqlite3"
    with sqlite3.connect(database) as db:
        db.execute("PRAGMA user_version=3")
    another_key = signed_plugin("other")[3]
    with pytest.raises(ValueError, match="Неподдерживаемая версия"):
        staging.trust_publisher(another_key, label="Другой", source_evidence="синтетический ключ", confirm=True)
    with sqlite3.connect(database) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 3


def test_publisher_trust_migrates_v1_without_losing_keys(staging, tmp_path):
    first_key = signed_plugin()[3]
    staging.trust_publisher(first_key, label="Первый", source_evidence="синтетический ключ", confirm=True)
    database = tmp_path / "var/plugin-staging/trusted-publishers.sqlite3"
    with sqlite3.connect(database) as db:
        db.execute("DROP TABLE plugin_signatures")
        db.execute("PRAGMA user_version=1")
    second_key = signed_plugin("other")[3]
    staging.trust_publisher(second_key, label="Второй", source_evidence="синтетический ключ", confirm=True)
    assert len(staging.publishers.snapshot()) == 2
    with sqlite3.connect(database) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2


def test_corrupt_package_cannot_be_enabled(staging, tmp_path):
    import_trusted(staging, signed_plugin())
    db = tmp_path / "var/plugin-staging/plugins.sqlite3"
    with sqlite3.connect(db) as connection:
        connection.execute("UPDATE plugin_versions SET package=?", (b"corrupt",))
    with pytest.raises(ValueError):
        staging.change_state("catalog", "1.0.0", True)
    assert staging.snapshot()["модули"][0]["целостность"] == "повреждена"


def test_corrupt_active_package_can_be_rolled_back(staging, tmp_path):
    from dataclasses import replace
    manifest, package, signature, public = signed_plugin()
    import_trusted(staging, (manifest, package, signature, public))
    newer = replace(manifest, версия="2.0.0")
    key = Ed25519PrivateKey.generate()
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    import_trusted(staging, (newer, package, key.sign(plugin_manifest_message(newer)), pub), update=True)
    with sqlite3.connect(tmp_path / "var/plugin-staging/plugins.sqlite3") as connection:
        connection.execute("UPDATE plugin_versions SET package=? WHERE version=?", (b"corrupt", "2.0.0"))
    assert staging.snapshot()["модули"][0]["целостность"] == "повреждена"
    assert staging.recover("catalog", "2.0.0", "rollback")["модули"][0]["целостность"] == "проверена"


def test_staged_dependencies_must_be_enabled_first(staging):
    import_trusted(staging, signed_plugin("base"))
    import_trusted(staging, signed_plugin("child", ("base",)))
    with pytest.raises(ОшибкаМодуля, match="зависим"):
        staging.change_state("child", "1.0.0", True)
    staging.change_state("base", "1.0.0", True)
    staging.change_state("child", "1.0.0", True)
    with pytest.raises(ОшибкаМодуля, match="зависим"):
        staging.change_state("base", "1.0.0", False)


def test_enabled_update_cannot_add_disabled_dependency(staging):
    import_trusted(staging, signed_plugin("base"))
    import_trusted(staging, signed_plugin("child"))
    staging.change_state("child", "1.0.0", True)
    manifest, package, _, _ = signed_plugin("child", ("base",))
    from dataclasses import replace
    manifest = replace(manifest, версия="2.0.0")
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    with pytest.raises(ОшибкаМодуля, match="зависимости"):
        import_trusted(staging, (manifest, package, key.sign(plugin_manifest_message(manifest)), public), update=True)
    assert next(m for m in staging.snapshot()["модули"] if m["название"] == "child")["версия"] == "1.0.0"


def test_recovery_checks_version_and_records_actor(staging):
    from dataclasses import replace
    manifest, package, signature, public = signed_plugin()
    import_trusted(staging, (manifest, package, signature, public))
    newer = replace(manifest, версия="2.0.0")
    key = Ed25519PrivateKey.generate()
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    import_trusted(staging, (newer, package, key.sign(plugin_manifest_message(newer)), pub), update=True)
    with pytest.raises(ValueError, match="версия"):
        staging.recover("catalog", "1.0.0", "remove", actor_id=42)
    state = staging.recover("catalog", "2.0.0", "rollback", actor_id=42)
    assert state["модули"][0]["версия"] == "1.0.0"
    assert staging.audit()[0] == {"name": "catalog", "version": "1.0.0", "action": "откат", "actor_id": 42}
    assert staging.recover("catalog", "1.0.0", "remove", actor_id=42)["модули"] == []
    assert staging.audit()[0]["action"] == "удаление"


def test_rollback_rejects_version_from_revoked_publisher(staging):
    manifest, package, _signature, old_public = signed_plugin()
    import_trusted(staging, (manifest, package, _signature, old_public))
    from dataclasses import replace
    updated = replace(manifest, версия="2.0.0")
    key = Ed25519PrivateKey.generate()
    new_public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    import_trusted(staging, (updated, package, key.sign(plugin_manifest_message(updated)), new_public), update=True)
    staging.change_state("catalog", "2.0.0", True)
    staging.revoke_publisher(sha256(old_public).hexdigest(), confirm=True)
    with pytest.raises(ValueError, match="Подпись модуля"):
        staging.recover("catalog", "2.0.0", "rollback")
    current = staging.snapshot()["модули"][0]
    assert current["версия"] == "2.0.0" and current["включён"] is True


def test_publisher_revoke_waits_for_in_progress_enable(staging, monkeypatch):
    signed = signed_plugin()
    import_trusted(staging, signed)
    public = signed[3]
    verification_finished = Event()
    continue_enable = Event()
    revoke_started = Event()
    revoke_finished = Event()
    failures = []
    verify = staging._verified_package
    revoke = staging.publishers.revoke

    def pause_after_verification(*args, **kwargs):
        result = verify(*args, **kwargs)
        verification_finished.set()
        if not continue_enable.wait(5):
            raise TimeoutError("Тест не разрешил завершить включение")
        return result

    def observe_revoke(*args, **kwargs):
        revoke_started.set()
        try:
            return revoke(*args, **kwargs)
        finally:
            revoke_finished.set()

    monkeypatch.setattr(staging, "_verified_package", pause_after_verification)
    monkeypatch.setattr(staging.publishers, "revoke", observe_revoke)

    def enable():
        try:
            staging.change_state("catalog", "1.0.0", True)
        except Exception as exc:  # noqa: BLE001 - собирать ошибку потока для главного теста
            failures.append(exc)

    enable_thread = Thread(target=enable)
    revoke_thread = Thread(target=lambda: staging.revoke_publisher(sha256(public).hexdigest(), confirm=True))
    enable_thread.start()
    assert verification_finished.wait(5)
    revoke_thread.start()
    assert revoke_started.wait(5)
    assert not revoke_finished.wait(0.1)
    assert staging.publishers.trusts(public)
    continue_enable.set()
    enable_thread.join(5)
    revoke_thread.join(5)
    assert not enable_thread.is_alive() and not revoke_thread.is_alive()
    assert failures == []
    assert staging.publishers.snapshot()[0]["отозван"] is True


def test_signed_cli_import(staging, tmp_path):
    manifest, package, signature, public = signed_plugin()
    manifest_file, package_file, signature_file = (tmp_path / name for name in ("manifest.json", "package.bin", "signature.bin"))
    manifest_file.write_text(МенеджерМодулей._manifest_json(manifest), encoding="utf-8")
    package_file.write_bytes(package)
    signature_file.write_bytes(signature)
    staging.trust_publisher(public, label="Тестовый издатель", source_evidence="синтетический ключ теста",
                            confirm=True)
    script = Path(__file__).resolve().parents[1] / "scripts/stage_plugin.py"
    command = [sys.executable, str(script), "--project-dir", str(tmp_path), "--manifest", str(manifest_file),
               "--package", str(package_file), "--signature", str(signature_file), "--publisher-public-key", public.hex()]
    result = subprocess.run(command, capture_output=True, timeout=15)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert staging.snapshot()["модули"][0]["название"] == "catalog"
    signature_file.write_bytes(b"x" * 64)
    assert subprocess.run(command, capture_output=True, timeout=15).returncode != 0


def test_staging_http_requires_auth_and_rejects_bad_requests(staging):
    import_trusted(staging, signed_plugin())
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
        with pytest.raises(urllib.error.HTTPError) as error:
            request(import_request, True)
        assert error.value.code == 409
        trust_request = {"action": "trust_add", "public_key_hex": public.hex(), "label": "Тестовый издатель",
                         "source_evidence": "синтетический ключ теста", "confirm": True}
        with pytest.raises(urllib.error.HTTPError) as error:
            request(trust_request, False)
        assert error.value.code == 401
        with request(trust_request) as response:
            assert json.load(response)["доверенные_издатели"][0]["отпечаток"]
        with request({"action": "trust_audit"}) as response:
            assert json.load(response)[0]["action"] == "доверие добавлено"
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
        fingerprint = sha256(public).hexdigest()
        with request({"action": "trust_revoke", "fingerprint": fingerprint, "confirm": True}) as response:
            json.load(response)
        with pytest.raises(urllib.error.HTTPError) as error:
            request({**import_request, "manifest": {**import_request["manifest"], "версия": "2.0.0"}, "update": True})
        assert error.value.code == 409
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
