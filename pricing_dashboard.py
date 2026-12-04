"""Ограниченный read-only DRY RUN ценообразования для Web Dashboard."""
from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal, InvalidOperation
from pathlib import Path

from log_redaction import redact_text
from market_preview import build_market_dashboard_snapshot
from pricing_model import ОграниченияЦены, РежимЦены, рассчитать_цену
from product_model import Product
from profit_model import РасходыТовара

MAX_PRICING_DASHBOARD_PRODUCTS = 100
_PRICE_REASONS = {
    "требуется_ручное_подтверждение": "Расчёт выполнен; изменение требует ручной проверки.",
    "режим_не_реализован": "Выбранный режим не поддерживается.",
    "нет_рыночной_цены": "Для конкурентного расчёта нет цены того же товара и валюты.",
    "верхняя_граница_ниже_минимальной_цены": "Ограничение сверху ниже минимальной рентабельной цены.",
    "невозможно_рассчитать_изменение": "Невозможно рассчитать изменение относительно текущей цены.",
    "слишком_резкое_изменение": "Изменение превышает заданный предел.",
    "аварийная_остановка": "Сценарий остановлен защитой.",
}


def _decimal(value: Decimal | int | str, field: str) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} должен быть числом") from None


def _text(value: object, limit: int) -> str:
    normalized = redact_text(value).strip()
    return normalized if len(normalized) <= limit else normalized[: limit - 1] + "…"


def build_pricing_dashboard_snapshot(
    products: Sequence[Product],
    history_path: str | Path,
    *,
    mode: str,
    margin: Decimal | int | str,
    sale_fee: Decimal | int | str,
    supplier_fee: Decimal | int | str,
    max_change_percent: Decimal | int | str,
    limit: int = 50,
) -> dict:
    """Сформировать ценовой сценарий из локальных данных без записи состояния."""
    if not isinstance(products, (tuple, list)) or any(not isinstance(item, Product) for item in products):
        raise ValueError("каталог товаров для ценообразования не подтверждён")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_PRICING_DASHBOARD_PRODUCTS:
        raise ValueError("лимит ценовой сводки вне допустимого диапазона")
    if not isinstance(mode, str) or mode not in {"safe", "competitive"}:
        raise ValueError("режим доступен только для безопасного DRY RUN")

    target_margin = _decimal(margin, "целевая маржа")
    marketplace_fee = _decimal(sale_fee, "комиссия продажи")
    provider_fee = _decimal(supplier_fee, "комиссия поставщика")
    max_change = _decimal(max_change_percent, "максимальное изменение цены")
    if target_margin + marketplace_fee >= 1:
        raise ValueError("целевая маржа вместе с комиссией продажи должна быть меньше 1")
    if max_change > 100:
        raise ValueError("максимальное изменение цены не может превышать 100 процентов")
    price_mode = РежимЦены.БЕЗОПАСНЫЙ if mode == "safe" else РежимЦены.КОНКУРЕНТНЫЙ
    constraints = ОграниченияЦены(
        price_mode,
        минимальная_маржа=target_margin,
        максимальное_изменение_процентов=max_change,
    )
    РасходыТовара(закупка=Decimal("0"), комиссия_поставщика=provider_fee, комиссия_продажи=marketplace_fee)
    market = build_market_dashboard_snapshot(products, history_path, limit=limit)
    market_by_product = {row["товар_id"]: row for row in market["товары"]}

    rows = []
    for product in products[:limit]:
        market_row = market_by_product.get(_text(product.product_id, 128))
        if market_row is None:
            raise ValueError("товар каталога не сопоставлен с рыночной сводкой")
        expenses = РасходыТовара(
            закупка=product.purchase_price,
            комиссия_поставщика=provider_fee,
            комиссия_продажи=marketplace_fee,
        )
        market_price = None
        stop_reason = None
        if mode == "competitive":
            if market_row["статус"] == "нужна_проверка_истории":
                stop_reason = "история рынка противоречива; конкурентный расчёт остановлен"
            elif market_row["минимальная_цена"] is None:
                stop_reason = "нет сохранённого рыночного предложения"
            elif market_row["валюта_рынка"] != product.currency:
                stop_reason = "валюты отличаются; конкурентный расчёт остановлен"
            else:
                market_price = Decimal(market_row["минимальная_цена"])

        proposal = рассчитать_цену(
            expenses,
            constraints,
            базовая_цена=product.sale_price,
            рыночная_цена=market_price,
            текущая_цена=product.sale_price,
        )
        proposed_price = proposal.цена
        profit = expenses.прибыль(proposed_price) if proposed_price is not None else None
        rows.append({
            "товар_id": _text(product.product_id, 128),
            "название": _text(product.name, 200),
            "валюта": _text(product.currency, 12),
            "цена_сейчас": format(product.sale_price, "f"),
            "себестоимость_сценария": format(expenses.себестоимость, "f"),
            "минимальная_цена": (
                None if proposal.минимальная_рентабельная_цена is None
                else format(proposal.минимальная_рентабельная_цена, "f")
            ),
            "минимум_рынка": market_row["минимальная_цена"],
            "валюта_рынка": market_row["валюта_рынка"],
            "предложенная_цена": None if proposed_price is None else format(proposed_price, "f"),
            "прибыль_после_комиссии": None if profit is None else format(profit, "f"),
            "изменение_процентов": (
                None if proposal.изменение_процентов is None
                else format(proposal.изменение_процентов, "f")
            ),
            "статус": "остановить" if stop_reason else proposal.статус,
            "причина": stop_reason or _PRICE_REASONS.get(proposal.причина, "Расчёт остановлен; требуется проверка."),
            "снимок_utc": market_row["снимок_utc"],
        })

    return {
        "лимит": limit,
        "обрезано": len(products) > limit,
        "режим": mode,
        "целевая_маржа": format(target_margin, "f"),
        "комиссия_продажи": format(marketplace_fee, "f"),
        "комиссия_поставщика": format(provider_fee, "f"),
        "лимит_изменения_процентов": format(max_change, "f"),
        "товары": rows,
    }
