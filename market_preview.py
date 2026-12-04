"""Read-only presentation of locally persisted market history."""
from __future__ import annotations

import html
from datetime import datetime, timezone
from pathlib import Path
from collections.abc import Sequence

from log_redaction import redact_text
from market_history import загрузить_всю_историю_рынка, загрузить_записи_истории
from market_model import ИсторияРынка, ПрофильРынка, оценить_цену_продажи, отфильтровать_конкурентов
from product_model import Product

_MARKET_PREVIEW_MAX_CHARS = 3500
MAX_MARKET_DASHBOARD_PRODUCTS = 100


def _display_field(value: object, limit: int) -> str:
    text = redact_text(value).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _format_snapshot_timestamp(timestamp: float) -> str:
    try:
        return datetime.fromtimestamp(timestamp, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    except (OverflowError, OSError, ValueError):
        return "время вне поддерживаемого диапазона"


def build_market_dashboard_snapshot(
    products: Sequence[Product],
    history_path: str | Path,
    limit: int = 50,
) -> dict:
    """Return bounded market summaries from local snapshots without seller details or network access."""
    if not isinstance(products, (tuple, list)) or any(not isinstance(item, Product) for item in products):
        raise ValueError("каталог товаров для анализа рынка не подтверждён")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_MARKET_DASHBOARD_PRODUCTS:
        raise ValueError("лимит рыночной сводки вне допустимого диапазона")

    entries = загрузить_всю_историю_рынка(history_path)
    by_product: dict[str, list] = {}
    for entry in entries:
        by_product.setdefault(entry.snapshot.идентификатор_товара, []).append(entry)

    rows = []
    for product in products[:limit]:
        item = {
            "товар_id": _display_field(product.product_id, 128),
            "название": _display_field(product.name, 200),
            "цена_продажи": format(product.sale_price, "f"),
            "валюта_продажи": _display_field(product.currency, 12),
            "статус": "нет_сохранённого_снимка",
            "минимальная_цена": None,
            "валюта_рынка": None,
            "предложений": 0,
            "доступно": 0,
            "позиция_цены": "нет сохранённых предложений",
            "направление": "нет данных",
            "снимок_utc": None,
        }
        product_entries = by_product.get(product.product_id)
        if not product_entries:
            rows.append(item)
            continue

        try:
            history = ИсторияРынка(tuple(entry.snapshot for entry in product_entries))
        except ValueError:
            item["статус"] = "нужна_проверка_истории"
            item["позиция_цены"] = "история содержит противоречивые данные"
            rows.append(item)
            continue

        latest_record = product_entries[-1]
        latest = history.последний
        profile = ПрофильРынка(latest)
        market_currency = next(iter(latest.предложения)).валюта if latest.предложения else None
        minimum = profile.минимальная_цена
        item.update({
            "статус": "есть_снимок",
            "минимальная_цена": None if minimum is None else format(minimum, "f"),
            "валюта_рынка": None if market_currency is None else _display_field(market_currency, 12),
            "предложений": profile.количество_предложений,
            "доступно": profile.доступное_количество,
            "направление": (
                "недостаточно снимков" if history.изменение_за_период is None
                else history.изменение_за_период.направление_цены
            ),
        })
        if latest.предложения and market_currency == product.currency:
            item["позиция_цены"] = оценить_цену_продажи(latest, product.sale_price).позиция
        elif latest.предложения:
            item["позиция_цены"] = "валюты отличаются; сравнение недоступно"
        else:
            item["позиция_цены"] = "снимок не содержит предложений"
        try:
            item["снимок_utc"] = datetime.fromtimestamp(
                latest_record.timestamp, timezone.utc
            ).isoformat(timespec="seconds").replace("+00:00", "Z")
        except (OverflowError, OSError, ValueError):
            item["снимок_utc"] = None
        rows.append(item)

    return {
        "лимит": limit,
        "обрезано": len(products) > limit,
        "товары": rows,
    }


def build_market_preview(
    products: Sequence[object],
    history_path: str | Path,
    limit: int = 20,
    *,
    allowed_sources: Sequence[str] | None = None,
    excluded_sellers: Sequence[str] = (),
    minimum_rating: object | None = None,
) -> str:
    """Render saved market snapshots without performing a network scan."""
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("limit must be a positive integer")
    lines = ["📊 <b>Рынок (локальная история)</b>"]
    if allowed_sources is not None or excluded_sellers or minimum_rating is not None:
        lines.append("🔎 Применены только явно заданные фильтры предпросмотра.")
    footer = "ℹ️ Read-only: сетевой сканер, закупки и изменение цен не выполнялись."
    found = 0
    filters_applied = allowed_sources is not None or bool(excluded_sellers) or minimum_rating is not None
    for product in products[:limit]:
        product_id = getattr(product, "product_id", None)
        if not isinstance(product_id, str) or not product_id.strip():
            raise ValueError("product ID is invalid")
        records = загрузить_записи_истории(history_path, product_id)
        if records is None:
            continue
        history = ИсторияРынка(tuple(item.snapshot for item in records))
        snapshot_timestamp = records[-1].timestamp
        if filters_applied:
            filtered_records = tuple(
                (item.timestamp, filtered)
                for item in records
                if (filtered := отфильтровать_конкурентов(
                    item.snapshot,
                    разрешённые_источники=allowed_sources,
                    исключённые_продавцы=excluded_sellers,
                    минимальный_рейтинг=minimum_rating,
                )).предложения
            )
            if not filtered_records:
                found += 1
                line = (
                    f"• <b>{html.escape(_display_field(getattr(product, 'name', product_id), 200))}</b> "
                    f"[{html.escape(_display_field(product_id, 128))}]: все предложения исключены фильтрами"
                )
                if len("\n".join((*lines, line, footer))) <= _MARKET_PREVIEW_MAX_CHARS:
                    lines.append(line)
                continue
            snapshot_timestamp, _ = filtered_records[-1]
            history = ИсторияРынка(tuple(snapshot for _, snapshot in filtered_records))
        found += 1
        profile = ПрофильРынка(history.последний)
        minimum = "—" if profile.минимальная_цена is None else str(profile.минимальная_цена)
        average = "—" if profile.средняя_цена is None else str(profile.средняя_цена)
        currency = history.последний.предложения[0].валюта if history.последний.предложения else "—"
        change = history.изменение_за_период
        direction = "нет предыдущего снимка" if change is None else change.направление_цены
        line = (
            f"• <b>{html.escape(_display_field(getattr(product, 'name', product_id), 200))}</b> "
            f"[{html.escape(_display_field(product_id, 128))}]: снимок {html.escape(_format_snapshot_timestamp(snapshot_timestamp))}; "
            f"минимум {minimum} {html.escape(_display_field(currency, 12))}, "
            f"средняя {average}, предложений {profile.количество_предложений}, "
            f"доступно {profile.доступное_количество}, направление: {html.escape(direction)}"
        )
        found += 1
        if len("\n".join((*lines, line, footer))) > _MARKET_PREVIEW_MAX_CHARS:
            marker = "… история обрезана по ограничению размера сообщения."
            while len(lines) > 1 and len("\n".join((*lines, marker, footer))) > _MARKET_PREVIEW_MAX_CHARS:
                lines.pop()
            lines.append(marker)
            break
        lines.append(line)
    if not found:
        lines.append("Сохранённых снимков рынка для товаров каталога нет.")
    lines.append(footer)
    return "\n".join(lines)
