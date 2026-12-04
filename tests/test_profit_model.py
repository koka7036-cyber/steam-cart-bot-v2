from decimal import Decimal, Inexact, Rounded, localcontext

import pytest

from profit_model import РасходыТовара, РасчётПродажи, _remaining_price_share_down


def test_себестоимость_и_прибыль_учитывают_все_расходы():
    расходы = РасходыТовара(
        закупка=Decimal("100"),
        комиссия_поставщика=Decimal("5"),
        конвертация=Decimal("2"),
        дополнительные_расходы=Decimal("3"),
        резерв_риска=Decimal("10"),
        фиксированная_комиссия_продажи=Decimal("4"),
        комиссия_продажи=Decimal("0.10"),
    )

    assert расходы.себестоимость == Decimal("120")
    assert расходы.прибыль(Decimal("150")) == Decimal("11")


def test_минимальная_цена_учитывает_целевую_прибыль_и_комиссию():
    расходы = РасходыТовара(закупка=Decimal("100"), комиссия_продажи=Decimal("0.10"))

    assert расходы.минимальная_цена() == Decimal("111.1111111111111111111111112")
    assert расходы.минимальная_цена(Decimal("18")) == Decimal("131.1111111111111111111111112")


@pytest.mark.parametrize("field", ["закупка", "резерв_риска"])
def test_отрицательные_расходы_запрещены(field):
    values = {"закупка": Decimal("0")}
    values[field] = Decimal("-1")
    with pytest.raises(ValueError):
        РасходыТовара(**values)


def test_комиссия_не_может_съесть_всю_цену():
    with pytest.raises(ValueError, match="меньше 1"):
        РасходыТовара(закупка=1, комиссия_продажи=1)

def test_структурированный_расчёт_продажи_возвращает_комиссию_выручку_и_маржу():
    расходы = РасходыТовара(закупка=100, комиссия_продажи="0.10")
    расчёт = расходы.рассчитать(150)
    assert isinstance(расчёт, РасчётПродажи)
    assert расчёт.комиссия_площадки == Decimal("15")
    assert расчёт.выручка_после_комиссии == Decimal("135")
    assert расчёт.прибыль == Decimal("35")
    assert расчёт.маржа == Decimal("35") / Decimal("150")


def test_high_precision_sale_commission_rounds_up_and_profit_does_not_overstate():
    price = Decimal("1.234567890123456789012345678")
    fee = Decimal("0.1234567890123456789012345678")
    expenses = РасходыТовара(0, комиссия_продажи=fee)

    result = expenses.рассчитать(price)

    with localcontext() as context:
        context.prec = 80
        exact_commission = price * fee
        exact_profit = price - exact_commission

    assert result.комиссия_площадки == Decimal("0.1524157875323883675049535155")
    assert result.комиссия_площадки >= exact_commission
    assert result.прибыль <= exact_profit
    assert expenses.прибыль(price) == result.прибыль


def test_минимальная_цена_с_маржой_учитывает_комиссию():
    расходы = РасходыТовара(закупка=100, комиссия_продажи="0.10")
    assert расходы.минимальная_цена_с_маржой("0.20") == Decimal("142.8571428571428571428571429")


def test_minimum_price_rounding_does_not_fall_below_target_margin():
    расходы = РасходыТовара(закупка=100, комиссия_продажи="0.10")
    price = расходы.минимальная_цена_с_маржой("0.20")

    assert расходы.прибыль(price) >= price * Decimal("0.20")


def test_high_precision_fee_and_margin_do_not_understate_profit_floor():
    fee = Decimal("0.1234567890123456789012345678")
    target_margin = Decimal("0.1")
    expenses = РасходыТовара(100, комиссия_продажи=fee)
    price = expenses.минимальная_цена_с_маржой(target_margin)

    with localcontext() as context:
        context.prec = 80
        actual_profit = price * (Decimal("1") - fee) - expenses.себестоимость
        assert actual_profit >= price * target_margin


def test_remaining_price_share_rounds_down_against_high_precision_value():
    fee = Decimal("0.1234567890123456789012345678")
    margin = Decimal("1e-29")
    denominator = _remaining_price_share_down(fee, margin)

    with localcontext() as context:
        context.prec = 80
        exact_denominator = Decimal("1") - fee - margin

    assert denominator <= exact_denominator


def test_маржа_не_может_исчерпать_цену_после_комиссии():
    расходы = РасходыТовара(закупка=100, комиссия_продажи="0.10")
    with pytest.raises(ValueError, match="положительную"):
        расходы.минимальная_цена_с_маржой("0.90")


@pytest.mark.parametrize("field", ["закупка", "фиксированная_комиссия_продажи"])
def test_expense_outside_supported_monetary_range_is_rejected(field):
    values = {"закупка": 0}
    values[field] = "1e1001"
    with pytest.raises(ValueError, match="поддерживаемом денежном диапазоне"):
        РасходыТовара(**values)


def test_profit_inputs_outside_decimal_context_range_are_rejected():
    expenses = РасходыТовара(10)
    with pytest.raises(ValueError, match="поддерживаемом денежном диапазоне"):
        expenses.рассчитать("1e1001")


def test_expense_with_excess_precision_is_rejected_before_calculation():
    with pytest.raises(ValueError, match="поддерживаемом денежном диапазоне"):
        РасходыТовара("12345678901234567890123456789")


def test_sum_of_max_range_expenses_does_not_overflow():
    expenses = РасходыТовара(
        закупка="9e999",
        комиссия_поставщика="9e999",
        конвертация="9e999",
        дополнительные_расходы="9e999",
        резерв_риска="9e999",
        фиксированная_комиссия_продажи="9e999",
    )

    assert expenses.себестоимость == Decimal("45e999")
    assert expenses.минимальная_цена() == Decimal("54e999")


def test_cost_aggregation_rounds_up_instead_of_dropping_small_expense():
    expenses = РасходыТовара(закупка="1e27", дополнительные_расходы="0.1")

    assert expenses.себестоимость == Decimal("1.000000000000000000000000001e27")
    assert expenses.минимальная_цена() >= expenses.себестоимость


def test_minimum_price_keeps_profit_nonnegative_after_rounding():
    cases = (
        (РасходыТовара(100, комиссия_продажи="0.10"), Decimal("0")),
        (РасходыТовара(100, комиссия_продажи="0.10"), Decimal("18")),
        (
            РасходыТовара(
                закупка="1e27",
                дополнительные_расходы="0.1",
                комиссия_продажи="0.10",
            ),
            Decimal("0"),
        ),
    )

    for expenses, target_profit in cases:
        price = expenses.минимальная_цена(target_profit)
        assert expenses.прибыль(price) >= target_profit


def test_margin_floor_covers_multiple_costs_and_fixed_fee_at_high_precision():
    expenses = РасходыТовара(
        закупка="123456789.0123456789012345678",
        комиссия_поставщика="0.00000002",
        конвертация="0.000000003",
        дополнительные_расходы="0.0000001",
        резерв_риска="0.0000004",
        фиксированная_комиссия_продажи="0.0000001",
        комиссия_продажи="0.2499999999999999999999999999",
    )
    target_margin = Decimal("0.25")

    price = expenses.минимальная_цена_с_маржой(target_margin)

    with localcontext() as context:
        context.prec = 100
        actual_profit = (
            price * (Decimal("1") - expenses.комиссия_продажи)
            - expenses.фиксированная_комиссия_продажи
            - expenses.себестоимость
        )
        assert actual_profit >= price * target_margin


def test_target_profit_floor_covers_all_costs_and_fixed_sale_fee():
    expenses = РасходыТовара(
        закупка="123.45",
        комиссия_поставщика="2.1",
        конвертация="0.2",
        дополнительные_расходы="0.05",
        резерв_риска="0.15",
        фиксированная_комиссия_продажи="3.75",
        комиссия_продажи="0.1376543210987654321098765432",
    )
    target_profit = Decimal("18.25")

    price = expenses.минимальная_цена(target_profit)

    with localcontext() as context:
        context.prec = 100
        actual_profit = (
            price * (Decimal("1") - expenses.комиссия_продажи)
            - expenses.фиксированная_комиссия_продажи
            - expenses.себестоимость
        )
        assert actual_profit >= target_profit


def test_profit_calculations_ignore_callers_decimal_precision():
    expenses = РасходыТовара(
        закупка="12.34567890123456789012345678",
        комиссия_поставщика="0.1234567890123456789012345678",
        дополнительные_расходы="0.0000000000000000000000000001",
        фиксированная_комиссия_продажи="0.01234567890123456789012345678",
        комиссия_продажи="0.1234567890123456789012345678",
    )
    sale_price = "25.12345678901234567890123456"
    target_margin = "0.1234567890123456789012345678"

    expected_calculation = expenses.рассчитать(sale_price)
    expected_floor = expenses.минимальная_цена_с_маржой(target_margin)
    with localcontext() as context:
        context.prec = 6
        actual_calculation = expenses.рассчитать(sale_price)
        actual_floor = expenses.минимальная_цена_с_маржой(target_margin)

    assert actual_calculation == expected_calculation
    assert actual_floor == expected_floor


def test_profit_calculations_ignore_callers_rounding_traps():
    expenses = РасходыТовара(закупка="1", комиссия_продажи="0.1234567890123456789012345678")
    expected = expenses.минимальная_цена("1")

    with localcontext() as context:
        context.traps[Inexact] = True
        context.traps[Rounded] = True
        actual = expenses.минимальная_цена("1")

    assert actual == expected
