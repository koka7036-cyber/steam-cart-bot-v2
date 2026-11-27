"""Pure read-only presentation for universal stock replenishment previews."""
from __future__ import annotations

import html
from collections.abc import Mapping, Sequence

from replenishment_model import рассчитать_пополнение
from stock_model import StockSnapshot
from stock_thresholds import stock_thresholds_from_config


def build_replenishment_preview(products: Sequence[object], config: Mapping[str, object], limit: int = 30) -> str:
    """Render a dry-run preview without creating orders or changing stock."""
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("limit must be a positive integer")
    lines = ["🔁 <b>Предпросмотр пополнения склада</b>"]
    configured = 0
    for item in products[:limit]:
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
            f"• <b>{html.escape(str(getattr(item, 'name', product_id)))}</b> "
            f"<code>{html.escape(str(product_id))}</code>: "
            f"{decision.статус} — {decision.причина}; количество: {decision.рекомендуемое_количество}"
        )
    if not configured:
        lines.append("Нет товаров с полными явно настроенными порогами.")
    lines.append("ℹ️ Read-only/dry-run: заказ, оплата, импорт и изменение склада не выполнялись.")
    return "\n".join(lines)