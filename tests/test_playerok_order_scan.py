"""Полное чтение продаж без загрузки лотов и без частичных контрольных точек."""
import asyncio
from types import SimpleNamespace

import pytest

pytest.importorskip("PyPlayerokAPI")
from PyPlayerokAPI.types.enums import ItemDealDirections
from services.playerok_key_client import PlayerokAccessError
from services.playerok_order_scan import scan_playerok_sales


def page(ids, total, more=False, cursor=None):
    return SimpleNamespace(deals=[SimpleNamespace(id=i, item=None) for i in ids], total_count=total,
                           page_info=SimpleNamespace(has_next_page=more, end_cursor=cursor))


class Client:
    def __init__(self, *pages):
        self.pages = list(pages)
        self.calls = []

    async def get_deal_summaries(self, **kwargs):
        self.calls.append(kwargs)
        result = self.pages.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def test_complete_scan_uses_summaries_and_follows_cursor():
    client = Client(page(["a", "b"], 3, True, "cursor-1"), page(["c"], 3))
    result = asyncio.run(scan_playerok_sales(client))
    assert [row.id for row in result] == ["a", "b", "c"]
    assert all(row.item is None for row in result)
    assert client.calls == [dict(count=24, direction=ItemDealDirections.OUT, after_cursor=None),
                            dict(count=24, direction=ItemDealDirections.OUT, after_cursor="cursor-1")]


@pytest.mark.parametrize("pages", [
    [page(["a"], 2, True, "c"), page(["a"], 2)],
    [page(["a"], 2, True, "c"), page(["b"], 3)],
    [page(["a"], 3, True, "c"), page(["b"], 3, True, "c")],
    [page(["a"], 2, False)],
    [page([], 2, True, "c")],
    [page(["a"], 2, True, "")],
])
def test_partial_or_moving_pages_fail_without_returning_a_snapshot(pages):
    with pytest.raises(PlayerokAccessError):
        asyncio.run(scan_playerok_sales(Client(*pages)))


def test_page_limit_and_transport_errors_propagate():
    with pytest.raises(PlayerokAccessError, match="предел"):
        asyncio.run(scan_playerok_sales(Client(page(["a"], 2, True, "c")), max_pages=1))
    error = PlayerokAccessError("Достигнут лимит запросов Playerok", 30)
    with pytest.raises(PlayerokAccessError) as caught:
        asyncio.run(scan_playerok_sales(Client(page(["a"], 2, True, "c"), error)))
    assert caught.value is error and caught.value.retry_after == 30


@pytest.mark.parametrize("limit", [0, 101, True, None])
def test_invalid_limit_never_requests(limit):
    client = Client()
    with pytest.raises(ValueError):
        asyncio.run(scan_playerok_sales(client, max_pages=limit))
    assert not client.calls


def test_cancel_before_first_page_never_requests():
    client = Client()
    with pytest.raises(PlayerokAccessError, match="остановлено"):
        asyncio.run(scan_playerok_sales(client, cancelled=lambda: True))
    assert not client.calls


def test_cancel_during_page_discards_result_and_never_requests_next():
    stopped = False

    class StoppingClient(Client):
        async def get_deal_summaries(self, **kwargs):
            nonlocal stopped
            result = await super().get_deal_summaries(**kwargs)
            stopped = True
            return result

    client = StoppingClient(page(["a"], 2, True, "c"), page(["b"], 2))
    with pytest.raises(PlayerokAccessError, match="остановлено"):
        asyncio.run(scan_playerok_sales(client, cancelled=lambda: stopped))
    assert len(client.calls) == 1


def test_cancel_during_final_page_does_not_return_snapshot():
    checks = iter((False, True))
    with pytest.raises(PlayerokAccessError, match="остановлено"):
        asyncio.run(scan_playerok_sales(Client(page(["a"], 1)), cancelled=lambda: next(checks)))


def test_invalid_cancel_callback_never_requests():
    client = Client()
    with pytest.raises(ValueError):
        asyncio.run(scan_playerok_sales(client, cancelled=True))
    assert not client.calls
