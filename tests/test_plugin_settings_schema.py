"""Совместимость подписей и строгая проверка настроек модуля."""
import json
from hashlib import sha256

import pytest

from plugin_manager import МенеджерМодулей
from plugin_registry import (МанифестМодуля, НастройкаМодуля, ОшибкаМодуля,
                             УровеньДоверия, проверить_настройки)


def manifest(**changes):
    values = dict(название="demo", версия="1.0", автор_источник="publisher",
                  контрольная_сумма=sha256(b"package").hexdigest(),
                  совместимая_версия_проекта="2.0", лицензия="MIT")
    return МанифестМодуля(**(values | changes))


def schema():
    return (НастройкаМодуля("enabled", "bool", True),
            НастройкаМодуля("interval", "int", 10, минимум=1, максимум=60),
            НастройкаМодуля("mode", "enum", "quiet", варианты=("quiet", "normal")))


def test_legacy_canonical_bytes_unchanged():
    item = manifest()
    legacy = {"название": "demo", "версия": "1.0", "автор_источник": "publisher",
              "контрольная_сумма": sha256(b"package").hexdigest(), "права": [],
              "зависимости": [], "уровень_риска": "требует_проверки",
              "совместимая_версия_проекта": "2.0", "журнал_изменений": [], "лицензия": "MIT"}
    expected = json.dumps(legacy, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    assert МенеджерМодулей._manifest_json(item) == expected
    assert МенеджерМодулей._manifest_json(МенеджерМодулей._manifest_from_json(expected)) == expected


def test_settings_are_signed_and_round_trip():
    original = manifest(настройки=schema())
    raw = МенеджерМодулей._manifest_json(original)
    assert "настройки" in json.loads(raw)
    assert МенеджерМодулей._manifest_from_json(raw) == original
    from services.plugin_staging import plugin_manifest_message
    assert plugin_manifest_message(original) != plugin_manifest_message(manifest())
    assert plugin_manifest_message(original) != plugin_manifest_message(
        manifest(настройки=(НастройкаМодуля("enabled", "bool", False),)))


def test_defaults_and_strict_values():
    item = manifest(настройки=schema())
    assert проверить_настройки(item, {}) == {"enabled": True, "interval": 10, "mode": "quiet"}
    assert проверить_настройки(item, {"enabled": False, "interval": 60, "mode": "normal"}) == {
        "enabled": False, "interval": 60, "mode": "normal"}
    for values in ({"enabled": 1}, {"interval": True}, {"interval": 0}, {"interval": 61},
                   {"mode": "other"}, {"unknown": 1}, [], {"enabled": None}):
        with pytest.raises(ОшибкаМодуля):
            проверить_настройки(item, values)


@pytest.mark.parametrize("key", ["", "UPPER", "../x", "api_key", "access_token", "password",
                                 "session_id", "cookie", "secret", "private_key", "key", "x" * 49])
def test_rejects_unsafe_keys(key):
    with pytest.raises(ОшибкаМодуля):
        НастройкаМодуля(key, "bool", True)


@pytest.mark.parametrize("args", [
    ("flag", "bool", 1), ("flag", "bool", True, 0), ("count", "int", True),
    ("count", "int", 5, 6, 4), ("count", "int", 0, False),
    ("count", "int", 10**10), ("mode", "enum", "a"),
    ("mode", "enum", "a", None, None, ("a", "a")),
    ("mode", "enum", "a", None, None, ("a", "<script>")),
    ("mode", "enum", "a", None, None, ["a"]),
    ("mode", "string", "a"),
])
def test_invalid_schema(args):
    with pytest.raises(ОшибкаМодуля):
        НастройкаМодуля(*args)


def test_duplicate_and_excess_fields():
    with pytest.raises(ОшибкаМодуля):
        manifest(настройки=(schema()[0], schema()[0]))
    with pytest.raises(ОшибкаМодуля):
        manifest(настройки=tuple(НастройкаМодуля(f"field_{i}", "bool", True) for i in range(33)))
    with pytest.raises(ОшибкаМодуля):
        manifest(настройки=list(schema()))


@pytest.mark.parametrize("change", [
    lambda d: d.update(настройки="bad"),
    lambda d: d.update(настройки=[{"ключ": "enabled", "тип": "bool", "значение_по_умолчанию": True,
                                    "extra": 1}]),
    lambda d: d.update(настройки=[{"ключ": "enabled", "тип": "bool", "значение_по_умолчанию": True,
                                    "варианты": "a"}]),
    lambda d: d.update(unknown=1),
])
def test_strict_json_parser(change):
    data = json.loads(МенеджерМодулей._manifest_json(manifest()))
    change(data)
    with pytest.raises(ОшибкаМодуля):
        МенеджерМодулей._manifest_from_json(json.dumps(data))


def test_duplicate_json_keys_and_nonfinite_rejected():
    raw = МенеджерМодулей._manifest_json(manifest(настройки=schema()))
    with pytest.raises(ОшибкаМодуля):
        МенеджерМодулей._manifest_from_json(raw.replace('"ключ":"enabled"', '"ключ":"enabled","ключ":"enabled"'))
    with pytest.raises(ОшибкаМодуля):
        МенеджерМодулей._manifest_from_json(raw.replace('"максимум":60', '"максимум":NaN'))


def test_same_version_cannot_replace_signed_manifest(tmp_path):
    service = МенеджерМодулей(tmp_path / "plugins.sqlite", authorize=lambda *a: True,
                             verify_source=lambda *a: True)
    service.установить(manifest(настройки=schema()), b"package", actor_id=1)
    changed = manifest(настройки=(НастройкаМодуля("enabled", "bool", False),))
    with pytest.raises(ОшибкаМодуля):
        service.обновить(changed, b"package", actor_id=1)
    with pytest.raises(ОшибкаМодуля):
        service.установить(changed, b"package", actor_id=1)



def test_localized_labels_are_signed_and_bounded():
    item = НастройкаМодуля("enabled", "bool", True, название="Включено")
    original = manifest(настройки=(item,))
    raw = МенеджерМодулей._manifest_json(original)
    assert МенеджерМодулей._manifest_from_json(raw) == original
    assert "Включено" in raw
    for label in ("", " пробел", "x" * 65, "a\nb", 7):
        with pytest.raises(ОшибкаМодуля):
            НастройкаМодуля("enabled", "bool", True, название=label)


def test_schema_limits_worst_case_encoded_values():
    fields = tuple(НастройкаМодуля(f"field_{i}", "enum", "я" * 48, варианты=("я" * 48,)) for i in range(32))
    with pytest.raises(ОшибкаМодуля, match="лимит"):
        manifest(настройки=fields)


def test_option_labels_are_signed_and_validated():
    field = НастройкаМодуля("mode", "enum", "quiet", варианты=("quiet", "normal"),
                           название="Режим", подписи_вариантов=("Тихий", "Обычный"))
    item = manifest(настройки=(field,))
    raw = МенеджерМодулей._manifest_json(item)
    assert МенеджерМодулей._manifest_from_json(raw) == item
    for labels in (("Один",), ("Один", ""), ("Один", "x" * 65), ["Один", "Два"]):
        with pytest.raises(ОшибкаМодуля):
            НастройкаМодуля("mode", "enum", "quiet", варианты=("quiet", "normal"), подписи_вариантов=labels)
