from decimal import Decimal

import pytest

from marketplace_model import (
    ОбъявлениеПлощадки,
    ПлощадкаТолькоЧтение,
    СостояниеПлощадки,
    объединить_объявления,
)


def item(platform="test", listing="1"):
    return ОбъявлениеПлощадки(platform, listing, "Card set", Decimal("10"), "rub", 2)


class StaticPlatform(ПлощадкаТолькоЧтение):
    имя = "test"

    def __init__(self, entries=()):
        self.entries = tuple(entries)

    def объявления(self):
        return self.entries


def test_normalizes_listing_and_combines_platforms():
    result = объединить_объявления([StaticPlatform([item()])])
    assert result[0].валюта == "RUB"
    assert result[0].цена == Decimal("10")


def test_platform_errors_are_explicit_and_fail_closed():
    class Broken(ПлощадкаТолькоЧтение):
        имя = "broken"

        def объявления(self):
            raise TimeoutError("offline")

    result = Broken().прочитать()
    assert result.состояние == СостояниеПлощадки.ОШИБКА
    assert result.ошибка == "TimeoutError"
    with pytest.raises(RuntimeError, match="ошибка чтения"):
        объединить_объявления([Broken()])


def test_platform_error_does_not_expose_exception_details():
    class SensitiveFailure(ПлощадкаТолькоЧтение):
        имя = "sensitive"

        def объявления(self):
            raise RuntimeError("Authorization: Bearer SYNTHETIC_SECRET https://host.invalid/?token=SYNTHETIC_SECRET")

    result = SensitiveFailure().прочитать()

    assert result.состояние == СостояниеПлощадки.ОШИБКА
    assert result.ошибка == "RuntimeError"
    assert "SYNTHETIC_SECRET" not in result.ошибка


def test_duplicate_listing_is_rejected():
    with pytest.raises(ValueError):
        объединить_объявления([StaticPlatform([item(), item()])])
