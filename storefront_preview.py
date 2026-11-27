"""Read-only public storefront rendering for universal digital products."""
from __future__ import annotations

import html
from collections.abc import Iterable

from product_model import Product


def select_storefront_products(products: Iterable[Product], *, limit: int = 30, query: str | None = None) -> tuple[Product, ...]:
    """Return only products matching the public search without mutating data."""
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
    return items[:limit]


def build_product_detail(product: Product) -> str:
    """Render public product fields; never expose purchase cost or internal source."""
    availability = (
        "по локальной записи доступен"
        if product.quantity > 0
        else "по локальной записи временно нет"
    )
    return "\n".join([
        "🛍 <b>Карточка товара</b>",
        f"<b>{html.escape(product.name)}</b>",
        f"Категория: {html.escape(product.category)}",
        f"Цена: {product.sale_price} {html.escape(product.currency)}",
        f"Наличие: {availability}",
        f"Способ выдачи: {html.escape(product.delivery_method)}",
        "",
        "ℹ️ Реальный склад отдельно не подтверждается. Покупка, оплата и выдача оформляются через оператора.",
    ])


def build_storefront_preview(products: Iterable[Product], *, limit: int = 30, query: str | None = None) -> str:
    if limit < 1:
        raise ValueError("limit must be positive")
    items = select_storefront_products(products, limit=limit, query=query)
    needle = (query or "").strip().casefold()
    if not items:
        if needle:
            return f"🛍 <b>Каталог магазина</b>\nПо запросу «{html.escape(needle)}» ничего не найдено."
        return ("🛍 <b>Каталог магазина</b>\n"
                "Сейчас доступных товаров нет.")
    lines = ["🛍 <b>Каталог магазина</b>", ""]
    shown = items
    for item in shown:
        availability = "по локальной записи доступен" if item.quantity > 0 else "по локальной записи временно нет"
        lines.append(
            f"• <b>{html.escape(item.name)}</b> — {item.sale_price} {html.escape(item.currency)}; "
            f"{availability}; способ выдачи: {html.escape(item.delivery_method)}"
        )
    lines.append("")
    lines.append("ℹ️ Это информационная витрина по локальному каталогу; реальный склад отдельно не подтверждается. Покупка, оплата и выдача оформляются отдельно оператором.")
    return "\n".join(lines)
