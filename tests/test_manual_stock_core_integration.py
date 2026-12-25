"""Проверка ручного склада и резервов на временной SQLite без выдачи."""
import pytest

from services.manual_digital_stock import ManualStockConflict, ManualStockImporter
from services.sqlite_trading_store import (
    SQLiteТорговоеХранилище, НедостаточноЕдиниц,
)
from services.supplier_delivery_vault import ЗашифрованноеХранилищеВыдачи
from services.trading_core import Заказ, СостояниеЗаказа


def make_vault(store):
    return ЗашифрованноеХранилищеВыдачи(
        store, keyring={"test-v1": b"T" * 32}, текущий_ключ_id="test-v1",
        проверить_доступ=lambda *_: False,
    )


def test_manual_stock_survives_restart_and_cannot_be_reserved_twice(tmp_path):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    importer = ManualStockImporter(make_vault(store))
    keys = ("SYNTHETIC-KEY-ALPHA", "SYNTHETIC-KEY-BETA")
    preview = importer.preview("digital-1", "batch-1", keys)
    assert preview.quantity == 2
    assert not store.свободные_единицы("digital-1")
    assert importer.apply("digital-1", "batch-1", keys, confirmed=True).created is True
    assert importer.apply("digital-1", "batch-1", keys, confirmed=True).created is False
    with pytest.raises(ManualStockConflict):
        importer.apply("digital-1", "batch-1", ("OTHER-KEY",), confirmed=True)

    store = SQLiteТорговоеХранилище(path)
    order = Заказ("FakeMarket", "order-1", "digital-1", 2, СостояниеЗаказа.ОПЛАЧЕН, "fake:order-1")
    reserve = store.зарезервировать(order, "reserve-1", 2)
    assert store.зарезервировать(order, "reserve-1", 2).идентификатор == reserve.идентификатор
    other = Заказ("FakeMarket", "order-2", "digital-1", 1, СостояниеЗаказа.ОПЛАЧЕН, "fake:order-2")
    with pytest.raises(НедостаточноЕдиниц):
        store.зарезервировать(other, "reserve-2", 1)
    assert store.проверить_целостность().здорово
    for file in tmp_path.iterdir():
        if file.is_file():
            assert all(key.encode() not in file.read_bytes() for key in keys)
