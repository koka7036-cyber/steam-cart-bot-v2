from __future__ import annotations

import json

import steam_asf
import pytest


_STEAM_ID = "76561197960265729"
_REMOTE_STEAM_ID = "76561197960265730"


def _checker():
    identity_check = getattr(steam_asf, "проверить_привязку_steamid_asf", None)
    assert callable(identity_check), "нужна явная read-only проверка ASF-профиля"
    return identity_check


def _farming_status():
    status = getattr(steam_asf, "get_farming_status_for_dashboard", None)
    assert callable(status), "нужна явная read-only сводка состояния фарма ASF"
    return status


def _payload(*, connected=True, steam_id=_STEAM_ID, result=None, success=True):
    return {
        "Success": success,
        "Result": result if result is not None else {
            "test_bot": {
                "IsConnectedAndLoggedOn": connected,
                "s_SteamID": steam_id,
            }
        },
    }


def _install_get(monkeypatch, payload, *, status_code=200):
    calls = []
    raw = json.dumps(payload).encode("utf-8")

    class Response:
        headers = {"Content-Length": str(len(raw))}

        def __init__(self):
            self.status_code = status_code

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size):
            return (raw[offset:offset + chunk_size] for offset in range(0, len(raw), chunk_size))

        def close(self):
            return None

    response = Response()
    monkeypatch.setattr(steam_asf.requests, "get", lambda url, **kwargs: (calls.append((url, kwargs)), response)[1])
    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", "http://127.0.0.1:1242/Api/Command")
    monkeypatch.setattr(steam_asf, "ПАРОЛЬ_IPC_ASF", "synthetic-test-password")
    return calls


def test_asf_identity_check_uses_only_exact_bot_get_and_returns_no_account_id(monkeypatch):
    calls = _install_get(monkeypatch, _payload())
    result = _checker()("test_bot", _STEAM_ID)

    assert calls == [(
        "http://127.0.0.1:1242/Api/Bot/test_bot",
        {
            "headers": {"Authentication": "synthetic-test-password"},
            "timeout": 15,
            "allow_redirects": False,
            "stream": True,
        },
    )]
    assert result == {"состояние": "подтверждено", "подключено": True, "совпадает": True}
    assert _STEAM_ID not in repr(result)


@pytest.mark.parametrize(("http_status", "payload", "state", "version"), [
    (200, {"Success": True, "Result": {
        "Version": "7.0.1.0", "GlobalConfig": {"IPCPassword": "synthetic-secret"},
    }}, "доступен", "7.0.1.0"),
    (401, {}, "нет доступа", None),
    (403, {}, "нет доступа", None),
    (503, {}, "недоступен", None),
    (200, {"Success": True, "Result": {"Version": "synthetic-secret"}}, "неверный ответ", None),
])
def test_asf_instance_status_filters_response_and_distinguishes_errors(
    monkeypatch, http_status, payload, state, version,
):
    calls = _install_get(monkeypatch, payload, status_code=http_status)
    monkeypatch.setenv("ASF_IPC_PROFILE_SECOND_URL", "http://127.0.0.1:2242/Api/Command")
    assert steam_asf.get_instance_status_for_dashboard("second") == {
        "состояние": state, "версия": version,
    }
    assert calls == [("http://127.0.0.1:2242/Api/ASF", {
        "headers": None, "timeout": 15, "allow_redirects": False, "stream": True,
    })]


def test_asf_identity_check_reports_mismatch_without_exposing_remote_steam_id(monkeypatch):
    _install_get(monkeypatch, _payload(steam_id=_REMOTE_STEAM_ID))

    result = _checker()("test_bot", _STEAM_ID)

    assert result == {"состояние": "не_совпадает", "подключено": True, "совпадает": False}
    assert _REMOTE_STEAM_ID not in repr(result)


def test_asf_instance_status_timeout_uses_default_profile_without_leaking_error(monkeypatch):
    _install_get(monkeypatch, {})
    calls = []

    def timeout(url, **kwargs):
        calls.append(url)
        raise steam_asf.requests.Timeout("synthetic-secret")

    monkeypatch.setattr(steam_asf.requests, "get", timeout)
    assert steam_asf.get_instance_status_for_dashboard("test_bot") == {
        "состояние": "недоступен", "версия": None,
    }
    assert calls == ["http://127.0.0.1:1242/Api/ASF"]


def test_asf_instance_status_unexpected_transport_error_fails_closed(monkeypatch):
    _install_get(monkeypatch, {})

    def broken_transport(_url, **_kwargs):
        raise RuntimeError("synthetic-secret")

    monkeypatch.setattr(steam_asf.requests, "get", broken_transport)

    assert steam_asf.get_instance_status_for_dashboard("test_bot") == {
        "состояние": "недоступен", "версия": None,
    }


def test_asf_identity_check_never_confirms_offline_bot_even_with_stale_id(monkeypatch):
    _install_get(monkeypatch, _payload(connected=False, steam_id=_STEAM_ID))

    result = _checker()("test_bot", _STEAM_ID)

    assert result == {"состояние": "не_подключен", "подключено": False, "совпадает": None}


@pytest.mark.parametrize("payload", [
    _payload(success=False),
    _payload(result={"another_bot": {"IsConnectedAndLoggedOn": True, "s_SteamID": _STEAM_ID}}),
    _payload(result={
        "test_bot": {"IsConnectedAndLoggedOn": True, "s_SteamID": _STEAM_ID},
        "another_bot": {"IsConnectedAndLoggedOn": True, "s_SteamID": _STEAM_ID},
    }),
    _payload(result={"test_bot": {"IsConnectedAndLoggedOn": "true", "s_SteamID": _STEAM_ID}}),
    _payload(steam_id=76561197960265729),
])
def test_asf_identity_check_rejects_malformed_or_ambiguous_bot_response(monkeypatch, payload):
    _install_get(monkeypatch, payload)

    with pytest.raises(ValueError):
        _checker()("test_bot", _STEAM_ID)


@pytest.mark.parametrize(("bot_name", "steam_id"), [
    ("test_bot/../private", _STEAM_ID),
    ("test_bot", "７６５６１１９７９６０２６５７２９"),
    ("test_bot", "not-a-steamid"),
])
def test_asf_identity_check_rejects_untrusted_inputs_without_network(monkeypatch, bot_name, steam_id):
    calls = []
    monkeypatch.setattr(steam_asf.requests, "get", lambda *_args, **_kwargs: calls.append(True))

    with pytest.raises(ValueError):
        _checker()(bot_name, steam_id)

    assert calls == []


def test_asf_identity_check_rejects_redirect_without_following_it(monkeypatch):
    calls = _install_get(monkeypatch, _payload(), status_code=302)

    with pytest.raises(ValueError):
        _checker()("test_bot", _STEAM_ID)

    assert calls[0][1]["allow_redirects"] is False


def test_asf_identity_check_hides_remote_json_decode_error(monkeypatch):
    secret_body = "synthetic-private-asf-response-body"

    class Response:
        status_code = 200
        headers = {"Content-Length": str(len(secret_body))}

        @staticmethod
        def raise_for_status():
            return None

        @staticmethod
        def iter_content(chunk_size):
            return iter((secret_body.encode("utf-8"),))

        @staticmethod
        def close():
            return None

    monkeypatch.setattr(steam_asf.requests, "get", lambda *_args, **_kwargs: Response())
    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", "https://asf.example.test:1242/Api/Command")

    with pytest.raises(ValueError) as error:
        _checker()("test_bot", _STEAM_ID)

    assert secret_body not in str(error.value)
    assert str(error.value) == "ASF IPC вернул некорректный JSON."


def test_asf_farming_status_uses_bot_get_and_returns_only_allowlisted_fields(monkeypatch):
    secret = "synthetic-steam-password"
    payload = {
        "Success": True,
        "Result": {
            "Test_Bot": {
                "BotName": "test_bot",
                "IsConnectedAndLoggedOn": True,
                "s_SteamID": _STEAM_ID,
                "PublicIP": "192.0.2.10",
                "BotConfig": {"SteamPassword": secret},
                "CardsFarmer": {
                    "NowFarming": True,
                    "Paused": False,
                    "CurrentGamesFarming": [{"AppID": 730, "GameName": "CS2", "Hidden": secret}],
                    "GamesToFarm": [{"AppID": 10}, {"AppID": 20}],
                    "TimeRemaining": "00:30:00",
                },
            },
        },
    }
    calls = _install_get(monkeypatch, payload)

    result = _farming_status()("test_bot")

    assert calls == [(
        "http://127.0.0.1:1242/Api/Bot/test_bot",
        {
            "headers": {"Authentication": "synthetic-test-password"},
            "timeout": 15,
            "allow_redirects": False,
            "stream": True,
        },
    )]
    assert result == {
        "профиль_asf": "test_bot",
        "подключено": True,
        "состояние_фарма": "активен",
        "игр_сейчас": 1,
        "игр_в_очереди": 2,
        "текущие_игры": [{"app_id": 730, "название": "CS2"}],
    }
    assert secret not in repr(result)
    assert "192.0.2.10" not in repr(result)
    assert _STEAM_ID not in repr(result)


def test_asf_farming_status_does_not_infer_farming_state_when_bot_is_offline(monkeypatch):
    payload = {
        "Success": True,
        "Result": {
            "test_bot": {
                "IsConnectedAndLoggedOn": False,
                "CardsFarmer": {"NowFarming": True, "Paused": False},
            },
        },
    }
    _install_get(monkeypatch, payload)

    assert _farming_status()("test_bot") == {
        "профиль_asf": "test_bot",
        "подключено": False,
        "состояние_фарма": "не подтверждено",
        "игр_сейчас": None,
        "игр_в_очереди": None,
    }


@pytest.mark.parametrize("payload", [
    {"Success": "true", "Result": {"test_bot": {}}},
    {"Success": True, "Result": {"test_bot": {"IsConnectedAndLoggedOn": True}}},
    {"Success": True, "Result": {"test_bot": {
        "IsConnectedAndLoggedOn": True,
        "CardsFarmer": {"NowFarming": "true", "Paused": False},
    }}},
    {"Success": True, "Result": {
        "test_bot": {
            "IsConnectedAndLoggedOn": True,
            "CardsFarmer": {
                "NowFarming": True, "Paused": False,
                "CurrentGamesFarming": [], "GamesToFarm": [],
            },
        },
        "TEST_BOT": {
            "IsConnectedAndLoggedOn": True,
            "CardsFarmer": {
                "NowFarming": True, "Paused": False,
                "CurrentGamesFarming": [], "GamesToFarm": [],
            },
        },
    }},
])
def test_asf_farming_status_rejects_malformed_bot_state(monkeypatch, payload):
    _install_get(monkeypatch, payload)

    with pytest.raises(ValueError):
        _farming_status()("test_bot")
