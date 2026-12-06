from __future__ import annotations

import steam_asf
import pytest


_STEAM_ID = "76561197960265729"
_REMOTE_STEAM_ID = "76561197960265730"


def _checker():
    identity_check = getattr(steam_asf, "проверить_привязку_steamid_asf", None)
    assert callable(identity_check), "нужна явная read-only проверка ASF-профиля"
    return identity_check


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

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return payload

    response = Response()
    response.status_code = status_code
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
        },
    )]
    assert result == {"состояние": "подтверждено", "подключено": True, "совпадает": True}
    assert _STEAM_ID not in repr(result)


def test_asf_identity_check_reports_mismatch_without_exposing_remote_steam_id(monkeypatch):
    _install_get(monkeypatch, _payload(steam_id=_REMOTE_STEAM_ID))

    result = _checker()("test_bot", _STEAM_ID)

    assert result == {"состояние": "не_совпадает", "подключено": True, "совпадает": False}
    assert _REMOTE_STEAM_ID not in repr(result)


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

        @staticmethod
        def raise_for_status():
            return None

        @staticmethod
        def json():
            raise ValueError(secret_body)

    monkeypatch.setattr(steam_asf.requests, "get", lambda *_args, **_kwargs: Response())
    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", "https://asf.example.test:1242/Api/Command")

    with pytest.raises(ValueError) as error:
        _checker()("test_bot", _STEAM_ID)

    assert secret_body not in str(error.value)
    assert str(error.value) == "ASF IPC вернул некорректный JSON."
