from decimal import Decimal

from supplier_http import HTTPНастройкиПоставщика, HTTPПоставщикТолькоЧтение
from supplier_model import СостояниеКаталога
import pytest


class Response:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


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
    assert calls[0][1]["timeout"] == 10.0
    assert calls[0][1]["headers"]["Authorization"] == "Bearer secret"


def test_http_supplier_errors_are_fail_closed():
    def get(*args, **kwargs):
        raise TimeoutError("offline")

    result = HTTPПоставщикТолькоЧтение(HTTPНастройкиПоставщика("api", "https://example.invalid"), get=get).каталог_результат()
    assert result.состояние == СостояниеКаталога.ОШИБКА


def test_supplier_rejects_non_https_url():
    with pytest.raises(ValueError):
        HTTPНастройкиПоставщика("api", "http://example.invalid/catalog")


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


def test_http_supplier_error_does_not_expose_exception_details():
    def get(*args, **kwargs):
        raise RuntimeError("token=PRIVATE_SECRET https://example.invalid/?secret=PRIVATE_SECRET")

    result = HTTPПоставщикТолькоЧтение(HTTPНастройкиПоставщика("api", "https://example.invalid"), get=get).каталог_результат()
    assert result.состояние == СостояниеКаталога.ОШИБКА
    assert result.ошибка == "RuntimeError"
    assert "PRIVATE_SECRET" not in result.ошибка
