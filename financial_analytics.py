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
    по_товарам: dict[str, dict[str, Decimal | int]] | None = None
    по_площадкам: dict[str, dict[str, Decimal | int]] | None = None
    по_категориям: dict[str, dict[str, Decimal | int]] | None = None
    возвраты: Decimal | None = None
    расходы: Decimal | None = None
    чистая_прибыль: Decimal | None = None
    статус_корректировок: str = "нет_данных"


def _dimension_label(value: object) -> str:
    if isinstance(value, str):
        label = " ".join(value.split())
    elif isinstance(value, int) and not isinstance(value, bool):
        label = str(value)
    else:
        return "не указан"
    if not label or len(label) > 128 or not label.isprintable():
        return "не указан"
    return label


def построить_финансовый_отчёт(
    записи: list[dict] | tuple[dict, ...], *, include_group_details: bool = False,
) -> ФинансовыйОтчёт:
    """Собрать отчёт без подстановки отсутствующих финансовых значений.

    Запись учитывается как заказ только при ``confirmed=True``. Поля
    revenue/cost/commission должны быть сохранены вызывающим слоем явно.
    Для чистой прибыли также нужны refunds и expenses в каждой записи.
    """
    rows = [row for row in записи if isinstance(row, dict) and row.get("confirmed") is True]
    if not rows:
        return ФинансовыйОтчёт(
            0, Decimal("0"), Decimal("0"), Decimal("0"), Decimal("0"),
            None, None, {}, None, {}, {}, {},
        )
    has_adjustments = any("refunds" in row or "expenses" in row for row in rows)
    adjustments = [(_money(row.get("refunds")), _money(row.get("expenses"))) for row in rows]
    adjustments_complete = all(refund is not None and expense is not None for refund, expense in adjustments)
    adjustment_status = "готово" if adjustments_complete else "нужна_проверка" if has_adjustments else "нет_данных"
    parsed_rows: list[tuple[Decimal, Decimal, Decimal, str, str, str, str]] = []
    incomplete = False
    for row in rows:
        parsed = {
            name: _money(row.get(name))
            for name in ("revenue", "cost", "commission")
        }
        if any(value is None for value in parsed.values()):
            incomplete = True
            continue
        supplier = _dimension_label(row.get("supplier"))
        product = _dimension_label(row.get("product"))
        platform = _dimension_label(row.get("platform"))
        category = _dimension_label(row.get("category"))
        parsed_rows.append((
            parsed["revenue"], parsed["cost"], parsed["commission"],
            supplier, product, platform, category,
        ))  # type: ignore[arg-type]

    precision = (
        2 * MAX_ABS_ADJUSTED_EXPONENT
        + MAX_SIGNIFICANT_DIGITS
        + len(str(len(rows)))
        + 4
    )
    def new_totals() -> dict[str, Decimal | int]:
        return {"orders": 0, "revenue": Decimal("0"), "profit": Decimal("0")}

    totals_by_dimension = [defaultdict(new_totals) for _ in range(4)]
    with localcontext() as context:
        context.prec = max(context.prec, precision)
        revenue = sum((values[0] for values in parsed_rows), Decimal("0"))
        cost = sum((values[1] for values in parsed_rows), Decimal("0"))
        commission = sum((values[2] for values in parsed_rows), Decimal("0"))
        for index, (row_revenue, row_cost, row_commission, supplier, product, platform, category) in enumerate(parsed_rows):
            for totals, label in zip(
                totals_by_dimension, (supplier, product, platform, category), strict=True,
            ):
                item = totals[label]
                item["orders"] = int(item["orders"]) + 1
                item["revenue"] = item["revenue"] + row_revenue
                item["profit"] = item["profit"] + row_revenue - row_cost - row_commission
                if include_group_details:
                    item["cost"] = item.get("cost", Decimal("0")) + row_cost
                    item["commission"] = item.get("commission", Decimal("0")) + row_commission
                    if adjustments_complete and not incomplete:
                        refund, expense = adjustments[index]
                        item["refunds"] = item.get("refunds", Decimal("0")) + refund
                        item["expenses"] = item.get("expenses", Decimal("0")) + expense
                if adjustments_complete and not incomplete:
                    refund, expense = adjustments[index]
                    item["net_profit"] = item.get("net_profit", Decimal("0")) + (
                        row_revenue - row_cost - row_commission - refund - expense
                    )
        profit = revenue - cost - commission
        refunds = sum((values[0] for values in adjustments), Decimal("0")) if adjustments_complete else None
        expenses = sum((values[1] for values in adjustments), Decimal("0")) if adjustments_complete else None
        net = profit - refunds - expenses if refunds is not None and expenses is not None else None
        if net is not None:
            refunds, expenses, net = (value.normalize() for value in (refunds, expenses, net))
        revenue, cost, commission, profit = (
            value.normalize() for value in (revenue, cost, commission, profit)
        )
        for dimension in totals_by_dimension:
            for totals in dimension.values():
                totals["revenue"] = totals["revenue"].normalize()  # type: ignore[union-attr]
                totals["profit"] = totals["profit"].normalize()  # type: ignore[union-attr]
                if "net_profit" in totals:
                    totals["net_profit"] = totals["net_profit"].normalize()
                for key in ("cost", "commission", "refunds", "expenses"):
                    if key in totals:
                        totals[key] = totals[key].normalize()

    def canonical_zero(value: Decimal) -> Decimal:
        return Decimal("0") if value.is_zero() else value

    revenue, cost, commission, profit = map(
        canonical_zero, (revenue, cost, commission, profit)
    )
    for dimension in totals_by_dimension:
        for totals in dimension.values():
            totals["revenue"] = canonical_zero(totals["revenue"])  # type: ignore[arg-type]
            totals["profit"] = canonical_zero(totals["profit"])  # type: ignore[arg-type]

    all_totals = (revenue, cost, commission, profit, *(
        value
        for dimension in totals_by_dimension
        for totals in dimension.values()
        for value in (totals["revenue"], totals["profit"])
    ))
    supplier_totals, product_totals, platform_totals, category_totals = (
        dict(dimension) for dimension in totals_by_dimension
    )
    if incomplete or len(parsed_rows) != len(rows) or any(
        not is_within_monetary_range(value) for value in all_totals
    ):
        for dimension in totals_by_dimension:
            for totals in dimension.values():
                totals.pop("net_profit", None)
                totals.pop("refunds", None)
                totals.pop("expenses", None)
        return ФинансовыйОтчёт(
            len(rows), None, None, None, None, None, None,
            supplier_totals, "неполные_или_недопустимые_финансовые_поля",
            product_totals, platform_totals, category_totals,
        )

    adjustment_values = (refunds, expenses, net, *(
        totals["net_profit"] for dimension in totals_by_dimension for totals in dimension.values()
        if "net_profit" in totals
    ))
    if adjustments_complete and any(not is_within_monetary_range(value) for value in adjustment_values):
        refunds = expenses = net = None
        adjustment_status = "нужна_проверка"
        for dimension in totals_by_dimension:
            for totals in dimension.values():
                totals.pop("net_profit", None)
                totals.pop("refunds", None)
                totals.pop("expenses", None)
    elif adjustments_complete:
        refunds, expenses, net = (canonical_zero(value) for value in (refunds, expenses, net))
        for dimension in totals_by_dimension:
            for totals in dimension.values():
                totals["net_profit"] = canonical_zero(totals["net_profit"])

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
        supplier_totals, None, product_totals, platform_totals, category_totals,
        refunds, expenses, net, adjustment_status,
    )
