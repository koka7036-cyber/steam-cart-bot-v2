"""Проверка сборки примера и подписанного импорта без торговых операций."""
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from plugin_manager import МенеджерМодулей
from scripts.build_wasm_plugin import build, main
from services.plugin_staging import PluginStaging, plugin_manifest_message

SOURCE = Path(__file__).resolve().parents[1] / "examples" / "plugins" / "abi_probe.wat"
OPTIONS = dict(name="abi_probe", version="1.0.0", author="Тест", license_name="MIT", project_version="3.0.0")


def test_example_build_sign_import_and_preview(tmp_path):
    output = tmp_path / "package"
    manifest = build(SOURCE, output, **OPTIONS)
    assert МенеджерМодулей._manifest_from_json((output / "manifest.json").read_text(encoding="utf-8")) == manifest
    package = (output / "module.wasm").read_bytes()
    project = tmp_path / "project"
    project.mkdir()
    (project / "plugin_manager.py").touch()
    staging = PluginStaging(project)
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    staging.trust_publisher(public, label="Тест", source_evidence="синтетический ключ", confirm=True)
    staging.import_signed(manifest, package, key.sign(plugin_manifest_message(manifest)), public)
    assert staging.preview("abi_probe", "1.0.0") == {"abi": "ok"}


def test_build_refuses_invalid_input_and_does_not_overwrite(tmp_path):
    output = tmp_path / "package"
    with pytest.raises(ValueError):
        build(SOURCE, output, **OPTIONS, permissions=["financial.write"])
    assert not output.exists()
    invalid = tmp_path / "invalid.wat"
    invalid.write_text("(module", encoding="utf-8")
    with pytest.raises(ValueError):
        build(invalid, output, **OPTIONS)
    assert not output.exists()
    build(SOURCE, output, **OPTIONS)
    before = (output / "module.wasm").read_bytes()
    with pytest.raises(FileExistsError):
        build(SOURCE, output, **OPTIONS)
    assert (output / "module.wasm").read_bytes() == before


def test_build_cli(tmp_path, capsys):
    assert main(["--source", str(SOURCE), "--output-dir", str(tmp_path / "package"),
                 "--name", "abi_probe", "--version", "1.0.0", "--author", "Тест",
                 "--license", "MIT", "--project-version", "3.0.0"]) == 0
    assert "Подпись" in capsys.readouterr().out
