"""Расчёт полной себестоимости и минимальной цены продажи.

Модуль не выполняет покупки, продажи или сетевые запросы. Все суммы
передаются в одной валюте; конвертация должна быть выполнена до расчёта
и зафиксирована вызывающим слоем.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


def _decimal(value: Decimal | int | str, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} должен быть числом") from None
    if not result.is_finite():
        raise ValueError(f"{field} должен быть конечным числом")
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
        return (
            self.закупка
            + self.комиссия_поставщика
            + self.конвертация
            + self.дополнительные_расходы
            + self.резерв_риска
        )

    def прибыль(self, цена_продажи: Decimal | int | str) -> Decimal:
        цена = _decimal(цена_продажи, "цена_продажи")
        return (
            цена * (Decimal("1") - self.комиссия_продажи)
            - self.фиксированная_комиссия_продажи
            - self.себестоимость
        )

    def минимальная_цена(self, целевая_прибыль: Decimal | int | str = Decimal("0")) -> Decimal:
        цель = _decimal(целевая_прибыль, "целевая_прибыль")
        return (
            self.себестоимость + self.фиксированная_комиссия_продажи + цель
        ) / (Decimal("1") - self.комиссия_продажи)
