"""Profile-bound Steam HTTP transport uses validated in-memory sessions only."""
from __future__ import annotations

import importlib

import pytest


STEAM_A = "76561198000000001"
STEAM_B = "76561198000000002"
COOKIE_A = f"{STEAM_A}||synthetic-cookie-a"
COOKIE_B = f"{STEAM_B}||synthetic-cookie-b"


class _Response:
    status_code = 200

    @staticmethod
    def json():
        return {"tradeofferid": "1234567890"}


def _types():
    try:
        transport_module = importlib.import_module("services.steam_profile_trade_transport")
    except ModuleNotFoundError:
        transport_module = None
    adapter_module = importlib.import_module("services.steam_trade_adapter")
    return getattr(transport_module, "SteamProfileTradeTransport", None), adapter_module.SteamTradeAdapter


def _registry(validator=None):
    from services.steam_session_registry import SteamSessionRegistry

    registry = SteamSessionRegistry(validator or (lambda _steamid64, _cookie: True))
    registry.register(STEAM_A, COOKIE_A)
    registry.register(STEAM_B, COOKIE_B)
    return registry


def test_adapter_binds_request_cookie_to_exact_selected_profile_once():
    transport_type, adapter_type = _types()
    assert transport_type is not None, "Нужен транспорт Steam, который сам выбирает проверенную cookie по SteamID"
    calls = []

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        return _Response()

    recipient_account_id = str(int(STEAM_B) - 76561197960265728)
    data = {
        "sessionid": "a" * 24,
        "partner": STEAM_B,
        "trade_offer_create_params": '{"trade_offer_access_token":"fake"}',
    }
    headers = {"Referer": f"https://steamcommunity.com/tradeoffer/new/?partner={recipient_account_id}&token=fake"}
    result = adapter_type(transport_type(fake_post, _registry(), allow_live_offers=True)).create_offer_for_account(
        steamid64=STEAM_B,
        expected_recipient_steamid64=STEAM_B,
        data=data,
        headers=headers,
    )

    assert result.исход == "created"
    assert calls == [(
        ("https://steamcommunity.com/tradeoffer/new/send",),
        {
            "data": data,
            "cookies": {"sessionid": "a" * 24, "steamLoginSecure": COOKIE_B},
            "headers": headers,
            "timeout": 20,
            "allow_redirects": False,
        },
    )]


@pytest.mark.parametrize(
    ("partner", "referer"),
    [
        (STEAM_B, "https://steamcommunity.com/tradeoffer/new/?partner=123&token=fake"),
        ("76561198000000123", "https://steamcommunity.com/tradeoffer/new/?partner=39734274&token=fake"),
        (STEAM_B, "https://steamcommunity.com/tradeoffer/new/?partner=39734274&partner=123&token=fake"),
        (STEAM_B, "https://example.invalid/tradeoffer/new/?partner=39734274&token=fake"),
        (STEAM_B, "http://steamcommunity.com/tradeoffer/new/?partner=39734274&token=fake"),
        (STEAM_B, "https://steamcommunity.com/other/?partner=39734274&token=fake"),
    ],
)
def test_transport_rejects_recipient_mismatch_before_post(partner, referer):
    transport_type, _adapter_type = _types()
    calls = []
    transport = transport_type(lambda *args, **kwargs: calls.append((args, kwargs)), _registry(), allow_live_offers=True)

    with pytest.raises(ValueError, match="получател"):
        transport.send_offer_form_for_account(
            steamid64=STEAM_A,
            expected_recipient_steamid64=STEAM_B,
            data={"sessionid": "a" * 24, "partner": partner},
            headers={"Referer": referer},
        )

    assert calls == []


def test_transport_rejects_missing_partner_reference_before_post():
    transport_type, _adapter_type = _types()
    calls = []
    transport = transport_type(lambda *args, **kwargs: calls.append((args, kwargs)), _registry(), allow_live_offers=True)

    with pytest.raises(ValueError, match="получател"):
        transport.send_offer_form_for_account(
            steamid64=STEAM_A,
            expected_recipient_steamid64=STEAM_B,
            data={"sessionid": "a" * 24, "partner": STEAM_B},
            headers={"Referer": "https://steamcommunity.com/tradeoffer/new/?token=fake"},
        )

    assert calls == []


@pytest.mark.parametrize(
    "create_params",
    [
        '{"trade_offer_access_token":"different"}',
        "not-json",
        "{}",
        '{"trade_offer_access_token":""}',
    ],
)
def test_transport_rejects_inconsistent_trade_token_before_post(create_params):
    transport_type, _adapter_type = _types()
    calls = []
    transport = transport_type(lambda *args, **kwargs: calls.append((args, kwargs)), _registry(), allow_live_offers=True)
    recipient_account_id = str(int(STEAM_B) - 76561197960265728)

    with pytest.raises(ValueError):
        transport.send_offer_form_for_account(
            steamid64=STEAM_A,
            expected_recipient_steamid64=STEAM_B,
            data={
                "sessionid": "a" * 24,
                "partner": STEAM_B,
                "trade_offer_create_params": create_params,
            },
            headers={
                "Referer": (
                    "https://steamcommunity.com/tradeoffer/new/?partner="
                    f"{recipient_account_id}&token=fake"
                )
            },
        )

    assert calls == []


def test_adapter_refuses_missing_or_invalid_profile_without_fallback_or_post():
    transport_type, adapter_type = _types()
    assert transport_type is not None
    calls = []
    registry = _registry()
    registry.remove(STEAM_B)

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        return _Response()

    adapter = adapter_type(transport_type(fake_post, registry, allow_live_offers=True))
    recipient_account_id = str(int(STEAM_B) - 76561197960265728)
    valid_data = {
        "sessionid": "a" * 24,
        "partner": STEAM_B,
        "trade_offer_create_params": '{"trade_offer_access_token":"fake"}',
    }
    valid_headers = {
        "Referer": (
            "https://steamcommunity.com/tradeoffer/new/?partner="
            f"{recipient_account_id}&token=fake"
        )
    }
    result = adapter.create_offer_for_account(
        steamid64=STEAM_B, expected_recipient_steamid64=STEAM_B,
        data=valid_data, headers=valid_headers,
    )
    invalid = adapter.create_offer_for_account(
        steamid64="not-a-steamid", expected_recipient_steamid64=STEAM_B,
        data=valid_data, headers=valid_headers,
    )

    assert result.исход == invalid.исход == "unknown"
    assert calls == []


@pytest.mark.parametrize("sessionid", ("", "x" * 24, "a" * 23, "a" * 25))
def test_transport_rejects_invalid_session_id_before_post(sessionid):
    transport_type, _adapter_type = _types()
    assert transport_type is not None
    calls = []
    transport = transport_type(lambda *args, **kwargs: calls.append((args, kwargs)), _registry(), allow_live_offers=True)

    with pytest.raises(ValueError):
        transport.send_offer_form_for_account(
            steamid64=STEAM_A,
            expected_recipient_steamid64=STEAM_B,
            data={"sessionid": sessionid},
            headers={},
        )

    assert calls == []


def test_transport_timeout_is_sent_once_and_adapter_returns_unknown_without_secret_text():
    transport_type, adapter_type = _types()
    assert transport_type is not None
    calls = []

    def fake_post(*_args, **_kwargs):
        calls.append("post")
        raise TimeoutError(COOKIE_B)

    result = adapter_type(transport_type(fake_post, _registry(), allow_live_offers=True)).create_offer_for_account(
        steamid64=STEAM_B,
        expected_recipient_steamid64=STEAM_B,
        data={
            "sessionid": "b" * 24,
            "partner": STEAM_B,
            "trade_offer_create_params": '{"trade_offer_access_token":"fake"}',
        },
        headers={
            "Referer": (
                "https://steamcommunity.com/tradeoffer/new/?partner="
                f"{int(STEAM_B) - 76561197960265728}&token=fake"
            )
        },
    )

    assert result.исход == "unknown"
    assert COOKIE_B not in result.сообщение
    assert calls == ["post"]


def test_transport_rejects_expected_recipient_mismatch_before_post():
    transport_type, _adapter_type = _types()
    calls = []
    transport = transport_type(lambda *args, **kwargs: calls.append((args, kwargs)), _registry(), allow_live_offers=True)
    recipient_account_id = str(int(STEAM_B) - 76561197960265728)

    with pytest.raises(ValueError, match="ожидаемым получателем"):
        transport.send_offer_form_for_account(
            steamid64=STEAM_A,
            expected_recipient_steamid64=STEAM_A,
            data={
                "sessionid": "a" * 24,
                "partner": STEAM_B,
                "trade_offer_create_params": '{"trade_offer_access_token":"fake"}',
            },
            headers={
                "Referer": (
                    "https://steamcommunity.com/tradeoffer/new/?partner="
                    f"{recipient_account_id}&token=fake"
                )
            },
        )

    assert calls == []


@pytest.mark.parametrize("expected_recipient", ("", "not-a-steamid", "76561197960265728"))
def test_transport_rejects_invalid_expected_recipient_before_post(expected_recipient):
    transport_type, _adapter_type = _types()
    calls = []
    transport = transport_type(lambda *args, **kwargs: calls.append((args, kwargs)), _registry(), allow_live_offers=True)

    with pytest.raises(ValueError, match="ожидаемый SteamID64"):
        transport.send_offer_form_for_account(
            steamid64=STEAM_A,
            expected_recipient_steamid64=expected_recipient,
            data={"sessionid": "a" * 24, "partner": STEAM_B},
            headers={},
        )

    assert calls == []


def test_transport_disables_live_offers_by_default_before_any_http_call():
    transport_type, adapter_type = _types()
    assert transport_type is not None
    calls = []
    transport = transport_type(lambda *args, **kwargs: calls.append((args, kwargs)), _registry())

    assert transport.live_offers_allowed is False
    with pytest.raises(PermissionError, match="Steam Trade Offer выключена"):
        adapter_type(transport).create_offer_for_account(
            steamid64=STEAM_B,
            expected_recipient_steamid64=STEAM_B,
            data={
                "sessionid": "b" * 24,
                "partner": STEAM_B,
                "trade_offer_create_params": '{"trade_offer_access_token":"fake"}',
            },
            headers={
                "Referer": (
                    "https://steamcommunity.com/tradeoffer/new/?partner="
                    f"{int(STEAM_B) - 76561197960265728}&token=fake"
                )
            },
        )

    assert calls == []


def test_transport_requires_a_boolean_live_offer_flag():
    transport_type, _adapter_type = _types()
    with pytest.raises(TypeError, match="Флаг отправки"):
        transport_type(lambda *_args, **_kwargs: None, _registry(), allow_live_offers=1)
