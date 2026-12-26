"""Сравнение пробных цен двух площадок без записи и сетевых запросов."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING, localcontext
import math
from pathlib import Path
import re

from decimal_limits import is_within_monetary_range
from log_redaction import redact_text
from market_history import ЗаписьИсторииРынка, загрузить_всю_историю_рынка
from market_model import СнимокРынка
from services.pricing_rules import match_pricing_rules
from pricing_model import ОграниченияЦены, РежимЦены, рассчитать_цену
from product_model import Product
from profit_model import РасходыТовара


PLATFORMS = ("FunPay", "Playerok")
_REASONS = {
    "требуется_ручное_подтверждение": "Расчёт требует ручного подтверждения.",
    "нет_рыночной_цены": "Нет предложений этой площадки в последнем снимке.",
    "верхняя_граница_ниже_минимальной_цены": "Верхняя граница ниже рентабельной цены.",
    "невозможно_рассчитать_изменение": "Невозможно рассчитать изменение от базы каталога.",
    "слишком_резкое_изменение": "Изменение превышает заданный предел.",
    "аварийная_остановка": "Расчёт остановлен защитой.",
}


def _money(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


def _ceil_minor(value: Decimal) -> Decimal:
    """Поднять порог до копейки или цента перед проверкой изменения цены."""
    if value.as_tuple().exponent >= -2:
        return value
    with localcontext() as context:
        context.prec = max(28, value.adjusted() + 4)
        result = value.quantize(Decimal("0.01"), rounding=ROUND_CEILING)
    if not is_within_monetary_range(result):
        raise ValueError("Цена вне поддерживаемого диапазона")
    return result


def _display(value: str, limit: int) -> str:
    text = redact_text(value).strip()
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _history_for_product(records, currency):
    """Проверить порядок, валюту и весь ряд перед выбором последнего снимка."""
    if not records:
        return None, None, None
    previous = None
    for record in records:
        if previous is not None and record.timestamp <= previous:
            return None, None, "История содержит неоднозначный порядок снимков."
        previous = record.timestamp
        if any(offer.валюта != currency for offer in record.snapshot.предложения):
            return None, None, "Валюта истории отличается от валюты каталога."
    last = records[-1]
    try:
        timestamp = datetime.fromtimestamp(last.timestamp, timezone.utc).isoformat(
            timespec="seconds"
        ).replace("+00:00", "Z")
    except (OverflowError, OSError, ValueError):
        return None, None, "Время снимка вне допустимого диапазона."
    return last.snapshot, timestamp, None


def select_pricing_products(products, product_id=None):
    """Выбрать точный ID до ограничения размера расчёта."""
    if not isinstance(products, (tuple, list)) or any(not isinstance(p, Product) for p in products):
        raise ValueError("Каталог не подтверждён.")
    if product_id is None:
        return products
    selected = tuple(p for p in products if p.product_id == product_id)
    if len(selected) > 1:
        raise ValueError("ID товара повторяется.")
    return selected


def build_platform_pricing_preview(
    products, history_path: str | Path, *, mode: str, margin, sale_fees,
    supplier_fee, max_change_percent, limit: int = 50, history_records=None, rules=(),
) -> dict:
    """Рассчитать две строки на товар. База каталога не означает цену на площадке."""
    if not isinstance(products, (list, tuple)) or any(not isinstance(p, Product) for p in products):
        raise ValueError("Каталог не подтверждён.")
    if len({p.product_id for p in products}) != len(products):
        raise ValueError("Повторные идентификаторы товаров.")
    if any(not re.fullmatch(r"[A-Z0-9]{1,12}", p.currency, re.ASCII)
           or redact_text(p.currency) != p.currency for p in products):
        raise ValueError("Валюта товара не подтверждена.")
    display_ids = [_display(p.product_id, 128) for p in products]
    if (len(set(display_ids)) != len(display_ids)
            or any(redact_text(p.product_id) != p.product_id for p in products)):
        raise ValueError("Идентификаторы товаров нельзя безопасно показать.")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Лимит должен быть от 1 до 100.")
    if mode not in ("safe", "competitive"):
        raise ValueError("Режим не поддерживается.")
    if not isinstance(sale_fees, dict) or set(sale_fees) != set(PLATFORMS):
        raise ValueError("Укажите комиссии обеих площадок.")
    price_mode = РежимЦены.БЕЗОПАСНЫЙ if mode == "safe" else РежимЦены.КОНКУРЕНТНЫЙ
    constraints = ОграниченияЦены(price_mode, минимальная_маржа=margin,
                                  максимальное_изменение_процентов=max_change_percent)
    if (constraints.максимальное_изменение_процентов is None
            or constraints.максимальное_изменение_процентов > 100):
        raise ValueError("Предел изменения должен быть от 0 до 100 процентов.")
    fees = {}
    for platform in PLATFORMS:
        expense = РасходыТовара(закупка=0, комиссия_поставщика=supplier_fee,
                               комиссия_продажи=sale_fees[platform])
        expense.минимальная_цена_с_маржой(constraints.минимальная_маржа)
        fees[platform] = expense
    if history_records is None:
        records = загрузить_всю_историю_рынка(history_path)
    else:
        if not isinstance(history_records, (tuple, list)) or any(
            type(record) is not ЗаписьИсторииРынка
            or type(record.snapshot) is not СнимокРынка
            or type(record.timestamp) not in (int, float)
            or not 0 < record.timestamp <= 253402300799 or not math.isfinite(record.timestamp)
            for record in history_records
        ):
            raise ValueError("Некорректные записи истории рынка.")
        records = history_records
    matched_rules = match_pricing_rules(rules)
    grouped = {}
    for record in records:
        grouped.setdefault(record.snapshot.идентификатор_товара, []).append(record)

    rows = []
    for product in products[:limit]:
        snapshot, timestamp, error = _history_for_product(grouped.get(product.product_id, ()), product.currency)
        matched = matched_rules.get(("product", product.product_id)) or matched_rules.get(("category", product.category))
        rule = matched["rule"] if matched else None
        effective = constraints if not rule else ОграниченияЦены(
            price_mode, минимальная_маржа=rule["margin"],
            максимальное_изменение_процентов=rule["max_change"],
        )
        currency_error = bool(rule and (product.currency not in ("RUB", "USD", "EUR")
                                       or rule["currency"] not in ("*", product.currency)))
        for platform in PLATFORMS:
            fee = fees[platform].комиссия_продажи if not rule else Decimal(rule[platform.lower() + "_fee"])
            supplier_cost = fees[platform].комиссия_поставщика if not rule else Decimal(rule["supplier_fee"])
            expense = РасходыТовара(закупка=product.purchase_price,
                                   комиссия_поставщика=0 if currency_error else supplier_cost,
                                   комиссия_продажи=fee)
            offers = () if snapshot is None else tuple(
                offer.цена for offer in snapshot.предложения
                if offer.источник.strip().casefold() == platform.casefold()
            )
            minimum = min(offers) if offers else None
            floor = None if currency_error else max(
                expense.минимальная_цена_с_маржой(effective.минимальная_маржа),
                expense.минимальная_цена(Decimal(rule["min_profit"]) if rule else 0),
            )
            minor_units_known = product.currency in ("RUB", "USD", "EUR")
            if floor is not None and minor_units_known:
                floor = _ceil_minor(floor)
            row = {
                "товар_id": _display(product.product_id, 128), "название": _display(product.name, 200), "площадка": platform,
                "валюта": product.currency, "базовая_цена": _money(product.sale_price),
                "комиссия_продажи": _money(expense.комиссия_продажи),
                "минимальная_цена": _money(floor), "минимум_рынка": _money(minimum),
                "снимок_utc": timestamp, "предложенная_цена": None,
                "прибыль_после_комиссии": None, "изменение_процентов": None,
                "статус": "остановить", "причина": "Валюта правила не совпадает с поддерживаемой валютой товара." if currency_error else error,
            }
            if matched:
                row["правило"] = matched
            if not error and not currency_error:
                bounds = ОграниченияЦены(
                    price_mode, минимальная_маржа=effective.минимальная_маржа,
                    нижняя_граница=floor,
                    максимальное_изменение_процентов=effective.максимальное_изменение_процентов,
                )
                target_base = _ceil_minor(product.sale_price) if minor_units_known else product.sale_price
                target_market = _ceil_minor(minimum) if minor_units_known and minimum is not None else minimum
                proposal = рассчитать_цену(expense, bounds, target_base, target_market, product.sale_price)
                row.update({
                    "предложенная_цена": _money(proposal.цена),
                    "прибыль_после_комиссии": _money(expense.прибыль(proposal.цена)) if proposal.цена is not None else None,
                    "изменение_процентов": _money(proposal.изменение_процентов) if proposal.цена is not None else None,
                    "статус": proposal.статус,
                    "причина": _REASONS.get(proposal.причина, "Требуется ручная проверка."),
                })
            rows.append(row)
    return {"лимит": limit, "режим": mode, "обрезано": len(products) > limit,
            "база": "цена_каталога", "строки": rows}
