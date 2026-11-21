from decimal import Decimal
from unittest.mock import Mock

import pytest
import requests

from funpay_market_adapter import получить_снимок_funpay
from market_model import РыночноеПредложение, СнимокРынка


def _row(lot_id="123", price="1 234,50 ₽", amount="7"):
    return (
        f'<a class="tc-item" href="https://funpay.com/lots/offer?id={lot_id}">'
        f'<div class="tc-price">{price}</div>'
        f'<div class="tc-amount">{amount}</div></a>'
    )


def _session(body, status=200):
    session = Mock(spec=requests.Session)
    session.get.return_value = Mock(status_code=status, text=body)
    return session


def test_readonly_snapshot_uses_explicit_product_mapping_and_session():
    session = _session('<div class="tc">' + _row() + _row("999", "10 $", "2") + "</div>")

    snapshot = получить_снимок_funpay(session, " product-1 ", "42", {"123"})

    assert snapshot == СнимокРынка(
        "product-1",
        (РыночноеПредложение("FunPay", "123", "product-1", Decimal("1234.50"), "RUB", 7),),
    )
    session.get.assert_called_once_with(
        "https://funpay.com/lots/42/trade", timeout=15, allow_redirects=False
    )
    session.post.assert_not_called()
    session.put.assert_not_called()
    session.delete.assert_not_called()
    session.patch.assert_not_called()


@pytest.mark.parametrize(
    ("raw", "price", "currency"),
    [("12.34 USD", "12.34", "USD"), ("9,50 €", "9.50", "EUR"), ("20 руб", None, None)],
)
def test_currency_normalization_and_unknown_currency(raw, price, currency):
    session = _session('<div class="tc">' + _row(price=raw) + "</div>")
    if price is None:
        with pytest.raises(ValueError, match="цена или валюта"):
            получить_снимок_funpay(session, "product", "42", {"123"})
    else:
        offer = получить_снимок_funpay(session, "product", "42", {"123"}).предложения[0]
        assert offer.цена == Decimal(price)
        assert offer.валюта == currency


def test_unmapped_lot_is_not_assigned_to_the_product():
    session = _session('<div class="tc">' + _row("999") + "</div>")

    assert получить_снимок_funpay(session, "product", "42", {"123"}).предложения == ()


def test_снимок_funpay_не_сравнивает_цены_разных_валют():
    session = _session('<div class="tc">' + _row("123", "10 $") + _row("999", "100 ₽") + "</div>")

    snapshot = получить_снимок_funpay(session, "product", "42", {"123", "999"})

    assert snapshot.количество_предложений == 2
    with pytest.raises(ValueError, match="валют"):
        _ = snapshot.минимальная_цена


def test_quantity_with_grouping_is_normalized():
    session = _session('<div class="tc">' + _row(amount="1\u00a0234") + "</div>")
    assert получить_снимок_funpay(session, "product", "42", {"123"}).предложения[0].количество == 1234


@pytest.mark.parametrize(
    "row",
    [
        _row(price="-1 ₽"),
        _row(price="NaN ₽"),
        _row(amount="0"),
        _row(amount="unknown"),
        _row().replace('<div class="tc-amount">7</div>', ""),
        _row().replace("https://funpay.com/lots/offer?id=123", "https://example.com/lots/offer?id=123"),
        _row() + _row(),
    ],
)
def test_invalid_or_duplicate_offers_are_rejected(row):
    session = _session('<div class="tc">' + row + "</div>")
    with pytest.raises(ValueError):
        получить_снимок_funpay(session, "product", "42", {"123"})


@pytest.mark.parametrize("mapping", [set(), {"x"}, {""}])
def test_missing_or_invalid_explicit_mapping_is_rejected_before_request(mapping):
    session = _session("")
    with pytest.raises(ValueError, match="сопоставление"):
        получить_снимок_funpay(session, "product", "42", mapping)
    session.get.assert_not_called()


def test_unrecognized_page_and_redirect_do_not_produce_empty_snapshot():
    with pytest.raises(ValueError, match="таблицу"):
        получить_снимок_funpay(_session("<html>login</html>"), "product", "42", {"123"})
    with pytest.raises(ValueError, match="HTTP"):
        получить_снимок_funpay(_session("", status=302), "product", "42", {"123"})


def test_http_errors_are_propagated():
    session = _session("")
    session.get.return_value.raise_for_status.side_effect = requests.HTTPError("503")
    with pytest.raises(requests.HTTPError, match="503"):
        получить_снимок_funpay(session, "product", "42", {"123"})
