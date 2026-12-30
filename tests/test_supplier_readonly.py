import json
import pytest

from services.supplier_readonly import read_supplier, SupplierReadError


class Response:
    def __init__(self, data=None, status=200, headers=None):
        self.data = json.dumps(data).encode()
        self.status_code = status
        self.headers = headers or {}

    def iter_content(self, size):
        yield self.data

    def close(self):
        pass


def test_littlefox_read_only_catalog():
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs))
        if url.endswith("/me"):
            return Response({"ok": True, "data": {"api_access": "enabled"}})
        return Response({"ok": True, "data": {"page": 1, "limit": 100, "total": 1,
            "pages": 1, "has_more": False, "items": [{"id": 42, "name": "Тест",
            "price": "12.50", "currency": "RUB", "stock": 2, "stock_unlimited": False}]}})

    result = read_supplier("littlefox", "synthetic", "RUB", get=get)
    assert result["count"] == 1
    assert result["offers"][0]["price"] == "12.50"
    assert [url for url, _ in calls] == [
        "https://littlefox-api.ru/api/v1/me", "https://littlefox-api.ru/api/v1/products"]
    assert all(not args["allow_redirects"] for _, args in calls)


def test_rate_limit_and_invalid_response_are_not_success():
    with pytest.raises(SupplierReadError) as error:
        read_supplier("littlefox", "synthetic", "RUB",
                      get=lambda *a, **k: Response(status=429, headers={"Retry-After": "75"}))
    assert error.value.retry_after == 75
    with pytest.raises(SupplierReadError):
        read_supplier("littlefox", "synthetic", "RUB", get=lambda *a, **k: Response({"ok": False}))
    with pytest.raises(ValueError):
        read_supplier("unknown", "synthetic", "RUB")


def test_gengine_catalog_preview():
    from tests.test_gengine_readonly_catalog import page, Response as GResponse
    result = read_supplier("gengine", "synthetic", "RUB",
                           get=lambda *a, **k: GResponse(page(0, 1, 1)))
    assert result["count"] == 1
    assert result["offers"][0]["price"] == "12.34"


def test_gengine_rate_limit_preserves_retry_after():
    with pytest.raises(SupplierReadError) as error:
        read_supplier("gengine", "synthetic", "RUB",
                      get=lambda *a, **k: Response(status=429, headers={"Retry-After": "7200"}))
    assert error.value.retry_after == 7200


def test_retry_after_http_date():
    from services.http_retry import retry_after_seconds
    assert retry_after_seconds("invalid") == 60
    assert retry_after_seconds("Thu, 31 Dec 2099 23:59:59 GMT") > 3600
