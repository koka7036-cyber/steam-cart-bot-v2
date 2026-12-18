from hashlib import sha256
import json
import sqlite3

import pytest
import wasmtime
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from plugin_registry import МанифестМодуля
from services.plugin_staging import PluginStaging, plugin_manifest_message
from services.plugin_wasm_runner import run_plugin_preview
from services.plugin_wasm_worker import MAX_MODULE


def module(body='i64.const 2', memory=1, extra=''):
    return bytes(wasmtime.wat2wasm(f'''(module {extra}
        (memory (export "memory") {memory}) (data (i32.const 0) "{{}}")
        (func (export "alloc") (param i32) (result i32) i32.const 1024)
        (func (export "handle") (param i32 i32) (result i64) {body}))'''))


def test_preview_isolated_and_cleans_up(tmp_path):
    assert run_plugin_preview(module(), tmp_path) == {}
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize('package', [
    module(extra='(import "env" "secret" (func))'),
    module(body='(loop $forever br $forever) i64.const 2'),
    module(memory=300),
    module(body='i64.const -1'),
    bytes(wasmtime.wat2wasm('(module (memory (export "memory") 1))')),
    b'\x00asm invalid',
    b'\x00asm' + b'x' * MAX_MODULE,
])
def test_preview_rejects_unsafe_or_invalid_modules(tmp_path, package):
    with pytest.raises(ValueError):
        run_plugin_preview(package, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_preview_checks_staged_version_and_integrity(tmp_path):
    (tmp_path / 'plugin_manager.py').touch()
    staging = PluginStaging(tmp_path)
    package = module()
    manifest = МанифестМодуля('example', '1.0.0', 'test', sha256(package).hexdigest(),
                              лицензия='MIT', совместимая_версия_проекта='3.0.0')
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    staging.trust_publisher(public, label="Тестовый издатель", source_evidence="синтетический ключ теста",
                            confirm=True)
    staging.import_signed(manifest, package, key.sign(plugin_manifest_message(manifest)), public)
    assert staging.preview('example', '1.0.0') == {}
    with pytest.raises(ValueError):
        staging.preview('example', '2.0.0')
    with sqlite3.connect(tmp_path / 'var/plugin-staging/plugins.sqlite3') as db:
        db.execute('UPDATE plugin_versions SET package=?', (b'changed',))
    with pytest.raises(ValueError, match='Целостность'):
        staging.preview('example', '1.0.0')


def test_timeout_cleans_up(tmp_path, monkeypatch):
    import subprocess

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired('worker', 20)

    monkeypatch.setattr(subprocess, 'run', timeout)
    with pytest.raises(ValueError, match='не завершена'):
        run_plugin_preview(module(), tmp_path)
    assert list(tmp_path.iterdir()) == []
