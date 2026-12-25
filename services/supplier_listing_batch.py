"""Пакетная подготовка предварительных лотов без публикации."""
from collections import defaultdict

from listing_preview import _normalized
from services.supplier_catalog_staging import StagingConflict
from services.supplier_listing_drafts import draft_revision


def preview_batch(store, entries, rules, options):
    if not isinstance(entries, list) or not 1 <= len(entries) <= 50:
        raise ValueError("Выберите от 1 до 50 товаров")
    if not isinstance(options, dict) or set(options) != {"platforms", "units_per_lot", "lots", "language"}:
        raise ValueError("Некорректные параметры пакета")
    if any(not isinstance(e, dict) or set(e) != {"product_id", "revision"}
           or not isinstance(e["product_id"], str) or not isinstance(e["revision"], str) for e in entries):
        raise ValueError("Некорректный товар в пакете")
    if len({e["product_id"] for e in entries}) != len(entries):
        raise ValueError("Повторный товар в пакете")
    snapshots = []
    for entry in entries:
        result = store.listing_preview(entry["product_id"], entry["revision"], rules, options)
        result.pop("revision")
        snapshots.append(result)
    # Отдельные предпросмотры не видят названия других товаров пакета.
    titles = defaultdict(list)
    for snapshot in snapshots:
        for row in snapshot["rows"]:
            if row["title"]:
                titles[(row["platform"], _normalized(row["title"]))].append(
                    (snapshot["product_id"], row["title"]))
    conflicts = []
    for (platform, _), matches in sorted(titles.items()):
        product_ids = sorted({identity for identity, _ in matches})
        if len(product_ids) > 1:
            conflicts.append({"platform": platform, "title": min(title for _, title in matches),
                              "product_ids": product_ids})
    plan = {"snapshots": snapshots, "conflicts": conflicts, "dry_run": True}
    return {**plan, "revision": draft_revision(plan)}


def save_batch(store, entries, rules, options, expected):
    plan = preview_batch(store, entries, rules, options)
    if not isinstance(expected, str) or plan["revision"] != expected:
        raise StagingConflict("Пакет изменился. Повторите предпросмотр")
    if plan["conflicts"]:
        raise StagingConflict("Названия лотов повторяются на одной площадке. Измените шаблоны и повторите предпросмотр")
    return {"entries": store.listing_journal.save_many(plan["snapshots"])}
