"""Проверки общих доменных контрактов торгового ядра."""
from dataclasses import FrozenInstanceError

import pytest

from services.trading_core import (
    Заказ,
    Выдача,
    Резерв,
    СостояниеЗаказа,
    СостояниеРезерва,
    СостояниеВыдачи,
    ТорговоеСобытие,
)


def test_заказ_normalizes_platform_identity_and_is_immutable():
    order = Заказ(" FunPay ", " 123 ", " steam-set ", 1, СостояниеЗаказа.ОПЛАЧЕН, "payment:123")

    assert (order.площадка, order.идентификатор, order.товар_id) == ("FunPay", "123", "steam-set")
    with pytest.raises(FrozenInstanceError):
        order.количество = 2


@pytest.mark.parametrize("quantity", (0, -1, True, 1.5))
def test_заказ_rejects_invalid_quantity(quantity):
    with pytest.raises(ValueError, match="Количество заказа"):
        Заказ("FunPay", "123", "steam-set", quantity, СостояниеЗаказа.ОПЛАЧЕН, "payment:123")


def test_резерв_rejects_duplicate_asset_ids_and_normalizes_units():
    reserve = Резерв("r1", "o1", "steam-set", (" 10 ", "20"))
    assert reserve.единицы == ("10", "20")
    with pytest.raises(ValueError, match="не может повторяться"):
        Резерв("r2", "o1", "steam-set", ("10", " 10 "))


@pytest.mark.parametrize("units", ((), "asset-1", ("",)))
def test_резерв_rejects_empty_or_malformed_units(units):
    with pytest.raises(ValueError):
        Резерв("r1", "o1", "steam-set", units)


def test_delivery_keeps_unknown_result_as_explicit_state():
    delivery = Выдача("d1", "o1", "r1", "delivery:o1", СостояниеВыдачи.НЕИЗВЕСТНО)
    assert delivery.состояние == СостояниеВыдачи.НЕИЗВЕСТНО


def test_delivery_normalizes_paired_external_reference():
    delivery = Выдача(
        "d1", "o1", "r1", "delivery:o1", СостояниеВыдачи.НЕИЗВЕСТНО,
        " steam_trade_offer ", " 1234567890 ",
    )
    assert delivery.внешний_провайдер == "steam_trade_offer"
    assert delivery.внешняя_ссылка == "1234567890"


@pytest.mark.parametrize(
    ("provider", "reference"),
    (("steam", ""), ("", "123"), ("steam", "bad\nreference"), ("x" * 65, "1"), ("steam", "r" * 257)),
)
def test_delivery_rejects_malformed_external_reference(provider, reference):
    with pytest.raises(ValueError):
        Выдача("d1", "o1", "r1", "delivery:o1", внешняя_ссылка=reference,
              внешний_провайдер=provider)


def test_event_requires_deduplication_key_and_normalizes_order_id():
    event = ТорговоеСобытие("Playerok", "evt-1", "deal_paid", "playerok:evt-1", " deal-9 ")
    assert event.заказ_id == "deal-9"
    with pytest.raises(ValueError, match="ключ_идемпотентности"):
        ТорговоеСобытие("FunPay", "evt-2", "paid", "")


def test_delivery_and_reservation_states_are_explicit():
    reserve = Резерв("r1", "o1", "p1", ("asset-1",), СостояниеРезерва.РУЧНАЯ_ПРОВЕРКА)
    assert reserve.состояние == СостояниеРезерва.РУЧНАЯ_ПРОВЕРКА
    assert СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА.value == "delivery_uncertain"
