"""Локальный план распределения свободного склада между выбранными лотами."""
from collections import Counter, defaultdict

from product_model import Product
from services.sqlite_trading_read_model import ОстаткиТовараЯдра

_FIELDS = {
    "FunPay": ("funpay_lot_id", "funpay_sets_per_item", "funpay_units_per_item"),
    "Playerok": ("playerok_item_id", "playerok_sets_per_item", "playerok_units_per_item"),
}


def plan_listing_stock(rows, products, inventory, *, steam_sets=None, other_demand=None):
    """Вернуть рекомендации в порядке строк. Остатки и площадки не изменяются.

    Свободные единицы распределяются равными раундами продаж между выбранными
    площадками, с учётом размера набора и запрошенного максимума каждой строки.
    """
    if (not isinstance(rows, (list, tuple)) or len(rows) > 100
            or not isinstance(products, (list, tuple))
            or not isinstance(inventory, (list, tuple))
            or any(not isinstance(p, Product) for p in products)
            or any(not isinstance(s, ОстаткиТовараЯдра) for s in inventory)):
        raise ValueError("Некорректные данные плана остатков")
    catalog = {p.product_id: p for p in products}
    stocks = {s.товар_id: s.доступно for s in inventory}
    if len(catalog) != len(products) or len(stocks) != len(inventory):
        raise ValueError("Повторные идентификаторы товара или склада")
    if steam_sets is not None and (not isinstance(steam_sets, dict) or any(
        not isinstance(pid, str) or not isinstance(counts, tuple) or not counts
        or len(counts) > 32 or any(type(n) is not int or n < 0 for n in counts)
        for pid, counts in steam_sets.items()
    )):
        raise ValueError("Некорректные полные Steam-наборы")
    if other_demand is not None and (not isinstance(other_demand, dict) or any(
        not isinstance(pid, str) or (n is not None and (type(n) is not int or n < 0))
        for pid, n in other_demand.items()
    )):
        raise ValueError("Некорректная потребность остальных лотов")
    bindings = Counter((platform, getattr(p, fields[0]))
                       for p in products for platform, fields in _FIELDS.items()
                       if getattr(p, fields[0]))
    selected = Counter()
    for row in rows:
        if (not isinstance(row, dict) or row.get("platform") not in _FIELDS
                or not isinstance(row.get("product_id"), str)
                or type(row.get("lots")) is not int or not 1 <= row["lots"] <= 100000):
            raise ValueError("Некорректная строка плана остатков")
        selected[(row["product_id"], row["platform"])] += 1
    results, groups, pools = [], defaultdict(list), {}
    for row in rows:
        pid, platform = row["product_id"], row["platform"]
        product = catalog.get(pid)
        result = {"state": "нет подтверждённой привязки", "available": stocks.get(pid),
                  "units_per_lot": None, "lots": None}
        results.append(result)
        if selected[(pid, platform)] != 1:
            result["state"] = "повтор товара на площадке"
            continue
        if product is None or product.catalog_active is not True:
            result["state"] = "активность товара не подтверждена"
            continue
        binding_field, sets_field, units_field = _FIELDS[platform]
        binding = getattr(product, binding_field)
        if not binding or bindings[(platform, binding)] != 1 or row.get("binding") != binding:
            continue
        if getattr(product, sets_field) is not None:
            if steam_sets is None or pid not in steam_sets:
                result["state"] = "нужна отдельная проверка полных Steam-наборов"
                continue
            units = getattr(product, sets_field)
            pool = steam_sets[pid]
            result.update(available=sum(pool), unit="наборов")
        else:
            units = getattr(product, units_field)
            pool = (stocks[pid],) if pid in stocks else None
            result["unit"] = "единиц"
        if type(units) is not int or not 1 <= units <= 100000:
            result["state"] = "размер продажи не подтверждён"
            continue
        result["units_per_lot"] = units
        if pool is None:
            result["state"] = "свободный остаток не подтверждён"
            continue
        pools.setdefault(pid, set()).add(pool)
        result["state"] = "рассчитано"
        result["lots"] = 0
        groups[pid].append((result, row["lots"], units))
    for pid, group in groups.items():
        # При неизвестной строке того же товара не распределяем его остаток.
        if len(pools[pid]) != 1 or len({r["unit"] for r, _, _ in group}) != 1 or any(row["product_id"] == pid and result["state"] != "рассчитано"
               for row, result in zip(rows, results)):
            for result, _, _ in group:
                result.update(state="другая строка товара не подтверждена", lots=None)
            continue
        pool = next(iter(pools[pid]))
        if other_demand is not None:
            outside = other_demand.get(pid)
            for result, _, _ in group:
                result["other_units"] = outside
            if outside is None or (outside and len(group) != 1):
                for result, _, _ in group:
                    result.update(state="остальные лоты не подтверждены", lots=None)
                continue
            if outside:
                size = group[0][2]
                if group[0][0]["unit"] == "наборов":
                    # При неизвестном выборе владельца учитываем худшую потерю
                    # целых продаж из-за распределения остатков между аккаунтами.
                    capacity = sum(n // size for n in pool)
                    if outside > sum(pool):
                        capacity = 0
                    elif len(pool) == 1:
                        capacity = (pool[0] - outside) // size
                    else:
                        loss = min(outside, (outside + size - 1) // size + max(0, sum(n > 0 for n in pool) - 1))
                        capacity = max(0, capacity - loss)
                    pool = (capacity * size,)
                else:
                    pool = (max(0, pool[0] - outside),)
        # Один заказ должен помещаться в остаток одного Steam-аккаунта.
        for remaining in pool:
            active = sorted(group, key=lambda entry: entry[0]["lots"])
            while active:
                active = [(r, cap, unit) for r, cap, unit in active
                          if r["lots"] < cap and unit <= remaining]
                if not active:
                    break
                rounds = min(min(cap - r["lots"] for r, cap, _ in active),
                             remaining // sum(unit for _, _, unit in active))
                if rounds:
                    for result, _, unit in active:
                        result["lots"] += rounds
                        remaining -= rounds * unit
                else:
                    for result, cap, unit in active:
                        if result["lots"] < cap and unit <= remaining:
                            result["lots"] += 1
                            remaining -= unit
    return results
