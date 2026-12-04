"""Расчёт полной себестоимости и минимальной цены продажи.

Модуль не выполняет покупки, продажи или сетевые запросы. Все суммы
передаются в одной валюте; конвертация должна быть выполнена до расчёта
и зафиксирована вызывающим слоем.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Inexact, ROUND_CEILING, ROUND_FLOOR, Rounded, Decimal, InvalidOperation, localcontext

from decimal_limits import MAX_SIGNIFICANT_DIGITS, is_within_monetary_range


def _divide_price_up(numerator: Decimal, denominator: Decimal) -> Decimal:
    """Round a positive price threshold upward so it cannot undercut its floor."""
    with localcontext() as context:
        context.prec = MAX_SIGNIFICANT_DIGITS
        context.rounding = ROUND_CEILING
        context.traps[Inexact] = False
        context.traps[Rounded] = False
        result = numerator / denominator
    if not is_within_monetary_range(result):
        raise ValueError("расчётная цена вне поддерживаемого денежного диапазона")
    return result


def _sum_money_up(values: tuple[Decimal, ...]) -> Decimal:
    """Round non-negative cost aggregation upward to avoid understating costs."""
    with localcontext() as context:
        context.prec = MAX_SIGNIFICANT_DIGITS
        context.rounding = ROUND_CEILING
        context.traps[Inexact] = False
        context.traps[Rounded] = False
        total = Decimal("0")
        for value in values:
            total += value
    if not is_within_monetary_range(total):
        raise ValueError("сумма расходов вне поддерживаемого денежного диапазона")
    return total


def _sale_commission_up(price: Decimal, rate: Decimal, fixed: Decimal) -> Decimal:
    """Round sale fees upward so reported profit cannot benefit from fee rounding."""
    with localcontext() as context:
        context.prec = MAX_SIGNIFICANT_DIGITS
        context.rounding = ROUND_CEILING
        context.traps[Inexact] = False
        context.traps[Rounded] = False
        commission = price * rate + fixed
    if not is_within_monetary_range(commission):
        raise ValueError("комиссия продажи вне поддерживаемого денежного диапазона")
    return commission


def _sale_revenue_and_profit_down(
    price: Decimal, commission: Decimal, cost: Decimal
) -> tuple[Decimal, Decimal]:
    """Round net revenue and profit downward to avoid overstating either value."""
    with localcontext() as context:
        context.prec = MAX_SIGNIFICANT_DIGITS
        context.rounding = ROUND_FLOOR
        context.traps[Inexact] = False
        context.traps[Rounded] = False
        revenue = price - commission
        profit = revenue - cost
    if revenue.is_zero():
        revenue = Decimal("0")
    if profit.is_zero():
        profit = Decimal("0")
    if not is_within_monetary_range(revenue) or not is_within_monetary_range(profit):
        raise ValueError("результат продажи вне поддерживаемого денежного диапазона")
    return revenue, profit


def _remaining_price_share_down(fee: Decimal, margin: Decimal = Decimal("0")) -> Decimal:
    """Round the remaining price share downward before dividing a cost floor."""
    with localcontext() as context:
        context.prec = MAX_SIGNIFICANT_DIGITS
        context.rounding = ROUND_FLOOR
        context.traps[Inexact] = False
        context.traps[Rounded] = False
        return Decimal("1") - fee - margin


def _decimal(value: Decimal | int | str, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} должен быть числом") from None
    if not is_within_monetary_range(result):
        raise ValueError(f"{field} должен быть конечным числом в поддерживаемом денежном диапазоне")
    if result < 0:
        raise ValueError(f"{field} не может быть отрицательным")
    return result


@dataclass(frozen=True)
class РасходыТовара:
    """Расходы на одну единицу товара в валюте продажи."""

    закупка: Decimal
    комиссия_поставщика: Decimal = Decimal("0")
    конвертация: Decimal = Decimal("0")
    дополнительные_расходы: Decimal = Decimal("0")
    резерв_риска: Decimal = Decimal("0")
    фиксированная_комиссия_продажи: Decimal = Decimal("0")
    комиссия_продажи: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        for name in (
            "закупка", "комиссия_поставщика", "конвертация",
            "дополнительные_расходы", "резерв_риска",
            "фиксированная_комиссия_продажи",
        ):
            object.__setattr__(self, name, _decimal(getattr(self, name), name))
        rate = _decimal(self.комиссия_продажи, "комиссия_продажи")
        if rate >= 1:
            raise ValueError("комиссия_продажи должна быть меньше 1")
        object.__setattr__(self, "комиссия_продажи", rate)

    @property
    def себестоимость(self) -> Decimal:
        return _sum_money_up((
            self.закупка,
            self.комиссия_поставщика,
            self.конвертация,
            self.дополнительные_расходы,
            self.резерв_риска,
        ))

    def прибыль(self, цена_продажи: Decimal | int | str) -> Decimal:
        цена = _decimal(цена_продажи, "цена_продажи")
        комиссия = _sale_commission_up(
            цена,
            self.комиссия_продажи,
            self.фиксированная_комиссия_продажи,
        )
        _выручка, прибыль = _sale_revenue_and_profit_down(
            цена, комиссия, self.себестоимость
        )
        return прибыль

    def минимальная_цена(self, целевая_прибыль: Decimal | int | str = Decimal("0")) -> Decimal:
        цель = _decimal(целевая_прибыль, "целевая_прибыль")
        numerator = _sum_money_up((
            self.себестоимость,
            self.фиксированная_комиссия_продажи,
            цель,
        ))
        denominator = _remaining_price_share_down(self.комиссия_продажи)
        return _divide_price_up(numerator, denominator)

    def рассчитать(self, цена_продажи: Decimal | int | str) -> "РасчётПродажи":
        return _рассчитать_продажу(self, цена_продажи)

    def минимальная_цена_с_маржой(
        self, целевая_маржа: Decimal | int | str
    ) -> Decimal:
        return _минимальная_цена_с_маржой(self, целевая_маржа)


@dataclass(frozen=True)
class РасчётПродажи:
    """Проверяемый read-only результат расчёта одной продажи."""

    цена_продажи: Decimal
    комиссия_площадки: Decimal
    выручка_после_комиссии: Decimal
    себестоимость: Decimal
    прибыль: Decimal
    маржа: Decimal | None


def _минимальная_цена_с_маржой(расходы: РасходыТовара, целевая_маржа: Decimal | int | str) -> Decimal:
    маржа = _decimal(целевая_маржа, "целевая_маржа")
    знаменатель = _remaining_price_share_down(расходы.комиссия_продажи, маржа)
    if знаменатель <= 0:
        raise ValueError("целевая_маржа должна оставлять положительную долю после комиссии")
    numerator = _sum_money_up((расходы.себестоимость, расходы.фиксированная_комиссия_продажи))
    return _divide_price_up(numerator, знаменатель)


def _рассчитать_продажу(расходы: РасходыТовара, цена_продажи: Decimal | int | str) -> РасчётПродажи:
    цена = _decimal(цена_продажи, "цена_продажи")
    комиссия = _sale_commission_up(
        цена,
        расходы.комиссия_продажи,
        расходы.фиксированная_комиссия_продажи,
    )
    выручка, прибыль = _sale_revenue_and_profit_down(
        цена, комиссия, расходы.себестоимость
    )
    with localcontext() as context:
        context.prec = MAX_SIGNIFICANT_DIGITS
        context.rounding = ROUND_FLOOR
        context.traps[Inexact] = False
        context.traps[Rounded] = False
        маржа = прибыль / цена if цена else None
    return РасчётПродажи(
        цена_продажи=цена,
        комиссия_площадки=комиссия,
        выручка_после_комиссии=выручка,
        себестоимость=расходы.себестоимость,
        прибыль=прибыль,
        маржа=маржа,
    )
