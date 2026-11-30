"""Read-only финансовая аналитика по явно сохранённым данным."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Inexact, ROUND_FLOOR, Rounded, Decimal, InvalidOperation, localcontext
from collections import defaultdict

from decimal_limits import (
    MAX_ABS_ADJUSTED_EXPONENT,
    MAX_SIGNIFICANT_DIGITS,
    is_within_monetary_range,
)


def _money(value: object) -> Decimal | None:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if is_within_monetary_range(result) and result >= 0 else None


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
    parsed_rows: list[tuple[Decimal, Decimal, Decimal, str]] = []
    incomplete = False
    for row in rows:
        parsed = {
            name: _money(row.get(name))
            for name in ("revenue", "cost", "commission")
        }
        if any(value is None for value in parsed.values()):
            incomplete = True
            continue
        supplier = str(row.get("supplier") or "не указан")
        parsed_rows.append((parsed["revenue"], parsed["cost"], parsed["commission"], supplier))  # type: ignore[arg-type]

    precision = (
        2 * MAX_ABS_ADJUSTED_EXPONENT
        + MAX_SIGNIFICANT_DIGITS
        + len(str(len(rows)))
        + 4
    )
    supplier_totals: dict[str, dict[str, Decimal | int]] = defaultdict(
        lambda: {"orders": 0, "revenue": Decimal("0"), "profit": Decimal("0")}
    )
    with localcontext() as context:
        context.prec = max(context.prec, precision)
        revenue = sum((values[0] for values in parsed_rows), Decimal("0"))
        cost = sum((values[1] for values in parsed_rows), Decimal("0"))
        commission = sum((values[2] for values in parsed_rows), Decimal("0"))
        for row_revenue, row_cost, row_commission, supplier in parsed_rows:
            item = supplier_totals[supplier]
            item["orders"] = int(item["orders"]) + 1
            item["revenue"] = item["revenue"] + row_revenue
            item["profit"] = item["profit"] + row_revenue - row_cost - row_commission
        profit = revenue - cost - commission
        revenue, cost, commission, profit = (
            value.normalize() for value in (revenue, cost, commission, profit)
        )
        for totals in supplier_totals.values():
            totals["revenue"] = totals["revenue"].normalize()  # type: ignore[union-attr]
            totals["profit"] = totals["profit"].normalize()  # type: ignore[union-attr]

    def canonical_zero(value: Decimal) -> Decimal:
        return Decimal("0") if value.is_zero() else value

    revenue, cost, commission, profit = map(
        canonical_zero, (revenue, cost, commission, profit)
    )
    for totals in supplier_totals.values():
        totals["revenue"] = canonical_zero(totals["revenue"])  # type: ignore[arg-type]
        totals["profit"] = canonical_zero(totals["profit"])  # type: ignore[arg-type]

    all_totals = (revenue, cost, commission, profit, *(
        value
        for totals in supplier_totals.values()
        for value in (totals["revenue"], totals["profit"])
    ))
    if incomplete or len(parsed_rows) != len(rows) or any(
        not is_within_monetary_range(value) for value in all_totals
    ):
        return ФинансовыйОтчёт(
            len(rows), None, None, None, None, None, None,
            dict(supplier_totals), "неполные_или_недопустимые_финансовые_поля",
        )

    with localcontext() as context:
        context.prec = MAX_SIGNIFICANT_DIGITS
        context.rounding = ROUND_FLOOR
        context.traps[Inexact] = False
        context.traps[Rounded] = False
        margin = profit / revenue if revenue else None
    with localcontext() as context:
        context.prec = MAX_SIGNIFICANT_DIGITS
        context.traps[Inexact] = False
        context.traps[Rounded] = False
        average = revenue / Decimal(len(rows))
    return ФинансовыйОтчёт(
        len(rows), revenue, cost, commission, profit, margin, average,
        dict(supplier_totals), None,
    )
