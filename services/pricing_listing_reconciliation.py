"""Сверка пробных цен с сохранёнными снимками лотов без сетевых операций."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, localcontext
import re

from decimal_limits import is_within_monetary_range
from listing_snapshots import ListingSnapshot
from log_redaction import redact_text
from product_model import Product

_MAX_AGE = timedelta(hours=24)
_PLATFORMS = {"FunPay": "funpay_lot_id", "Playerok": "playerok_item_id"}


def _aware(value):
    return isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None


def _display(value, limit):
    text = redact_text(value).strip()
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _amount(value):
    if (type(value) not in (str, Decimal) or
            (type(value) is str and (len(value) > 128 or not re.fullmatch(r"[0-9]+(?:[.][0-9]+)?", value)))):
        raise ValueError("Цена не подтверждена")
    try:
        amount = Decimal(value)
    except (InvalidOperation, ValueError):
        raise ValueError("Цена не подтверждена") from None
    if not is_within_monetary_range(amount) or amount < 0:
        raise ValueError("Цена не подтверждена")
    rendered = format(amount, "f")
    if len(rendered) > 128 or not is_within_monetary_range(Decimal(rendered)):
        raise ValueError("Цена не подтверждена")
    return amount


def _evidence(snapshot, platform, identity, *, observation=False):
    """Вернуть время и цену точного ID либо отрицательное наблюдение."""
    if (not isinstance(snapshot, ListingSnapshot) or snapshot.platform != platform
            or not _aware(snapshot.captured_at) or type(snapshot.complete) is not bool
            or not isinstance(snapshot.listings, tuple) or len(snapshot.listings) > 10000
            or (observation and (snapshot.complete or len(snapshot.listings) > 1))):
        raise ValueError("Некорректный снимок")
    if any(not isinstance(item, dict) or type(item.get("id")) is not str for item in snapshot.listings):
        raise ValueError("Некорректный ID снимка")
    matches = [item for item in snapshot.listings if item["id"] == identity]
    if observation and len(matches) != len(snapshot.listings):
        raise ValueError("Наблюдение относится к другому лоту")
    if len(matches) > 1:
        return snapshot.captured_at, "ambiguous", None, None
    if not matches:
        return snapshot.captured_at, "missing", None, None
    item = matches[0]
    try:
        price = _amount(item.get("price"))
        currency = item.get("currency")
        if type(currency) is not str or not re.fullmatch(r"[A-Z]{3}", currency, re.ASCII):
            raise ValueError()
    except ValueError:
        return snapshot.captured_at, "missing", None, None
    return snapshot.captured_at, "confirmed", price, currency


def _result(status, identity=None, captured=None, price=None, delta=None):
    return {"статус": status, "лот_id": identity,
            "снимок_utc": captured.astimezone(timezone.utc).isoformat() if captured else None,
            "цена_лота": format(price, "f") if price is not None else None,
            "разница": format(delta, "f") if delta is not None else None}


def reconcile_pricing_listings(preview, products, snapshots=None, *, observations=None, now=None):
    """Дополнить проверенный preview полем «сверка_лота» в каждой строке.

    products — текущий каталог Product, snapshots — локальные ListingSnapshot,
    observations — отображение (площадка, ID) из load_listing_observations.
    Более новое отрицательное наблюдение отменяет старую цену. Разница равна
    предложению минус цене лота. При неподтверждённой цене разница отсутствует.
    """
    now = datetime.now(timezone.utc) if now is None else now
    if not _aware(now):
        raise ValueError("Требуется время с часовым поясом")
    if (not isinstance(preview, dict) or not isinstance(preview.get("строки"), list)
            or not isinstance(products, (tuple, list)) or any(not isinstance(p, Product) for p in products)):
        raise ValueError("Некорректный расчёт или каталог")
    if snapshots is not None and not isinstance(snapshots, (tuple, list)):
        raise ValueError("Некорректный список снимков")
    if observations is not None and not isinstance(observations, dict):
        raise ValueError("Некорректные наблюдения")
    catalog = {p.product_id: p for p in products}
    if len(catalog) != len(products):
        raise ValueError("Повторные ID товаров")
    bindings = Counter((platform, getattr(product, field))
                       for product in products for platform, field in _PLATFORMS.items()
                       if getattr(product, field) is not None)
    by_platform = {}
    for snapshot in snapshots or ():
        if (not isinstance(snapshot, ListingSnapshot) or snapshot.platform not in _PLATFORMS
                or snapshot.platform in by_platform):
            raise ValueError("Повторная или неизвестная площадка снимка")
        by_platform[snapshot.platform] = snapshot

    def check(row):
        platform = row.get("площадка")
        product = catalog.get(row.get("товар_id"))
        if platform not in _PLATFORMS or product is None:
            return _result("catalog_changed")
        try:
            if (row.get("валюта") != product.currency or _amount(row.get("базовая_цена")) != product.sale_price
                    or row.get("название") != _display(product.name, 200)):
                return _result("catalog_changed")
        except ValueError:
            return _result("catalog_changed")
        identity = getattr(product, _PLATFORMS[platform])
        if identity is None:
            return _result("unbound")
        if bindings[(platform, identity)] != 1:
            return _result("ambiguous", identity)
        sources = []
        if platform in by_platform:
            sources.append((by_platform[platform], False))
        if (platform, identity) in (observations or {}):
            sources.append((observations[(platform, identity)], True))
        if not sources:
            return _result("missing", identity)
        try:
            evidence = [_evidence(snapshot, platform, identity, observation=observed)
                        for snapshot, observed in sources]
        except (ValueError, TypeError, OverflowError):
            return _result("invalid", identity)
        captured = max(item[0] for item in evidence)
        if captured > now:
            return _result("future", identity, captured)
        if now - captured > _MAX_AGE:
            return _result("stale", identity, captured)
        latest = [item[1:] for item in evidence if item[0] == captured]
        if len(set(latest)) != 1:
            return _result("ambiguous", identity, captured)
        status, price, currency = latest[0]
        if status != "confirmed":
            return _result(status, identity, captured)
        if currency != product.currency:
            return _result("currency_mismatch", identity, captured)
        delta = None
        if row.get("статус") == "dry_run":
            try:
                proposed = _amount(row.get("предложенная_цена"))
                with localcontext() as context:
                    context.prec = 2100
                    delta = proposed - price
                if not is_within_monetary_range(delta) or len(format(delta, "f")) > 128:
                    return _result("invalid", identity, captured)
            except ValueError:
                return _result("invalid", identity, captured)
        return _result("confirmed", identity, captured, price, delta)

    rows = []
    for row in preview["строки"]:
        if not isinstance(row, dict):
            raise ValueError("Некорректная строка расчёта")
        rows.append({**row, "сверка_лота": check(row)})
    return {**preview, "строки": rows}
