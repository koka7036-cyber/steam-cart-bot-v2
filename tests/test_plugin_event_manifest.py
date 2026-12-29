"""Подписанные ограничения типов событий и совместимость старых манифестов."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from plugin_manager import МенеджерМодулей
from plugin_registry import МанифестМодуля, ОшибкаМодуля, ПОДДЕРЖИВАЕМЫЕ_СОБЫТИЯ
from services.plugin_staging import plugin_manifest_message, verify_plugin_signature


def manifest(**changes):
    values = dict(название="demo", версия="1.0.0", автор_источник="publisher",
                  контрольная_сумма=sha256(b"package").hexdigest(),
                  совместимая_версия_проекта="3.0.0", лицензия="MIT")
    return МанифестМодуля(**(values | changes))


def test_legacy_bytes_and_signature_unchanged():
    item = manifest()
    legacy = dict(название="demo", версия="1.0.0", автор_источник="publisher",
                  контрольная_сумма=sha256(b"package").hexdigest(), права=[],
                  зависимости=[], уровень_риска="требует_проверки",
                  совместимая_версия_проекта="3.0.0", журнал_изменений=[], лицензия="MIT")
    expected = json.dumps(legacy, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    assert МенеджерМодулей._manifest_json(item) == expected
    assert МенеджерМодулей._manifest_from_json(expected) == item
    assert plugin_manifest_message(item) == b"SteamCartManager/plugin-manifest/v1\x00" + expected.encode()


def test_event_scope_is_signed_and_round_trips():
    item = manifest(права=("events.subscribe",), события=("order.created", "delivery.review"))
    raw = МенеджерМодулей._manifest_json(item)
    assert json.loads(raw)["события"] == ["order.created", "delivery.review"]
    assert МенеджерМодулей._manifest_from_json(raw) == item
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    signature = key.sign(plugin_manifest_message(item))
    assert verify_plugin_signature(item, signature, public)
    assert not verify_plugin_signature(replace(item, события=("order.updated",)), signature, public)
    assert not verify_plugin_signature(replace(item, события=()), signature, public)


@pytest.mark.parametrize("events", [("unknown",), ("order.created", "order.created"),
                                   ("order.created", 1), ["order.created"], (None,)])
def test_invalid_event_scopes_rejected(events):
    with pytest.raises(ОшибкаМодуля):
        manifest(права=("events.subscribe",), события=events)


def test_scope_requires_subscription_permission():
    with pytest.raises(ОшибкаМодуля, match="events.subscribe"):
        manifest(события=("order.created",))
    assert len(ПОДДЕРЖИВАЕМЫЕ_СОБЫТИЯ) == 7


@pytest.mark.parametrize("value", ["order.created", None, {}, ["unknown"], ["order.created", "order.created"]])
def test_invalid_serialized_scopes_rejected(value):
    raw = json.loads(МенеджерМодулей._manifest_json(manifest(права=("events.subscribe",))))
    raw["события"] = value
    with pytest.raises(ОшибкаМодуля):
        МенеджерМодулей._manifest_from_json(json.dumps(raw))


def test_build_cli_includes_event_scope(tmp_path):
    pytest.importorskip("wasmtime")
    from scripts.build_wasm_plugin import main

    source = Path(__file__).resolve().parents[1] / "examples/plugins/abi_probe.wat"
    output = tmp_path / "package"
    assert main(["--source", str(source), "--output-dir", str(output), "--name", "demo",
                 "--version", "1.0.0", "--author", "publisher", "--license", "MIT",
                 "--project-version", "3.0.0", "--permission", "events.subscribe",
                 "--event", "order.created", "--event", "delivery.review"]) == 0
    item = МенеджерМодулей._manifest_from_json((output / "manifest.json").read_text(encoding="utf-8"))
    assert item.события == ("order.created", "delivery.review")
