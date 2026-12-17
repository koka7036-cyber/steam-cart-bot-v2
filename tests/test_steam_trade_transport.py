"""Проверки HTTP-границы Steam Trade на локальном fake transport."""
from __future__ import annotations

import importlib


def _transport_class():
    try:
        module = importlib.import_module("services.steam_trade_transport")
    except ModuleNotFoundError:
        return None
    return getattr(module, "SteamTradeTransport", None)


def test_transport_sends_one_offer_request_to_the_fixed_endpoint():
    transport_type = _transport_class()
    assert transport_type is not None, "Steam Trade transport должен быть выделен в отдельный адаптер"

    calls = []
    response = object()

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        return response

    data = {"sessionid": "synthetic-session", "tradeoffermessage": "синтетический заказ"}
    cookies = {"steamLoginSecure": "synthetic-cookie"}
    headers = {"Referer": "https://steamcommunity.com/tradeoffer/new/?partner=123&token=synthetic"}

    result = transport_type(fake_post, allow_live_offers=True).send_offer_form(
        data=data,
        cookies=cookies,
        headers=headers,
    )

    assert result is response
    assert calls == [(
        ("https://steamcommunity.com/tradeoffer/new/send",),
        {
            "data": data,
            "cookies": cookies,
            "headers": headers,
            "timeout": 20,
            "allow_redirects": False,
        },
    )]


def test_transport_propagates_timeout_without_repeating_the_post():
    transport_type = _transport_class()
    assert transport_type is not None, "Steam Trade transport должен быть выделен в отдельный адаптер"

    calls = []

    def fake_post(*_args, **_kwargs):
        calls.append("post")
        raise TimeoutError("synthetic timeout")

    transport = transport_type(fake_post, allow_live_offers=True)

    try:
        transport.send_offer_form(data={}, cookies={}, headers={})
    except TimeoutError as error:
        assert str(error) == "synthetic timeout"
    else:
        raise AssertionError("Транспорт должен передать вызывающему коду неопределённый исход")

    assert calls == ["post"]


def test_legacy_transport_refuses_live_post_by_default():
    transport_type = _transport_class()
    assert transport_type is not None
    calls = []
    transport = transport_type(lambda *args, **kwargs: calls.append((args, kwargs)))

    assert transport.live_offers_allowed is False
    try:
        transport.send_offer_form(data={}, cookies={}, headers={})
    except PermissionError as error:
        assert "Steam Trade Offer выключена" in str(error)
    else:
        raise AssertionError("Транспорт должен отказать до сетевого POST")

    assert calls == []


def test_legacy_transport_rejects_non_boolean_live_offer_flag():
    transport_type = _transport_class()
    assert transport_type is not None
    try:
        transport_type(lambda *_args, **_kwargs: None, allow_live_offers=1)
    except TypeError as error:
        assert "Флаг отправки" in str(error)
    else:
        raise AssertionError("Транспорт должен требовать логический флаг")
