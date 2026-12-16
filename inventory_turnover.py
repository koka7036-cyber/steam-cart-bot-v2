"""Оборачиваемость по подтверждённой себестоимости и дневным оценкам склада."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, Inexact, Rounded, ROUND_HALF_EVEN, localcontext
import re

from decimal_limits import MAX_ABS_ADJUSTED_EXPONENT, MAX_SIGNIFICANT_DIGITS, is_within_monetary_range
from financial_expenses import load_financial_document
from financial_preview import load_financial_records

_DAYS = {"7d": 7, "30d": 30, "90d": 90}
_CURRENCY = re.compile(r"[A-Z]{3}", re.ASCII)


def load_inventory_valuations(path):
    return load_financial_document(path)


def load_turnover_inputs(directory):
    """Отсутствующий журнал продаж не считается подтверждённым нулём."""
    from pathlib import Path

    root = Path(directory)
    sales_path = root / "financial_records.json"
    valuations = load_inventory_valuations(root / "inventory_valuations.json")
    if valuations is None:
        return None
    if not sales_path.is_file() or sales_path.is_symlink():
        return None
    return load_financial_records(sales_path, missing_is_error=True), valuations


def _amount(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)) or len(str(value)) > 128:
        raise ValueError("Некорректная стоимость")
    try:
        amount = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("Некорректная стоимость") from exc
    if not is_within_monetary_range(amount) or amount < 0:
        raise ValueError("Некорректная стоимость")
    return amount


def build_inventory_turnover(records, valuations, period: str, *, now: datetime | None = None) -> dict:
    """Расчёт за полные сутки UTC по среднему дневному остатку по себестоимости."""
    if not isinstance(period, str) or period not in _DAYS:
        raise ValueError("Неподдерживаемый период")
    reference = now if now is not None else datetime.now(timezone.utc)
    if not isinstance(reference, datetime) or reference.tzinfo is None or reference.utcoffset() is None:
        raise ValueError("Нужна дата с часовым поясом")
    end = reference.astimezone(timezone.utc).date() - timedelta(days=1)
    days = _DAYS[period]
    start = end - timedelta(days=days - 1)
    empty = {"статус": "недоступно", "период": period, "начало": start.isoformat(), "конец": end.isoformat(),
             "валюта": None, "себестоимость_продаж": None, "средний_остаток": None,
             "оборотов": None, "дней_в_запасе": None}
    review = {**empty, "статус": "нужна_проверка"}
    if valuations is None:
        return empty
    try:
        if (not isinstance(valuations, dict) or type(valuations.get("version")) is not int
                or valuations["version"] != 1 or valuations.get("scope") != "store"
                or valuations.get("valuation") != "cost" or valuations.get("sales_complete") is not True
                or not isinstance(valuations.get("currency"), str) or not _CURRENCY.fullmatch(valuations["currency"])
                or not isinstance(valuations.get("values"), list) or len(valuations["values"]) > 3660
                or not isinstance(records, (list, tuple)) or len(records) > 10000):
            return review
        currency = valuations["currency"]
        if not (date.fromisoformat(valuations["coverage_start"]) <= start
                and date.fromisoformat(valuations["coverage_end"]) >= end):
            return review
        daily = {}
        for row in valuations["values"]:
            if not isinstance(row, dict) or row.get("confirmed") is not True:
                return review
            day = date.fromisoformat(row["date"])
            if day in daily or day > end + timedelta(days=1):
                return review
            daily[day] = _amount(row["amount"])
        if any(start + timedelta(days=index) not in daily for index in range(days)):
            return review
        costs = []
        for row in records:
            if not isinstance(row, dict):
                return review
            if type(row.get("confirmed")) is not bool:
                return review
            if row["confirmed"] is False:
                continue
            if not isinstance(row.get("occurred_at"), str) or len(row["occurred_at"]) > 40:
                return review
            stamp = datetime.fromisoformat(row["occurred_at"].replace("Z", "+00:00"))
            if stamp.tzinfo is None or stamp.utcoffset() is None:
                return review
            day = stamp.astimezone(timezone.utc).date()
            if start <= day <= end:
                if row.get("currency") != currency:
                    return review
                costs.append(_amount(row.get("cost")))
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return review
    with localcontext() as context:
        context.prec = 2 * MAX_ABS_ADJUSTED_EXPONENT + MAX_SIGNIFICANT_DIGITS + 10
        context.rounding = ROUND_HALF_EVEN
        context.traps[Inexact] = False
        context.traps[Rounded] = False
        cost = sum(costs, Decimal("0")).normalize()
        stock = sum((daily[start + timedelta(days=index)] for index in range(days)), Decimal("0")).normalize()
    if not is_within_monetary_range(cost) or not is_within_monetary_range(stock):
        return review
    if not stock:
        return {**review, "статус": "неопределено"}
    with localcontext() as context:
        context.prec = MAX_SIGNIFICANT_DIGITS
        context.rounding = ROUND_HALF_EVEN
        context.traps[Inexact] = False
        context.traps[Rounded] = False
        average = stock / Decimal(days)
        turns = cost * Decimal(days) / stock
        holding_days = stock / cost if cost else None
        numbers = (average, turns, holding_days)
        if any(value is not None and (not value.is_finite() or abs(value.adjusted()) > 12) for value in numbers):
            return review
        return {**empty, "статус": "готово", "валюта": currency,
                "себестоимость_продаж": format(cost, "f"), "средний_остаток": format(average, ".2f"),
                "оборотов": format(turns, ".4f"),
                "дней_в_запасе": None if holding_days is None else format(holding_days, ".2f")}


def format_inventory_turnover(result: dict) -> str:
    """Показать агрегаты расчёта без исходных записей."""
    status = result["статус"]
    if status == "недоступно":
        return "Журнал оценок склада или продаж отсутствует."
    if status == "неопределено":
        return "Средний остаток равен нулю. Коэффициент не определён."
    if status != "готово":
        return "Проверьте полноту дневных оценок, продаж и валюты."
    return "\n".join([
        "Оборачиваемость склада",
        f"Период UTC — {result['начало']} — {result['конец']}",
        f"Себестоимость продаж — {result['себестоимость_продаж']} {result['валюта']}",
        f"Средний остаток — {result['средний_остаток']} {result['валюта']}",
        f"Оборотов за период — {result['оборотов']}",
        f"Дней в запасе при таком темпе — {result['дней_в_запасе'] or 'не определено'}",
    ])
