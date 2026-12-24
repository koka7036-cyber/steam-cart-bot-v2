from dataclasses import replace
from decimal import Decimal
import threading

import pytest

from product_catalog import load_catalog
from services.supplier_catalog_staging import (
    ConfiguredSupplierCatalogs, DemoSupplierCatalogStaging,
    SupplierCatalogStaging, StagingConflict, prepare_supplier_product,
)
from supplier_model import ТоварПоставщика


@pytest.fixture
def setup_store(tmp_path):
    (tmp_path / "listing_snapshots.py").touch()
    items = [ТоварПоставщика("Поставщик", "external-1", "Подписка", Decimal("70"), "RUB", 9)]
    local = []
    calls = []

    def read(source):
        calls.append(source)
        assert source == "Поставщик"
        return tuple(items)

    store = SupplierCatalogStaging(tmp_path, read, lambda: tuple(local), lambda: ["Поставщик"])
    return store, items, local, calls


def mapping(**changes):
    return {"product_id": "local-1", "category": "Подписки", "sale_price": "100",
            "currency": "RUB", "delivery_method": "manual", "risk_level": "low", **changes}


def test_staged_listing_preview_is_read_only_and_requires_current_revision(setup_store):
    from services.listing_rules import DemoListingRuleStore, MissingListingRules

    store, _, local, calls = setup_store
    preview = store.preview("Поставщик", "external-1", mapping())
    store.save("Поставщик", "external-1", mapping(), preview["revision"])
    record = store.records()[0]
    rules = DemoListingRuleStore([{
        "source_category": "Подписки", "platform": "FunPay", "category": "Подписки площадки",
        "templates": {"ru": {"title": "{name}", "description": "Выдача: {delivery}"},
                      "en": {"title": "{name}", "description": "Delivery: {delivery}"}}
    }]).list()
    options = {"platforms": ["FunPay"], "units_per_lot": 1, "lots": 1, "language": "ru"}
    before_calls = len(calls)
    result = store.listing_preview("local-1", record["revision"], rules, options)
    assert result["dry_run"] and result["rows"][0]["title"] == "Подписка"
    assert not result["rows"][0]["ready"] and "остаток" in result["rows"][0]["issues"][0]
    assert store.records() == [record] and local == [] and len(calls) == before_calls
    assert store.listing_journal.list("local-1") == []
    saved = store.save_listing_preview("local-1", record["revision"], rules, options, result["revision"])
    assert saved["created"] and store.listing_journal.list("local-1")[0]["snapshot"]["rows"] == result["rows"]
    assert not store.save_listing_preview("local-1", record["revision"], rules, options, result["revision"])["created"]
    with pytest.raises(StagingConflict):
        store.save_listing_preview("local-1", record["revision"], rules, {**options, "lots": 2}, result["revision"])
    assert len(calls) == before_calls and local == []
    both_rules = rules + [{"rule": {**rules[0]["rule"], "platform": "Playerok"}}]
    priced_options = {**options, "platforms": ["FunPay", "Playerok"], "prices": {"FunPay": "115", "Playerok": "125"}}
    priced = store.listing_preview("local-1", record["revision"], both_rules, priced_options)
    assert [row["price"] for row in priced["rows"]] == ["115", "125"]
    assert store.list()[0]["sale_price"] == "100"
    with pytest.raises(ValueError):
        store.listing_preview("local-1", record["revision"], rules, {**options, "prices": {"Playerok": "125"}})
    with pytest.raises(MissingListingRules):
        store.listing_preview("local-1", record["revision"], rules, {**options, "platforms": ["Playerok"]})
    with pytest.raises(StagingConflict):
        store.listing_preview("local-1", "0" * 64, rules, options)
    store.change("local-1", "archive", None, record["revision"])
    with pytest.raises(StagingConflict):
        store.listing_preview("local-1", record["revision"], rules, options)


def test_supplier_listing_journal_rejects_tampering_and_keeps_demo_in_memory(setup_store):
    import sqlite3
    from services.supplier_listing_drafts import SupplierListingDraftJournal, draft_revision

    store, _, _, _ = setup_store
    snapshot = {"product_id": "p", "product_revision": "a" * 64, "options": {}, "dry_run": True,
                "notice": "Тест", "rows": [{"product_id": "p", "ready": False, "binding": None}]}
    journal = SupplierListingDraftJournal(store.project)
    journal.save(snapshot, draft_revision(snapshot))
    path = store.project / "var" / "supplier-listing-drafts.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("UPDATE drafts SET payload='{}'")
    with pytest.raises(ValueError):
        journal.list("p")
    memory = SupplierListingDraftJournal(None)
    memory.save(snapshot, draft_revision(snapshot))
    assert len(memory.list("p")) == 1
    with pytest.raises(ValueError):
        memory.save({**snapshot, "rows": [{"product_id": "p", "ready": True, "binding": None}]}, "a" * 64)


def test_preview_save_export_isolated(setup_store):
    store, items, local, calls = setup_store
    assert store.sources() == ["Поставщик"] and store.list() == [] and calls == []
    assert not (store.project / "var").exists()
    assert store.catalog("Поставщик")[0]["available"] == 9
    preview = store.preview("Поставщик", "external-1", mapping())
    assert preview["product"]["quantity"] == 0
    assert "catalog_active" not in preview["product"]
    assert not (store.project / "var").exists()
    store.save("Поставщик", "external-1", mapping(), preview["revision"])
    assert store.list() == [preview["product"]]
    with pytest.raises(StagingConflict):
        store.save("Поставщик", "external-1", mapping(), preview["revision"])
    exported = store.export()
    products = load_catalog(store.project / exported["path"])
    assert products[0].quantity == 0 and products[0].purchase_price == Decimal("70")
    assert store.export() == exported
    assert not (store.project / "products.json").exists() and local == []


def test_changed_supplier_and_local_catalog_block_save(setup_store):
    store, items, local, _ = setup_store
    preview = store.preview("Поставщик", "external-1", mapping())
    items[0] = replace(items[0], цена_единицы=Decimal("71"))
    with pytest.raises(StagingConflict):
        store.save("Поставщик", "external-1", mapping(), preview["revision"])
    preview = store.preview("Поставщик", "external-1", mapping())
    from product_model import Product
    local.append(Product(**preview["product"]))
    with pytest.raises(StagingConflict):
        store.save("Поставщик", "external-1", mapping(), preview["revision"])
    assert store.list() == []


def test_changed_supplier_description_invalidates_preview(setup_store):
    store, items, _, _ = setup_store
    items[0] = replace(items[0], категория_id="3", категория_название="Подписки", описание="Первое описание")
    assert store.catalog("Поставщик")[0]["description"] == "Первое описание"
    preview = store.preview("Поставщик", "external-1", mapping())
    assert preview["supplier_metadata"]["category_id"] == "3"
    items[0] = replace(items[0], описание="Новое описание")
    with pytest.raises(StagingConflict):
        store.save("Поставщик", "external-1", mapping(), preview["revision"])
    assert store.list() == []


def test_supplier_metadata_survives_save_edit_and_export(setup_store):
    import json
    store, items, _, _ = setup_store
    items[0] = replace(items[0], категория_id="3", категория_название="Подписки", описание="Описание\nСтрока")
    preview = store.preview("Поставщик", "external-1", mapping())
    store.save("Поставщик", "external-1", mapping(), preview["revision"])
    record = store.records()[0]
    metadata = record["supplier_metadata"]
    assert metadata == preview["supplier_metadata"]
    updated = store.change("local-1", "edit", {
        "category": "Категория", "sale_price": "120", "delivery_method": "manual", "risk_level": "low"
    }, record["revision"])
    assert updated["supplier_metadata"] == metadata
    assert store.history("local-1")[0]["supplier_metadata"] == metadata
    snapshot = store.export()
    data = json.loads((store.project / snapshot["metadata_path"]).read_text(encoding="utf-8"))
    assert data == {"version": 1, "products": {"local-1": metadata}}


@pytest.mark.parametrize("changes", [
    {"currency": "USD"}, {"sale_price": "NaN"}, {"sale_price": "0"},
    {"product_id": "bad\x00id"}, {"category": ""}, {"quantity": 10},
])
def test_invalid_mapping(setup_store, changes):
    _, items, _, _ = setup_store
    with pytest.raises(ValueError):
        prepare_supplier_product(items[0], mapping(**changes))


def test_concurrent_save_has_one_winner(setup_store):
    store, _, _, _ = setup_store
    preview = store.preview("Поставщик", "external-1", mapping())
    results = []

    def save():
        try:
            store.save("Поставщик", "external-1", mapping(), preview["revision"])
            results.append("saved")
        except StagingConflict:
            results.append("conflict")

    workers = [threading.Thread(target=save) for _ in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=10)
        assert not worker.is_alive()
    assert sorted(results) == ["conflict", "saved"]


def test_demo_is_memory_only(setup_store):
    _, items, _, _ = setup_store
    demo = DemoSupplierCatalogStaging(items)
    preview = demo.preview("Поставщик", "external-1", mapping())
    demo.save("Поставщик", "external-1", mapping(), preview["revision"])
    assert demo.export()["path"] == "Демо, снимок в памяти"
    assert not (setup_store[0].project / "var").exists()
    assert DemoSupplierCatalogStaging(items).list() == []


def test_configured_reader_uses_selected_read_only_adapter(monkeypatch, setup_store):
    from types import SimpleNamespace
    import supplier_http
    from supplier_model import РезультатКаталога, СостояниеКаталога

    _, items, _, _ = setup_store
    settings = SimpleNamespace(имя="Поставщик", adapter_type="littlefox")
    calls = []

    class Adapter:
        def __init__(self, config):
            assert config is settings

        def каталог_результат(self):
            calls.append("read")
            return РезультатКаталога(СостояниеКаталога.УСПЕХ, tuple(items))

    monkeypatch.setenv("SUPPLIER_PROVIDERS_JSON", "configured")
    monkeypatch.setattr(supplier_http, "настройки_поставщиков_из_окружения", lambda: (settings,))
    monkeypatch.setattr(supplier_http, "LittleFoxПоставщикТолькоЧтение", Adapter)
    reader = ConfiguredSupplierCatalogs()
    assert reader.names() == ["Поставщик"] and not calls
    assert reader.read("Поставщик") == tuple(items) and calls == ["read"]
    with pytest.raises(ValueError):
        reader.read("Другой")


def test_staging_api_requires_token_and_rejects_unknown_actions():
    import json
    import urllib.error
    import urllib.request
    import dashboard_demo

    server = dashboard_demo.создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/suppliers/staging"

    def request(body, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=3) as response:
            return json.load(response)

    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            request({"action": "status"})
        assert error.value.code == 401
        assert request({"action": "status"}, dashboard_demo._ДЕМО_ТОКЕН)["products"] == []
        with pytest.raises(urllib.error.HTTPError) as error:
            request({"action": "purchase"}, dashboard_demo._ДЕМО_ТОКЕН)
        assert error.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def batch_entries():
    return [{"external_id": "external-1", "mapping": mapping()},
            {"external_id": "external-2", "mapping": mapping(product_id="local-2")}]


def test_batch_reads_once_and_saves_atomically(setup_store):
    store, items, _, calls = setup_store
    items.append(replace(items[0], идентификатор_товара="external-2", название="Ключ"))
    preview = store.preview_batch("Поставщик", batch_entries())
    assert len(calls) == 1 and len(preview["items"]) == 2
    store.save_batch("Поставщик", batch_entries(), preview["revision"])
    assert len(calls) == 2
    assert {p["product_id"] for p in store.list()} == {"local-1", "local-2"}
    assert all(p["quantity"] == 0 for p in store.list())
    with pytest.raises(StagingConflict):
        store.save_batch("Поставщик", batch_entries(), preview["revision"])
    assert len(store.list()) == 2


def test_batch_conflict_rolls_back_every_insert(setup_store):
    store, items, _, _ = setup_store
    items.append(replace(items[0], идентификатор_товара="external-2"))
    preview = store.preview_batch("Поставщик", batch_entries())
    second = store.preview("Поставщик", "external-2", mapping(product_id="local-2"))
    store.save("Поставщик", "external-2", mapping(product_id="local-2"), second["revision"])
    with pytest.raises(StagingConflict):
        store.save_batch("Поставщик", batch_entries(), preview["revision"])
    assert [p["product_id"] for p in store.list()] == ["local-2"]


def test_batch_rejects_changed_supplier_and_duplicate_ids(setup_store):
    store, items, _, _ = setup_store
    items.append(replace(items[0], идентификатор_товара="external-2"))
    preview = store.preview_batch("Поставщик", batch_entries())
    items[1] = replace(items[1], цена_единицы=Decimal("99"))
    with pytest.raises(StagingConflict):
        store.save_batch("Поставщик", batch_entries(), preview["revision"])
    assert store.list() == []
    duplicate = batch_entries()
    duplicate[1]["mapping"] = mapping()
    with pytest.raises(ValueError):
        store.preview_batch("Поставщик", duplicate)
    with pytest.raises(ValueError):
        store.preview_batch("Поставщик", [batch_entries()[0]] * 2)


def test_demo_batch_is_isolated(setup_store):
    _, items, _, _ = setup_store
    items.append(replace(items[0], идентификатор_товара="external-2"))
    demo = DemoSupplierCatalogStaging(items)
    preview = demo.preview_batch("Поставщик", batch_entries())
    demo.save_batch("Поставщик", batch_entries(), preview["revision"])
    assert len(demo.list()) == 2
    assert DemoSupplierCatalogStaging(items).list() == []
    assert not (setup_store[0].project / "var").exists()


@pytest.mark.parametrize("demo", [False, True])
def test_staged_edit_archive_restore_and_history(setup_store, demo):
    store, items, _, _ = setup_store
    if demo:
        store = DemoSupplierCatalogStaging(items)
    preview = store.preview("Поставщик", "external-1", mapping())
    store.save("Поставщик", "external-1", mapping(), preview["revision"])
    original = store.records()[0]
    changes = {"category": "Новая категория", "sale_price": "120",
               "delivery_method": "manual", "risk_level": "low"}
    edited = store.change("local-1", "edit", changes, original["revision"])
    assert edited["product"]["sale_price"] == "120"
    assert edited["product"]["purchase_price"] == "70" and edited["product"]["quantity"] == 0
    with pytest.raises(StagingConflict):
        store.change("local-1", "archive", None, original["revision"])
    archived = store.change("local-1", "archive", None, edited["revision"])
    assert store.list() == [] and store.records()[0]["archived"]
    with pytest.raises(StagingConflict):
        store.preview("Поставщик", "external-1", mapping())
    restored = store.change("local-1", "restore", None, archived["revision"])
    assert store.list() == [restored["product"]]
    assert [event["operation"] for event in store.history("local-1")] == ["restore", "archive", "edit", "create"]
    with pytest.raises(ValueError):
        store.change("local-1", "edit", {**changes, "quantity": 1}, restored["revision"])


def test_version_one_catalog_migrates_on_write(setup_store):
    import json
    import sqlite3
    store, _, _, _ = setup_store
    preview = store.preview("Поставщик", "external-1", mapping())
    path = store._path(create=True)
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE products (id TEXT PRIMARY KEY, source TEXT NOT NULL, "
                   "external_id TEXT NOT NULL, payload TEXT NOT NULL, UNIQUE(source,external_id))")
        db.execute("INSERT INTO products VALUES (?,?,?,?)", (
            "local-1", "Поставщик", "external-1", json.dumps(preview["product"])))
        db.execute("PRAGMA user_version=1")
    record = store.records()[0]
    assert store.history("local-1")[0]["at"] is None
    store.change("local-1", "archive", None, record["revision"])
    assert [h["operation"] for h in store.history("local-1")] == ["archive", "initial"]
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
    backups = list(path.parent.glob("supplier-catalog-v1-backup-*.sqlite3"))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        assert db.execute("SELECT id FROM products").fetchone()[0] == "local-1"

def test_listing_batch_preview_save_revalidate_and_idempotency(setup_store):
    from services.listing_rules import DemoListingRuleStore, MissingListingRules
    from services.supplier_listing_batch import preview_batch, save_batch

    store, items, _, calls = setup_store
    items.append(ТоварПоставщика("Поставщик", "external-2", "Вторая подписка", Decimal("80"), "RUB", 4))
    for external, identity in [("external-1", "local-1"), ("external-2", "local-2")]:
        plan = store.preview("Поставщик", external, mapping(product_id=identity))
        store.save("Поставщик", external, mapping(product_id=identity), plan["revision"])
    entries = [{"product_id": r["product"]["product_id"], "revision": r["revision"]} for r in store.records()]
    rules = DemoListingRuleStore([{
        "source_category": "Подписки", "platform": "FunPay", "category": "Подписки площадки",
        "templates": {"ru": {"title": "{name}", "description": "Выдача: {delivery}"},
                      "en": {"title": "{name}", "description": "Delivery: {delivery}"}}
    }]).list()
    options = {"platforms": ["FunPay"], "units_per_lot": 1, "lots": 1, "language": "ru"}
    count = len(calls)
    plan = preview_batch(store, entries, rules, options)
    assert plan["dry_run"] and len(plan["snapshots"]) == 2
    assert not store.listing_journal.list("local-1") and len(calls) == count
    with pytest.raises(StagingConflict):
        save_batch(store, entries, rules, options, "0" * 64)
    first = save_batch(store, entries, rules, options, plan["revision"])["entries"]
    second = save_batch(store, entries, rules, options, plan["revision"])["entries"]
    assert all(r["created"] for r in first) and not any(r["created"] for r in second)
    assert [r["id"] for r in first] == [r["id"] for r in second]
    with pytest.raises(ValueError):
        preview_batch(store, entries + entries[:1], rules, options)
    with pytest.raises(MissingListingRules):
        preview_batch(store, entries, rules, {**options, "platforms": ["Playerok"]})
    store.change(entries[0]["product_id"], "archive", None, entries[0]["revision"])
    with pytest.raises(StagingConflict):
        save_batch(store, entries, rules, options, plan["revision"])
    assert len(store.listing_journal.list("local-2")) == 1


def test_listing_batch_journal_rolls_back_whole_batch(setup_store):
    from services.listing_rules import DemoListingRuleStore
    from services.supplier_listing_batch import preview_batch, save_batch

    store, items, _, _ = setup_store
    items.append(ТоварПоставщика("Поставщик", "external-2", "Вторая подписка", Decimal("80"), "RUB", 4))
    for external, identity in [("external-1", "local-1"), ("external-2", "local-2")]:
        plan = store.preview("Поставщик", external, mapping(product_id=identity))
        store.save("Поставщик", external, mapping(product_id=identity), plan["revision"])
    entries = [{"product_id": r["product"]["product_id"], "revision": r["revision"]} for r in store.records()]
    rules = DemoListingRuleStore([{
        "source_category": "Подписки", "platform": "FunPay", "category": "Подписки площадки",
        "templates": {"ru": {"title": "{name}", "description": "Выдача: {delivery}"},
                      "en": {"title": "{name}", "description": "Delivery: {delivery}"}}
    }]).list()
    options = {"platforms": ["FunPay"], "units_per_lot": 1, "lots": 1, "language": "ru"}
    plan = preview_batch(store, entries, rules, options)
    journal = store.listing_journal
    with journal._connection(create=True) as db, db:
        journal._schema(db, create=True)
        db.executemany("INSERT INTO drafts(product_id,created_at,revision,payload) VALUES (?,?,?,?)",
                       [("other", "test", str(i), "{}") for i in range(999)])
    with pytest.raises(ValueError, match="Журнал заполнен"):
        save_batch(store, entries, rules, options, plan["revision"])
    assert not journal.list("local-1") and not journal.list("local-2")
