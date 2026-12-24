from hashlib import sha256
import json
import sqlite3
from threading import Thread
import urllib.error
import urllib.request

import pytest
import wasmtime
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from plugin_manager import МенеджерМодулей
from plugin_preview import build_plugin_catalog
from plugin_registry import МанифестМодуля, НастройкаМодуля
from services.plugin_settings import read_settings, save_settings
from services.plugin_staging import PluginStaging, plugin_manifest_message
from system_status import собрать_снимок
from web_dashboard import создать_сервер


@pytest.fixture
def staged(tmp_path):
    (tmp_path / 'plugin_manager.py').touch()
    staging = PluginStaging(tmp_path)
    package = bytes(wasmtime.wat2wasm('''(module (memory (export "memory") 1)
        (func (export "alloc") (param i32) (result i32) i32.const 1024)
        (func (export "handle") (param i32 i32) (result i64)
          local.get 0 i64.extend_i32_u i64.const 32 i64.shl local.get 1 i64.extend_i32_u i64.or))'''))
    manifest = МанифестМодуля('example', '1.0.0', 'test', sha256(package).hexdigest(),
        права=('events.subscribe',), лицензия='MIT', совместимая_версия_проекта='3.0.0',
        настройки=(НастройкаМодуля('enabled', 'bool', True),
                   НастройкаМодуля('interval', 'int', 10, минимум=1, максимум=60),
                   НастройкаМодуля('mode', 'enum', 'quiet', варианты=('quiet', 'normal'))))
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    staging.trust_publisher(public, label='Тест', source_evidence='синтетический ключ теста', confirm=True)
    staging.import_signed(manifest, package, key.sign(plugin_manifest_message(manifest)), public)
    return staging, manifest, public


def test_settings_are_signed_versioned_and_used_by_real_wasm(staged, tmp_path):
    staging, manifest, _ = staged
    path = tmp_path / 'var/plugin-staging/plugin-settings.sqlite3'
    initial = read_settings(staging, 'example', '1.0.0')
    assert initial['значения'] == {'enabled': True, 'interval': 10, 'mode': 'quiet'}
    assert not path.exists()
    assert staging.preview('example', '1.0.0')['settings'] == initial['значения']
    raw = json.loads(МенеджерМодулей._manifest_json(manifest))
    assert build_plugin_catalog([raw])['манифесты'][0]['статус'] == 'только манифест'
    saved = save_settings(staging, 'example', '1.0.0', {'interval': 30, 'mode': 'normal'}, initial['версия'])
    assert saved['версия'] != initial['версия']
    restarted = PluginStaging(tmp_path)
    assert read_settings(restarted, 'example', '1.0.0') == saved
    assert restarted.preview('example', '1.0.0')['settings'] == saved['значения']
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT count(*) FROM audit').fetchone()[0] == 1
    with pytest.raises(ValueError, match='изменились'):
        save_settings(staging, 'example', '1.0.0', {}, initial['версия'])


@pytest.mark.parametrize('values', [{'interval': True}, {'interval': 61}, {'mode': 'other'},
                                   {'enabled': 1}, {'token': 'secret'}])
def test_invalid_values_do_not_create_database(staged, tmp_path, values):
    staging, _, _ = staged
    initial = read_settings(staging, 'example', '1.0.0')
    with pytest.raises(ValueError):
        save_settings(staging, 'example', '1.0.0', values, initial['версия'])
    assert not (tmp_path / 'var/plugin-staging/plugin-settings.sqlite3').exists()


def test_revocation_blocks_read_and_preview(staged):
    staging, _, public = staged
    staging.revoke_publisher(sha256(public).hexdigest(), confirm=True)
    with pytest.raises(ValueError):
        read_settings(staging, 'example', '1.0.0')
    with pytest.raises(ValueError):
        staging.preview('example', '1.0.0')


def test_settings_http_requires_auth_confirmation_and_current_revision(staged):
    staging, _, _ = staged
    token = 'x' * 32
    server = создать_сервер(lambda: собрать_снимок([]), token, порт=0, хранилище_модулей=lambda: staging)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f'http://127.0.0.1:{server.server_port}/api/system/plugin-staging'

    def request(data, auth=True):
        headers = {'Content-Type': 'application/json'}
        if auth:
            headers['Authorization'] = 'Bearer ' + token
        with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(data).encode(), headers=headers), timeout=5) as response:
            return json.load(response)

    base = {'name': 'example', 'version': '1.0.0'}
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            request(dict(base, action='settings_read'), False)
        assert error.value.code == 401
        initial = request(dict(base, action='settings_read'))
        update = dict(base, action='settings_save', values={'enabled': False}, revision=initial['версия'], confirm=False)
        with pytest.raises(urllib.error.HTTPError) as error:
            request(update)
        assert error.value.code == 409
        saved = request(dict(update, confirm=True))
        assert saved['значения']['enabled'] is False
        with pytest.raises(urllib.error.HTTPError) as error:
            request(dict(update, confirm=True))
        assert error.value.code == 409
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)



def test_replayed_events_include_current_signed_settings(staged, tmp_path):
    staging, _, _ = staged
    history = tmp_path / 'history.sqlite3'
    with sqlite3.connect(history) as db:
        db.execute('CREATE TABLE audit_log(audit_id INTEGER PRIMARY KEY,action TEXT,created_at TEXT)')
        db.execute("INSERT INTO audit_log VALUES(1,'marketplace_snapshot_created','2026-01-01')")
    staging.trading_db = history
    staging.change_state('example', '1.0.0', True)
    initial = read_settings(staging, 'example', '1.0.0')
    save_settings(staging, 'example', '1.0.0', {'interval': 42}, initial['версия'])
    result = staging.replay_events('example', '1.0.0')
    assert result['обработано'] == 1
    assert result['результат']['settings']['interval'] == 42
    assert staging.replay_events('example', '1.0.0')['обработано'] == 0
