"""Пакетная подготовка предварительных лотов без публикации."""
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
    plan = {"snapshots": snapshots, "dry_run": True}
    return {**plan, "revision": draft_revision(plan)}


def save_batch(store, entries, rules, options, expected):
    plan = preview_batch(store, entries, rules, options)
    if not isinstance(expected, str) or plan["revision"] != expected:
        raise StagingConflict("Пакет изменился. Повторите предпросмотр")
    return {"entries": store.listing_journal.save_many(plan["snapshots"])}
