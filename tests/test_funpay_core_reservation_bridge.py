import pytest

from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import Заказ, СостояниеЗаказа
from services.funpay_core_reservation_bridge import связать_резерв_funpay_с_ядром


STEAM_ID = "76561198000000001"
ORDER_NUMBER = "A1B2C3D4"
PRODUCT_ID = "steam-card-set"
ASSET_IDS = tuple(str(value) for value in range(100, 110))


def _order(quantity=2):
    return Заказ(
        площадка="FunPay",
        идентификатор=ORDER_NUMBER,
        товар_id=PRODUCT_ID,
        количество=quantity,
        состояние=СостояниеЗаказа.ОПЛАЧЕН,
        ключ_идемпотентности=f"FunPay:{ORDER_NUMBER}",
    )


def _record():
    return {
        "key": f"fp-order-{ORDER_NUMBER}",
        "funpay_order_number": ORDER_NUMBER,
        "status": "reserved",
        "sets_total": 2,
        "reservation": {"steamid64": STEAM_ID, "asset_ids": list(ASSET_IDS)},
    }


def _store(tmp_path, assets=ASSET_IDS):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы(
        PRODUCT_ID,
        tuple(f"steam-card:v1:{STEAM_ID}:{asset_id}" for asset_id in assets),
    )
    return store


def test_bridge_creates_exact_core_reservation_then_persists_its_link(tmp_path):
    store = _store(tmp_path)
    record = _record()
    saved_links = []

    def persist_link(reservation_id):
        saved_links.append(reservation_id)
        record["core_reservation_id"] = reservation_id

    reservation = связать_резерв_funpay_с_ядром(
        order=_order(),
        funpay_record=record,
        store=store,
        persist_reservation_link=persist_link,
    )

    assert reservation.единицы == tuple(
        f"steam-card:v1:{STEAM_ID}:{asset_id}" for asset_id in ASSET_IDS
    )
    assert record["core_reservation_id"] == reservation.идентификатор
    assert saved_links == [reservation.идентификатор]
    assert store.получить_резерв_заказа("FunPay", ORDER_NUMBER) == reservation
    assert store.свободные_единицы(PRODUCT_ID) == ()
    assert store.проверить_целостность().здорово


def test_bridge_accepts_normalized_reserved_state_from_funpay_projection(tmp_path):
    store = _store(tmp_path)
    record = _record()
    order = Заказ(
        площадка="FunPay",
        идентификатор=ORDER_NUMBER,
        товар_id=PRODUCT_ID,
        количество=2,
        состояние=СостояниеЗаказа.РЕЗЕРВ_СОЗДАН,
        ключ_идемпотентности=f"FunPay:{ORDER_NUMBER}",
    )

    reservation = связать_резерв_funpay_с_ядром(
        order=order,
        funpay_record=record,
        store=store,
        persist_reservation_link=lambda reservation_id: record.update(
            core_reservation_id=reservation_id
        ),
    )

    assert reservation.состояние.value == "reserved"
    assert record["core_reservation_id"] == reservation.идентификатор
    assert store.проверить_целостность().здорово


def test_bridge_retry_links_existing_core_reservation_after_legacy_save_failure(tmp_path):
    store = _store(tmp_path)
    record = _record()

    with pytest.raises(OSError, match="ledger write failed"):
        связать_резерв_funpay_с_ядром(
            order=_order(),
            funpay_record=record,
            store=store,
            persist_reservation_link=lambda _reservation_id: (_ for _ in ()).throw(
                OSError("ledger write failed")
            ),
        )

    first = store.получить_резерв_заказа("FunPay", ORDER_NUMBER)
    assert first is not None
    retry = связать_резерв_funpay_с_ядром(
        order=_order(),
        funpay_record=record,
        store=store,
        persist_reservation_link=lambda reservation_id: record.update(
            core_reservation_id=reservation_id
        ),
    )

    assert retry == first
    assert record["core_reservation_id"] == first.идентификатор
    assert store.свободные_единицы(PRODUCT_ID) == ()
    assert store.проверить_целостность().здорово


def test_bridge_rejects_stale_link_without_creating_a_replacement(tmp_path):
    store = _store(tmp_path)
    record = _record()
    record["core_reservation_id"] = "lost-durable-reservation"
    saved_links = []

    with pytest.raises(ValueError, match="ссылка FunPay не подтверждена"):
        связать_резерв_funpay_с_ядром(
            order=_order(),
            funpay_record=record,
            store=store,
            persist_reservation_link=saved_links.append,
        )

    assert store.получить_резерв_заказа("FunPay", ORDER_NUMBER) is None
    assert store.свободные_единицы(PRODUCT_ID) == tuple(
        f"steam-card:v1:{STEAM_ID}:{asset_id}" for asset_id in ASSET_IDS
    )
    assert saved_links == []


def test_bridge_does_not_reserve_or_link_when_core_stock_lacks_exact_asset(tmp_path):
    available = ASSET_IDS[:-1]
    store = _store(tmp_path, available)
    record = _record()
    saved_links = []

    with pytest.raises(ValueError, match="точные активы FunPay недоступны"):
        связать_резерв_funpay_с_ядром(
            order=_order(),
            funpay_record=record,
            store=store,
            persist_reservation_link=saved_links.append,
        )

    assert store.получить_резерв_заказа("FunPay", ORDER_NUMBER) is None
    assert store.получить_заказ("FunPay", ORDER_NUMBER) is None
    assert len(store.свободные_единицы(PRODUCT_ID)) == len(available)
    assert "core_reservation_id" not in record
    assert saved_links == []
