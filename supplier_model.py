"""Сравнение поставщиков без сетевых запросов и без закупок."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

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
        try:
            цена = Decimal(str(self.цена_единицы))
            срок = Decimal(str(self.срок_часов))
            success = Decimal(str(self.успешность))
            returns = Decimal(str(self.возвраты))
            risk = Decimal(str(self.риск))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError("Числовые поля поставщика должны быть корректными") from None
        if not цена.is_finite() or цена < 0:
            raise ValueError("Цена не может быть отрицательной или нечисловой")
        if not isinstance(self.доступно, int) or isinstance(self.доступно, bool) or self.доступно < 0:
            raise ValueError("Доступное количество должно быть неотрицательным целым числом")
        if not срок.is_finite() or срок < 0:
            raise ValueError("Срок не может быть отрицательным или нечисловым")
        for name, value in (("успешность", success), ("возвраты", returns), ("риск", risk)):
            if not value.is_finite() or not (Decimal("0") <= value <= Decimal("1")):
                raise ValueError(f"{name} должен быть в диапазоне 0..1")
        object.__setattr__(self, "цена_единицы", цена)
        object.__setattr__(self, "срок_часов", срок)
        object.__setattr__(self, "успешность", success)
        object.__setattr__(self, "возвраты", returns)
        object.__setattr__(self, "риск", risk)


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
    if другие_расходы.закупка != 0:
        raise ValueError("другие_расходы должны содержать закупку=0; цена поставщика берётся из кандидата")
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
