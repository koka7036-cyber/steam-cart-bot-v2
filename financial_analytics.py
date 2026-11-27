"""Read-only финансовая аналитика по явно сохранённым данным."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from collections import defaultdict


def _money(value: object) -> Decimal | None:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if result.is_finite() and result >= 0 else None


@dataclass(frozen=True)
class ФинансовыйОтчёт:
    заказы: int
    выручка: Decimal | None
    себестоимость: Decimal | None
    комиссии: Decimal | None
    прибыль: Decimal | None
    маржа: Decimal | None
    средний_чек: Decimal | None
    по_поставщикам: dict[str, dict[str, Decimal | int]]
    причина_неполноты: str | None


def построить_финансовый_отчёт(записи: list[dict] | tuple[dict, ...]) -> ФинансовыйОтчёт:
    """Собрать отчёт без подстановки отсутствующих финансовых значений.

    Запись учитывается как заказ только при ``confirmed=True``. Поля
    revenue/cost/commission должны быть сохранены вызывающим слоем явно.
    """
    rows = [row for row in записи if isinstance(row, dict) and row.get("confirmed") is True]
    if not rows:
        return ФинансовыйОтчёт(0, Decimal("0"), Decimal("0"), Decimal("0"), Decimal("0"), None, None, {}, None)
    values: dict[str, list[Decimal]] = {"revenue": [], "cost": [], "commission": []}
    incomplete = False
    supplier_totals: dict[str, dict[str, Decimal | int]] = defaultdict(lambda: {"orders": 0, "revenue": Decimal("0"), "profit": Decimal("0")})
    for row in rows:
        parsed = {name: _money(row.get(name)) for name in values}
        if any(value is None for value in parsed.values()):
            incomplete = True
            continue
        for name, value in parsed.items():
            values[name].append(value)  # type: ignore[arg-type]
        supplier = str(row.get("supplier") or "не указан")
        profit = parsed["revenue"] - parsed["cost"] - parsed["commission"]  # type: ignore[operator]
        item = supplier_totals[supplier]
        item["orders"] = int(item["orders"]) + 1
        item["revenue"] = item["revenue"] + parsed["revenue"]  # type: ignore[operator]
        item["profit"] = item["profit"] + profit  # type: ignore[operator]
    complete_count = len(values["revenue"])
    if incomplete or complete_count != len(rows):
        return ФинансовыйОтчёт(len(rows), None, None, None, None, None, None, dict(supplier_totals), "отсутствуют_явные_финансовые_поля")
    revenue = sum(values["revenue"], Decimal("0"))
    cost = sum(values["cost"], Decimal("0"))
    commission = sum(values["commission"], Decimal("0"))
    profit = revenue - cost - commission
    return ФинансовыйОтчёт(len(rows), revenue, cost, commission, profit, profit / revenue if revenue else None, revenue / Decimal(len(rows)), dict(supplier_totals), None)
