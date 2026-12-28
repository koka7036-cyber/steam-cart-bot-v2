import json

import pytest

from services.steam_session_file_source import SteamSessionFileSource
from services.steam_session_registry import SteamSessionRegistry


STEAM_ID = "76561198000000001"


def _cookie(steamid64):
    return f"{steamid64}||session-token"


class CookieRecorder:
    def __init__(self):
        self.values = []

    def __call__(self, steamid64, cookie):
        self.values.append((steamid64, cookie))
        return cookie == _cookie(steamid64)


def test_source_loads_only_requested_account_into_registry_without_exposing_cookie(tmp_path):
    root = tmp_path / "steam_sessions"
    root.mkdir()
    (root / f"{STEAM_ID}.json").write_text(json.dumps({
        "steamLoginSecure": _cookie(STEAM_ID),
        "timestamp": 1,
    }), encoding="utf-8")
    other_id = "76561198000000002"
    (root / f"{other_id}.json").write_text(json.dumps({
        "steamLoginSecure": _cookie(other_id),
        "timestamp": 1,
    }), encoding="utf-8")
    validator = CookieRecorder()
    registry = SteamSessionRegistry(validator)

    assert SteamSessionFileSource(root, registry).загрузить(STEAM_ID) is True

    assert registry.get(STEAM_ID).steamid64 == STEAM_ID
    assert registry.get(other_id) is None
    assert validator.values == [(STEAM_ID, _cookie(STEAM_ID))] * 2


def test_source_missing_file_does_not_change_registry(tmp_path):
    validator = CookieRecorder()
    registry = SteamSessionRegistry(validator)

    assert SteamSessionFileSource(tmp_path / "sessions", registry).загрузить(STEAM_ID) is False
    assert registry.get(STEAM_ID) is None
    assert validator.values == []


@pytest.mark.parametrize(
    "contents",
    (
        '{"steamLoginSecure":"cookie","steamLoginSecure":"other"}',
        '{"steamLoginSecure":7}',
        '{"steamLoginSecure":"cookie","unexpected":"value"}',
        '{"steamLoginSecure":"cookie","timestamp":true}',
        '[]',
    ),
)
def test_source_rejects_malformed_or_ambiguous_session_file(tmp_path, contents):
    root = tmp_path / "sessions"
    root.mkdir()
    path = root / f"{STEAM_ID}.json"
    path.write_text(contents, encoding="utf-8")
    registry = SteamSessionRegistry(CookieRecorder())

    with pytest.raises(ValueError, match="файл Steam-сессии недействителен"):
        SteamSessionFileSource(root, registry).загрузить(STEAM_ID)

    assert registry.get(STEAM_ID) is None
    assert path.read_text(encoding="utf-8") == contents


def test_source_rejects_cookie_for_a_different_profile_without_logging_it(tmp_path, caplog):
    root = tmp_path / "sessions"
    root.mkdir()
    secret = _cookie("76561198000000002")
    path = root / f"{STEAM_ID}.json"
    path.write_text(json.dumps({"steamLoginSecure": secret}), encoding="utf-8")
    registry = SteamSessionRegistry(lambda _steamid64, _cookie: True)

    with pytest.raises(ValueError, match="файл Steam-сессии недействителен"):
        SteamSessionFileSource(root, registry).загрузить(STEAM_ID)

    assert secret not in caplog.text
    assert registry.get(STEAM_ID) is None
    assert path.read_text(encoding="utf-8") == json.dumps({"steamLoginSecure": secret})


def test_source_rejects_invalid_steam_id_before_file_access(tmp_path):
    registry = SteamSessionRegistry(CookieRecorder())
    source = SteamSessionFileSource(tmp_path, registry)

    with pytest.raises(ValueError, match="SteamID64 задан некорректно"):
        source.загрузить("../session")


def test_invalid_replacement_does_not_leave_previous_session_active(tmp_path):
    root = tmp_path / "sessions"
    root.mkdir()
    path = root / f"{STEAM_ID}.json"
    path.write_text(json.dumps({"steamLoginSecure": _cookie(STEAM_ID)}), encoding="utf-8")
    registry = SteamSessionRegistry(lambda _steamid64, _cookie: True)
    source = SteamSessionFileSource(root, registry)
    assert source.загрузить(STEAM_ID) is True

    path.write_text('{"steamLoginSecure":false}', encoding="utf-8")
    with pytest.raises(ValueError, match="файл Steam-сессии недействителен"):
        source.загрузить(STEAM_ID)

    assert registry.get(STEAM_ID) is None

def test_source_rejects_hardlinked_file(tmp_path):
    import os
    root = tmp_path / "sessions"
    root.mkdir()
    original = tmp_path / "original.json"
    original.write_text(json.dumps({"steamLoginSecure": _cookie(STEAM_ID)}), encoding="utf-8")
    try:
        os.link(original, root / f"{STEAM_ID}.json")
    except OSError:
        pytest.skip("Жёсткие ссылки недоступны")
    registry = SteamSessionRegistry(CookieRecorder())
    with pytest.raises(ValueError, match="файл Steam-сессии недействителен"):
        SteamSessionFileSource(root, registry).загрузить(STEAM_ID)
    assert not registry.содержит_зарегистрированную_сессию(STEAM_ID)


def test_source_rejects_linked_parent(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / f"{STEAM_ID}.json").write_text(json.dumps({"steamLoginSecure": _cookie(STEAM_ID)}), encoding="utf-8")
    link = tmp_path / "linked"
    try:
        link.symlink_to(real, target_is_directory=True)
    except OSError:
        pytest.skip("Создание символических ссылок недоступно")
    registry = SteamSessionRegistry(CookieRecorder())
    with pytest.raises(ValueError, match="файл Steam-сессии недействителен"):
        SteamSessionFileSource(link, registry).загрузить(STEAM_ID)


def test_source_rejects_replaced_file_before_read(tmp_path, monkeypatch):
    import os
    root = tmp_path / "sessions"
    root.mkdir()
    path = root / f"{STEAM_ID}.json"
    path.write_text(json.dumps({"steamLoginSecure": _cookie(STEAM_ID)}), encoding="utf-8")
    replacement = root / "replacement"
    replacement.write_text(json.dumps({"steamLoginSecure": _cookie(STEAM_ID)}), encoding="utf-8")
    original_open = os.open

    def replace_before_open(filename, flags, *args, **kwargs):
        os.replace(replacement, path)
        return original_open(filename, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", replace_before_open)
    registry = SteamSessionRegistry(CookieRecorder())
    with pytest.raises(ValueError, match="файл Steam-сессии недействителен"):
        SteamSessionFileSource(root, registry).загрузить(STEAM_ID)
    assert not registry.содержит_зарегистрированную_сессию(STEAM_ID)
