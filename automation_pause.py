"""Fail-closed предохранитель автоматизации магазина."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


@dataclass(frozen=True)
class КонтекстПаузы:
    доступный_остаток: int | None
    доступный_бюджет: Decimal | None
    себестоимость_выгодна: bool | None
    ошибка_поставщика: bool
    критическая_ошибка: bool
    изменение_рынка_процентов: Decimal | None = None
    допустимое_изменение_рынка_процентов: Decimal | None = None


@dataclass(frozen=True)
class РешениеПаузы:
    автоматизация_разрешена: bool
    статус: str
    причина: str
    проверки: tuple[str, ...]


def _decimal(value: object, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} должен быть числом") from None
    if not result.is_finite() or result < 0:
        raise ValueError(f"{field} не может быть отрицательным или нечисловым")
    return result


def оценить_паузу(контекст: КонтекстПаузы) -> РешениеПаузы:
    """Разрешить автоматизацию только при полном наборе безопасных фактов."""
    checks: list[str] = []
    def pause(reason: str) -> РешениеПаузы:
        return РешениеПаузы(False, "пауза", reason, tuple(checks))
    if контекст.доступный_остаток is None:
        return pause("остаток_неизвестен")
    if контекст.доступный_остаток <= 0:
        return pause("отсутствует_товар")
    checks.append("остаток")
    if контекст.доступный_бюджет is None:
        return pause("бюджет_неизвестен")
    if _decimal(контекст.доступный_бюджет, "доступный_бюджет") == 0:
        return pause("недостаточный_баланс")
    checks.append("бюджет")
    if контекст.себестоимость_выгодна is not True:
        return pause("невыгодная_себестоимость")
    checks.append("себестоимость")
    if контекст.ошибка_поставщика:
        return pause("ошибка_поставщика")
    checks.append("поставщик")
    if контекст.критическая_ошибка:
        return pause("критическая_ошибка")
    checks.append("критические_ошибки")
    if (контекст.изменение_рынка_процентов is None) != (контекст.допустимое_изменение_рынка_процентов is None):
        return pause("аномалия_рынка_неопределена")
    if контекст.изменение_рынка_процентов is not None:
        change = _decimal(контекст.изменение_рынка_процентов, "изменение_рынка_процентов")
        limit = _decimal(контекст.допустимое_изменение_рынка_процентов, "допустимое_изменение_рынка_процентов")
        if change > limit:
            return pause("аномальное_изменение_рынка")
    checks.append("рынок")
    return РешениеПаузы(True, "работа", "все_проверки_пройдены", tuple(checks))
