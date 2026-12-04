"""Read-only public storefront rendering for universal digital products."""
from __future__ import annotations

import html
from collections.abc import Iterable

from log_redaction import redact_text
from product_model import Product

_STOREFRONT_MAX_CHARS = 3500


def _bounded_preview(text: str) -> str:
    if len(text) > _STOREFRONT_MAX_CHARS:
        return "⚠️ Предпросмотр магазина слишком велик; сократите длину запроса или полей товара."
    return text


def _safe_html(value: str) -> str:
    return html.escape(redact_text(value))


def select_storefront_products(products: Iterable[Product], *, limit: int = 30, query: str | None = None) -> tuple[Product, ...]:
    """Return only products matching the public search without mutating data."""
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("limit must be a positive integer")
    if query is not None and not isinstance(query, str):
        raise ValueError("query must be a string or None")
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
    return _bounded_preview("\n".join([
        "🛍 <b>Карточка товара</b>",
        f"<b>{_safe_html(product.name)}</b>",
        f"Категория: {_safe_html(product.category)}",
        f"Цена: {product.sale_price} {_safe_html(product.currency)}",
        f"Наличие: {availability}",
        f"Способ выдачи: {_safe_html(product.delivery_method)}",
        "",
        "ℹ️ Реальный склад отдельно не подтверждается. Покупка, оплата и выдача оформляются через оператора.",
    ]))


def build_storefront_preview(products: Iterable[Product], *, limit: int = 30, query: str | None = None) -> str:
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("limit must be a positive integer")
    if query is not None and not isinstance(query, str):
        raise ValueError("query must be a string or None")
    items = select_storefront_products(products, limit=limit, query=query)
    needle = (query or "").strip().casefold()
    if not items:
        if needle:
            display_query = _safe_html((query or "").strip())
            return _bounded_preview(f"🛍 <b>Каталог магазина</b>\nПо запросу «{display_query}» ничего не найдено.")
        return ("🛍 <b>Каталог магазина</b>\n"
                "Сейчас доступных товаров нет.")
    lines = ["🛍 <b>Каталог магазина</b>", ""]
    shown = items
    for item in shown:
        availability = "по локальной записи доступен" if item.quantity > 0 else "по локальной записи временно нет"
        lines.append(
            f"• <b>{_safe_html(item.name)}</b> — {item.sale_price} {_safe_html(item.currency)}; "
            f"{availability}; способ выдачи: {_safe_html(item.delivery_method)}"
        )
    lines.append("")
    lines.append("ℹ️ Это информационная витрина по локальному каталогу; реальный склад отдельно не подтверждается. Покупка, оплата и выдача оформляются отдельно оператором.")
    return _bounded_preview("\n".join(lines))
