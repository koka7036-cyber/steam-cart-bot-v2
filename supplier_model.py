"""Сравнение поставщиков без сетевых запросов и без закупок."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from profit_model import РасходыТовара


@dataclass(frozen=True)
class КандидатПоставщика:
    имя: str
    цена_единицы: Decimal
    доступно: int
    срок_часов: Decimal
    успешность: Decimal
    возвраты: Decimal
    риск: Decimal

    def __post_init__(self) -> None:
        if not self.имя.strip():
            raise ValueError("Имя поставщика не может быть пустым")
        if self.цена_единицы < 0 or self.доступно < 0:
            raise ValueError("Цена и доступное количество не могут быть отрицательными")
        if self.срок_часов < 0:
            raise ValueError("Срок не может быть отрицательным")
        for name in ("успешность", "возвраты", "риск"):
            value = getattr(self, name)
            if not (Decimal("0") <= value <= Decimal("1")):
                raise ValueError(f"{name} должен быть в диапазоне 0..1")


@dataclass(frozen=True)
class ОценкаПоставщика:
    кандидат: КандидатПоставщика
    себестоимость: Decimal
    прибыль: Decimal
    доминируется: bool


def сравнить_поставщиков(
    кандидаты: list[КандидатПоставщика] | tuple[КандидатПоставщика, ...],
    другие_расходы: РасходыТовара,
    цена_продажи: Decimal,
    требуемое_количество: int,
) -> tuple[ОценкаПоставщика, ...]:
    """Вернуть кандидатов с расчётом и отметкой Pareto-доминирования.

    Никакие веса не задаются произвольно: решение о выборе остаётся за
    администратором или отдельным явно настроенным правилом.
    """
    if требуемое_количество < 1:
        raise ValueError("Требуемое количество должно быть положительным")
    оценки = []
    for candidate in кандидаты:
        if candidate.доступно < требуемое_количество:
            continue
        стоимость = другие_расходы.себестоимость + candidate.цена_единицы * требуемое_количество
        прибыль = другие_расходы.прибыль(цена_продажи) * требуемое_количество - candidate.цена_единицы * требуемое_количество
        оценки.append(ОценкаПоставщика(candidate, стоимость, прибыль, False))
    result = []
    for item in оценки:
        dominated = any(
            other is not item and _доминирует(other, item)
            for other in оценки
        )
        result.append(ОценкаПоставщика(item.кандидат, item.себестоимость, item.прибыль, dominated))
    return tuple(result)


def _доминирует(left: ОценкаПоставщика, right: ОценкаПоставщика) -> bool:
    a, b = left.кандидат, right.кандидат
    better_or_equal = (
        left.себестоимость <= right.себестоимость
        and a.срок_часов <= b.срок_часов
        and a.успешность >= b.успешность
        and a.возвраты <= b.возвраты
        and a.риск <= b.риск
    )
    strictly_better = (
        left.себестоимость < right.себестоимость
        or a.срок_часов < b.срок_часов
        or a.успешность > b.успешность
        or a.возвраты < b.возвраты
        or a.риск < b.риск
    )
    return better_or_equal and strictly_better
