import json

import pytest

from plugin_preview import build_plugin_preview, load_plugin_manifests


def manifest(**changes):
    value = {
        "название": "catalog",
        "версия": "1.0.0",
        "автор_источник": "test",
        "контрольная_сумма": "a" * 64,
        "совместимая_версия_проекта": ">=2.0",
    }
    value.update(changes)
    return value


def test_preview_shows_safe_manifest_without_execution():
    text = build_plugin_preview([manifest()])
    assert "разрешён только как манифест" in text
    assert "не импортировался" in text


def test_preview_rejects_sensitive_permissions():
    text = build_plugin_preview([manifest(права=["secrets.read"])])
    assert "отклонён" in text
    assert "опасные права" in text


def test_manifest_file_missing_is_empty(tmp_path):
    assert load_plugin_manifests(tmp_path / "plugins.json") == ()


def test_manifest_file_corruption_fails_closed(tmp_path):
    path = tmp_path / "plugins.json"
    path.write_text("not-json", encoding="utf-8")
    with pytest.raises(ValueError):
        load_plugin_manifests(path)