from dataclasses import replace
from decimal import Decimal
import time

import pytest

from product_model import Product
from services.playerok_event_adapter import нормализовать_playerok_событие
from services.playerok_steam_reservation import спланировать_резерв_steam_playerok
from services.playerok_verified_digital import ПодтверждённоеКоличествоPlayerok
from services.sqlite_trading_store import (
    КонфликтРезервирования, НедостаточноЕдиниц, SQLiteТорговоеХранилище,
)
from services.steam_account_inventory import SteamAccountInventorySnapshot, SteamInventoryCard
from services.steam_profile_snapshot_source import ПодтверждённыеСнимкиПрофилейSteam
from services.steam_set_product_rules import SteamSetProductRules

A, B = "76561198000000001", "76561198000000002"


def card(owner, asset, cls, tradable=True):
    return SteamInventoryCard(f"steam-card:v1:{owner}:{asset}", asset, "Игра", "Карта", cls, "0", tradable)


@pytest.fixture
def setup(tmp_path):
    product = Product(product_id="set", category="Steam", name="Набор", source="manual",
                      source_product_id="set", purchase_price=Decimal("1"), sale_price=Decimal("2"),
                      currency="RUB", quantity=1, delivery_method="steam_trade", risk_level="low",
                      playerok_item_id="item-42", playerok_sets_per_item=1, catalog_active=True)
    record = {"deal_id": "deal-17", "item_id": "item-42", "platform_status": "paid",
              "fulfillment_status": "needs_review", "sets": None}
    event = нормализовать_playerok_событие({"deal_id": "deal-17", "item_id": "item-42",
                                           "event_type": "ITEM_PAID", "status": "paid", "sets": None})
    snapshots = ПодтверждённыеСнимкиПрофилейSteam(("a", "b"), (
        SteamAccountInventorySnapshot(A, (card(A, "1", "100"), card(A, "2", "200"))),
        SteamAccountInventorySnapshot(B, (card(B, "1", "100"), card(B, "2", "200"),
                                          card(B, "3", "100"), card(B, "4", "200"))),
    ), (A, B), {A: "А", B: "Б"})
    rules = SteamSetProductRules({"version": 1, "products": {"set": [["100", "0"], ["200", "0"]]}}, ["set"])
    store = SQLiteТорговоеХранилище(tmp_path / "trading_core.sqlite3")
    for snap in snapshots.снимки:
        store.добавить_единицы("set", [c.unit_id for c in snap.cards])
    yield dict(record=record, event=event, quantity=ПодтверждённоеКоличествоPlayerok("deal-17", "item-42", 2),
               catalog=(product,), rules=rules, snapshots=snapshots, store=store, legacy=({}, {}, (), {}))
    store.закрыть()


def test_select_complete_sets_from_single_owner_and_reuse(setup):
    plan = спланировать_резерв_steam_playerok(**setup)
    assert plan.steamid64 == B
    assert plan.заказ.количество == 2 and plan.заказ.ключ_идемпотентности == "Playerok:deal-17"
    assert len(plan.единицы) == 4 and all(f":{B}:" in unit for unit in plan.единицы)
    store = setup["store"]
    assert store.получить_резерв_заказа("Playerok", "deal-17") is None
    store.зарезервировать_точные_единицы(plan.заказ, "reserve", plan.единицы)
    assert спланировать_резерв_steam_playerok(**setup) == plan


@pytest.mark.parametrize("change", ["quantity", "event", "inactive", "duplicate", "stale"])
def test_reject_unconfirmed_inputs(setup, change):
    if change == "quantity":
        setup["quantity"] = None
    elif change == "event":
        setup["event"] = replace(setup["event"], источник="FunPay")
    elif change == "inactive":
        setup["catalog"] = (replace(setup["catalog"][0], catalog_active=False),)
    elif change == "duplicate":
        setup["catalog"] *= 2
    else:
        setup["snapshots"] = replace(setup["snapshots"], получено_монотонно=time.monotonic() - 121)
    with pytest.raises(ValueError):
        спланировать_резерв_steam_playerok(**setup)
    assert setup["store"].получить_резерв_заказа("Playerok", "deal-17") is None


def test_legacy_holds_and_tradability_prevent_cross_owner_mixing(setup):
    setup["legacy"] = ({}, {"voucher": {"delivery_state": "uncertain", "steamid64": B,
                                       "reserved_asset_ids": ["3"]}}, (), {})
    with pytest.raises(НедостаточноЕдиниц):
        спланировать_резерв_steam_playerok(**setup)
    setup["legacy"] = ({}, {}, (), {})
    snaps = setup["snapshots"]
    b = snaps.снимки[1]
    b = replace(b, cards=tuple(replace(c, tradable=False) if c.asset_id == "3" else c for c in b.cards))
    setup["snapshots"] = replace(snaps, снимки=(snaps.снимки[0], b))
    with pytest.raises(НедостаточноЕдиниц):
        спланировать_резерв_steam_playerok(**setup)


def test_changed_live_snapshot_rejects_existing_reserve(setup):
    plan = спланировать_резерв_steam_playerok(**setup)
    setup["store"].зарезервировать_точные_единицы(plan.заказ, "reserve", plan.единицы)
    snaps = setup["snapshots"]
    b = snaps.снимки[1]
    b = replace(b, cards=tuple(replace(c, tradable=False) if c.asset_id == "3" else c for c in b.cards))
    setup["snapshots"] = replace(snaps, снимки=(snaps.снимки[0], b))
    with pytest.raises(КонфликтРезервирования):
        спланировать_резерв_steam_playerok(**setup)


def test_non_steam_product_is_left_to_digital_projection(setup):
    setup["catalog"] = (replace(setup["catalog"][0], delivery_method="digital_key"),)
    assert спланировать_резерв_steam_playerok(**setup) is None


def test_inbox_reserves_exact_sets_and_releases_only_after_verified_refund(setup):
    from services.playerok_inbox_consumer import PlayerokInboxConsumer
    from services.trading_core import СостояниеРезерва

    store = setup["store"]
    record = setup["record"]
    store.принять_событие(setup["event"])
    consumer = PlayerokInboxConsumer(
        store, загрузить_ledger=lambda: {"orders": {"deal-17": record}},
        загрузить_каталог=lambda: setup["catalog"],
        загрузить_количество=lambda _: setup["quantity"],
        проверить_возврат=lambda *_: True,
        планировать_steam=lambda record, event, quantity, catalog: спланировать_резерв_steam_playerok(
            **{**setup, "record": record, "event": event, "quantity": quantity, "catalog": catalog}),
    )
    assert consumer.обработать(1).завершено == 1
    reserve = store.получить_резерв_заказа("Playerok", "deal-17")
    assert store.получить_заказ("Playerok", "deal-17").количество == 2 and len(reserve.единицы) == 4
    assert all(f":{B}:" in unit for unit in reserve.единицы)
    assert consumer.обработать(1).проверено == 0
    record.update(platform_status="rolled_back", fulfillment_status="rolled_back")
    event = нормализовать_playerok_событие({"deal_id": "deal-17", "item_id": "item-42",
                                           "event_type": "DEAL_ROLLED_BACK", "status": "rolled_back", "sets": None})
    store.принять_событие(event)
    assert consumer.обработать(1).завершено == 1
    assert store.получить_резерв_заказа("Playerok", "deal-17").состояние is СостояниеРезерва.ОСВОБОЖДЁН
    assert set(reserve.единицы).issubset(store.свободные_единицы("set"))


@pytest.mark.parametrize("confirmed", [False, True])
def test_dashboard_reservation_survives_restart_and_refund_requires_verification(setup, tmp_path, monkeypatch, confirmed):
    import json

    import services.playerok_steam_preview as preview
    from services.playerok_inbox_consumer import PlayerokInboxConsumer
    from services.trading_core import СостояниеРезерва

    store = setup["store"]
    record = setup["record"]
    (tmp_path / "playerok_orders.json").write_text(
        json.dumps({"orders": {"deal-17": record}}), encoding="utf-8",
    )
    store.принять_событие(setup["event"])

    def factory(root, project, readonly_store):
        return lambda record, event, quantity, catalog: спланировать_резерв_steam_playerok(
            **{**setup, "store": readonly_store, "record": record, "event": event,
               "quantity": quantity, "catalog": catalog},
        )

    monkeypatch.setattr(preview, "создать_планировщик_steam_playerok", factory)
    inputs = (tmp_path, tmp_path, "deal-17", lambda: setup["catalog"], lambda _: setup["quantity"])
    plan = preview.предпросмотреть_резерв_steam_playerok(*inputs)
    assert preview.подтвердить_резерв_steam_playerok(*inputs, plan["отпечаток"])["резерв_создан"]
    original = store.получить_резерв_заказа("Playerok", "deal-17")
    assert len(original.единицы) == 4
    assert all(f":{B}:" in unit for unit in original.единицы)

    record.update(platform_status="rolled_back", fulfillment_status="rolled_back")
    refund = нормализовать_playerok_событие({
        "deal_id": "deal-17", "item_id": "item-42", "event_type": "DEAL_ROLLED_BACK",
        "status": "rolled_back", "sets": None,
    })
    # Новый экземпляр читает сохранённый резерв после перезапуска.
    with SQLiteТорговоеХранилище(tmp_path / "trading_core.sqlite3", без_миграций=True) as restarted:
        restarted.принять_событие(refund)
        worker = PlayerokInboxConsumer(
            restarted, загрузить_ledger=lambda: {"orders": {"deal-17": record}},
            загрузить_каталог=lambda: setup["catalog"], проверить_возврат=lambda *_: confirmed,
        )
        result = worker.обработать(1)
        saved = restarted.получить_резерв_заказа("Playerok", "deal-17")
        if confirmed:
            assert result.завершено == 1
            assert saved.состояние is СостояниеРезерва.ОСВОБОЖДЁН
            assert set(original.единицы).issubset(restarted.свободные_единицы("set"))
            assert worker.обработать(1).проверено == 0
        else:
            assert result.ручная_проверка == 1
            assert saved.состояние is СостояниеРезерва.СОЗДАН
            assert not set(original.единицы).intersection(restarted.свободные_единицы("set"))


def test_stock_race_rolls_back_order_and_snapshot(setup):
    from services.playerok_inbox_consumer import PlayerokInboxConsumer
    from services.trading_core import Заказ, СостояниеЗаказа

    store = setup["store"]
    store.принять_событие(setup["event"])
    def race(record, event, quantity, catalog):
        plan = спланировать_резерв_steam_playerok(**{**setup, "record": record, "event": event,
                                                     "quantity": quantity, "catalog": catalog})
        other = Заказ("FunPay", "other", "set", 1, СостояниеЗаказа.ОПЛАЧЕН, "FunPay:other")
        store.зарезервировать_точные_единицы(other, "other-reserve", plan.единицы[:1])
        return plan
    consumer = PlayerokInboxConsumer(
        store, загрузить_ledger=lambda: {"orders": {"deal-17": setup["record"]}},
        загрузить_каталог=lambda: setup["catalog"], загрузить_количество=lambda _: setup["quantity"],
        планировать_steam=race,
    )
    assert consumer.обработать(1).ручная_проверка == 1
    assert store.получить_заказ("Playerok", "deal-17") is None
    assert store.получить_снимок_заказа("Playerok", "deal-17") is None


def test_missing_legacy_sources_and_mismatched_set_size_are_rejected(setup):
    setup["legacy"] = ({}, None, (), {})
    with pytest.raises(ValueError):
        спланировать_резерв_steam_playerok(**setup)
    setup["legacy"] = ({}, {}, (), {})
    setup["catalog"] = (replace(setup["catalog"][0], playerok_sets_per_item=5),)
    setup["record"] = {**setup["record"], "sets": 1, "fulfillment_status": "awaiting_trade_url"}
    with pytest.raises(ValueError):
        спланировать_резерв_steam_playerok(**setup)
