"""Учёт остальных привязанных лотов по полным локальным снимкам."""
from collections import Counter
from datetime import datetime, timedelta, timezone

from listing_snapshots import ListingSnapshot, _MAX_AGE
from services.listing_stock_sync import _FIELDS


def read_other_listing_demand(rows, products, snapshots, *, observations=None, now=None):
    """Вернуть потребность вне пакета или None для неподтверждённого товара.

    Считаются все привязанные объявления, включая неактивные. Полнота и
    происхождение локального снимка требуют отдельного подтверждения оператором.
    """
    now = datetime.now(timezone.utc) if now is None else now
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError("Не подтверждено время проверки лотов")
    catalog = {p.product_id: p for p in products}
    bindings = Counter((platform, getattr(p, fields[0]))
                       for p in products for platform, fields in _FIELDS.items()
                       if getattr(p, fields[0]))
    selected = {(r["product_id"], r["platform"]) for r in rows
                if r.get("platform") in _FIELDS and r.get("product_id") in catalog
                and r.get("binding") == getattr(catalog[r["product_id"]], _FIELDS[r["platform"]][0])}
    by_platform = {}
    for snapshot in snapshots or ():
        if (not isinstance(snapshot, ListingSnapshot) or snapshot.platform not in _FIELDS
                or not isinstance(snapshot.captured_at, datetime) or snapshot.captured_at.utcoffset() is None):
            raise ValueError("Некорректный снимок лотов")
        if snapshot.platform in by_platform:
            raise ValueError("Повторная площадка снимка")
        by_platform[snapshot.platform] = snapshot
    result = {}
    for pid in dict.fromkeys(r["product_id"] for r in rows):
        product = catalog.get(pid)
        if product is None:
            result[pid] = None
            continue
        kinds = {"steam" if getattr(product, _FIELDS[p][1]) is not None else "units"
                 for product_id, p in selected if product_id == pid}
        total, valid = 0, len(kinds) == 1
        for platform, (binding_field, sets_field, units_field) in _FIELDS.items():
            binding = getattr(product, binding_field)
            if not binding or (pid, platform) in selected:
                continue
            snapshot = by_platform.get(platform)
            observed = (observations or {}).get((platform, binding))
            if observed is not None and (
                not isinstance(observed, ListingSnapshot) or observed.platform != platform or observed.complete
                or not isinstance(observed.captured_at, datetime) or observed.captured_at.utcoffset() is None
                or not isinstance(observed.listings, tuple) or len(observed.listings) > 1
                or (observed.listings and (not isinstance(observed.listings[0], dict)
                                          or observed.listings[0].get("id") != binding))
            ):
                valid = False
                break
            if observed is not None and (snapshot is None or observed.captured_at >= snapshot.captured_at):
                snapshot = observed
                if not snapshot.listings:
                    valid = False
                    break
            elif snapshot is None or snapshot.complete is not True:
                valid = False
                break
            if (bindings[(platform, binding)] != 1
                    or not isinstance(snapshot.captured_at, datetime) or snapshot.captured_at.utcoffset() is None
                    or not timedelta(0) <= now - snapshot.captured_at <= _MAX_AGE
                    or not isinstance(snapshot.listings, tuple) or len(snapshot.listings) > 10000):
                valid = False
                break
            if any(not isinstance(item, dict) or not isinstance(item.get("id"), str)
                   or not item["id"].strip() for item in snapshot.listings):
                valid = False
                break
            ids = [item["id"] for item in snapshot.listings]
            if len(set(ids)) != len(ids):
                valid = False
                break
            matches = [item for item in snapshot.listings if item["id"] == binding]
            if not matches:
                continue
            quantity = matches[0].get("quantity")
            size = getattr(product, sets_field)
            kind = "steam" if size is not None else "units"
            size = size if size is not None else getattr(product, units_field)
            if (type(quantity) is not int or not 0 <= quantity <= 999999999
                    or type(size) is not int or not 1 <= size <= 100000
                    or (quantity and kind not in kinds)):
                valid = False
                break
            total += quantity * size
        result[pid] = total if valid else None
    return result
