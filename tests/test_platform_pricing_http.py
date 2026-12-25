"""Контракт сравнения цен и HTTP панели без торговых операций."""
from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal
from http.client import HTTPConnection
import json
import threading
from urllib.parse import urlencode

import pytest

from platform_pricing_preview import build_platform_pricing_preview
from product_model import Product
from services.platform_pricing_http import parse_query, validate_response
from web_dashboard import создать_сервер


TOKEN = "test-dashboard-token-0123456789012345"
PARAMS = {"mode": "safe", "margin": "0.2", "supplier_fee": "0", "max_change": "100",
          "funpay_fee": "0.1", "playerok_fee": "0.2", "limit": "1"}


def payload():
    product = Product("p1", "keys", "Ключ", "local", "source", Decimal("50"),
                      Decimal("60"), "RUB", 1, "key", "low")
    return build_platform_pricing_preview(
        [product], "not-used", mode="safe", margin="0.2",
        sale_fees={"FunPay": "0.1", "Playerok": "0.2"},
        supplier_fee="0", max_change_percent="100", limit=1, history_records=[],
    )


def test_parse_query_preserves_per_platform_fees_and_limit():
    assert parse_query(urlencode(PARAMS)) == (
        1, "safe", Decimal("0.2"), {"FunPay": Decimal("0.1"), "Playerok": Decimal("0.2")},
        Decimal("0"), Decimal("100"),
    )
    without_limit = {k: v for k, v in PARAMS.items() if k != "limit"}
    assert parse_query(urlencode(without_limit))[0] == 50


@pytest.mark.parametrize("changes", [
    {"mode": "aggressive"}, {"margin": "NaN"}, {"margin": "0.8"},
    {"funpay_fee": "-1"}, {"playerok_fee": "1"}, {"supplier_fee": "1e9"},
    {"max_change": "101"}, {"limit": "0"}, {"limit": "101"},
    {"limit": "١"}, {"extra": "1"}, {"margin": ""}, {"margin": "9" * 129},
])
def test_parse_query_rejects_invalid_values(changes):
    with pytest.raises(ValueError):
        parse_query(urlencode({**PARAMS, **changes}))


def test_parse_query_rejects_duplicates_missing_and_malformed():
    query = urlencode(PARAMS)
    for invalid in (query + "&mode=safe", query + "&limit=1",
                    urlencode({k: v for k, v in PARAMS.items() if k != "mode"}),
                    "mode", query + "&broken"):
        with pytest.raises(ValueError):
            parse_query(invalid)


def test_validate_response_checks_pair_and_fee():
    data = payload()
    fees = {"FunPay": Decimal("0.1"), "Playerok": Decimal("0.2")}
    assert validate_response(data, 1, "safe", fees) == data
    cases = []
    bad = deepcopy(data)
    bad["строки"].pop()
    cases.append(bad)
    bad = deepcopy(data)
    bad["строки"][1]["товар_id"] = "other"
    cases.append(bad)
    bad = deepcopy(data)
    bad["строки"][1]["комиссия_продажи"] = "0.1"
    cases.append(bad)
    bad = deepcopy(data)
    bad["строки"][0]["статус"] = "остановить"
    cases.append(bad)
    bad = deepcopy(data)
    bad["строки"][0]["снимок_utc"] = "yesterday"
    cases.append(bad)
    bad = deepcopy(data)
    bad["строки"][0]["название"] = "x" * 201
    cases.append(bad)
    for bad in cases:
        with pytest.raises(ValueError):
            validate_response(bad, 1, "safe", fees)


@contextmanager
def server_with(provider):
    server = создать_сервер(lambda: None, TOKEN, порт=0, поставщик_сравнения_цен=provider)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def request(port, query, token=TOKEN):
    connection = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        headers = {} if token is None else {"Authorization": "Bearer " + token}
        connection.request("GET", "/api/platform-pricing-preview?" + query, headers=headers)
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def test_http_auth_validation_and_success():
    calls = []

    def provider(*args):
        calls.append(args)
        return payload()

    with server_with(provider) as port:
        query = urlencode(PARAMS)
        assert request(port, query, None)[0] == 401
        assert request(port, query, "wrong")[0] == 401
        assert request(port, query + "&mode=safe")[0] == 400
        assert request(port, urlencode({**PARAMS, "playerok_fee": "NaN"}))[0] == 400
        assert calls == []
        status, body = request(port, query)
        assert status == 200
        data = json.loads(body)
        assert [row["площадка"] for row in data["строки"]] == ["FunPay", "Playerok"]
        assert len(calls) == 1
        assert calls[0] == parse_query(query)


def test_http_rejects_corrupted_provider_response_without_leaking_details():
    bad = payload()
    bad["строки"][1]["товар_id"] = "private-value"
    with server_with(lambda *_: bad) as port:
        status, body = request(port, urlencode(PARAMS))
        assert status == 503
        assert b"private-value" not in body
