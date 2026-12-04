from decimal import Decimal
import pytest
from replenishment_model import рассчитать_пополнение
from stock_model import StockSnapshot


def test_пополнение_останавливается_при_ненастроенных_порогах():
    result = рассчитать_пополнение(StockSnapshot(3))
    assert result.статус == "остановить"
    assert result.причина == "пороги_не_настроены"


def test_пополнение_не_требуется_при_остатке_выше_минимума():
    result = рассчитать_пополнение(StockSnapshot(10, minimum_quantity=5, target_quantity=15), 2, 100)
    assert result.статус == "не_требуется"
    assert result.рекомендуемое_количество == 0
    assert result.стоимость == Decimal("0")


def test_пополнение_считает_количество_до_целевого_остатка():
    result = рассчитать_пополнение(StockSnapshot(3, reserved_quantity=2, minimum_quantity=5, target_quantity=10), "2.5", 20)
    assert result.статус == "dry_run"
    assert result.рекомендуемое_количество == 7
    assert result.стоимость == Decimal("17.5")


def test_пополнение_останавливается_при_нехватке_бюджета():
    result = рассчитать_пополнение(StockSnapshot(3, minimum_quantity=5, target_quantity=10), 3, 10)
    assert result.статус == "остановить"
    assert result.причина == "недостаточный_бюджет_для_целевого_остатка"
    assert result.рекомендуемое_количество == 7


def test_стоимость_и_бюджет_должны_задаваться_вместе():
    with pytest.raises(ValueError):
        рассчитать_пополнение(StockSnapshot(1, minimum_quantity=2, target_quantity=3), 2)


@pytest.mark.parametrize(
    ("unit_cost", "budget"),
    (
        ("1e1001", "1"),
        ("1e-1001", "1"),
        ("1", "1e1001"),
        ("1", "12345678901234567890123456789"),
    ),
)
def test_replenishment_rejects_money_inputs_outside_shared_range(unit_cost, budget):
    stock = StockSnapshot(0, minimum_quantity=1, target_quantity=2)

    with pytest.raises(ValueError, match="денежного диапазона"):
        рассчитать_пополнение(stock, unit_cost, budget)


def test_replenishment_rejects_aggregate_cost_outside_shared_range():
    stock = StockSnapshot(0, minimum_quantity=1, target_quantity=10)

    with pytest.raises(ValueError, match="стоимость пополнения вне поддерживаемого"):
        рассчитать_пополнение(stock, "1e1000", "1e1000")
