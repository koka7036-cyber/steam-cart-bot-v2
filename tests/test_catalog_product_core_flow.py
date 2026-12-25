"""Локальный каталог, склад и резерв на синтетической временной базе."""
import pytest

from product_catalog import load_catalog, save_catalog
from services.catalog_activity_editor import CatalogActivityEditor
from services.catalog_product_editor import CatalogProductEditor
from services.digital_binding_editor import BindingConflict, BindingInputError, DigitalBindingEditor
from services.digital_marketplace_binding import ПодтверждённаяПокупка, проецировать_цифровую_покупку
from services.manual_digital_stock import ManualStockImporter
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.supplier_delivery_vault import ЗашифрованноеХранилищеВыдачи


def test_local_catalog_to_reserved_stock(tmp_path):
    catalog = tmp_path / "products.json"
    save_catalog(catalog, ())
    history = tmp_path / "var" / "digital-binding-history"
    editor = CatalogProductEditor(catalog, history)
    initial = editor.status()["версия"]
    fields = dict(product_id="game-1", name="Игра", category="Игры",
                  purchase_price="100", sale_price="150", currency="RUB",
                  delivery_method="key", risk_level="low")
    created = editor.create(fields, initial)
    assert created["активен"] is False
    product = load_catalog(catalog)[0]
    assert product.quantity == 0 and product.funpay_lot_id is None
    with pytest.raises(BindingConflict):
        editor.create(fields, initial)

    details = dict(purchase_price="110.25", sale_price="170.50", currency="RUB",
                   delivery_method="key", risk_level="medium")
    draft = editor.update_draft("game-1", details, created["версия"])
    assert draft["закупка"] == "110.25" and draft["продажа"] == "170.50"
    renamed = editor.update("game-1", "Игра Deluxe", "Игры", draft["версия"])
    active = CatalogActivityEditor(catalog, history).save("game-1", True, renamed["версия"])
    bound = DigitalBindingEditor(catalog, history).save("FunPay", "game-1", "123", 1, active["версия"])
    assert bound["лот_id"] == "123"
    with pytest.raises((BindingConflict, BindingInputError)):
        editor.update_draft("game-1", details, bound["версия"])
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    vault = ЗашифрованноеХранилищеВыдачи(
        store, keyring={"test-v1": b"T" * 32}, текущий_ключ_id="test-v1",
        проверить_доступ=lambda *_: False,
    )
    ManualStockImporter(vault).apply("game-1", "batch-1", ("FAKE-ALPHA", "FAKE-BETA"), confirmed=True)
    order = проецировать_цифровую_покупку(
        ПодтверждённаяПокупка("FunPay", "ABCD1234", "123", 2, True), load_catalog(catalog),
    )
    reserve = store.зарезервировать(order, "reserve-1", 2)
    assert len(reserve.единицы) == 2
    assert store.зарезервировать(order, "reserve-1", 2).идентификатор == reserve.идентификатор
    assert not store.свободные_единицы("game-1")
    assert store.проверить_целостность().здорово
