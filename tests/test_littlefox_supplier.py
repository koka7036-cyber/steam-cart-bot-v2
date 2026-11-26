import pytest

from littlefox_supplier import LittleFoxApiError, LittleFoxClient


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self.payload = payload

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


def test_account_read_uses_bearer_header_and_returns_balance_summary():
    session = FakeSession(FakeResponse(200, {
        "ok": True,
        "data": {
            "username": "shop-user",
            "balance_kopeks": 12050,
            "held_kopeks": 2050,
            "balance": "120.50",
            "held": "20.50",
            "currency": "RUB",
            "limits": {"requests_per_minute": 60},
            "api_access": "enabled",
        },
    }))

    account = LittleFoxClient("test-only-key", session=session).get_account()

    assert account.username == "shop-user"
    assert account.balance == "120.50"
    assert account.held == "20.50"
    assert account.requests_per_minute == 60
    url, kwargs = session.calls[0]
    assert url.endswith("/me")
    assert kwargs["headers"] == {"Authorization": "Bearer test-only-key"}
    assert kwargs["params"] == {"currency": "RUB"}


def test_fallback_money_format_uses_integer_kopeks():
    session = FakeSession(FakeResponse(200, {
        "ok": True,
        "data": {
            "balance_kopeks": 12345,
            "held_kopeks": 7,
            "limits": {},
        },
    }))

    account = LittleFoxClient("test-only-key", session=session).get_account()

    assert account.balance == "123.45"
    assert account.held == "0.07"


def test_catalog_read_parses_available_products_and_query():
    session = FakeSession(FakeResponse(200, {
        "ok": True,
        "data": {
            "items": [{
                "id": 42,
                "name": "Product",
                "price_kopeks": 19900,
                "price": "199.00",
                "currency": "RUB",
                "stock": 12,
                "stock_unlimited": False,
                "available": True,
                "category": {"id": 3, "name": "Subscriptions"},
            }],
            "page": 1,
            "limit": 10,
            "total": 1,
            "pages": 1,
            "has_more": False,
        },
    }))

    page = LittleFoxClient("test-only-key", session=session).list_products(limit=10)

    assert page.total == 1
    assert page.items[0].product_id == 42
    assert page.items[0].category == "Subscriptions"
    assert page.items[0].stock == 12
    assert page.items[0].available is True
    _url, kwargs = session.calls[0]
    assert kwargs["params"] == {
        "page": 1, "limit": 10, "lang": "ru", "currency": "RUB", "available": "true",
    }


def test_limited_stock_product_requires_numeric_stock():
    with pytest.raises(LittleFoxApiError):
        LittleFoxClient._parse_product({
            "id": 1,
            "name": "Product",
            "price_kopeks": 100,
            "stock": None,
            "stock_unlimited": False,
        })


def test_provider_error_body_is_never_returned():
    secret = "test-only-key"
    session = FakeSession(FakeResponse(401, {
        "ok": False,
        "error": {"code": "token_invalid", "message": secret},
    }))

    with pytest.raises(LittleFoxApiError) as error:
        LittleFoxClient(secret, session=session).get_account()

    assert "HTTP 401" in str(error.value)
    assert secret not in str(error.value)


def test_rate_limit_is_reported_without_retrying():
    session = FakeSession(FakeResponse(429, {"ok": False, "error": "too many"}))
    client = LittleFoxClient("test-only-key", session=session)

    with pytest.raises(LittleFoxApiError, match="HTTP 429"):
        client.get_account()

    assert len(session.calls) == 1


def test_secret_and_query_configuration_are_validated_before_request():
    session = FakeSession(FakeResponse(200, {"ok": True, "data": {}}))
    with pytest.raises(LittleFoxApiError):
        LittleFoxClient(" ", session=session)
    client = LittleFoxClient("test-only-key", session=session)

    with pytest.raises(ValueError):
        client.list_products(currency="EUR")
    assert not session.calls


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_redirect_is_rejected_without_forwarding_api_key(status):
    session = FakeSession(FakeResponse(status, {}))
    with pytest.raises(LittleFoxApiError, match=f"HTTP {status}"):
        LittleFoxClient("test-only-key", session=session).get_account()
    assert len(session.calls) == 1
    assert session.calls[0][1]["allow_redirects"] is False
