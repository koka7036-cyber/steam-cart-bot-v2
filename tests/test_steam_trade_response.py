"""Проверки классификации ответа Steam Trade без сетевого доступа."""

import importlib

import pytest


def _классификатор():
    try:
        module = importlib.import_module("services.steam_trade_response")
    except ModuleNotFoundError:
        return None
    return getattr(module, "классифицировать_ответ_создания_предложения", None)


@pytest.mark.parametrize(
    ("status", "body", "parse_error", "expected"),
    [
        (429, {"tradeofferid": "123"}, False, ("unknown", None)),
        (301, {"tradeofferid": "123"}, False, ("unknown", None)),
        (302, {"tradeofferid": "123"}, False, ("unknown", None)),
        (303, {"tradeofferid": "123"}, False, ("unknown", None)),
        (307, {"tradeofferid": "123"}, False, ("unknown", None)),
        (308, {"tradeofferid": "123"}, False, ("unknown", None)),
        (408, None, False, ("unknown", None)),
        (409, None, False, ("unknown", None)),
        (503, None, False, ("unknown", None)),
        (400, None, True, ("failed", None)),
        (200, None, True, ("unknown", None)),
        (400, {"strError": "synthetic rejection"}, False, ("failed", None)),
        (200, [], False, ("unknown", None)),
        (200, {"success": True}, False, ("unknown", None)),
        (200, {"strError": "synthetic rejection"}, False, ("failed", None)),
        (200, {"tradeofferid": "１２３"}, False, ("unknown", None)),
        (200, {"tradeofferid": "123"}, False, ("created", "123")),
    ],
)
def test_классификатор_безопасно_различает_отказ_успех_и_неясный_исход(
    status, body, parse_error, expected,
):
    classifier = _классификатор()
    assert classifier is not None, "Классификатор ответа Steam должен быть отдельной функцией"

    result = classifier(status, body, ошибка_разбора=parse_error)

    assert (result.исход, result.offer_id) == expected
    if expected[0] == "unknown":
        assert "неясен" in result.сообщение
    if expected[0] == "failed":
        assert "отклонил" in result.сообщение
