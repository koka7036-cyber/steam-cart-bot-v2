"""Pure read-only presentation for universal stock replenishment previews."""
from __future__ import annotations

import html
from collections.abc import Mapping, Sequence

from log_redaction import redact_text
from replenishment_model import рассчитать_пополнение
from stock_model import StockSnapshot
from stock_thresholds import stock_thresholds_from_config

_REPLENISHMENT_PREVIEW_MAX_CHARS = 3500


def build_replenishment_preview(products: Sequence[object], config: Mapping[str, object], limit: int = 30) -> str:
    """Render a dry-run preview without creating orders or changing stock."""
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("limit must be a positive integer")
    lines = ["🔁 <b>Предпросмотр пополнения склада</b>"]
    configured = 0
    preview_products = products[:limit]
    omitted_products = products[limit:]
    omitted_configured = 0
    for item in preview_products:
        product_id = getattr(item, "product_id", None)
        thresholds = stock_thresholds_from_config(config, product_id)
        if thresholds is None:
            continue
        quantity = getattr(item, "quantity", None)
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 0:
            raise ValueError("product quantity is invalid")
        configured += 1
        stock = StockSnapshot(
            available_quantity=quantity,
            minimum_quantity=thresholds.minimum_quantity,
            target_quantity=thresholds.target_quantity,
            maximum_quantity=thresholds.maximum_quantity,
        )
        decision = рассчитать_пополнение(stock)
        lines.append(
            f"• <b>{html.escape(redact_text(str(getattr(item, 'name', product_id))))}</b> "
            f"<code>{html.escape(redact_text(str(product_id)))}</code>: "
            f"{decision.статус} — {decision.причина}; количество: {decision.рекомендуемое_количество}"
        )
    for item in omitted_products:
        product_id = getattr(item, "product_id", None)
        if stock_thresholds_from_config(config, product_id) is not None:
            omitted_configured += 1
    if not configured and not omitted_configured:
        lines.append("Нет товаров с полными явно настроенными порогами.")
    if omitted_configured:
        lines.append(
            f"… Ещё {omitted_configured} товаров с порогами не показаны "
            f"(лимит предпросмотра: {limit})."
        )
    elif omitted_products:
        lines.append(f"… Ещё {len(omitted_products)} товаров каталога не показаны (лимит: {limit}).")
    lines.append("ℹ️ Read-only/dry-run: заказ, оплата, импорт и изменение склада не выполнялись.")
    result = "\n".join(lines)
    if len(result) > _REPLENISHMENT_PREVIEW_MAX_CHARS:
        return "⚠️ Предпросмотр пополнения слишком велик; сократите каталог или длину названий товаров."
    return result
