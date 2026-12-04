from decimal import Decimal

import pytest

from market_model import РыночноеПредложение
from profit_model import РасходыТовара
from purchase_preview import ОграниченияЗакупки, построить_dry_run_закупки


def offers():
    return [
        РыночноеПредложение("seller-a", "a", "item", Decimal("10"), "RUB", 2),
        РыночноеПредложение("seller-b", "b", "item", Decimal("12"), "RUB", 2),
    ]

def test_dry_run_selects_cheapest_without_side_effects():
    preview = построить_dry_run_закупки("item", offers(), ОграниченияЗакупки(12, 3), РасходыТовара(0), Decimal(20))
    assert preview.статус == "dry_run"
    assert preview.причина == "требуется_ручное_подтверждение"
    assert preview.общая_стоимость == Decimal(32)
    assert preview.общая_прибыль == Decimal("28")
    assert [p.идентификатор_предложения for p in preview.выбранные_предложения] == ["a", "a", "b"]

def test_dry_run_stops_when_stock_is_insufficient():
    preview = построить_dry_run_закупки("item", offers(), ОграниченияЗакупки(10, 5), РасходыТовара(0), Decimal(20))
    assert preview.статус == "остановить"
    assert preview.причина == "недостаточно_подходящих_предложений"

def test_dry_run_stops_when_profit_is_not_positive():
    preview = построить_dry_run_закупки("item", offers(), ОграниченияЗакупки(12, 1), РасходыТовара(0, дополнительные_расходы=Decimal("20")), Decimal(20))
    assert preview.статус == "остановить"
    assert preview.причина == "защита_минимальной_прибыли"


def test_dry_run_applies_seller_limit_and_minimum_rating():
    offers = [
        РыночноеПредложение("FunPay", "a", "item", Decimal("10"), "RUB", 2, "seller", Decimal("4.8")),
        РыночноеПредложение("FunPay", "b", "item", Decimal("11"), "RUB", 2, "seller", Decimal("4.2")),
        РыночноеПредложение("FunPay", "c", "item", Decimal("12"), "RUB", 2, "other", Decimal("4.9")),
    ]
    preview = построить_dry_run_закупки(
        "item", offers, ОграниченияЗакупки(12, 2, максимум_у_продавца=1, минимальный_рейтинг=Decimal("4.5")),
        РасходыТовара(0), Decimal(20),
    )
    assert [p.идентификатор_предложения for p in preview.выбранные_предложения] == ["a", "c"]


def test_dry_run_does_not_mix_currencies():
    offers = [
        РыночноеПредложение("seller-a", "rub", "item", Decimal("10"), "RUB", 1),
        РыночноеПредложение("seller-b", "usd", "item", Decimal("1"), "USD", 1),
    ]
    preview = построить_dry_run_закупки(
        "item", offers, ОграниченияЗакупки(10, 1, валюта="RUB"),
        РасходыТовара(0), Decimal(20),
    )
    assert [p.идентификатор_предложения for p in preview.выбранные_предложения] == ["rub"]


def test_dry_run_stops_when_budget_is_exceeded():
    preview = построить_dry_run_закупки(
        "item", offers(), ОграниченияЗакупки(12, 3, максимальный_бюджет=Decimal("31")),
        РасходыТовара(0), Decimal(20),
    )
    assert preview.статус == "остановить"
    assert preview.причина == "превышен_бюджет_закупки"
    assert preview.общая_стоимость == Decimal(32)


def test_dry_run_applies_seller_allow_and_deny_lists():
    preview = построить_dry_run_закупки(
        "item", offers(),
        ОграниченияЗакупки(12, 1, разрешённые_продавцы=frozenset({"seller-b"})),
        РасходыТовара(0), Decimal(20),
    )
    assert [p.идентификатор_предложения for p in preview.выбранные_предложения] == ["b"]


def test_allow_and_deny_overlap_is_rejected():
    import pytest
    with pytest.raises(ValueError):
        ОграниченияЗакупки(10, 1, разрешённые_продавцы=frozenset({"seller"}), запрещённые_продавцы=frozenset({"seller"}))

def test_dry_run_stops_below_explicit_minimum_profit():
    preview = построить_dry_run_закупки(
        "item", offers(),
        ОграниченияЗакупки(12, 1, минимальная_прибыль=Decimal("20")),
        РасходыТовара(0), Decimal(20),
    )
    assert preview.статус == "остановить"
    assert preview.причина == "защита_минимальной_прибыли"


def test_dry_run_stops_when_daily_budget_remaining_is_insufficient():
    preview = построить_dry_run_закупки(
        "item", offers(),
        ОграниченияЗакупки(12, 3, дневной_бюджет=Decimal("40"), потрачено_сегодня=Decimal("10")),
        РасходыТовара(0), Decimal(20),
    )
    assert preview.статус == "остановить"
    assert preview.причина == "превышен_дневной_бюджет"


def test_daily_budget_cannot_have_spending_above_limit():
    import pytest
    with pytest.raises(ValueError):
        ОграниченияЗакупки(10, 1, дневной_бюджет=10, потрачено_сегодня=11)


def test_purchase_preview_rejects_quantity_over_materialization_limit():
    import pytest

    with pytest.raises(ValueError, match="допустимый диапазон предпросмотра"):
        ОграниченияЗакупки(10, 10_001)


def test_purchase_preview_rejects_aggregate_cost_outside_monetary_range():
    import pytest

    offer = РыночноеПредложение("seller", "offer", "item", "1e1000", "RUB", 10_000)
    limits = ОграниченияЗакупки("1e1000", 10_000)

    with pytest.raises(ValueError, match="Общая стоимость вне поддерживаемого денежного диапазона"):
        построить_dry_run_закупки("item", [offer], limits, РасходыТовара(0), Decimal("1"))


@pytest.mark.parametrize(
    "field",
    (
        "максимальная_цена",
        "максимальный_бюджет",
        "минимальная_прибыль",
        "дневной_бюджет",
        "потрачено_сегодня",
    ),
)
@pytest.mark.parametrize("value", ("1e1001", "1e-1001", "12345678901234567890123456789"))
def test_purchase_preview_rejects_monetary_limits_outside_shared_range(field, value):
    settings = {"максимальная_цена": 10, "количество": 1}
    settings[field] = value

    with pytest.raises(ValueError, match="вне поддерживаемого денежного диапазона"):
        ОграниченияЗакупки(**settings)
