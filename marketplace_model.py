"""Общий read-only контракт торговых площадок.

Модель не содержит авторизации, публикации объявлений, оплаты или выдачи.
Конкретные адаптеры могут реализовать только чтение и вернуть нормализованный
результат, не меняя FunPay/Playerok и не требуя переписывания ядра.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum


@dataclass(frozen=True)
class ОбъявлениеПлощадки:
    площадка: str
    идентификатор: str
    название: str
    цена: Decimal
    валюта: str
    доступно: int

    def __post_init__(self) -> None:
        for value in (self.площадка, self.идентификатор, self.название, self.валюта):
            if not isinstance(value, str) or not value.strip():
                raise ValueError("поля объявления не могут быть пустыми")
        try:
            price = Decimal(str(self.цена))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError("цена объявления должна быть числом") from None
        if not price.is_finite() or price < 0:
            raise ValueError("цена объявления должна быть неотрицательной")
        if not isinstance(self.доступно, int) or isinstance(self.доступно, bool) or self.доступно < 0:
            raise ValueError("остаток объявления должен быть неотрицательным целым")
        object.__setattr__(self, "цена", price)
        object.__setattr__(self, "валюта", self.валюта.strip().upper())


class СостояниеПлощадки(StrEnum):
    УСПЕХ = "успех"
    ОШИБКА = "ошибка"


@dataclass(frozen=True)
class РезультатПлощадки:
    состояние: СостояниеПлощадки
    объявления: tuple[ОбъявлениеПлощадки, ...] = ()
    ошибка: str = ""

    def __post_init__(self) -> None:
        if self.состояние == СостояниеПлощадки.УСПЕХ and self.ошибка:
            raise ValueError("успешный результат не должен содержать ошибку")
        if self.состояние == СостояниеПлощадки.ОШИБКА and not self.ошибка.strip():
            raise ValueError("ошибка площадки должна содержать причину")


class ПлощадкаТолькоЧтение:
    имя: str

    def объявления(self) -> tuple[ОбъявлениеПлощадки, ...]:
        raise NotImplementedError

    def прочитать(self) -> РезультатПлощадки:
        try:
            return РезультатПлощадки(СостояниеПлощадки.УСПЕХ, tuple(self.объявления()))
        except Exception as exc:
            return РезультатПлощадки(
                СостояниеПлощадки.ОШИБКА,
                ошибка=f"{type(exc).__name__}: {exc}",
            )


def объединить_объявления(
    площадки: tuple[ПлощадкаТолькоЧтение, ...] | list[ПлощадкаТолькоЧтение],
) -> tuple[ОбъявлениеПлощадки, ...]:
    """Объединить только успешные snapshots; ошибки не скрываются."""
    results = tuple(platform.прочитать() for platform in площадки)
    errors = tuple(result.ошибка for result in results if result.состояние == СостояниеПлощадки.ОШИБКА)
    if errors:
        raise RuntimeError("ошибка чтения площадки: " + "; ".join(errors))
    items = tuple(item for result in results for item in result.объявления)
    keys = [(item.площадка, item.идентификатор) for item in items]
    if len(keys) != len(set(keys)):
        raise ValueError("объединённые объявления содержат дубли")
    return items
