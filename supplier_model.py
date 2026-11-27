"""Сравнение поставщиков без сетевых запросов и без закупок."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum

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

@dataclass(frozen=True)
class ТоварПоставщика:
    """Нормализованная запись каталога поставщика (только чтение)."""

    поставщик: str
    идентификатор_товара: str
    название: str
    цена_единицы: Decimal
    валюта: str
    доступно: int

    def __post_init__(self) -> None:
        if not self.поставщик.strip() or not self.идентификатор_товара.strip():
            raise ValueError("Поставщик и идентификатор товара обязательны")
        if not self.название.strip():
            raise ValueError("Название товара не может быть пустым")
        try:
            price = Decimal(str(self.цена_единицы))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError("Цена товара должна быть числом") from None
        if not price.is_finite() or price < 0:
            raise ValueError("Цена товара не может быть отрицательной или нечисловой")
        if not self.валюта.strip():
            raise ValueError("Валюта товара обязательна")
        if not isinstance(self.доступно, int) or isinstance(self.доступно, bool) or self.доступно < 0:
            raise ValueError("Наличие товара должно быть неотрицательным целым числом")
        object.__setattr__(self, "цена_единицы", price)
        object.__setattr__(self, "валюта", self.валюта.strip().upper())


class ПоставщикТолькоЧтение:
    """Контракт адаптера внешнего поставщика без метода покупки."""

    имя: str

    def каталог(self) -> tuple[ТоварПоставщика, ...]:
        raise NotImplementedError

    def найти(self, идентификатор_товара: str) -> tuple[ТоварПоставщика, ...]:
        товар = идентификатор_товара.strip()
        if not товар:
            raise ValueError("Идентификатор товара не может быть пустым")
        return tuple(item for item in self.каталог() if item.идентификатор_товара == товар)


class СостояниеКаталога(StrEnum):
    УСПЕХ = "успех"
    ОШИБКА = "ошибка"


@dataclass(frozen=True)
class РезультатКаталога:
    """Нормализованный результат адаптера; ошибки не маскируются пустым каталогом."""

    состояние: СостояниеКаталога
    товары: tuple[ТоварПоставщика, ...] = ()
    ошибка: str = ""

    def __post_init__(self) -> None:
        if self.состояние == СостояниеКаталога.УСПЕХ and self.ошибка:
            raise ValueError("успешный результат не должен содержать ошибку")
        if self.состояние == СостояниеКаталога.ОШИБКА and not self.ошибка.strip():
            raise ValueError("ошибка каталога должна содержать причину")


def получить_каталог_безопасно(поставщик: ПоставщикТолькоЧтение) -> РезультатКаталога:
    """Вызвать read-only адаптер и вернуть явную ошибку без закупки или повтора."""
    try:
        return РезультатКаталога(СостояниеКаталога.УСПЕХ, tuple(поставщик.каталог()))
    except Exception as exc:
        return РезультатКаталога(СостояниеКаталога.ОШИБКА, ошибка=f"{type(exc).__name__}: {exc}")


@dataclass(frozen=True)
class КаталогПоставщика(ПоставщикТолькоЧтение):
    """Безсетевой адаптер для тестов и будущих API-коннекторов."""

    имя: str
    товары: tuple[ТоварПоставщика, ...] = ()

    def __post_init__(self) -> None:
        if not self.имя.strip():
            raise ValueError("Имя поставщика не может быть пустым")
        товары = tuple(self.товары)
        if any(item.поставщик != self.имя for item in товары):
            raise ValueError("Товар каталога принадлежит другому поставщику")
        ids = [item.идентификатор_товара for item in товары]
        if len(ids) != len(set(ids)):
            raise ValueError("Каталог не может содержать дублирующиеся товары")
        object.__setattr__(self, "товары", товары)

    def каталог(self) -> tuple[ТоварПоставщика, ...]:
        return self.товары


def объединить_каталоги(
    поставщики: tuple[ПоставщикТолькоЧтение, ...] | list[ПоставщикТолькоЧтение],
) -> tuple[ТоварПоставщика, ...]:
    """Собрать read-only каталог; дубли не скрываются, а отклоняются."""
    result = tuple(item for supplier in поставщики for item in supplier.каталог())
    keys = [(item.поставщик, item.идентификатор_товара) for item in result]
    if len(keys) != len(set(keys)):
        raise ValueError("Объединённый каталог содержит дублирующиеся записи")
    return result
