import json

import pytest

import plugin_preview
from plugin_preview import (
    build_installed_plugin_catalog,
    build_installed_plugin_preview,
    build_plugin_preview,
    load_plugin_manifests,
)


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


def test_catalog_returns_read_only_summary_and_redacts_manifest_fields():
    from log_redaction import register_secret

    secret = "Synthetic-Web-Plugin-Secret"
    register_secret("test_web_plugin_catalog_secret", secret)
    try:
        build_catalog = getattr(plugin_preview, "build_plugin_catalog", None)
        assert callable(build_catalog)
        catalog = build_catalog([
            manifest(название=f"catalog token={secret}", права=["catalog.read"]),
            manifest(название="unknown", права=["custom.unknown"]),
        ])
    finally:
        register_secret("test_web_plugin_catalog_secret", "")

    assert catalog["доступность"] == "доступна"
    assert [item["статус"] for item in catalog["манифесты"]] == ["только манифест", "отклонён"]
    assert "catalog.read" in catalog["манифесты"][0]["детали"]
    assert catalog["манифесты"][0]["доверие"] == "требует проверки"
    assert catalog["манифесты"][0]["права"] == "catalog.read"
    assert catalog["манифесты"][0]["зависимости"] == "нет"
    assert "неподдерживаемые права" in catalog["манифесты"][1]["детали"]
    assert catalog["манифесты"][1]["доверие"] == "требует проверки"
    assert catalog["манифесты"][1]["права"] == "custom.unknown"
    assert catalog["манифесты"][1]["зависимости"] == "нет"
    assert secret not in json.dumps(catalog, ensure_ascii=False)


def test_catalog_caps_list_size_and_reports_hidden_count():
    catalog = plugin_preview.build_plugin_catalog([
        manifest(название=f"plugin-{index}") for index in range(35)
    ])

    assert len(catalog["манифесты"]) == 30
    assert catalog["скрыто"] == 5


def test_preview_rejects_sensitive_permissions():
    text = build_plugin_preview([manifest(права=["secrets.read"])])
    assert "отклонён" in text
    assert "опасные права" in text


def test_preview_redacts_registered_secret_from_manifest_and_validation_error():
    from log_redaction import register_secret

    secret = "Synthetic-Plugin-Manifest-Secret"
    register_secret("test_plugin_preview_secret", secret)
    try:
        text = build_plugin_preview([
            manifest(название=secret, уровень_риска=secret),
        ])
    finally:
        register_secret("test_plugin_preview_secret", "")

    assert secret not in text
    assert "[REDACTED]" in text


def test_preview_stays_within_telegram_message_limit_for_large_manifest_fields():
    manifests = [
        manifest(
            название=f"plugin-{index}-" + "&" * 2000,
            уровень_риска="<invalid>" * 2000,
        )
        for index in range(30)
    ]

    text = build_plugin_preview(manifests)

    assert len(text) <= 3500
    assert "остальные записи скрыты" in text
    assert "<invalid>" not in text


def test_manifest_file_missing_is_empty(tmp_path):
    assert load_plugin_manifests(tmp_path / "plugins.json") == ()


def test_manifest_file_corruption_fails_closed(tmp_path):
    path = tmp_path / "plugins.json"
    path.write_text("not-json", encoding="utf-8")
    with pytest.raises(ValueError):
        load_plugin_manifests(path)


@pytest.mark.parametrize(
    "payload",
    (
        '[{"название":"first","название":"second"}]',
        '[{"details":{"permission":"read","permission":"write"}}]',
    ),
)
def test_manifest_file_rejects_duplicate_json_keys(tmp_path, payload):
    path = tmp_path / "plugins.json"
    path.write_text(payload, encoding="utf-8")
    original = path.read_bytes()

    with pytest.raises(ValueError, match="unavailable or corrupted"):
        load_plugin_manifests(path)

    assert path.read_bytes() == original


def test_manifest_file_rejects_oversized_input(tmp_path):
    path = tmp_path / "plugins.json"
    path.write_bytes(b" " * (1024 * 1024 + 1))

    with pytest.raises(ValueError, match="exceeds the supported size"):
        load_plugin_manifests(path)


def test_manifest_file_rejects_too_many_entries(tmp_path):
    path = tmp_path / "plugins.json"
    path.write_text(json.dumps([{}] * 1001), encoding="utf-8")

    with pytest.raises(ValueError, match="too many entries"):
        load_plugin_manifests(path)


def test_installed_plugin_preview_reports_safe_state_and_never_claims_execution():
    state = {
        "доступность": "доступна",
        "модули": ({
            "название": "<catalog>", "версия": "1.0.0", "включён": True,
            "код_исполняется": False, "целостность": "проверена",
        },),
        "скрыто": 0,
    }
    text = build_installed_plugin_preview(state)

    assert "&lt;catalog&gt;" in text
    assert "включён" in text
    assert "код не запускается" in text
    assert "<catalog>" not in text


def test_installed_plugin_catalog_bounds_and_redacts_values():
    from log_redaction import register_secret

    secret = "Synthetic-Installed-Plugin-Secret"
    register_secret("test_installed_plugin_secret", secret)
    try:
        catalog = build_installed_plugin_catalog({
            "доступность": "доступна",
            "модули": [{
                "название": f"catalog {secret}", "версия": "1.0.0",
                "включён": True, "целостность": "проверена",
                "секретный_пакет": "never expose",
            }],
            "скрыто": 3,
        })
    finally:
        register_secret("test_installed_plugin_secret", "")

    rendered = json.dumps(catalog, ensure_ascii=False)
    assert secret not in rendered
    assert "never expose" not in rendered
    assert catalog["модули"][0]["код_исполняется"] is False
    assert catalog["скрыто"] == 3


def test_installed_plugin_preview_respects_telegram_limit():
    text = build_installed_plugin_preview({
        "доступность": "доступна",
        "модули": tuple({
            "название": f"plugin-{index}-" + "x" * 80,
            "версия": "1.0.0",
            "включён": True,
            "целостность": "проверена",
        } for index in range(30)),
        "скрыто": 0,
    })

    assert len(text) <= 1800
    assert "список сокращён" in text
