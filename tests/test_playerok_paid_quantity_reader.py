"""Подтверждение количества Playerok перед резервом без сети."""
import json

import pytest

import services.playerok_deal_reader as reader
from services.playerok_verified_digital import ПодтверждённоеКоличествоPlayerok


@pytest.fixture
def root(tmp_path):
    record = {"deal_id": "deal-1", "item_id": "listing-1", "platform_status": "paid",
              "fulfillment_status": "needs_review", "sets": None}
    (tmp_path / "playerok_orders.json").write_text(json.dumps({"orders": {"deal-1": record}}), encoding="utf-8")
    return tmp_path


def test_proof_requires_both_independent_quantity_and_paid_owned_sdk_deal(root, monkeypatch):
    calls = []
    proof = ПодтверждённоеКоличествоPlayerok("deal-1", "listing-1", 2)
    def quantity(deal, item):
        calls.append(("quantity", deal, item))
        return proof
    def review(deal, record, project):
        calls.append(("review", deal, record["item_id"], project))
        return {"подтверждено": True}
    monkeypatch.setattr(reader, "_сверить_оплаченную_сделку_playerok", review)
    provider = reader.поставщик_подтверждённого_количества_playerok(root, root, источник_количества=quantity)
    assert provider("deal-1") == proof
    assert calls == [("quantity", "deal-1", "listing-1"), ("review", "deal-1", "listing-1", root)]
    monkeypatch.setattr(reader, "_сверить_оплаченную_сделку_playerok", lambda *args: {"подтверждено": False})
    assert provider("deal-1") is None


@pytest.mark.parametrize("proof", [
    None, ПодтверждённоеКоличествоPlayerok("other", "listing-1", 1),
    ПодтверждённоеКоличествоPlayerok("deal-1", "other", 1),
    ПодтверждённоеКоличествоPlayerok("deal-1", "listing-1", True),
    ПодтверждённоеКоличествоPlayerok("deal-1", "listing-1", 10001),
])
def test_unbound_proof_never_calls_sdk(root, monkeypatch, proof):
    def forbidden(*args):
        pytest.fail("SDK не должен вызываться")
    monkeypatch.setattr(reader, "_сверить_оплаченную_сделку_playerok", forbidden)
    provider = reader.поставщик_подтверждённого_количества_playerok(
        root, root, источник_количества=lambda *_: proof,
    )
    assert provider("deal-1") is None
    assert provider("missing") is None


def test_source_failure_propagates_for_retry_and_releases_lock(root, monkeypatch):
    calls = []
    def quantity(deal, item):
        calls.append(deal)
        if len(calls) == 1:
            raise TimeoutError("synthetic")
        return ПодтверждённоеКоличествоPlayerok(deal, item, 1)
    monkeypatch.setattr(reader, "_сверить_оплаченную_сделку_playerok", lambda *args: {"подтверждено": True})
    provider = reader.поставщик_подтверждённого_количества_playerok(root, root, источник_количества=quantity)
    with pytest.raises(TimeoutError):
        provider("deal-1")
    assert provider("deal-1").продаж == 1


def test_no_source_is_a_configuration_error(root):
    with pytest.raises(TypeError):
        reader.поставщик_подтверждённого_количества_playerok(root, root, источник_количества=None)


def test_sdk_contract_and_consumer_reserve_only_confirmed_deal(root, monkeypatch):
    pytest.importorskip("PyPlayerokAPI")
    from PyPlayerokAPI.models.item import ItemDeal
    from PyPlayerokAPI.types.enums import ItemDealDirections, ItemDealStatuses
    from types import SimpleNamespace
    from product_model import Product
    from services.playerok_event_adapter import нормализовать_playerok_событие
    from services.playerok_inbox_consumer import PlayerokInboxConsumer
    from services.sqlite_trading_store import SQLiteТорговоеХранилище

    monkeypatch.setenv("PLAYEROK_TOKEN", "test-only")
    calls = []
    deal = ItemDeal.model_construct(
        id="deal-1", direction=ItemDealDirections.OUT, status=ItemDealStatuses.PAID,
        has_problem=False, item=SimpleNamespace(id="listing-1", user=SimpleNamespace(id="seller-1")),
    )
    class Client:
        async def get_me(self, *, force_reload):
            calls.append(("me", force_reload))
            return SimpleNamespace(id="seller-1")
        async def get_deal(self, identity):
            calls.append(("deal", identity))
            return deal
        async def close(self):
            calls.append(("close",))

    monkeypatch.setattr(reader, "создать_sdk_клиент_playerok", lambda *args, **kwargs: Client())
    provider = reader.поставщик_подтверждённого_количества_playerok(
        root, root, источник_количества=lambda ident, item: ПодтверждённоеКоличествоPlayerok(ident, item, 2),
    )
    record = {"deal_id": "deal-1", "item_id": "listing-1", "platform_status": "paid",
              "fulfillment_status": "needs_review", "sets": None}
    product = Product("key-1", "keys", "Ключ", "local", "src", 1, 2, "RUB", 2,
                      "key", "low", catalog_active=True, playerok_item_id="listing-1",
                      playerok_units_per_item=1)
    with SQLiteТорговоеХранилище(root / "core.sqlite3") as store:
        store.добавить_единицы("key-1", ("synthetic-1", "synthetic-2"))
        event = нормализовать_playerok_событие({
            "deal_id": "deal-1", "item_id": "listing-1", "sets": None,
            "event_type": "ITEM_PAID", "status": "paid",
        })
        assert event is not None and store.принять_событие(event)
        consumer = PlayerokInboxConsumer(
            store, загрузить_ledger=lambda: {"orders": {"deal-1": record}},
            загрузить_каталог=lambda: (product,), загрузить_количество=provider,
        )
        result = consumer.обработать(1)
        assert result.завершено == 1 and result.заказы[0].количество == 2
        assert store.получить_выдачу_заказа("Playerok", "deal-1") is None
    assert calls == [("me", True), ("deal", "deal-1"), ("close",)]
    deal.has_problem = True
    assert provider("deal-1") is None
