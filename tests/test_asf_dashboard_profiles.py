from __future__ import annotations

import requests

from services.asf_dashboard_profiles import (
    create_asf_client_for_bot,
    get_asf_ipc_scope,
)


class _Response:
    status_code = 200

    def raise_for_status(self):
        return None

    def json(self):
        return {"Success": True, "Result": "read-only status"}


class _Transport:
    def __init__(self):
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return _Response()

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return _Response()


def test_selected_asf_bot_uses_its_own_environment_profile():
    environment = {
        "ASF_IPC_PROFILE_PRIMARY_URL": "http://127.0.0.1:1242/Api/Command",
        "ASF_IPC_PROFILE_PRIMARY_PASSWORD": "first-private-password",
        "ASF_IPC_PROFILE_SECONDARY_URL": "http://127.0.0.1:1243/Api/Command",
        "ASF_IPC_PROFILE_SECONDARY_PASSWORD": "second-private-password",
    }
    first_transport = _Transport()
    second_transport = _Transport()

    first = create_asf_client_for_bot(
        "primary", environment=environment, transport=first_transport,
    )
    second = create_asf_client_for_bot(
        "secondary", environment=environment, transport=second_transport,
    )

    assert first.get_bot_status("primary")[0] is True
    assert second.get_bot_status("secondary")[0] is True
    assert first_transport.calls[0][0] == "http://127.0.0.1:1242/Api/Command"
    assert first_transport.calls[0][1]["headers"] == {
        "Authentication": "first-private-password",
    }
    assert second_transport.calls[0][0] == "http://127.0.0.1:1243/Api/Command"
    assert second_transport.calls[0][1]["headers"] == {
        "Authentication": "second-private-password",
    }
    assert get_asf_ipc_scope("primary", environment=environment) == "per-profile"
    assert get_asf_ipc_scope("secondary", environment=environment) == "per-profile"


def test_profiles_without_overrides_keep_the_legacy_ipc_environment():
    transport = _Transport()
    client = create_asf_client_for_bot(
        "primary",
        environment={
            "ASF_IPC_URL": "http://127.0.0.1:1242/Api/Command",
            "ASF_IPC_PASSWORD": "legacy-private-password",
        },
        transport=transport,
    )

    assert client.get_bot_status("primary")[0] is True
    assert transport.calls[0][0] == "http://127.0.0.1:1242/Api/Command"
    assert transport.calls[0][1]["headers"] == {
        "Authentication": "legacy-private-password",
    }
    assert get_asf_ipc_scope("primary", environment={}) == "shared"


def test_profile_scope_does_not_expose_ipc_url_or_password():
    secret = "ipc-password-never-return-this"
    environment = {
        "ASF_IPC_PROFILE_PRIMARY_URL": "https://ipc.example.invalid/Api/Command",
        "ASF_IPC_PROFILE_PRIMARY_PASSWORD": secret,
    }
    client = create_asf_client_for_bot(
        "primary", environment=environment, transport=_Transport(),
    )

    assert secret not in repr(client)
    assert secret not in get_asf_ipc_scope("primary", environment=environment)
    assert "ipc.example.invalid" not in get_asf_ipc_scope("primary", environment=environment)


def test_partial_or_ambiguous_profile_configuration_fails_closed():
    incomplete = {
        "ASF_IPC_PROFILE_PRIMARY_PASSWORD": "private-password",
    }
    try:
        create_asf_client_for_bot("primary", environment=incomplete)
    except ValueError as error:
        assert "private-password" not in str(error)
    else:
        raise AssertionError("Частная конфигурация без URL должна быть отклонена")

    ambiguous = {
        "ASF_IPC_PROFILE_PRIMARY_URL": "http://127.0.0.1:1242/Api/Command",
        "asf_ipc_profile_primary_url": "http://127.0.0.1:1243/Api/Command",
    }
    try:
        create_asf_client_for_bot("primary", environment=ambiguous)
    except ValueError as error:
        assert "http://" not in str(error)
    else:
        raise AssertionError("Неоднозначные имена переменных должны быть отклонены")


def test_remote_http_profile_is_rejected_before_transport_use():
    transport = _Transport()
    client = create_asf_client_for_bot(
        "primary",
        environment={
            "ASF_IPC_PROFILE_PRIMARY_URL": "http://asf.example.invalid/Api/Command",
        },
        transport=transport,
    )

    assert client.get_bot_status("primary") == (
        False, "Удалённый ASF IPC требует HTTPS.",
    )
    assert transport.calls == []


def test_profile_transport_errors_never_return_the_ipc_password():
    secret = "private-password-from-profile"

    class _FailingTransport(_Transport):
        def post(self, _url, **_kwargs):
            raise requests.ConnectionError(f"transport detail contains {secret}")

    client = create_asf_client_for_bot(
        "primary",
        environment={
            "ASF_IPC_PROFILE_PRIMARY_URL": "http://127.0.0.1:1242/Api/Command",
            "ASF_IPC_PROFILE_PRIMARY_PASSWORD": secret,
        },
        transport=_FailingTransport(),
    )

    success, message = client.get_bot_status("primary")
    assert success is False
    assert secret not in message
    assert secret not in repr(client)


def test_steam_asf_wrapper_uses_profile_specific_client(monkeypatch):
    import steam_asf

    transport = _Transport()
    monkeypatch.setenv(
        "ASF_IPC_PROFILE_PRIMARY_URL", "http://127.0.0.1:1242/Api/Command",
    )
    monkeypatch.setenv("ASF_IPC_PROFILE_PRIMARY_PASSWORD", "wrapper-private-password")
    monkeypatch.setattr(steam_asf, "requests", transport)
    get_status = steam_asf.get_bot_status_for_dashboard

    assert get_status("primary") == (True, "read-only status")
    assert transport.calls[0][0] == "http://127.0.0.1:1242/Api/Command"
    assert transport.calls[0][1]["headers"] == {
        "Authentication": "wrapper-private-password",
    }


def test_non_ascii_asf_bot_names_keep_the_legacy_shared_client(monkeypatch):
    import steam_asf

    transport = _Transport()
    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", "http://127.0.0.1:1242/Api/Command")
    monkeypatch.setattr(steam_asf, "ПАРОЛЬ_IPC_ASF", "legacy-private-password")
    monkeypatch.setattr(steam_asf, "requests", transport)
    get_status = steam_asf.get_bot_status_for_dashboard

    assert get_status("\u0411\u043e\u0442") == (True, "read-only status")
    assert transport.calls[0][1]["headers"] == {
        "Authentication": "legacy-private-password",
    }


def test_steam_asf_wrapper_trims_profile_name_before_resolving_ipc(monkeypatch):
    import steam_asf

    transport = _Transport()
    monkeypatch.setenv(
        "ASF_IPC_PROFILE_PRIMARY_URL", "http://127.0.0.1:1242/Api/Command",
    )
    monkeypatch.setattr(steam_asf, "requests", transport)
    get_status = steam_asf.get_bot_status_for_dashboard

    assert get_status(" primary ") == (True, "read-only status")
    assert transport.calls[0][1]["json"] == {"Command": "status primary"}


def test_legacy_steam_asf_status_ignores_dashboard_profile_override(monkeypatch):
    import steam_asf

    transport = _Transport()
    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", "http://127.0.0.1:1242/Api/Command")
    monkeypatch.setattr(steam_asf, "ПАРОЛЬ_IPC_ASF", "legacy-private-password")
    monkeypatch.setenv("ASF_IPC_PROFILE_PRIMARY_URL", "http://127.0.0.1:1243/Api/Command")
    monkeypatch.setenv("ASF_IPC_PROFILE_PRIMARY_PASSWORD", "dashboard-private-password")
    monkeypatch.setattr(steam_asf, "requests", transport)

    assert steam_asf.получить_статус_бота_asf("primary") == (True, "read-only status")
    assert transport.calls[0][0] == "http://127.0.0.1:1242/Api/Command"
    assert transport.calls[0][1]["headers"] == {
        "Authentication": "legacy-private-password",
    }


def test_dashboard_status_uses_profile_specific_ipc(monkeypatch):
    import steam_asf

    transport = _Transport()
    monkeypatch.setenv("ASF_IPC_PROFILE_PRIMARY_URL", "http://127.0.0.1:1243/Api/Command")
    monkeypatch.setenv("ASF_IPC_PROFILE_PRIMARY_PASSWORD", "dashboard-private-password")
    monkeypatch.setattr(steam_asf, "requests", transport)

    assert steam_asf.get_bot_status_for_dashboard("primary") == (True, "read-only status")
    assert transport.calls[0][0] == "http://127.0.0.1:1243/Api/Command"
    assert transport.calls[0][1]["headers"] == {
        "Authentication": "dashboard-private-password",
    }
