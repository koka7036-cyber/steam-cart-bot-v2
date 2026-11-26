import pytest

from gengine_supplier import GEngineApiError, GEngineClient


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self.payload = payload

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return next(self.responses)


def test_balance_and_catalog_are_read_with_api_key_header():
    session = FakeSession([
        FakeResponse(200, {"success": True, "data": {
            "balance": 120.5, "cashback": 0, "currency": "RUB",
        }}),
        FakeResponse(200, {"total": 2, "limit": 10, "offset": 0, "items": [
            {"id": 11, "name": "Game key", "slug": "game-key"},
            {"id": 12, "name": "Another game", "price": 300},
        ]}),
    ])
    client = GEngineClient("test-only-key", session=session)

    assert client.get_balance() == ("120.5", "RUB")
    page = client.list_products(limit=10)

    assert page.total == 2
    assert page.has_more is False
    assert [(item.product_id, item.name, item.price) for item in page.items] == [
        (11, "Game key", None), (12, "Another game", "300"),
    ]
    assert session.calls[0][0].endswith("/users/balance")
    assert session.calls[0][1]["headers"] == {"X-API-Key": "test-only-key"}
    assert session.calls[1][0].endswith("/keys/storefront")
    assert session.calls[1][1]["params"] == {"limit": 10, "offset": 0}


def test_catalog_errors_are_sanitized_and_not_retried():
    secret = "test-only-key"
    session = FakeSession([FakeResponse(401, {"message": secret})])
    client = GEngineClient(secret, session=session)

    with pytest.raises(GEngineApiError, match="HTTP 401") as error:
        client.list_products()

    assert secret not in str(error.value)
    assert len(session.calls) == 1


@pytest.mark.parametrize("value", [True, -1, "bad", None])
def test_balance_rejects_invalid_values(value):
    session = FakeSession([FakeResponse(200, {
        "success": True, "data": {"balance": value, "currency": "RUB"},
    })])
    with pytest.raises(GEngineApiError):
        GEngineClient("test-only-key", session=session).get_balance()


def test_client_has_no_order_or_purchase_methods():
    assert not hasattr(GEngineClient, "create_order")
    assert not hasattr(GEngineClient, "purchase")


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_redirect_is_rejected_without_forwarding_api_key(status):
    session = FakeSession([FakeResponse(status, {})])
    with pytest.raises(GEngineApiError, match=f"HTTP {status}"):
        GEngineClient("test-only-key", session=session).get_balance()
    assert len(session.calls) == 1
    assert session.calls[0][1]["allow_redirects"] is False
