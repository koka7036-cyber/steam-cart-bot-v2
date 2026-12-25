"""Проверка совпадений названий между товарами пакета."""
import pytest

from services.supplier_catalog_staging import StagingConflict
from services.supplier_listing_batch import preview_batch, save_batch


class Store:
    def __init__(self):
        self.saved = []
        self.listing_journal = self

    def listing_preview(self, product_id, revision, rules, options):
        titles = {"a": "Ａ  Ключ", "b": "a ключ", "c": "Другой"}
        rows = [{"platform": platform, "title": titles[product_id], "ready": False,
                 "binding": None, "product_id": product_id}
                for platform in options["platforms"]]
        return {"product_id": product_id, "product_revision": revision, "options": options,
                "rows": rows, "dry_run": True, "notice": "Тест", "revision": "test"}

    def save_many(self, snapshots):
        self.saved.extend(snapshots)
        return snapshots


def entries(*ids):
    return [{"product_id": identity, "revision": "1"} for identity in ids]


def options(*platforms):
    return {"platforms": list(platforms), "units_per_lot": 1, "lots": 1, "language": "ru"}


def test_normalized_titles_block_save_without_writing():
    store = Store()
    plan = preview_batch(store, entries("b", "a", "c"), [], options("FunPay", "Playerok"))
    assert [(c["platform"], c["product_ids"]) for c in plan["conflicts"]] == [
        ("FunPay", ["a", "b"]), ("Playerok", ["a", "b"])]
    with pytest.raises(StagingConflict, match="Названия лотов повторяются"):
        save_batch(store, entries("b", "a", "c"), [], options("FunPay", "Playerok"), plan["revision"])
    assert store.saved == []


def test_unique_titles_can_be_saved():
    store = Store()
    plan = preview_batch(store, entries("a", "c"), [], options("FunPay"))
    assert plan["conflicts"] == []
    assert len(save_batch(store, entries("a", "c"), [], options("FunPay"), plan["revision"])["entries"]) == 2
