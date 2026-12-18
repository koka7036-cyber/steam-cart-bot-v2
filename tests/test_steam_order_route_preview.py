from services.marketplace_order_adapter import проецировать_funpay_заказ
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_account_inventory import SteamAccountInventorySnapshot, SteamInventoryCard
from services.steam_set_product_rules import SteamSetProductRules


BUYER = "76561197960265851"
SELLER_A = "76561198000000001"
SELLER_B = "76561198000000002"
PRODUCT = "steam-set"


def _record():
    return {
        "key": "fp-order-ORDER123",
        "funpay_order_number": "ORDER123",
        "sets_total": 1,
        "status": "awaiting_input",
        "expected_steam_partner_id": "123",
        "expected_recipient_verification": {
            "source": "admin_independent_attestation",
            "expected_partner_id": "123",
            "verified_by": 7,
            "verified_at": 100,
        },
    }


def _snapshot(owner, prefix, sets=1):
    cards = tuple(
        (class_id, f"{prefix}{set_number}{card_number}")
        for set_number in range(1, sets + 1)
        for card_number, class_id in enumerate(("101", "202"), start=1)
    )
    return SteamAccountInventorySnapshot(owner, tuple(
        SteamInventoryCard(
            f"steam-card:v1:{owner}:{asset}", asset, "Игра", f"Карта {class_id}", class_id, "0",
        )
        for class_id, asset in cards
    ))


def _rules():
    return SteamSetProductRules(
        {"version": 1, "products": {PRODUCT: [["101", "0"], ["202", "0"]]}},
        [PRODUCT],
    )


def test_order_route_preview_excludes_attested_recipient_and_stays_read_only(tmp_path):
    from services.steam_order_route_preview import предпросмотреть_маршрут_заказа_funpay

    record = _record()
    order = проецировать_funpay_заказ(record, товар_id=PRODUCT).заказ
    snapshots = (
        _snapshot(BUYER, "1", sets=2),
        _snapshot(SELLER_A, "2"),
        _snapshot(SELLER_B, "3"),
    )
    database = tmp_path / "trading.sqlite3"
    units = tuple(card.unit_id for snapshot in snapshots for card in snapshot.cards)
    with SQLiteТорговоеХранилище(database) as store:
        store.добавить_единицы(PRODUCT, units)
    before = database.read_bytes()

    preview = предпросмотреть_маршрут_заказа_funpay(
        order,
        record,
        "123",
        snapshots,
        (BUYER, SELLER_A, SELLER_B),
        _rules(),
        PRODUCT,
        1,
        database,
        заказы={record["key"]: record},
        ваучеры={},
        проданные_asset_id=(),
        проданные_asset_id_по_владельцам={},
        сейчас=100,
    )

    assert preview.аттестация_совпала_со_снимком_заказа is True
    assert preview.маршрут_доступен is True
    assert preview.доступно_наборов == 1
    assert preview.запрошено_наборов == 1
    assert preview.текущий_trade_url_проверен is False
    assert preview.резерв_создан is False
    assert preview.trade_offer_отправлен is False
    assert all(owner not in repr(preview) for owner in (BUYER, SELLER_A, SELLER_B))
    assert database.read_bytes() == before


def test_order_route_preview_rejects_mismatched_recipient_before_stock_read(tmp_path):
    import pytest

    from services.steam_order_route_preview import предпросмотреть_маршрут_заказа_funpay

    record = _record()
    order = проецировать_funpay_заказ(record, товар_id=PRODUCT).заказ
    database = tmp_path / "missing.sqlite3"

    with pytest.raises(ValueError, match="аттестация"):
        предпросмотреть_маршрут_заказа_funpay(
            order,
            record,
            "999",
            (_snapshot(BUYER, "1"),),
            (BUYER,),
            _rules(),
            PRODUCT,
            1,
            database,
            заказы={record["key"]: record},
            ваучеры={},
            проданные_asset_id=(),
            проданные_asset_id_по_владельцам={},
            сейчас=100,
        )

    assert not database.exists()


def test_order_route_preview_rejects_stale_saved_order_record(tmp_path):
    import pytest

    from services.steam_order_route_preview import предпросмотреть_маршрут_заказа_funpay

    record = _record()
    stale = dict(record, manual_review_reason="recipient_changed")
    order = проецировать_funpay_заказ(record, товар_id=PRODUCT).заказ
    database = tmp_path / "missing.sqlite3"

    with pytest.raises(ValueError, match="не совпадает с текущим журналом"):
        предпросмотреть_маршрут_заказа_funpay(
            order,
            record,
            "123",
            (_snapshot(BUYER, "1"), _snapshot(SELLER_A, "2")),
            (BUYER, SELLER_A),
            _rules(),
            PRODUCT,
            1,
            database,
            заказы={record["key"]: stale},
            ваучеры={},
            проданные_asset_id=(),
            проданные_asset_id_по_владельцам={},
            сейчас=100,
        )

    assert not database.exists()


def test_order_route_preview_never_selects_the_buyer_profile(tmp_path):
    from services.steam_order_route_preview import предпросмотреть_маршрут_заказа_funpay

    record = _record()
    order = проецировать_funpay_заказ(record, товар_id=PRODUCT).заказ
    database = tmp_path / "trading.sqlite3"
    with SQLiteТорговоеХранилище(database) as store:
        store.добавить_единицы(PRODUCT, tuple(card.unit_id for card in _snapshot(BUYER, "1").cards))

    preview = предпросмотреть_маршрут_заказа_funpay(
        order,
        record,
        "123",
        (_snapshot(BUYER, "1"),),
        (BUYER,),
        _rules(),
        PRODUCT,
        1,
        database,
        заказы={record["key"]: record},
        ваучеры={},
        проданные_asset_id=(),
        проданные_asset_id_по_владельцам={},
        сейчас=100,
    )

    assert preview.аттестация_совпала_со_снимком_заказа is True
    assert preview.маршрут_доступен is False
    assert preview.доступно_наборов == 0
    assert BUYER not in repr(preview)


def test_order_route_preview_refuses_existing_reservation(tmp_path):
    import pytest

    from services.steam_order_route_preview import предпросмотреть_маршрут_заказа_funpay

    record = _record()
    record["reservation"] = {"steamid64": SELLER_A, "asset_ids": ["201", "202"]}
    order = проецировать_funpay_заказ(record, товар_id=PRODUCT).заказ
    database = tmp_path / "missing.sqlite3"

    with pytest.raises(ValueError, match="зарезервирован"):
        предпросмотреть_маршрут_заказа_funpay(
            order,
            record,
            "123",
            (_snapshot(BUYER, "1"), _snapshot(SELLER_A, "2")),
            (BUYER, SELLER_A),
            _rules(),
            PRODUCT,
            1,
            database,
            заказы={record["key"]: record},
            ваучеры={},
            проданные_asset_id=(),
            проданные_asset_id_по_владельцам={},
            сейчас=100,
        )

    assert not database.exists()
