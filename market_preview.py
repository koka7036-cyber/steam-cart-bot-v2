"""Read-only presentation of locally persisted market history."""
from __future__ import annotations

import html
from pathlib import Path
from collections.abc import Sequence

from market_history import загрузить_историю
from market_model import ПрофильРынка


def build_market_preview(products: Sequence[object], history_path: str | Path, limit: int = 20) -> str:
    """Render saved market snapshots without performing a network scan."""
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("limit must be a positive integer")
    lines = ["📊 <b>Рынок (локальная история)</b>"]
    found = 0
    for product in products[:limit]:
        product_id = getattr(product, "product_id", None)
        if not isinstance(product_id, str) or not product_id.strip():
            raise ValueError("product ID is invalid")
        history = загрузить_историю(history_path, product_id)
        if history is None:
            continue
        found += 1
        profile = ПрофильРынка(history.последний)
        minimum = "—" if profile.минимальная_цена is None else str(profile.минимальная_цена)
        average = "—" if profile.средняя_цена is None else str(profile.средняя_цена)
        currency = history.последний.предложения[0].валюта if history.последний.предложения else "—"
        change = history.изменение_за_период
        direction = "нет предыдущего снимка" if change is None else change.направление_цены
        lines.append(
            f"• <b>{html.escape(str(getattr(product, 'name', product_id)))}</b> "
            f"[{html.escape(product_id)}]: минимум {minimum} {currency}, "
            f"средняя {average}, предложений {profile.количество_предложений}, "
            f"доступно {profile.доступное_количество}, направление: {html.escape(direction)}"
        )
    if not found:
        lines.append("Сохранённых снимков рынка для товаров каталога нет.")
    lines.append("ℹ️ Read-only: сетевой сканер, закупки и изменение цен не выполнялись.")
    return "\n".join(lines)