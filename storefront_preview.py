"""Read-only public storefront rendering for universal digital products."""
from __future__ import annotations

import html
from collections.abc import Iterable

from product_model import Product


def build_storefront_preview(products: Iterable[Product], *, limit: int = 30, query: str | None = None) -> str:
    if limit < 1:
        raise ValueError("limit must be positive")
    items = tuple(products)
    needle = (query or "").strip().casefold()
    if needle:
        items = tuple(
            item for item in items
            if needle in item.name.casefold()
            or needle in item.category.casefold()
            or needle in item.product_id.casefold()
        )
    if not items:
        if needle:
            return f"🛍 <b>Каталог магазина</b>\nПо запросу «{html.escape(needle)}» ничего не найдено."
        return ("🛍 <b>Каталог магазина</b>\n"
                "Сейчас доступных товаров нет.")
    lines = ["🛍 <b>Каталог магазина</b>", ""]
    shown = items[:limit]
    for item in shown:
        availability = "по локальной записи доступен" if item.quantity > 0 else "по локальной записи временно нет"
        lines.append(
            f"• <b>{html.escape(item.name)}</b> — {item.sale_price} {html.escape(item.currency)}; "
            f"{availability}; способ выдачи: {html.escape(item.delivery_method)}"
        )
    if len(items) > limit:
        lines.append(f"… ещё {len(items) - limit}")
    lines.append("")
    lines.append("ℹ️ Это информационная витрина по локальному каталогу; реальный склад отдельно не подтверждается. Покупка, оплата и выдача оформляются отдельно оператором.")
    return "\n".join(lines)
