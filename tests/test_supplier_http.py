import json
from decimal import Decimal

from supplier_http import HTTPНастройкиПоставщика, HTTPПоставщикТолькоЧтение, LittleFoxCatalogAdapter, LittleFoxПоставщикТолькоЧтение
import supplier_http
from supplier_model import СостояниеКаталога
import pytest


class Response:
    def __init__(self, payload, status_code=200, *, headers=None, chunks=None):
        self.payload = payload
        self.status_code = status_code
        self.headers = headers or {}
        self.chunks = chunks
        self.closed = False

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload

    def iter_content(self, chunk_size):
        assert chunk_size == supplier_http._CATALOG_CHUNK_BYTES
        if self.chunks is not None:
            yield from self.chunks
        else:
            yield json.dumps(self.payload).encode("utf-8")

    def close(self):
        self.closed = True


def test_http_supplier_normalizes_read_only_catalog():
    calls = []

    def get(*args, **kwargs):
        calls.append((args, kwargs))
        return Response({"products": [{"id": "p1", "name": "Card", "price": "10.5", "currency": "rub", "available": 2}]})

    result = HTTPПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("api", "https://example.invalid/catalog", "secret"), get=get
    ).каталог_результат()
    assert result.состояние == СостояниеКаталога.УСПЕХ
    assert result.товары[0].цена_единицы == Decimal("10.5")
    assert calls[0][1]["timeout"] == (10.0, 1.0)
    assert calls[0][1]["allow_redirects"] is False
    assert calls[0][1]["stream"] is True
    assert calls[0][1]["headers"]["Authorization"] == "Bearer secret"


def test_supplier_health_probe_reads_only_one_bounded_catalog_page():
    calls = []
    response = Response({"products": []})
    settings = HTTPНастройкиПоставщика(
        "api", "https://example.invalid/catalog", monitor_interval_seconds=900
    )
    adapter = HTTPПоставщикТолькоЧтение(
        settings,
        get=lambda url, **kwargs: calls.append((url, kwargs)) or response,
    )

    assert adapter.проверить_доступность() is True
    assert len(calls) == 1
    assert calls[0][1]["allow_redirects"] is False
    assert calls[0][1]["stream"] is True
    assert response.closed


def test_supplier_health_probe_does_not_follow_redirects():
    response = Response({"products": []}, status_code=302)
    adapter = HTTPПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("api", "https://example.invalid/catalog"),
        get=lambda *_args, **_kwargs: response,
    )

    assert adapter.проверить_доступность() is False
    assert response.closed


def test_supplier_health_probe_rejects_oversized_first_page():
    response = Response({}, chunks=[b"x" * (128 * 1024 + 1)])
    adapter = HTTPПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("api", "https://example.invalid/catalog"),
        get=lambda *_args, **_kwargs: response,
    )

    assert adapter.проверить_доступность() is False
    assert response.closed


def test_littlefox_catalog_maps_confirmed_read_only_schema_and_auth():
    calls = []
    payload = {"ok": True, "data": {"items": [
        {"id": 42, "name": "Товар", "price": "199.00", "currency": "RUB", "stock": 12, "stock_unlimited": False}
    ], "page": 1, "limit": 100, "total": 1, "pages": 1, "has_more": False}}
    response = Response(payload)

    result = LittleFoxПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("LittleFox", "https://littlefox-api.ru/api/v1/products?page=1&limit=100&lang=ru&currency=RUB", "synthetic-token"),
        get=lambda *args, **kwargs: calls.append((args, kwargs)) or response,
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.УСПЕХ
    assert result.товары[0].идентификатор_товара == "42"
    assert result.товары[0].доступно == 12
    assert calls[0][1]["headers"] == {"Authorization": "Bearer synthetic-token"}
    assert calls[0][1]["allow_redirects"] is False
    assert response.closed


def test_littlefox_balance_reads_only_public_account_summary(monkeypatch):
    monkeypatch.setattr(supplier_http, "_BALANCE_LAST_REQUEST", {})
    calls = []
    response = Response({"ok": True, "data": {"telegram_id": "private", "username": "private",
        "currency": "RUB", "balance_kopeks": 100000, "held_kopeks": 19900,
        "limits": {"requests_per_minute": 60}}})
    client = LittleFoxПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("LittleFox", "https://littlefox-api.ru/api/v1/products", "test-balance-key"),
        get=lambda *a, **kw: calls.append((a, kw)) or response)
    assert client.баланс() == {"currency": "RUB", "available_minor": 100000, "held_minor": 19900,
                               "requests_per_minute": 60}
    assert calls[0][0] == ("https://littlefox-api.ru/api/v1/me?currency=RUB",)
    assert calls[0][1]["allow_redirects"] is False
    assert calls[0][1]["headers"] == {"Authorization": "Bearer test-balance-key"}
    assert response.closed
    with pytest.raises(supplier_http.SupplierBalanceRateLimit):
        client.баланс()
    assert len(calls) == 1


@pytest.mark.parametrize("url", ["https://example.invalid/api/v1/products",
                                  "https://littlefox-api.ru:444/api/v1/products",
                                  "https://littlefox-api.ru/api/v1/other"])
def test_littlefox_balance_refuses_untrusted_origin(url):
    calls = []
    client = LittleFoxПоставщикТолькоЧтение(HTTPНастройкиПоставщика("test", url, "test-key"),
                                          get=lambda *a, **kw: calls.append(a))
    with pytest.raises(ValueError):
        client.баланс()
    assert not calls


def test_littlefox_balance_handles_rate_limit_and_invalid_response(monkeypatch):
    monkeypatch.setattr(supplier_http, "_BALANCE_LAST_REQUEST", {})
    monkeypatch.setattr(supplier_http, "_ACCOUNT_RETRY_UNTIL", {})
    config = HTTPНастройкиПоставщика("LittleFox", "https://littlefox-api.ru/api/v1/products", "test-limit-key")
    response = Response({}, status_code=429)
    with pytest.raises(supplier_http.SupplierBalanceRateLimit):
        LittleFoxПоставщикТолькоЧтение(config, get=lambda *a, **kw: response).баланс()
    assert response.closed
    monkeypatch.setattr(supplier_http, "_BALANCE_LAST_REQUEST", {})
    monkeypatch.setattr(supplier_http, "_ACCOUNT_RETRY_UNTIL", {})
    invalid = Response({"ok": True, "data": {"currency": "USD", "balance_kopeks": True, "held_kopeks": 0}})
    with pytest.raises(ValueError):
        LittleFoxПоставщикТолькоЧтение(config, get=lambda *a, **kw: invalid).баланс()
    assert invalid.closed


def test_littlefox_history_filters_delivery_data_and_validates_pagination(monkeypatch):
    monkeypatch.setattr(supplier_http, "_BALANCE_LAST_REQUEST", {})
    monkeypatch.setattr(supplier_http, "_ACCOUNT_RETRY_UNTIL", {})
    row = {"id": "LF-ORDER-1", "product": {"id": 42, "name": "private name"}, "quantity": 1,
           "status": "delivered", "created_at": "2026-09-21 09:00:00", "total_kopeks": 19900,
           "charged_kopeks": 19900, "held_kopeks": 0, "refunded_kopeks": 0,
           "delivery_data": "sensitive delivery", "failure_message": "private error"}
    response = Response({"ok": True, "data": {"items": [row], "page": 1, "limit": 20,
                                             "has_more": True, "currency": "RUB"}})
    calls = []
    client = LittleFoxПоставщикТолькоЧтение(HTTPНастройкиПоставщика(
        "LittleFox", "https://littlefox-api.ru/api/v1/products", "test-history-key"),
        get=lambda *a, **kw: calls.append((a, kw)) or response)
    result = client.история("orders")
    assert result["has_more"] and result["items"][0]["created_at"] == "2026-09-21T09:00:00Z"
    assert "sensitive" not in repr(result) and "private" not in repr(result)
    assert calls[0][0] == ("https://littlefox-api.ru/api/v1/orders?page=1&limit=20&currency=RUB",)
    assert calls[0][1]["allow_redirects"] is False and response.closed
    with pytest.raises(supplier_http.SupplierBalanceRateLimit):
        client.история("orders", 2)
    assert len(calls) == 1


def test_littlefox_transaction_history_and_retry_after(monkeypatch):
    monkeypatch.setattr(supplier_http, "_BALANCE_LAST_REQUEST", {})
    monkeypatch.setattr(supplier_http, "_ACCOUNT_RETRY_UNTIL", {})
    config = HTTPНастройкиПоставщика("LittleFox", "https://littlefox-api.ru/api/v1/products", "test-tx-key")
    row = {"id": 1042, "type": "purchase", "order_id": "LF-ORDER-1", "amount_kopeks": -19900,
           "created_at": "2026-09-21 09:00:00"}
    response = Response({"ok": True, "data": {"items": [row], "page": 2, "limit": 50,
                                             "has_more": False, "currency": "USD"}})
    client = LittleFoxПоставщикТолькоЧтение(config, get=lambda *a, **kw: response)
    assert client.история("transactions", 2, "USD")["items"][0]["amount_minor"] == -19900
    monkeypatch.setattr(supplier_http, "_BALANCE_LAST_REQUEST", {})
    limited = Response({}, status_code=429, headers={"Retry-After": "120"})
    client = LittleFoxПоставщикТолькоЧтение(config, get=lambda *a, **kw: limited)
    with pytest.raises(supplier_http.SupplierBalanceRateLimit):
        client.история("transactions")
    with pytest.raises(supplier_http.SupplierBalanceRateLimit):
        client.баланс()
    assert limited.closed


def test_littlefox_http_date_blocks_account_requests(monkeypatch):
    from email.utils import formatdate
    from types import SimpleNamespace
    import supplier_retry_after

    # Значение Windows CI, при котором вычитание float давало 7200.000000000001.
    now = 2544.718
    monkeypatch.setattr(supplier_http, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(supplier_retry_after, "time", SimpleNamespace(time=lambda: 100.0))
    monkeypatch.setattr(supplier_http, "_BALANCE_LAST_REQUEST", {})
    monkeypatch.setattr(supplier_http, "_ACCOUNT_RETRY_UNTIL", {})
    config = HTTPНастройкиПоставщика("LittleFox", "https://littlefox-api.ru/api/v1/products", "test-date-key")
    response = Response({}, status_code=429, headers={"retry-after": formatdate(7300, usegmt=True)})
    calls = []
    client = LittleFoxПоставщикТолькоЧтение(config, get=lambda *a, **kw: calls.append(a) or response)
    with pytest.raises(supplier_http.SupplierBalanceRateLimit):
        client.баланс()
    with pytest.raises(supplier_http.SupplierBalanceRateLimit):
        client.история("orders")
    assert len(calls) == 1
    assert response.closed
    until = next(iter(supplier_http._ACCOUNT_RETRY_UNTIL.values()))
    assert until == now + 7200


@pytest.mark.parametrize("kind,page,currency", [("orders/1", 1, "RUB"), ("orders", 0, "RUB"),
                                                ("orders", True, "RUB"), ("orders", 1, "EUR")])
def test_littlefox_history_rejects_invalid_requests_before_network(kind, page, currency):
    calls = []
    client = LittleFoxПоставщикТолькоЧтение(HTTPНастройкиПоставщика(
        "LittleFox", "https://littlefox-api.ru/api/v1/products", "test-invalid-key"),
        get=lambda *a, **kw: calls.append(a))
    with pytest.raises(ValueError):
        client.история(kind, page, currency)
    assert not calls


def test_littlefox_catalog_preserves_public_category_and_plain_description():
    raw = {"id": 42, "name": "Товар", "price": "199.00", "currency": "RUB",
           "stock": 12, "stock_unlimited": False, "category": {"id": 3, "name": "Подписки"},
           "description": "Первая строка\nВторая строка", "description_html": "<strong>ignored</strong>"}
    item = LittleFoxCatalogAdapter().normalize_item("LittleFox", raw)
    assert (item.категория_id, item.категория_название) == ("3", "Подписки")
    assert item.описание == raw["description"]
    assert "ignored" not in item.описание


@pytest.mark.parametrize("metadata", [
    {"category": "unexpected"}, {"category": {"id": True}},
    {"category": {"name": 123}}, {"description": "x" * 8193},
    {"description": "bad" + chr(0)},
])
def test_littlefox_rejects_malformed_public_metadata(metadata):
    raw = {"id": 42, "name": "Товар", "price": "199", "currency": "RUB",
           "stock": 1, "stock_unlimited": False, **metadata}
    with pytest.raises(ValueError):
        LittleFoxCatalogAdapter().normalize_item("LittleFox", raw)


def test_littlefox_catalog_preserves_documented_wholesale_tiers():
    payload = {"ok": True, "data": {"items": [
        {"id": 42, "name": "Товар", "price": "199.00", "currency": "RUB", "stock": 12,
         "stock_unlimited": False, "wholesale_tiers": [
             {"min_quantity": 5, "unit_price": "179.00", "unit_price_kopeks": 17900, "currency": "RUB"},
         ]}
    ], "page": 1, "limit": 100, "total": 1, "pages": 1, "has_more": False}}
    result = LittleFoxПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("LittleFox", "https://littlefox-api.ru/api/v1/products?currency=RUB"),
        get=lambda *_args, **_kwargs: Response(payload),
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.УСПЕХ
    tier = result.товары[0].оптовые_цены[0]
    assert tier.минимальное_количество == 5
    assert tier.цена_единицы == Decimal("179.00")
    assert tier.валюта == "RUB"
    assert tier.цена_в_копейках == 17900


@pytest.mark.parametrize("tiers", ["invalid", [{"min_quantity": True, "unit_price": "5", "unit_price_kopeks": 500, "currency": "RUB"}]])
def test_littlefox_catalog_fails_closed_for_invalid_wholesale_tiers(tiers):
    payload = {"ok": True, "data": {"items": [
        {"id": 42, "name": "Товар", "price": "199.00", "currency": "RUB", "stock": 12,
         "stock_unlimited": False, "wholesale_tiers": tiers}
    ], "page": 1, "limit": 100, "total": 1, "pages": 1, "has_more": False}}

    result = LittleFoxПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("LittleFox", "https://littlefox-api.ru/api/v1/products?currency=RUB"),
        get=lambda *_args, **_kwargs: Response(payload),
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.товары == ()


def test_littlefox_catalog_fails_closed_when_wholesale_tier_currency_differs_from_item():
    payload = {"ok": True, "data": {"items": [
        {"id": 42, "name": "Товар", "price": "199.00", "currency": "RUB", "stock": 12,
         "stock_unlimited": False, "wholesale_tiers": [
             {"min_quantity": 5, "unit_price": "1.79", "unit_price_kopeks": 17900, "currency": "USD"},
         ]}
    ], "page": 1, "limit": 100, "total": 1, "pages": 1, "has_more": False}}

    result = LittleFoxПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("LittleFox", "https://littlefox-api.ru/api/v1/products?currency=RUB"),
        get=lambda *_args, **_kwargs: Response(payload),
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.товары == ()


def test_littlefox_rub_wholesale_price_must_match_exact_kopeks():
    payload = {"ok": True, "data": {"items": [
        {"id": 42, "name": "Товар", "price": "199.00", "currency": "RUB", "stock": 12,
         "stock_unlimited": False, "wholesale_tiers": [
             {"min_quantity": 5, "unit_price": "179.01", "unit_price_kopeks": 17900, "currency": "RUB"},
         ]}
    ], "page": 1, "limit": 100, "total": 1, "pages": 1, "has_more": False}}

    result = LittleFoxПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("LittleFox", "https://littlefox-api.ru/api/v1/products?currency=RUB"),
        get=lambda *_args, **_kwargs: Response(payload),
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.товары == ()


def test_littlefox_catalog_preserves_documented_unlimited_stock():
    payload = {"ok": True, "data": {"items": [
        {"id": 42, "name": "Товар", "price": "1.00", "currency": "RUB", "stock": None, "stock_unlimited": True}
    ], "page": 1, "limit": 100, "total": 1, "pages": 1, "has_more": False}}
    result = LittleFoxПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("LittleFox", "https://littlefox-api.ru/api/v1/products"),
        get=lambda *_args, **_kwargs: Response(payload),
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.УСПЕХ
    assert result.товары[0].доступно is None


def test_littlefox_catalog_fails_closed_when_more_pages_are_available():
    payload = {"ok": True, "data": {"items": [], "page": 1, "limit": 100, "total": 1, "pages": 2, "has_more": True}}
    result = LittleFoxПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("LittleFox", "https://littlefox-api.ru/api/v1/products"),
        get=lambda *_args, **_kwargs: Response(payload),
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert "ValueError" == result.ошибка


def test_littlefox_catalog_reads_all_documented_pages_and_checks_snapshot_totals():
    responses = {
        1: Response({"ok": True, "data": {"items": [
            {"id": 42, "name": "Первый", "price": "1.00", "currency": "RUB", "stock": 2, "stock_unlimited": False}
        ], "page": 1, "limit": 1, "total": 2, "pages": 2, "has_more": True}}),
        2: Response({"ok": True, "data": {"items": [
            {"id": 43, "name": "Второй", "price": "2.00", "currency": "RUB", "stock": 3, "stock_unlimited": False}
        ], "page": 2, "limit": 1, "total": 2, "pages": 2, "has_more": False}}),
    }
    calls = []

    def get(url, **kwargs):
        calls.append(url)
        page = int(dict(part.split("=") for part in url.split("?")[1].split("&"))["page"])
        return responses[page]

    adapter = LittleFoxCatalogAdapter(page_size=1, max_pages=3)
    result = LittleFoxПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("LittleFox", "https://littlefox-api.ru/api/v1/products?lang=ru&currency=RUB"),
        get=get,
        adapter=adapter,
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.УСПЕХ
    assert [item.идентификатор_товара for item in result.товары] == ["42", "43"]
    assert len(calls) == 2
    assert "page=1" in calls[0] and "limit=1" in calls[0]
    assert "page=2" in calls[1] and "limit=1" in calls[1]
    assert all(response.closed for response in responses.values())


def test_littlefox_catalog_rejects_page_drift_and_closes_all_responses():
    first = Response({"ok": True, "data": {"items": [], "page": 1, "limit": 1, "total": 2, "pages": 2, "has_more": True}})
    second = Response({"ok": True, "data": {"items": [], "page": 2, "limit": 1, "total": 3, "pages": 3, "has_more": True}})
    calls = iter((first, second))
    result = LittleFoxПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("LittleFox", "https://littlefox-api.ru/api/v1/products"),
        get=lambda *_args, **_kwargs: next(calls),
        adapter=LittleFoxCatalogAdapter(page_size=1, max_pages=3),
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.товары == ()
    assert first.closed and second.closed


def test_littlefox_catalog_fails_closed_when_pagination_cap_is_reached():
    response = Response({"ok": True, "data": {"items": [], "page": 1, "limit": 1, "total": 2, "pages": 2, "has_more": True}})
    result = LittleFoxПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("LittleFox", "https://littlefox-api.ru/api/v1/products"),
        get=lambda *_args, **_kwargs: response,
        adapter=LittleFoxCatalogAdapter(page_size=1, max_pages=1),
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.товары == ()
    assert response.closed


def test_littlefox_page_size_is_within_documented_bounds():
    with pytest.raises(ValueError):
        LittleFoxCatalogAdapter(page_size=101)


def test_littlefox_complete_catalog_must_start_at_first_page():
    with pytest.raises(ValueError, match="страницы 1"):
        LittleFoxCatalogAdapter().catalog_page_urls(
            HTTPНастройкиПоставщика("LittleFox", "https://littlefox-api.ru/api/v1/products?page=2")
        )


def test_http_supplier_errors_are_fail_closed():
    def get(*args, **kwargs):
        raise TimeoutError("offline")

    result = HTTPПоставщикТолькоЧтение(HTTPНастройкиПоставщика("api", "https://example.invalid"), get=get).каталог_результат()
    assert result.состояние == СостояниеКаталога.ОШИБКА


def test_supplier_rejects_non_https_url():
    with pytest.raises(ValueError):
        HTTPНастройкиПоставщика("api", "http://example.invalid/catalog")


@pytest.mark.parametrize(
    "url",
    (
        "https://synthetic-user@example.invalid/catalog",
        "https://synthetic-user:synthetic-password@example.invalid/catalog",
    ),
)
def test_supplier_rejects_credentials_embedded_in_catalog_url(url):
    with pytest.raises(ValueError, match="встроенные credentials") as error:
        HTTPНастройкиПоставщика("api", url)

    assert "synthetic-password" not in str(error.value)


def test_http_supplier_rejects_duplicate_ids_fail_closed():
    def get(*args, **kwargs):
        return Response({"products": [
            {"id": "p1", "name": "A", "price": "1", "currency": "rub", "available": 1},
            {"id": "p1", "name": "B", "price": "2", "currency": "rub", "available": 1},
        ]})

    result = HTTPПоставщикТолькоЧтение(HTTPНастройкиПоставщика("api", "https://example.invalid"), get=get).каталог_результат()
    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.товары == ()
    assert result.ошибка == "ValueError"


def test_http_supplier_rejects_duplicate_json_keys_fail_closed():
    response = Response(
        [],
        chunks=[b'{"products":[{"id":"first","id":"second","name":"Card",'
                b'"price":"1","currency":"RUB","available":1}]}'],
    )
    result = HTTPПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("api", "https://example.invalid"),
        get=lambda *_args, **_kwargs: response,
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.товары == ()
    assert result.ошибка == "ValueError"
    assert response.closed


@pytest.mark.parametrize(
    "price",
    ("1e1001", "1e-1001", "12345678901234567890123456789"),
)
def test_http_supplier_rejects_price_outside_shared_monetary_range(price):
    row = {"id": "p1", "name": "Card", "price": price, "currency": "RUB", "available": 1}
    response = Response({"products": [row]})

    result = HTTPПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("api", "https://example.invalid/catalog"),
        get=lambda *_args, **_kwargs: response,
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.товары == ()
    assert result.ошибка == "ValueError"
    assert response.closed


def test_http_supplier_rejects_redirect_response_even_with_valid_json_body():
    def get(*args, **kwargs):
        return Response({"products": [{"id": "p1", "name": "Card", "price": "1", "currency": "RUB", "available": 1}]}, status_code=302)

    result = HTTPПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("api", "https://example.invalid/catalog", "synthetic-token"),
        get=get,
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.товары == ()
    assert result.ошибка == "ValueError"


def test_http_supplier_rejects_bool_available_and_incomplete_rows():
    payloads = [
        [{"id": "p1", "name": "A", "price": "1", "currency": "rub", "available": True}],
        [{"id": "p1", "name": "A", "price": "1", "currency": "rub"}],
    ]
    for products in payloads:
        def get(*args, **kwargs):
            return Response({"products": products})

        result = HTTPПоставщикТолькоЧтение(HTTPНастройкиПоставщика("api", "https://example.invalid"), get=get).каталог_результат()
        assert result.состояние == СостояниеКаталога.ОШИБКА
        assert result.товары == ()


def test_http_supplier_rejects_oversized_declared_body_before_consuming_chunks():
    response = Response(
        [], headers={"Content-Length": str(2 * 1024 * 1024 + 1)}, chunks=[b"must not be read"]
    )

    result = HTTPПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("api", "https://example.invalid"),
        get=lambda *_args, **_kwargs: response,
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.товары == ()
    assert result.ошибка == "ValueError"
    assert response.closed


def test_http_supplier_stops_chunked_body_at_size_limit_and_closes_response():
    response = Response(
        [],
        chunks=[b"x" * (1024 * 1024), b"y" * (1024 * 1024), b"z"],
    )

    result = HTTPПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("api", "https://example.invalid"),
        get=lambda *_args, **_kwargs: response,
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.товары == ()
    assert result.ошибка == "ValueError"
    assert response.closed


def test_http_supplier_rejects_too_many_items_without_partial_success():
    products = [
        {"id": f"p{i}", "name": "Card", "price": "1", "currency": "RUB", "available": 1}
        for i in range(10_001)
    ]
    response = Response({"products": products})

    result = HTTPПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("api", "https://example.invalid"),
        get=lambda *_args, **_kwargs: response,
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.товары == ()
    assert result.ошибка == "ValueError"
    assert response.closed


@pytest.mark.parametrize("field", ("id", "name", "currency"))
@pytest.mark.parametrize("invalid_value", (None, 7))
def test_http_supplier_rejects_non_string_required_text_fields(field, invalid_value):
    row = {"id": "p1", "name": "Card", "price": "1", "currency": "RUB", "available": 1}
    row[field] = invalid_value

    result = HTTPПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("api", "https://example.invalid"),
        get=lambda *_args, **_kwargs: Response({"products": [row]}),
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.товары == ()


def test_http_supplier_error_does_not_expose_exception_details():
    def get(*args, **kwargs):
        raise RuntimeError("token=PRIVATE_SECRET https://example.invalid/?secret=PRIVATE_SECRET")

    result = HTTPПоставщикТолькоЧтение(HTTPНастройкиПоставщика("api", "https://example.invalid"), get=get).каталог_результат()
    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.ошибка == "RuntimeError"
    assert "PRIVATE_SECRET" not in result.ошибка


def test_http_supplier_closes_response_and_hides_stream_exception_details():
    def chunks():
        yield b'{"products":'
        raise TimeoutError("synthetic-token leaked by provider stream")

    response = Response([], chunks=chunks())
    result = HTTPПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("api", "https://example.invalid/catalog", "synthetic-token"),
        get=lambda *_args, **_kwargs: response,
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.товары == ()
    assert result.ошибка == "TimeoutError"
    assert "synthetic-token" not in result.ошибка
    assert "leaked by provider stream" not in result.ошибка
    assert response.closed


def test_http_supplier_enforces_total_deadline_during_trickled_response(monkeypatch):
    import supplier_http

    clock = {"now": 0.0}
    monkeypatch.setattr(supplier_http.time, "monotonic", lambda: clock["now"])
    yielded = []

    def chunks():
        for value in json.dumps({"products": []}).encode("utf-8"):
            clock["now"] += 0.25
            yielded.append(value)
            yield bytes((value,))

    response = Response([], chunks=chunks())
    result = HTTPПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("api", "https://example.invalid/catalog", таймаут_сек=1.0),
        get=lambda *_args, **_kwargs: response,
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.товары == ()
    assert result.ошибка == "TimeoutError"
    assert len(yielded) < len(json.dumps({"products": []}).encode("utf-8"))
    assert response.closed


@pytest.mark.parametrize("body", (b"\xff", b'{"products":'))
def test_http_supplier_closes_response_on_invalid_utf8_or_json(body):
    response = Response([], chunks=[body])
    result = HTTPПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("api", "https://example.invalid/catalog"),
        get=lambda *_args, **_kwargs: response,
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.товары == ()
    assert result.ошибка in {"UnicodeDecodeError", "JSONDecodeError"}
    assert response.closed

@pytest.mark.parametrize(
    "url",
    (
        "https://example.invalid:abc/catalog",
        "https://example.invalid:99999/catalog",
        "https://example.invalid:/catalog",
        "https://[::1/catalog",
        "https:///catalog",
    ),
)
def test_supplier_rejects_malformed_https_authority_before_request(url):
    called = []
    with pytest.raises(ValueError):
        settings = HTTPНастройкиПоставщика("api", url)
        HTTPПоставщикТолькоЧтение(settings, get=lambda *_a, **_k: called.append(True)).каталог_результат()
    assert called == []

@pytest.mark.parametrize("status_code", (301, 302, 303, 307, 308))
def test_http_supplier_never_follows_any_redirect_status_with_credentials(status_code):
    calls = []
    response = Response({"products": [{"id": "p1", "name": "Card", "price": "1", "currency": "RUB", "available": 1}]}, status_code=status_code)

    def get(url, **kwargs):
        calls.append((url, kwargs))
        return response

    result = HTTPПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("api", "https://supplier.example/catalog", "synthetic-token"),
        get=get,
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.товары == ()
    assert len(calls) == 1
    assert calls[0][0] == "https://supplier.example/catalog"
    assert calls[0][1]["allow_redirects"] is False
    assert calls[0][1]["headers"]["Authorization"] == "Bearer synthetic-token"
    assert response.closed


def test_supplier_http_accepts_custom_read_only_adapter_for_nested_payload_and_fields():
    from supplier_http import DefaultSupplierAdapter

    class VendorAdapter(DefaultSupplierAdapter):
        def extract_rows(self, payload):
            return payload["data"]["items"]

        def normalize_item(self, source, raw):
            return super().normalize_item(source, {
                "id": raw["sku"], "name": raw["title"], "price": raw["amount"],
                "currency": raw["currency_code"], "available": raw["stock"],
            })

    payload = {"data": {"items": [{
        "sku": "sku-7", "title": "Card", "amount": "12.50",
        "currency_code": "RUB", "stock": 4,
    }]}}
    result = HTTPПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("vendor", "https://example.invalid/catalog"),
        get=lambda *_a, **_k: Response(payload),
        adapter=VendorAdapter(),
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.УСПЕХ
    assert result.товары[0].идентификатор_товара == "sku-7"
    assert result.товары[0].доступно == 4


def test_supplier_http_adapter_builds_auth_headers_without_changing_transport_policy():
    from supplier_http import DefaultSupplierAdapter

    class HeaderAdapter(DefaultSupplierAdapter):
        def build_headers(self, settings):
            return {"X-Api-Key": settings.токен, "Accept": "application/json"}

    calls = []
    result = HTTPПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("vendor", "https://example.invalid/catalog", "synthetic-key"),
        get=lambda url, **kwargs: calls.append((url, kwargs)) or Response({"products": []}),
        adapter=HeaderAdapter(),
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.УСПЕХ
    assert calls[0][1]["headers"] == {"X-Api-Key": "synthetic-key", "Accept": "application/json"}
    assert calls[0][1]["allow_redirects"] is False
    assert calls[0][1]["stream"] is True

@pytest.mark.parametrize(
    "headers",
    (
        {"X-Api-Key\r\nInjected": "value"},
        {"X-Api-Key": "value\r\nInjected: yes"},
        {"X-Api-Key": 7},
    ),
)
def test_supplier_adapter_rejects_malformed_headers_before_get(headers):
    class HeaderAdapter:
        def build_headers(self, _settings):
            return headers

    calls = []
    result = HTTPПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("vendor", "https://example.invalid/catalog"),
        get=lambda *_a, **_k: calls.append(True),
        adapter=HeaderAdapter(),
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert calls == []
    assert result.ошибка == "ValueError"


def test_configurable_json_adapter_maps_nested_rows_and_vendor_field_names():
    from supplier_http import JSONFieldMapSupplierAdapter

    adapter = JSONFieldMapSupplierAdapter(
        rows_path=("data", "items"),
        id_field="sku", name_field="title", price_field="amount",
        currency_field="currency_code", available_field="stock",
        auth_header="X-Api-Key", auth_prefix="",
    )
    payload = {"data": {"items": [{
        "sku": "sku-9", "title": "Booster", "amount": "7.25",
        "currency_code": "RUB", "stock": 3,
    }]}}
    calls = []
    result = HTTPПоставщикТолькоЧтение(
        HTTPНастройкиПоставщика("vendor", "https://example.invalid/catalog", "runtime-key"),
        get=lambda url, **kwargs: calls.append((url, kwargs)) or Response(payload),
        adapter=adapter,
    ).каталог_результат()

    assert result.состояние == СостояниеКаталога.УСПЕХ
    assert result.товары[0].идентификатор_товара == "sku-9"
    assert result.товары[0].цена_единицы == Decimal("7.25")
    assert calls[0][1]["headers"]["X-Api-Key"] == "runtime-key"

@pytest.mark.parametrize(
    "changes",
    (
        {"rows_path": ("data", "")},
        {"id_field": ""},
        {"auth_header": "X-Key\r\nInjected"},
        {"auth_prefix": "Bearer\r\nInjected: yes"},
    ),
)
def test_json_field_map_adapter_rejects_invalid_configuration(changes):
    from supplier_http import JSONFieldMapSupplierAdapter

    with pytest.raises(ValueError):
        JSONFieldMapSupplierAdapter(**changes)
