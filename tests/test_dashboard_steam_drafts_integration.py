"""Подключение черновиков Steam без изменения действующих профилей."""

import json

import pytest

import dashboard_local
from services.steam_profile_import import ОшибкаПрофилей


def test_local_panel_uses_project_drafts_and_rereads_source(tmp_path, monkeypatch):
    data = tmp_path / "data"
    project = tmp_path / "project"
    data.mkdir()
    project.mkdir()
    source = data / "steam_accounts.json"
    current = {"accounts": {"Первый": {"steam_id": "76561198000000001", "asf_bot": "Farm1"}}, "active": "Первый"}
    source.write_text(json.dumps(current, ensure_ascii=False), encoding="utf-8")
    original = source.read_bytes()
    captured = {}
    monkeypatch.setattr(dashboard_local, "создать_сервер", lambda snapshot, token, **kwargs: captured.update(kwargs) or object())
    dashboard_local.создать_локальный_сервер(data, порт=0, каталог_проекта=project)
    store = captured["хранилище_черновиков_steam"]
    read = captured["поставщик_исходных_профилей_steam"]
    raw = json.dumps({"accounts": {"Второй": {"steam_id": "76561198000000002", "asf_bot": "Farm2"}}}, ensure_ascii=False).encode()
    saved = store.import_selected(raw, [0], store.snapshot()["версия"], read())
    assert saved["профили"][0]["имя"] == "Второй"
    assert source.read_bytes() == original
    assert not (data / "var").exists()
    assert (project / "var").is_dir()
    source.write_text("{", encoding="utf-8")
    with pytest.raises(ОшибкаПрофилей):
        read()


def test_no_project_disables_drafts(tmp_path, monkeypatch):
    captured = {}
    monkeypatch.setattr(dashboard_local, "создать_сервер", lambda snapshot, token, **kwargs: captured.update(kwargs) or object())
    dashboard_local.создать_локальный_сервер(tmp_path, порт=0)
    assert captured["хранилище_черновиков_steam"] is None
