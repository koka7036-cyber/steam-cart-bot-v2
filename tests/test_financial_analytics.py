from decimal import Decimal, Inexact, Rounded, localcontext
from financial_analytics import построить_финансовый_отчёт


def row(revenue="100", cost="60", commission="10", supplier="s1", product=None, platform=None):
    return {
        "confirmed": True, "revenue": revenue, "cost": cost,
        "commission": commission, "supplier": supplier,
        "product": product, "platform": platform,
    }


def test_финансовый_отчёт_считает_прибыль_маржу_и_средний_чек():
    report = построить_финансовый_отчёт([row(), row("200", "100", "20", "s2")])
    assert report.заказы == 2
    assert report.выручка == Decimal("300")
    assert report.себестоимость == Decimal("160")
    assert report.комиссии == Decimal("30")
    assert report.прибыль == Decimal("110")
    assert report.маржа == Decimal("0.3666666666666666666666666666")
    assert report.средний_чек == Decimal("150")


def test_финансовый_отчёт_агрегирует_поставщиков():
    report = построить_финансовый_отчёт([row(), row(supplier="s1")])
    assert report.по_поставщикам["s1"]["orders"] == 2
    assert report.по_поставщикам["s1"]["profit"] == Decimal("60")


def test_финансовый_отчёт_агрегирует_прибыль_по_товарам_и_площадкам():
    report = построить_финансовый_отчёт([
        row("100", "60", "10", supplier="s1", product="Пакет A", platform="FunPay"),
        row("200", "100", "20", supplier="s2", product="Пакет A", platform="FunPay"),
        row("50", "30", "5", supplier="s1", product="Ключ B", platform="Playerok"),
    ])

    assert report.по_товарам["Пакет A"] == {
        "orders": 2, "revenue": Decimal("300"), "profit": Decimal("110"),
    }
    assert report.по_товарам["Ключ B"] == {
        "orders": 1, "revenue": Decimal("50"), "profit": Decimal("15"),
    }
    assert report.по_площадкам["FunPay"] == {
        "orders": 2, "revenue": Decimal("300"), "profit": Decimal("110"),
    }
    assert report.по_площадкам["Playerok"] == {
        "orders": 1, "revenue": Decimal("50"), "profit": Decimal("15"),
    }


def test_margin_rounds_down_instead_of_overstating_profitability():
    report = построить_финансовый_отчёт([row("3", "1", "0")])

    assert report.маржа == Decimal("0.6666666666666666666666666666")


def test_financial_report_is_independent_of_callers_decimal_precision():
    records = [row("3", "1", "0")]
    expected = построить_финансовый_отчёт(records)
    with localcontext() as context:
        context.prec = 6
        actual = построить_финансовый_отчёт(records)

    assert actual == expected


def test_financial_report_ignores_callers_rounding_traps():
    records = [row("3", "1", "0")]
    expected = построить_финансовый_отчёт(records)
    with localcontext() as context:
        context.traps[Inexact] = True
        context.traps[Rounded] = True
        actual = построить_финансовый_отчёт(records)

    assert actual == expected


def test_неполные_финансовые_поля_не_выдумываются():
    report = построить_финансовый_отчёт([row(), {"confirmed": True, "revenue": 100}])
    assert report.прибыль is None
    assert report.маржа is None
    assert report.причина_неполноты == "неполные_или_недопустимые_финансовые_поля"


def test_money_values_outside_shared_calculation_range_block_report():
    report = построить_финансовый_отчёт([row("1e1001", "0", "0")])

    assert report.прибыль is None
    assert report.причина_неполноты == "неполные_или_недопустимые_финансовые_поля"


def test_aggregate_preserves_exact_sum_that_normalizes_within_supported_precision():
    value = "1.234567890123456789012345678"
    report = построить_финансовый_отчёт([row(value, "0", "0") for _ in range(100)])

    assert report.выручка == Decimal("123.4567890123456789012345678")
    assert report.прибыль == report.выручка
    assert report.причина_неполноты is None


def test_aggregate_with_excess_exact_precision_blocks_report():
    value = "1.234567890123456789012345678"
    report = построить_финансовый_отчёт([row(value, "0", "0") for _ in range(101)])

    assert report.выручка is None
    assert report.прибыль is None
    assert report.причина_неполноты == "неполные_или_недопустимые_финансовые_поля"


def test_неподтверждённые_записи_не_учитываются():
    report = построить_финансовый_отчёт([{**row(), "confirmed": False}])
    assert report.заказы == 0
    assert report.прибыль == Decimal("0")


def test_net_profit_requires_explicit_adjustments_for_every_confirmed_record():
    first = {**row(), "category": "Подписки", "refunds": "12", "expenses": "3"}
    second = {**row("50", "30", "5"), "category": "Подписки", "refunds": "0", "expenses": "2"}
    report = построить_финансовый_отчёт([first, second])
    assert report.прибыль == Decimal("45")
    assert report.возвраты == Decimal("12") and report.расходы == Decimal("5")
    assert report.чистая_прибыль == Decimal("28")
    assert report.по_категориям["Подписки"]["net_profit"] == Decimal("28")
    assert report.статус_корректировок == "готово"
    for bad in (None, "-1", "NaN", "1e1001"):
        incomplete = построить_финансовый_отчёт([first, {**second, "expenses": bad}])
        assert incomplete.прибыль == Decimal("45")
        assert incomplete.чистая_прибыль is None and incomplete.возвраты is None
        assert incomplete.статус_корректировок == "нужна_проверка"
        assert "net_profit" not in incomplete.по_категориям["Подписки"]


def test_net_profit_preserves_decimal_precision_and_allows_losses():
    records = [{**row("3", "1", "0"), "refunds": "3", "expenses": "0.123456789012345678901234567"}]
    expected = построить_финансовый_отчёт(records)
    with localcontext() as context:
        context.prec = 6
        context.traps[Inexact] = True
        context.traps[Rounded] = True
        actual = построить_финансовый_отчёт(records)
    assert actual == expected
    assert actual.чистая_прибыль == Decimal("-1.123456789012345678901234567")


def test_net_profit_outside_supported_precision_is_withheld():
    report = построить_финансовый_отчёт([
        {**row("3", "1", "0"), "refunds": "3", "expenses": "0.1234567890123456789012345678"}
    ])
    assert report.прибыль == Decimal("2")
    assert report.чистая_прибыль is None
    assert report.статус_корректировок == "нужна_проверка"
    assert all("net_profit" not in totals for totals in report.по_поставщикам.values())
