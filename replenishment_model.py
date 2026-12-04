"""Read-only расчёт потребности в пополнении универсального склада."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from decimal_limits import is_within_monetary_range
from stock_model import StockSnapshot


def _decimal(value: Decimal | int | str, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} должен быть числом") from None
    if not is_within_monetary_range(result) or result < 0:
        raise ValueError(f"{field} не может быть отрицательным или вне денежного диапазона")
    return result


@dataclass(frozen=True)
class РешениеПополнения:
    """Предпросмотр количества; не является командой на закупку."""

    статус: str
    причина: str
    текущий_остаток: int
    зарезервировано: int | None
    целевой_остаток: int | None
    рекомендуемое_количество: int
    стоимость: Decimal | None
    доступный_бюджет: Decimal | None


def рассчитать_пополнение(
    склад: StockSnapshot,
    стоимость_единицы: Decimal | int | str | None = None,
    максимальный_бюджет: Decimal | int | str | None = None,
) -> РешениеПополнения:
    """Рассчитать dry-run пополнения до target, остановившись при нехватке бюджета."""
    if (стоимость_единицы is None) != (максимальный_бюджет is None):
        raise ValueError("стоимость_единицы и максимальный_бюджет должны задаваться вместе")
    unit_cost = _decimal(стоимость_единицы, "стоимость_единицы") if стоимость_единицы is not None else None
    budget = _decimal(максимальный_бюджет, "максимальный_бюджет") if максимальный_бюджет is not None else None
    if склад.minimum_quantity is None or склад.target_quantity is None:
        return РешениеПополнения("остановить", "пороги_не_настроены", склад.available_quantity, склад.reserved_quantity, склад.target_quantity, 0, None, budget)
    if склад.available_quantity >= склад.minimum_quantity:
        return РешениеПополнения("не_требуется", "остаток_выше_минимума", склад.available_quantity, склад.reserved_quantity, склад.target_quantity, 0, Decimal("0") if unit_cost is not None else None, budget)
    quantity = склад.target_quantity - склад.available_quantity
    cost = unit_cost * quantity if unit_cost is not None else None
    if cost is not None and not is_within_monetary_range(cost):
        raise ValueError("стоимость пополнения вне поддерживаемого денежного диапазона")
    if budget is not None and cost is not None and cost > budget:
        return РешениеПополнения("остановить", "недостаточный_бюджет_для_целевого_остатка", склад.available_quantity, склад.reserved_quantity, склад.target_quantity, quantity, cost, budget)
    return РешениеПополнения("dry_run", "остаток_ниже_минимума", склад.available_quantity, склад.reserved_quantity, склад.target_quantity, quantity, cost, budget)
