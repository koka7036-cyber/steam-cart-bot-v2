"""Контракты чтения сделки Playerok без сети и торговых действий."""
from enum import IntEnum
from http.client import HTTPConnection
from threading import Thread
from types import SimpleNamespace
import json

import pytest

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from services.playerok_deal_reader import PlayerokDealReader, _identity


class Status(IntEnum):
    PAID = 0
    PENDING = 1
    ROLLED_BACK = 5


class Direction(IntEnum):
    OUT = 1
    IN = 0


class Deal(SimpleNamespace):
    pass


def deal(**changes):
    return Deal(**({
        "id": "deal-1", "direction": Direction.OUT, "status": Status.PAID,
        "has_problem": False, "item": SimpleNamespace(id="item-1", user=SimpleNamespace(id="seller-1")),
    } | changes))


class Client:
    def __init__(self, value):
        self.value = value
        self.calls = []
        self.closed = False

    async def get_me(self, *, force_reload):
        self.calls.append(("me", force_reload))
        return SimpleNamespace(id="seller-1")

    async def get_deal(self, identity):
        self.calls.append(("deal", identity))
        return self.value

    async def close(self):
        self.closed = True


def check(value, **record):
    client = Client(value)
    reader = PlayerokDealReader(lambda _: client, token="test-only")
    result = reader.сверить("deal-1", {"deal_id": "deal-1", "item_id": "item-1", "platform_status": "paid"} | record,
                            deal_type=Deal, paid_status=Status.PAID, out_direction=Direction.OUT)
    assert client.closed
    return result, client


def test_paid_owned_deal_does_not_confirm_quantity():
    result, client = check(deal())
    assert result["подтверждено"] is True
    assert "Число продаж требует" in result["статус"]
    assert client.calls == [("me", True), ("deal", "deal-1")]


@pytest.mark.parametrize("changes", [
    {"id": "other"}, {"direction": Direction.IN},
    {"item": SimpleNamespace(id="item-1", user=SimpleNamespace(id="other"))},
])
def test_foreign_or_mismatched_deal_rejected(changes):
    client = Client(deal(**changes))
    reader = PlayerokDealReader(lambda _: client, token="test-only")
    with pytest.raises(ValueError):
        reader.сверить("deal-1", {"deal_id": "deal-1", "item_id": "item-1"},
                        deal_type=Deal, paid_status=Status.PAID, out_direction=Direction.OUT)
    assert client.closed


@pytest.mark.parametrize("changes", [
    {"status": Status.PENDING}, {"status": 0}, {"has_problem": True}, {"has_problem": None},
    {"item": SimpleNamespace(id="other", user=SimpleNamespace(id="seller-1"))},
])
def test_unconfirmed_payment_or_listing(changes):
    result, _ = check(deal(**changes))
    assert result["подтверждено"] is False


def test_local_conflict_does_not_call_sdk():
    client = Client(deal())
    reader = PlayerokDealReader(lambda _: client, token="test-only")
    result = reader.сверить("deal-1", {"deal_id": "deal-1", "item_id": "item-1", "mapping_conflict": True},
                            deal_type=Deal, paid_status=Status.PAID, out_direction=Direction.OUT)
    assert not result["подтверждено"] and not client.calls


def refund_check(value, record=None):
    client = Client(value)
    reader = PlayerokDealReader(lambda _: client, token="test-only")
    result = reader.сверить_возврат(
        "deal-1", record if record is not None else {
            "deal_id": "deal-1", "item_id": "item-1", "platform_status": "rolled_back",
            "fulfillment_status": "rolled_back",
        }, deal_type=Deal, refund_status=Status.ROLLED_BACK, out_direction=Direction.OUT,
    )
    return result, client


def test_refund_requires_exact_owned_rolled_back_deal():
    result, client = refund_check(deal(status=Status.ROLLED_BACK))
    assert result is True and client.closed
    assert client.calls == [("me", True), ("deal", "deal-1")]


@pytest.mark.parametrize("changes", [
    {"status": Status.PAID}, {"status": 5}, {"has_problem": True}, {"has_problem": None},
    {"item": SimpleNamespace(id="other", user=SimpleNamespace(id="seller-1"))},
])
def test_refund_rejects_stale_or_unconfirmed_deal(changes):
    result, client = refund_check(deal(**({"status": Status.ROLLED_BACK} | changes)))
    assert result is False and client.closed


@pytest.mark.parametrize("changes", [
    {"id": "other"}, {"direction": Direction.IN},
    {"item": SimpleNamespace(id="item-1", user=SimpleNamespace(id="other"))},
])
def test_refund_rejects_foreign_deal(changes):
    with pytest.raises(ValueError):
        refund_check(deal(**({"status": Status.ROLLED_BACK} | changes)))


@pytest.mark.parametrize("changes", [
    {"deal_id": "other"}, {"item_id": "../other"}, {"mapping_conflict": True},
    {"platform_status": "paid"}, {"fulfillment_status": "needs_review"},
])
def test_refund_local_conflict_does_not_call_sdk(changes):
    record = {"deal_id": "deal-1", "item_id": "item-1", "platform_status": "rolled_back",
              "fulfillment_status": "rolled_back"} | changes
    result, client = refund_check(deal(status=Status.ROLLED_BACK), record)
    assert result is False and not client.calls


@pytest.mark.parametrize("value", ["", "../deal", "a" * 129, None, "https://example.test"])
def test_invalid_identity(value):
    assert not _identity(value)


def test_demo_http_auth_and_validation():
    server = создать_демо_сервер(порт=0)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    def get(query, token=None):
        client = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        try:
            client.request("GET", "/api/playerok/deal-review?" + query,
                           headers={"Authorization": "Bearer " + token} if token else {})
            response = client.getresponse()
            return response.status, response.read()
        finally:
            client.close()
    try:
        assert get("order_id=DEMO-DIGITAL-2")[0] == 401
        assert get("order_id=../x", _ДЕМО_ТОКЕН)[0] == 400
        assert get("order_id=x&order_id=y", _ДЕМО_ТОКЕН)[0] == 400
        status, body = get("order_id=DEMO-DIGITAL-2", _ДЕМО_ТОКЕН)
        assert status == 200 and json.loads(body)["подтверждено"] is True
        status, body = get("order_id=unknown", _ДЕМО_ТОКЕН)
        assert status == 200 and json.loads(body)["подтверждено"] is False
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
