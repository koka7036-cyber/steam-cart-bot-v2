from types import SimpleNamespace
from enum import IntEnum

import pytest

from listing_snapshots import reconcile_listing_preview
from services.playerok_listing_reader import MAX_BOUND_ITEMS, PlayerokListingReader


class OwnItem:
    def __init__(self, identity):
        self.id = identity
        self.name = "Карточки"
        self.description = "Описание"
        self.category = SimpleNamespace(id="cat")


class ItemStatuses(IntEnum):
    APPROVED = 2
    BLOCKED = 4
    UNKNOWN = 99


@pytest.mark.parametrize("status,expected", [(ItemStatuses.APPROVED, "Активен"),
                                            (ItemStatuses.BLOCKED, "Заблокирован"),
                                            (ItemStatuses.UNKNOWN, None), (2, None)])
def test_observed_status_is_informational_and_requires_named_value(status, expected):
    item = OwnItem("123")
    item.status = status
    snapshot = reader(FakeClient({"123": item})).читать_лоты(("123",), OwnItem)
    row = {"platform": "Playerok", "binding": "123", "title": "Карточки", "category": "cat",
           "description": "Описание", "price": "10", "currency": "RUB", "lots": 1}
    check = reconcile_listing_preview({"rows": [row]}, (snapshot,))["rows"][0]["snapshot_check"]
    assert check.get("playerok_status") == expected
    assert check["unverified"] == ["price", "currency", "quantity"]
    if status == ItemStatuses.BLOCKED:
        assert "причину блокировки" in check["playerok_attention"]
        assert "статус требует внимания" in check["state"]
    else:
        assert "playerok_attention" not in check


class FakeClient:
    def __init__(self, items):
        self.items = items
        self.calls = []
        self.closed = False

    async def get_item(self, *, id):
        self.calls.append(id)
        item = self.items.get(id)
        if isinstance(item, Exception):
            raise item
        return item

    async def close(self):
        self.closed = True


def reader(client):
    return PlayerokListingReader(lambda _: client, token="test-token")


def test_reads_bound_own_items_and_marks_unknown_fields():
    client = FakeClient({"123": OwnItem("123")})
    snapshot = reader(client).читать_лоты(("123", "456"), OwnItem)
    assert client.calls == ["123", "456"] and client.closed
    assert not snapshot.complete and len(snapshot.listings) == 1
    preview = {"rows": [{"platform": "Playerok", "binding": "123", "title": "Карточки",
                         "category": "cat", "description": "Описание", "price": "10",
                         "currency": "RUB", "lots": 1}]}
    check = reconcile_listing_preview(preview, (snapshot,))["rows"][0]["snapshot_check"]
    assert check["state"].startswith("частичное совпадение")
    assert check["unverified"] == ["price", "currency", "quantity"]
    assert not check["differences"]


@pytest.mark.parametrize("item", [object(), OwnItem("different"), RuntimeError("offline")])
def test_rejects_foreign_or_mismatched_items_and_closes(item):
    client = FakeClient({"123": item})
    with pytest.raises((ValueError, RuntimeError)):
        reader(client).читать_лоты(("123",), OwnItem)
    assert client.closed


@pytest.mark.parametrize("ids", [(), ("123", "123"), ("../123",),
                                  tuple(str(i) for i in range(MAX_BOUND_ITEMS + 1))])
def test_invalid_bindings_never_create_client(ids):
    calls = []
    instance = PlayerokListingReader(lambda token: calls.append(token), token="test-token")
    with pytest.raises(ValueError):
        instance.читать_лоты(ids, OwnItem)
    assert not calls
