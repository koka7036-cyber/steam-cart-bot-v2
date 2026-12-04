"""Безопасный read-only предпросмотр автоматического ценообразования."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from decimal import Inexact, ROUND_CEILING, Rounded, Decimal, InvalidOperation, localcontext

from decimal_limits import (
    MAX_ABS_ADJUSTED_EXPONENT,
    MAX_SIGNIFICANT_DIGITS,
    is_within_monetary_range,
)
from profit_model import РасходыТовара


class РежимЦены(StrEnum):
    БЕЗОПАСНЫЙ = "безопасный"
    КОНКУРЕНТНЫЙ = "конкурентный"
    ПРИБЫЛЬНЫЙ = "прибыльный"
    АГРЕССИВНЫЙ = "агрессивный"


def _decimal(value: Decimal | int | str, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} должен быть числом") from None
    if not is_within_monetary_range(result):
        raise ValueError(f"{field} вне поддерживаемого денежного диапазона")
    if result < 0:
        raise ValueError(f"{field} не может быть отрицательным или нечисловым")
    return result


@dataclass(frozen=True)
class ОграниченияЦены:
    """Явные ограничения цены, не выполняющие изменений на площадке."""

    режим: РежимЦены
    минимальная_маржа: Decimal = Decimal("0")
    нижняя_граница: Decimal | None = None
    верхняя_граница: Decimal | None = None
    максимальное_изменение_процентов: Decimal | None = None
    аварийная_остановка: bool = False

    def __post_init__(self) -> None:
        try:
            mode = РежимЦены(self.режим)
        except (TypeError, ValueError):
            raise ValueError("неизвестный режим ценообразования") from None
        object.__setattr__(self, "режим", mode)
        if not isinstance(self.аварийная_остановка, bool):
            raise ValueError("аварийная_остановка должна быть логическим значением")
        margin = _decimal(self.минимальная_маржа, "минимальная_маржа")
        if margin >= 1:
            raise ValueError("минимальная_маржа должна быть меньше 1")
        object.__setattr__(self, "минимальная_маржа", margin)
        for name in ("нижняя_граница", "верхняя_граница", "максимальное_изменение_процентов"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _decimal(value, name))
        if self.нижняя_граница is not None and self.верхняя_граница is not None and self.нижняя_граница > self.верхняя_граница:
            raise ValueError("нижняя_граница не может быть выше верхней_границы")


@dataclass(frozen=True)
class ПредпросмотрЦены:
    цена: Decimal | None
    минимальная_рентабельная_цена: Decimal | None
    режим: РежимЦены
    статус: str
    причина: str
    изменение_процентов: Decimal | None


def рассчитать_цену(
    расходы: РасходыТовара,
    ограничения: ОграниченияЦены,
    базовая_цена: Decimal | int | str,
    рыночная_цена: Decimal | int | str | None = None,
    текущая_цена: Decimal | int | str | None = None,
) -> ПредпросмотрЦены:
    """Рассчитать цену-предпросмотр; функция не меняет каталог или лоты."""
    if ограничения.аварийная_остановка:
        return ПредпросмотрЦены(
            None, None, ограничения.режим, "остановить", "аварийная_остановка", None
        )
    floor = расходы.минимальная_цена_с_маржой(ограничения.минимальная_маржа)
    if ограничения.режим is РежимЦены.АГРЕССИВНЫЙ:
        return ПредпросмотрЦены(None, floor, ограничения.режим, "остановить", "режим_не_реализован", None)
    base = _decimal(базовая_цена, "базовая_цена")
    market = _decimal(рыночная_цена, "рыночная_цена") if рыночная_цена is not None else None
    if ограничения.режим in (РежимЦены.КОНКУРЕНТНЫЙ, РежимЦены.АГРЕССИВНЫЙ) and market is None:
        return ПредпросмотрЦены(None, floor, ограничения.режим, "остановить", "нет_рыночной_цены", None)
    target = market if market is not None and ограничения.режим in (РежимЦены.КОНКУРЕНТНЫЙ, РежимЦены.АГРЕССИВНЫЙ) else base
    price = max(target, floor)
    if ограничения.нижняя_граница is not None:
        price = max(price, ограничения.нижняя_граница)
    if ограничения.верхняя_граница is not None and price > ограничения.верхняя_граница:
        return ПредпросмотрЦены(None, floor, ограничения.режим, "остановить", "верхняя_граница_ниже_минимальной_цены", None)
    change = None
    if текущая_цена is not None:
        current = _decimal(текущая_цена, "текущая_цена")
        if current == 0:
            if price != 0:
                return ПредпросмотрЦены(None, floor, ограничения.режим, "остановить", "невозможно_рассчитать_изменение", None)
            change = Decimal("0")
        else:
            exact_precision = (
                2 * MAX_ABS_ADJUSTED_EXPONENT + MAX_SIGNIFICANT_DIGITS + 2
            )
            with localcontext() as context:
                context.prec = max(context.prec, exact_precision)
                context.traps[Inexact] = False
                context.traps[Rounded] = False
                absolute_difference = abs(price - current)
            with localcontext() as context:
                context.prec = MAX_SIGNIFICANT_DIGITS
                context.rounding = ROUND_CEILING
                context.traps[Inexact] = False
                context.traps[Rounded] = False
                change = absolute_difference / current * Decimal("100")
            if price < current:
                change = -change
        if ограничения.максимальное_изменение_процентов is not None and abs(change) > ограничения.максимальное_изменение_процентов:
            return ПредпросмотрЦены(None, floor, ограничения.режим, "остановить", "слишком_резкое_изменение", change)
    return ПредпросмотрЦены(price, floor, ограничения.режим, "dry_run", "требуется_ручное_подтверждение", change)
