"""Тесты локальных настроек AI без сетевых обращений."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import sqlite3

import pytest

from services.local_ai_settings import LocalAISettings, LocalAISettingsConflict


@pytest.fixture
def project(tmp_path):
    (tmp_path / "bot.py").touch()
    return tmp_path


def test_opt_in_and_revision_roundtrip(project, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Сетевые запросы запрещены")
    monkeypatch.setattr("http.client.HTTPConnection", forbidden)
    settings = LocalAISettings(project)
    empty = settings.read()
    assert empty == {"model": None, "revision": "0" * 64}
    assert settings.provider() is None
    assert not (project / "var").exists()
    saved = settings.save("qwen3:8b", empty["revision"])
    assert saved["revision"] != empty["revision"]
    assert LocalAISettings(project).read() == saved
    assert settings.provider().model == "qwen3:8b"
    disabled = settings.save(None, saved["revision"])
    assert disabled["model"] is None and settings.provider() is None
    with pytest.raises(LocalAISettingsConflict):
        settings.save("other", saved["revision"])


@pytest.mark.parametrize("model", ["", "model:cloud", "with spaces", "https://example.com", 12, True])
def test_invalid_model_does_not_create_storage(project, model):
    settings = LocalAISettings(project)
    with pytest.raises(ValueError):
        settings.save(model, settings.read()["revision"])
    assert not (project / "var").exists()


def test_concurrent_save_uses_compare_and_swap(project):
    settings = LocalAISettings(project)
    revision = settings.read()["revision"]

    def save(model):
        try:
            return LocalAISettings(project).save(model, revision)["model"]
        except LocalAISettingsConflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, ("model-one", "model-two")))
    assert results.count(None) == 1
    assert settings.read()["model"] in results


def test_corrupt_storage_is_not_overwritten(project):
    settings = LocalAISettings(project)
    saved = settings.save("model-one", settings.read()["revision"])
    path = project / "var" / "local-ai-settings.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA user_version=9")
    before = path.read_bytes()
    with pytest.raises(ValueError):
        settings.read()
    with pytest.raises(ValueError):
        settings.save("model-two", saved["revision"])
    assert path.read_bytes() == before


def test_rejects_unconfirmed_project_and_invalid_revision(tmp_path):
    with pytest.raises(ValueError):
        LocalAISettings(tmp_path)
    (tmp_path / "bot.py").touch()
    settings = LocalAISettings(tmp_path)
    with pytest.raises(ValueError):
        settings.save("model", None)
    assert not (tmp_path / "var").exists()


def test_rejects_hardlinked_database(project, tmp_path):
    settings = LocalAISettings(project)
    saved = settings.save("model", settings.read()["revision"])
    path = project / "var" / "local-ai-settings.sqlite3"
    link = tmp_path / "linked.sqlite3"
    try:
        os.link(path, link)
    except OSError:
        pytest.skip("Жёсткие ссылки недоступны")
    with pytest.raises(ValueError):
        settings.read()
    with pytest.raises(ValueError):
        settings.save("other", saved["revision"])


def test_rejects_linked_storage_directory(project, tmp_path):
    target = tmp_path / "outside"
    target.mkdir()
    try:
        (project / "var").symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("Символьные ссылки недоступны")
    settings = LocalAISettings(project)
    with pytest.raises(ValueError):
        settings.read()
    with pytest.raises(ValueError):
        settings.save("model", "0" * 64)
    assert not list(target.iterdir())

def test_stale_first_save_does_not_create_an_unreadable_database(project):
    settings = LocalAISettings(project)
    with pytest.raises(LocalAISettingsConflict):
        settings.save("model", "1" * 64)
    assert settings.read() == {"model": None, "revision": "0" * 64}
    assert not (project / "var").exists()


def test_telegram_and_dashboard_can_resolve_the_same_live_project_setting(project, monkeypatch):
    from local_ai import local_provider_for_project

    monkeypatch.delenv("STEAM_CART_LOCAL_AI_MODEL", raising=False)
    settings = LocalAISettings(project)
    assert local_provider_for_project(project) is None
    saved = settings.save("qwen3:8b", settings.read()["revision"])
    assert local_provider_for_project(project).model == settings.provider().model == "qwen3:8b"
    saved = settings.save("another-model", saved["revision"])
    assert local_provider_for_project(project).model == "another-model"
    settings.save(None, saved["revision"])
    assert local_provider_for_project(project) is None


def test_environment_override_keeps_existing_managed_behavior(project, monkeypatch):
    from local_ai import local_provider_for_project

    settings = LocalAISettings(project)
    settings.save("panel-model", settings.read()["revision"])
    monkeypatch.setenv("STEAM_CART_LOCAL_AI_MODEL", "managed-model")
    assert local_provider_for_project(project).model == "managed-model"
    monkeypatch.setenv("STEAM_CART_LOCAL_AI_MODEL", "model:cloud")
    with pytest.raises(ValueError):
        local_provider_for_project(project)
    assert settings.read()["model"] == "panel-model"
