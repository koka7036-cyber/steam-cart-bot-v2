from __future__ import annotations

import pytest

from services.supplier_delivery_vault import ЗашифрованноеХранилищеВыдачи
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.supplier_littlefox_decoder import ДекодерПоставкиLittleFox
from supplier_purchase import ОтветЗакупки, СостояниеЗакупки
from services.trading_core import Заказ, СостояниеЗаказа


def _ответ(*, данные="example@example.com\nFICTIONAL-PASSWORD", количество=1):
    return ОтветЗакупки(
        "LF-API-TEST0001", СостояниеЗакупки.ВЫДАН, 42, количество,
        19900 * количество, данные,
    )


def test_decoder_preserves_complete_single_item_delivery_data_verbatim():
    raw = "  example@example.com\r\nFICTIONAL-PASSWORD  "
    decoder = ДекодерПоставкиLittleFox(товар_поставщика_id=42)

    assert decoder.поставщик_id == "LittleFox"
    assert decoder.товар_поставщика_id == 42
    assert decoder.схема_id == "littlefox-api-v1-delivery-data-single-unit"
    assert decoder.декодировать(raw, 1) == (raw,)


def test_decoder_rejects_multiple_units_without_documented_item_delimiter():
    decoder = ДекодерПоставкиLittleFox(товар_поставщика_id=42)

    with pytest.raises(ValueError, match="только для количества 1"):
        decoder.декодировать('["one", "two"]', 2)


@pytest.mark.parametrize("data", [None, "", " \r\n ", b"raw bytes"])
def test_decoder_rejects_missing_or_non_string_delivery_data(data):
    decoder = ДекодерПоставкиLittleFox(товар_поставщика_id=42)

    with pytest.raises(ValueError, match="строкой с данными"):
        decoder.декодировать(data, 1)


def test_decoder_requires_valid_vendor_product_id():
    with pytest.raises(ValueError, match="положительным целым числом"):
        ДекодерПоставкиLittleFox(товар_поставщика_id=True)


def test_littlefox_delivery_is_encrypted_and_imported_as_one_opaque_stock_unit(tmp_path):
    raw = "example@example.com\r\nFICTIONAL-PASSWORD"
    answer = _ответ(данные=raw)
    decoder = ДекодерПоставкиLittleFox(товар_поставщика_id=42)
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    vault = ЗашифрованноеХранилищеВыдачи(
        store,
        keyring={"test-v1": b"K" * 32},
        текущий_ключ_id="test-v1",
        проверить_доступ=lambda *_args: True,
    )

    assert vault.импортировать_поставку(
        "LittleFox", answer, товар_поставщика_id=42,
        локальный_товар_id="example-product", декодер=decoder,
    ) is True
    unit_ids = store.свободные_единицы("example-product")
    assert len(unit_ids) == 1
    assert raw.encode("utf-8") not in path.read_bytes()

    order = Заказ(
        "FunPay", "synthetic-order", "example-product", 1,
        СостояниеЗаказа.ОПЛАЧЕН, "synthetic-order-key",
    )
    reservation = store.создать(order, 1)
    store.начать_выдачу(order, reservation.идентификатор, "synthetic-delivery")
    recovered_vault = ЗашифрованноеХранилищеВыдачи(
        SQLiteТорговоеХранилище(path),
        keyring={"test-v1": b"K" * 32},
        текущий_ключ_id="test-v1",
        проверить_доступ=lambda *_args: True,
    )
    material = recovered_vault.получить_для_выдачи(
        reservation.идентификатор, actor="synthetic-test-adapter",
    )

    assert tuple(item.материал for item in material) == (raw,)
