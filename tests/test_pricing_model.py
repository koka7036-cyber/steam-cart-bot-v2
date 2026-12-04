from decimal import Decimal, Inexact, Rounded, localcontext

import pytest

from pricing_model import ОграниченияЦены, РежимЦены, рассчитать_цену
from profit_model import РасходыТовара


def test_безопасный_режим_не_опускается_ниже_рентабельной_цены():
    result = рассчитать_цену(РасходыТовара(100), ОграниченияЦены(РежимЦены.БЕЗОПАСНЫЙ, минимальная_маржа="0.10"), 90)
    assert result.статус == "dry_run"
    assert result.цена == Decimal("111.1111111111111111111111112")


def test_конкурентный_режим_требует_рыночную_цену():
    result = рассчитать_цену(РасходыТовара(10), ОграниченияЦены(РежимЦены.КОНКУРЕНТНЫЙ), 20)
    assert result.статус == "остановить"
    assert result.причина == "нет_рыночной_цены"


def test_верхняя_граница_не_позволяет_убыточную_цену():
    result = рассчитать_цену(РасходыТовара(100), ОграниченияЦены(РежимЦены.БЕЗОПАСНЫЙ, верхняя_граница=99), 100)
    assert result.статус == "остановить"
    assert result.причина == "верхняя_граница_ниже_минимальной_цены"


@pytest.mark.parametrize(
    "upper_cap,expected_status",
    (
        ("111.1111111111111111111111111", "остановить"),
        ("111.1111111111111111111111112", "dry_run"),
    ),
)
def test_upper_price_cap_is_compared_to_rounded_up_profit_floor(upper_cap, expected_status):
    result = рассчитать_цену(
        РасходыТовара(100),
        ОграниченияЦены(
            РежимЦены.БЕЗОПАСНЫЙ,
            минимальная_маржа="0.10",
            верхняя_граница=upper_cap,
        ),
        90,
    )

    assert result.статус == expected_status
    if expected_status == "остановить":
        assert result.цена is None
    else:
        assert result.цена == Decimal(upper_cap)


def test_резкое_изменение_останавливается():
    result = рассчитать_цену(РасходыТовара(10), ОграниченияЦены(РежимЦены.БЕЗОПАСНЫЙ, максимальное_изменение_процентов=10), 30, текущая_цена=20)
    assert result.статус == "остановить"
    assert result.причина == "слишком_резкое_изменение"
    assert result.изменение_процентов == Decimal("50")


def test_аварийная_остановка_не_возвращает_цену():
    result = рассчитать_цену(РасходыТовара(10), ОграниченияЦены(РежимЦены.АГРЕССИВНЫЙ, аварийная_остановка=True), 20, рыночная_цена=18)
    assert result.цена is None
    assert result.причина == "аварийная_остановка"
    assert result.минимальная_рентабельная_цена is None


def test_аварийная_остановка_предшествует_невычислимому_floor():
    expenses = РасходыТовара(10, комиссия_продажи="0.9")
    constraints = ОграниченияЦены(
        РежимЦены.БЕЗОПАСНЫЙ,
        минимальная_маржа="0.2",
        аварийная_остановка=True,
    )

    result = рассчитать_цену(expenses, constraints, "invalid-unused-input")

    assert result.статус == "остановить"
    assert result.причина == "аварийная_остановка"
    assert result.цена is None
    assert result.минимальная_рентабельная_цена is None


def test_агрессивный_режим_не_возвращает_цену_без_определённого_правила():
    result = рассчитать_цену(
        РасходыТовара(10), ОграниченияЦены(РежимЦены.АГРЕССИВНЫЙ), 20, рыночная_цена=18
    )

    assert result.статус == "остановить"
    assert result.цена is None
    assert result.причина == "режим_не_реализован"


def test_границы_и_маржа_валидируются():
    with pytest.raises(ValueError):
        ОграниченияЦены(РежимЦены.БЕЗОПАСНЫЙ, минимальная_маржа=1)
    with pytest.raises(ValueError):
        ОграниченияЦены(РежимЦены.БЕЗОПАСНЫЙ, нижняя_граница=20, верхняя_граница=10)


def test_unknown_pricing_mode_is_rejected():
    with pytest.raises(ValueError, match="неизвестный режим"):
        ОграниченияЦены("automatic")


@pytest.mark.parametrize("value", (None, 0, 1, "false"))
def test_emergency_stop_requires_explicit_boolean(value):
    with pytest.raises(ValueError, match="аварийная_остановка должна быть логическим"):
        ОграниченияЦены(РежимЦены.БЕЗОПАСНЫЙ, аварийная_остановка=value)


@pytest.mark.parametrize("field", ("минимальная_маржа", "верхняя_граница"))
def test_pricing_limits_outside_supported_monetary_range_are_rejected(field):
    with pytest.raises(ValueError, match="поддерживаемого денежного диапазона"):
        ОграниченияЦены(РежимЦены.БЕЗОПАСНЫЙ, **{field: "1e1001"})


def test_pricing_inputs_outside_decimal_context_range_are_rejected():
    with pytest.raises(ValueError, match="вне поддерживаемого денежного диапазона"):
        рассчитать_цену(РасходыТовара(10), ОграниченияЦены(РежимЦены.БЕЗОПАСНЫЙ), "1e1001")


def test_percentage_change_at_supported_range_edges_remains_finite():
    result = рассчитать_цену(
        РасходыТовара(0),
        ОграниченияЦены(РежимЦены.БЕЗОПАСНЫЙ),
        "1e1000",
        текущая_цена="1e-1000",
    )

    assert result.изменение_процентов.is_finite()
    assert result.статус == "dry_run"


def test_price_decrease_guard_compares_exact_delta_before_rounding_percentage():
    result = рассчитать_цену(
        РасходыТовара(0),
        ОграниченияЦены(
            РежимЦены.БЕЗОПАСНЫЙ,
            максимальное_изменение_процентов="99.99999999999999999999999999",
        ),
        Decimal("1e-1000"),
        текущая_цена=Decimal("1e27"),
    )

    assert result.статус == "остановить"
    assert result.причина == "слишком_резкое_изменение"


@pytest.mark.parametrize("base,current", ((4, 3), (2, 3)))
def test_maximum_change_guard_rounds_percentage_away_from_zero(base, current):
    result = рассчитать_цену(
        РасходыТовара(0),
        ОграниченияЦены(
            РежимЦены.БЕЗОПАСНЫЙ,
            максимальное_изменение_процентов="33.33333333333333333333333333",
        ),
        base,
        текущая_цена=current,
    )

    assert result.статус == "остановить"
    assert result.причина == "слишком_резкое_изменение"
    assert abs(result.изменение_процентов) == Decimal("33.33333333333333333333333334")


def test_price_preview_is_independent_of_callers_decimal_precision():
    expenses = РасходыТовара(
        закупка="12.34567890123456789012345678",
        фиксированная_комиссия_продажи="0.01234567890123456789012345678",
        комиссия_продажи="0.1234567890123456789012345678",
    )
    limits = ОграниченияЦены(
        РежимЦены.БЕЗОПАСНЫЙ,
        минимальная_маржа="0.1",
        максимальное_изменение_процентов="50",
    )
    expected = рассчитать_цену(expenses, limits, "20", текущая_цена="18")
    with localcontext() as context:
        context.prec = 6
        actual = рассчитать_цену(expenses, limits, "20", текущая_цена="18")

    assert actual == expected


def test_price_preview_ignores_callers_rounding_traps():
    expected = рассчитать_цену(
        РасходыТовара(закупка="1"),
        ОграниченияЦены(
            РежимЦены.БЕЗОПАСНЫЙ,
            максимальное_изменение_процентов="50",
        ),
        "10",
        текущая_цена="9",
    )
    with localcontext() as context:
        context.traps[Inexact] = True
        context.traps[Rounded] = True
        actual = рассчитать_цену(
            РасходыТовара(закупка="1"),
            ОграниченияЦены(
                РежимЦены.БЕЗОПАСНЫЙ,
                максимальное_изменение_процентов="50",
            ),
            "10",
            текущая_цена="9",
        )

    assert actual == expected
