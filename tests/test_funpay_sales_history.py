"""Чтение продаж FunPay на синтетических страницах без сети."""
import json
from types import SimpleNamespace

import pytest

from services.funpay_sales_history import разобрать_продажи_funpay, поставщик_истории_продаж_funpay


def card(identity="ABCD1234", status="info", price="1 234,50 ₽", date="Сегодня, 14:30"):
    return (f'<a class="tc-item {status}" href="/orders/{identity}/">'
            f'<div class="tc-order">#{identity}</div><div class="tc-price">{price}</div>'
            f'<div class="tc-date-time">{date}</div>'
            '<div class="media-user-name">private-buyer</div>'
            '<div class="order-desc">private-description</div></a>')


def page(cards="", cursor=None, owner=42):
    more = f'<input type="hidden" name="continue" value="{cursor}">' if cursor else ""
    return (f'<html><body data-app-data=\'{{"userId":{owner}}}\'>'
            '<div class="user-link-name">private-seller</div>'
            '<h1 class="page-header page-header-no-hr">Мои продажи</h1>'
            f'{cards}{more}</body></html>')


class Response:
    status_code = 200
    def __init__(self, value):
        self.body = value.encode("utf-8")
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def iter_content(self, size):
        yield self.body


class Session:
    def __init__(self, first, second):
        self.first, self.second, self.calls = first, second, []
        self.cookies = SimpleNamespace(set=lambda *args, **kwargs: self.calls.append(("cookie", args[0])))
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        return Response(self.first)
    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        return Response(self.second)


def test_parse_statuses_and_redact_private_fields():
    result = разобрать_продажи_funpay(page(
        card() + card("CLOSED12", "", "2.5 USD") + card("REFUND12", "warning", "30 €"), "NEXT1234",
    ))
    assert [row["статус"] for row in result["заказы"]] == ["paid", "closed", "refunded"]
    assert result["заказы"][0]["сумма"] == "1234.50"
    assert result["заказы"][1]["валюта"] == "USD"
    assert result["следующий_курсор"] == "NEXT1234" and result["есть_ещё"]
    assert "private" not in repr(result)


@pytest.mark.parametrize("html", [
    "<html><body>login</body></html>",
    page(card() + card()),
    page(card(status="info warning")),
    page(card(status="unknown")),
    page(card(price="NaN ₽")),
    page(card(price="1 000 XXX")),
    page(card(date="")),
    page(card(date="bad\x00date")),
    page(card(), "../bad"),
    page("", "NEXT1234"),
    page(card()).replace('"userId":42', '"userId":true'),
    page(card()).replace("</a>", ""),
])
def test_unconfirmed_page_is_rejected(html):
    with pytest.raises(ValueError):
        разобрать_продажи_funpay(html)


def test_empty_authenticated_history_is_valid():
    assert разобрать_продажи_funpay(page()) == {
        "заказы": [], "есть_ещё": False, "следующий_курсор": None,
    }


def test_explicit_read_and_pagination_use_only_read_endpoints(tmp_path):
    config = tmp_path / "funpay_config.json"
    config.write_text(json.dumps({"golden_key": "test-only"}), encoding="utf-8")
    before = config.read_bytes()
    session = Session(page(card(), "NEXT1234"), card("SECOND12", "warning", "10 ₽"))
    read = поставщик_истории_продаж_funpay(tmp_path, session_factory=lambda: session)
    assert session.calls == []
    first = read()
    assert first["следующий_курсор"] == "NEXT1234"
    second = read(first["следующий_курсор"])
    assert second["заказы"][0]["заказ_id"] == "SECOND12" and not second["есть_ещё"]
    requests = [entry for entry in session.calls if entry[0] != "cookie"]
    assert [entry[0] for entry in requests] == ["GET", "GET", "POST"]
    assert all(entry[1] == "https://funpay.com/orders/trade" for entry in requests)
    assert all(entry[2]["allow_redirects"] is False for entry in requests)
    assert requests[-1][2]["data"] == {"continue": "NEXT1234"}
    assert config.read_bytes() == before and list(tmp_path.iterdir()) == [config]


def test_invalid_cursor_never_reads_credentials_or_opens_session(tmp_path):
    def forbidden():
        pytest.fail("Запрос не должен выполняться")
    read = поставщик_истории_продаж_funpay(tmp_path, session_factory=forbidden)
    for cursor in ("../bad", "", "a" * 10, True):
        with pytest.raises(ValueError):
            read(cursor)


def test_pagination_rejects_changed_owner_and_repeated_cursor(tmp_path):
    (tmp_path / "funpay_config.json").write_text('{"golden_key":"test-only"}', encoding="utf-8")
    for second in (page(card("SECOND12"), owner=99), page(card("SECOND12"), "NEXT1234")):
        session = Session(page(card(), "NEXT1234"), second)
        read = поставщик_истории_продаж_funpay(tmp_path, session_factory=lambda: session)
        with pytest.raises(ValueError):
            read("NEXT1234")
