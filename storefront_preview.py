"""Read-only public storefront rendering for universal digital products."""
from __future__ import annotations

import html
from collections.abc import Iterable

from product_model import Product


def build_storefront_preview(products: Iterable[Product], *, limit: int = 30) -> str:
    if limit < 1:
        raise ValueError("limit must be positive")
    items = tuple(products)
    if not items:
        return ("🛍 <b>Каталог магазина</b>\n"
                "Сейчас доступных товаров нет.")
    lines = ["🛍 <b>Каталог магазина</b>", ""]
    shown = items[:limit]
    for item in shown:
        availability = "доступен" if item.quantity > 0 else "временно нет"
        lines.append(
            f"• <b>{html.escape(item.name)}</b> — {item.sale_price} {html.escape(item.currency)}; "
            f"{availability}; способ выдачи: {html.escape(item.delivery_method)}"
        )
    if len(items) > limit:
        lines.append(f"… ещё {len(items) - limit}")
    lines.append("")
    lines.append("ℹ️ Это информационная витрина. Покупка, оплата и выдача оформляются отдельно оператором.")
    return "\n".join(lines)
