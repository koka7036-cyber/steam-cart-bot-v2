"""Объединённый отчёт использует только чтение и никогда не разрешает выдачу."""
from unittest.mock import Mock

import pytest

from product_model import Product
from services.digital_review_staging import DigitalReviewStaging, ReviewConflict
from services.sqlite_trading_read_model import ОстаткиТовараЯдра


def fixture(platform="FunPay", *, paid=True, sales=2, available=6):
    order = "ABCD" if platform == "FunPay" else "deal-1"
    lot = "123" if platform == "FunPay" else "item-1"
    records = {
        ("FunPay", "ABCD"): {"funpay_order_number": "ABCD", "status": "awaiting_input"},
        ("Playerok", "deal-1"): {"deal_id": "deal-1", "item_id": "item-1", "platform_status": "paid",
                                  "fulfillment_status": "needs_review", "sets": None},
    }
    product = Product(product_id="key-1", category="keys", name="Ключ", source="local",
                      source_product_id="src", purchase_price=1, sale_price=2, currency="RUB",
                      quantity=7, delivery_method="key", risk_level="low", catalog_active=True,
                      funpay_lot_id="123", funpay_units_per_item=3,
                      playerok_item_id="item-1", playerok_units_per_item=3)
    funpay = Mock(return_value={"оплата": paid, "продаж": sales if paid else None})
    playerok = Mock(return_value={"подтверждено": paid})
    stock = Mock(return_value=ОстаткиТовараЯдра("key-1", available, 2, 0, 1))
    service = DigitalReviewStaging(read_record=lambda p, i: records.get((p, i)),
                                   read_catalog=lambda: (product,), read_stock=stock,
                                   read_funpay=funpay, read_playerok=playerok)
    common = {"площадка": platform, "заказ_id": order}
    version = service.operate(common | {"action": "status"})["версия"]
    saved = service.operate(common | {"action": "save", "версия": version, "лот_id": lot,
                                      "продаж": 2, "подтверждение": True})
    request = common | {"action": "report", "версия": saved["версия"]}
    return service, request, records, funpay, playerok, stock


@pytest.mark.parametrize(("platform", "paid", "sales", "available", "status"), [
    ("FunPay", True, 2, 6, "ручная_проверка"),
    ("FunPay", True, 3, 6, "число_не_совпало"),
    ("FunPay", False, 2, 6, "оплата_не_подтверждена"),
    ("FunPay", True, 2, 5, "недостаточно_на_складе"),
    ("Playerok", True, 2, 6, "ручная_проверка"),
])
def test_report_is_read_only(platform, paid, sales, available, status):
    service, request, _, funpay, playerok, stock = fixture(platform, paid=paid, sales=sales, available=available)
    before = tuple(service._memory.iterdump())
    report = service.operate(request)
    assert report["статус"] == status
    assert report["оплата_подтверждена"] is paid
    assert report["лот_подтвержден"] is (paid and platform == "Playerok")
    assert report["продаж_площадки"] == (sales if paid and platform == "FunPay" else None)
    assert report["число_совпало"] is ((sales == 2) if paid and platform == "FunPay" else None)
    assert report["отметка"]["продаж"] == 2
    assert report["склад"]["требуется"] == 6
    assert report["склад"]["достаточно"] is (available >= 6)
    assert report["выдача_разрешена"] is False
    assert tuple(service._memory.iterdump()) == before
    (funpay if platform == "FunPay" else playerok).assert_called_once()
    stock.assert_called_once_with("key-1")


def test_stale_version_never_contacts_marketplace():
    service, request, records, funpay, _, stock = fixture()
    records[("FunPay", "ABCD")]["changed"] = True
    with pytest.raises(ReviewConflict):
        service.operate(request)
    funpay.assert_not_called()
    stock.assert_not_called()


@pytest.mark.parametrize("phase", ["marketplace", "stock"])
def test_context_change_during_read_rejected(phase):
    service, request, records, funpay, _, stock = fixture()
    if phase == "marketplace":
        def change(*_):
            records[("FunPay", "ABCD")]["changed"] = True
            return {"оплата": True, "продаж": 2}
        funpay.side_effect = change
    else:
        def change(*_):
            records[("FunPay", "ABCD")]["changed"] = True
            return ОстаткиТовараЯдра("key-1", 6, 0, 0, 0)
        stock.side_effect = change
    with pytest.raises(ReviewConflict):
        service.operate(request)


def test_missing_or_invalid_stock_never_produces_ready_report():
    service, request, _, _, _, stock = fixture()
    stock.return_value = ОстаткиТовараЯдра("other", 100, 0, 0, 0)
    with pytest.raises(RuntimeError):
        service.operate(request)


@pytest.mark.parametrize("extra", [{"версия": "bad"}, {"лишнее": True}])
def test_report_requires_exact_request_fields(extra):
    service, request, _, funpay, _, _ = fixture()
    with pytest.raises(ValueError):
        service.operate(request | extra)
    funpay.assert_not_called()
