"""Пробное сравнение по явно сопоставленным товарам каталогов."""
from __future__ import annotations

import re

from supplier_model import ТоварПоставщика
from supplier_preview import supplier_comparison_report


def catalog_supplier_report(candidates, read_catalog, quantity=None):
    """Читает каждый настроенный каталог один раз. Ничего не сохраняет."""
    if not isinstance(candidates, (tuple, list)) or len(candidates) > 100:
        raise ValueError("Некорректный список кандидатов")
    snapshots = {}
    identities = set()
    groups = {}
    for candidate in candidates:
        if not isinstance(candidate, dict):
            raise ValueError("Некорректный кандидат")
        source, external_id = candidate.get("catalog_source"), candidate.get("external_id")
        if (not isinstance(source, str) or not source.strip() or len(source) > 128
                or not isinstance(external_id, str) or not external_id.strip() or len(external_id) > 128):
            raise ValueError("Нужно явно указать источник и ID товара")
        source, external_id = source.strip(), external_id.strip()
        product_id = candidate.get("product_id", "")
        if (not isinstance(product_id, str) or len(product_id) > 100
                or product_id and not re.fullmatch(r"[\w.-]+", product_id)):
            raise ValueError("Некорректный ID сравниваемого товара")
        identity = (source, external_id)
        if identity in identities:
            raise ValueError("Повторное сопоставление товара")
        identities.add(identity)
        if source not in snapshots:
            if len(snapshots) >= 10:
                raise ValueError("Слишком много каталогов")
            items = tuple(read_catalog(source))
            index = {}
            for item in items:
                if not isinstance(item, ТоварПоставщика) or item.поставщик != source or item.идентификатор_товара in index:
                    raise ValueError("Некорректный каталог поставщика")
                index[item.идентификатор_товара] = item
            snapshots[source] = index
        item = snapshots[source].get(external_id)
        if item is None:
            raise ValueError("Товар не найден в каталоге поставщика")
        row = dict(candidate, supplier=source, price=str(item.цена_единицы), currency=item.валюта,
                   available=item.доступно, availability_confirmed=item.доступно is not None,
                   wholesale_tiers=[dict(min_quantity=tier.минимальное_количество,
                       unit_price=str(tier.цена_единицы), currency=tier.валюта,
                       unit_price_kopeks=tier.цена_в_копейках) for tier in item.оптовые_цены])
        groups.setdefault(product_id, []).append(row)
    if not any(groups):
        return supplier_comparison_report(groups.get("", []), quantity)
    reports = [{"product_id": product_id, "отчёт": supplier_comparison_report(rows, quantity)}
               for product_id, rows in groups.items()]
    # Сохраняем прежний формат одиночного отчёта для существующих клиентов.
    return dict(reports[0]["отчёт"], группы=reports) if len(reports) == 1 else {"группы": reports}
