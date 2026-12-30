import json
from decimal import Decimal

import pytest

from listing_snapshots import reconcile_listing_preview
from services.funpay_listing_reader import читать_лоты_funpay, parse_funpay_editor


def editor(identity="123"):
    return f'''<form class="form-offer-editor" data-offer='{{"id": {identity}}}'>
      <input name="node_id" value="456"><input name="fields[summary][ru]" value="Карточки">
      <input name="fields[summary][en]" value="Cards">
      <textarea name="fields[desc][ru]">Описание</textarea>
      <textarea name="fields[desc][en]">Description</textarea>
      <input name="secrets" value="PRIVATE"><input name="csrf_token" value="PRIVATE">
    </form>'''


class Response:
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def iter_content(self, size):
        yield self.body.encode("utf-8")


class Cookies:
    def __init__(self):
        self.values = []

    def set(self, *args, **kwargs):
        self.values.append((args, kwargs))


class Session:
    def __init__(self, home='<div data-app-data="{&quot;userId&quot;: 42}"></div>'):
        self.cookies = Cookies()
        self.home, self.calls, self.closed = home, [], False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return Response(self.home if url == "https://funpay.com/" else editor())


def test_workspace_key_used_without_reading_or_changing_legacy_config(tmp_path):
    session = Session()
    snapshot = читать_лоты_funpay(("123",), каталог_данных=tmp_path,
                                  session_factory=lambda: session, workspace_key="workspace-test")
    assert snapshot.listings[0]["id"] == "123"
    assert session.cookies.values[0][0] == ("golden_key", "workspace-test")
    assert not (tmp_path / "funpay_config.json").exists()
    with pytest.raises(ValueError):
        читать_лоты_funpay(("123",), каталог_данных=tmp_path, workspace_key="bad;key")


def test_read_only_editor_and_localized_reconciliation(tmp_path):
    config = tmp_path / "funpay_config.json"
    config.write_text(json.dumps({"golden_key": "test-key"}), encoding="utf-8")
    before = config.read_bytes()
    session = Session()
    snapshot = читать_лоты_funpay(("123",), каталог_данных=tmp_path, session_factory=lambda: session)
    assert session.closed and len(session.calls) == 2 and config.read_bytes() == before
    assert all(call[1]["allow_redirects"] is False for call in session.calls)
    assert session.calls[1][1]["params"] == {"offer": "123"}
    assert "PRIVATE" not in repr(snapshot) and "test-key" not in repr(snapshot)
    preview = {"rows": [{"platform": "FunPay", "binding": "123", "title": "Cards", "language": "en",
                         "category": "456", "description": "Description", "price": "10",
                         "currency": "RUB", "lots": 1}]}
    check = reconcile_listing_preview(preview, (snapshot,))["rows"][0]["snapshot_check"]
    assert not check["differences"] and check["unverified"] == ["price", "currency", "quantity"]


@pytest.mark.parametrize("page", [editor("999"), "<form></form>",
                                  '<form class="form-offer-editor"><input name="node_id" value="456"></form>'])
def test_unconfirmed_editor_rejected(page):
    with pytest.raises(ValueError):
        parse_funpay_editor(page, "123")


def test_selected_category_and_duplicate_fields():
    page = editor().replace('<input name="node_id" value="456">',
                            '<select name="node_id"><option value="456" selected>Категория</option></select>')
    assert parse_funpay_editor(page, "123")["category"] == "456"
    with pytest.raises(ValueError):
        parse_funpay_editor(page.replace("</form>", '<input name="node_id" value="789"></form>'), "123")


def test_price_currency_and_manual_quantity_are_read_only_when_explicit():
    fields = ('<input name="price" value="12.50"><input name="amount" value="7">'
              '<span class="form-control-feedback">₽</span>')
    result = parse_funpay_editor(editor().replace("</form>", fields + "</form>"), "123")
    assert (result["price"], result["currency"], result["quantity"]) == (Decimal("12.50"), "RUB", 7)
    auto = fields + '<input type="checkbox" name="auto_delivery" checked>'
    result = parse_funpay_editor(editor().replace("</form>", auto + "</form>"), "123")
    assert result["quantity"] is None
    assert "PRIVATE" not in repr(result)


@pytest.mark.parametrize("price,feedback", [
    ("NaN", "₽"), ("1e3", "₽"), ("12.50", "$"), ("12.50", "RUB"), ("0", "RUB"),
])
def test_ambiguous_or_invalid_prices_are_not_confirmed(price, feedback):
    fields = f'<input name="price" value="{price}"><span class="form-control-feedback">{feedback}</span>'
    if price == "12.50" and feedback == "RUB":
        fields += '<span class="form-control-feedback">EUR</span>'
    result = parse_funpay_editor(editor().replace("</form>", fields + "</form>"), "123")
    assert result["price"] is None and result["currency"] is None


def test_auth_failure_and_invalid_ids_do_not_read_lots(tmp_path):
    (tmp_path / "funpay_config.json").write_text('{"golden_key":"test-key"}', encoding="utf-8")
    session = Session(home="login")
    with pytest.raises(ValueError):
        читать_лоты_funpay(("123",), каталог_данных=tmp_path, session_factory=lambda: session)
    assert session.closed and len(session.calls) == 1
    with pytest.raises(ValueError):
        читать_лоты_funpay(("../123",), каталог_данных=tmp_path, session_factory=lambda: session)
    assert len(session.calls) == 1
