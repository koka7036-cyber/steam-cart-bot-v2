"""Read-only анализ спроса по подтверждённым событиям продаж."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import math


def _finite(value: object) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _quantity(value: object) -> int | None:
    try:
        result = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if result > 0 and not isinstance(value, bool) else None


@dataclass(frozen=True)
class СрезСпроса:
    период_дней: Decimal
    подтверждённые_продажи: int
    проданное_количество: int
    скорость_в_день: Decimal

    @property
    def есть_данные(self) -> bool:
        return self.проданное_количество > 0


@dataclass(frozen=True)
class АнализСпроса:
    текущий: СрезСпроса
    предыдущий: СрезСпроса | None
    изменение_скорости_процентов: Decimal | None
    прогноз_на_период: int | None
    статус: str
    причина: str


def _срез(
    события: object,
    начало: float,
    конец: float,
) -> СрезСпроса:
    if конец <= начало:
        raise ValueError("конец периода должен быть позже начала")
    count = 0
    quantity = 0
    for event in события if isinstance(события, (list, tuple)) else ():
        if not isinstance(event, dict) or event.get("confirmed") is not True:
            continue
        timestamp = _finite(event.get("timestamp"))
        amount = _quantity(event.get("quantity"))
        if timestamp is None or amount is None or not начало <= timestamp < конец:
            continue
        count += 1
        quantity += amount
    days = Decimal(str(конец - начало)) / Decimal("86400")
    return СрезСпроса(days, count, quantity, Decimal(quantity) / days)


def проанализировать_спрос(
    события: list[dict] | tuple[dict, ...],
    сейчас: float,
    период_дней: int | Decimal = 7,
    горизонт_дней: int | Decimal = 7,
) -> АнализСпроса:
    """Рассчитать скорость и прогноз только по confirmed=True событиям."""
    now = _finite(сейчас)
    if now is None:
        raise ValueError("сейчас должен быть конечным timestamp")
    days = Decimal(str(период_дней))
    horizon = Decimal(str(горизонт_дней))
    if days <= 0 or horizon <= 0:
        raise ValueError("периоды должны быть положительными")
    current_start = now - float(days) * 86400
    previous_start = now - float(days * 2) * 86400
    current = _срез(события, current_start, now)
    previous = _срез(события, previous_start, current_start)
    change = None
    if previous.скорость_в_день != 0:
        change = (current.скорость_в_день - previous.скорость_в_день) / previous.скорость_в_день * Decimal("100")
    forecast = int((current.скорость_в_день * horizon).to_integral_value(rounding="ROUND_CEILING")) if current.есть_данные else None
    status = "есть_данные" if current.есть_данные else "нет_подтверждённых_данных"
    return АнализСпроса(current, previous, change, forecast, status, status)
