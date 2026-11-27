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
