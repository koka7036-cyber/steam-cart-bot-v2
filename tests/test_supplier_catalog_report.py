from decimal import Decimal

import pytest

from services.supplier_catalog_report import catalog_supplier_report
from supplier_model import ТоварПоставщика, СтупеньОптовойЦены


def candidate(source="A", external_id="one", **changes):
    return dict(catalog_source=source, external_id=external_id, sale_price="100",
                sale_currency="RUB", lead_hours="2", success="0.98",
                returns="0.01", risk="0.02", **changes)


def test_catalog_prices_stock_and_tiers_override_saved_values():
    calls = []
    tier = СтупеньОптовойЦены(3, Decimal("60"), "RUB", 6000)
    def read(source):
        calls.append(source)
        return (ТоварПоставщика(source, "one", "Товар", Decimal("70"), "RUB", 5, (tier,)),)
    raw = candidate(price="1", available=999, supplier="Другое имя")
    report = catalog_supplier_report([raw], read, 3)
    assert calls == ["A"]
    assert report["строки"][0]["себестоимость"] == "180"
    assert report["строки"][0]["остаток"] == 5
    assert report["строки"][0]["рекомендован"]
    assert raw["price"] == "1"


def test_catalog_read_once_and_unknown_stock_not_recommended():
    calls = []
    def read(source):
        calls.append(source)
        return tuple(ТоварПоставщика(source, key, key, Decimal("20"), "RUB", None)
                     for key in ("one", "two"))
    result = catalog_supplier_report([candidate(), candidate(external_id="two")], read)
    assert calls == ["A"]
    assert all(not row["рекомендован"] and not row["остаток_подтверждён"] for row in result["строки"])


def test_reports_are_separate_per_product_and_read_each_source_once():
    calls = []
    def read(source):
        calls.append(source)
        return tuple(ТоварПоставщика(source, key, key, Decimal("20"), "RUB", 5)
                     for key in ("one", "two"))
    rows = [dict(candidate(), product_id="game-1"),
            dict(candidate(external_id="two"), product_id="game-2", sale_price="200"),
            dict(candidate(source="B"), product_id="game-1")]
    report = catalog_supplier_report(rows, read, 2)
    assert calls == ["A", "B"]
    assert "строки" not in report
    groups = {group["product_id"]: group["отчёт"] for group in report["группы"]}
    assert len(groups["game-1"]["строки"]) == 2
    assert groups["game-1"]["цена_продажи"] == "100"
    assert groups["game-2"]["цена_продажи"] == "200"
    assert groups["game-2"]["строки"][0]["рекомендован"]


@pytest.mark.parametrize("rows", [
    [candidate(external_id="missing")], [candidate(), candidate()],
    [{"catalog_source": "A"}], [candidate(source="B")],
])
def test_invalid_or_mismatched_mapping_fails_closed(rows):
    def read(source):
        return (ТоварПоставщика("A", "one", "Товар", Decimal("20"), "RUB", 5),)
    with pytest.raises(ValueError):
        catalog_supplier_report(rows, read)


def test_catalog_failure_does_not_fall_back_to_saved_price():
    def read(source):
        raise RuntimeError("unavailable")
    with pytest.raises(RuntimeError):
        catalog_supplier_report([candidate(price="1", available=99)], read)


def test_demo_catalog_endpoint_requires_auth_and_recalculates():
    import json
    import threading
    import urllib.error
    import urllib.request
    from dashboard_demo import создать_демо_сервер, _ДЕМО_ТОКЕН

    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/suppliers/catalog-report?quantity=3"
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url, timeout=5)
        assert error.value.code == 401
        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {_ДЕМО_ТОКЕН}"})
        with urllib.request.urlopen(request, timeout=5) as response:
            report = json.load(response)
        assert report["количество"] == 3
        assert report["строки"][0]["рекомендован"]
        assert report["строки"][1]["состояние"] == "Недостаточно товара"
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
