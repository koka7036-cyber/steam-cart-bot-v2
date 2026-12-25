from dataclasses import replace
from decimal import Decimal

import pytest

from listing_preview import build_listing_preview
from product_model import Product
from services.sqlite_trading_read_model import ОстаткиТовараЯдра


def product(pid="p1", **kwargs):
    return Product(pid, "Карточки", f"Товар {pid}", "manual", pid, Decimal("5"), Decimal("10"),
                   "RUB", 999, "manual", "low", **kwargs)


def request(pid="p1", platform="FunPay", **kwargs):
    return {"product_id": pid, "platform": platform, "category": "category-1", "source_category": "Карточки",
            "units_per_lot": 1, "lots": 1, "language": "ru", "title": "{name}",
            "description": "{category} · {delivery} · {price} {currency}", **kwargs}


def stock(pid="p1", available=3):
    return ОстаткиТовараЯдра(pid, available, 0, 0, 0)


def test_batch_uses_shared_core_stock_and_exact_bindings():
    p = product(funpay_lot_id="123", funpay_sets_per_item=1)
    result = build_listing_preview([p], [stock()], [request(), request(platform="Playerok", lots=2)])
    assert result["dry_run"] and len(result["revision"]) == 64
    assert [(r["action"], r["binding"], r["ready"]) for r in result["rows"]] == [
        ("обновление", "123", True), ("создание", None, True)]
    assert result["rows"][0]["description"] == "Карточки · manual · 10 RUB"
    assert result == build_listing_preview([p], [stock()], [request(), request(platform="Playerok", lots=2)])
    over = build_listing_preview([p], [stock()], [request(lots=2), request(platform="Playerok", lots=2)])
    assert not any(row["ready"] for row in over["rows"])


def test_missing_stock_mapping_and_duplicates_are_blocked():
    p = product(funpay_lot_id="123", funpay_sets_per_item=1)
    other = replace(product("p2"), funpay_lot_id="123", funpay_sets_per_item=1)
    result = build_listing_preview([p, other], [], [request(source_category="Другая"), request(), request("missing")])
    assert all(not row["ready"] for row in result["rows"])
    assert any("Привязка" in issue for issue in result["rows"][0]["issues"])
    assert any("повторяется" in issue for issue in result["rows"][1]["issues"])
    assert result["rows"][2]["action"] is None


@pytest.mark.parametrize("template", ["{name.__class__}", "{name!r}", "{name:>10}", "{missing}", "{"])
def test_templates_cannot_access_objects_or_execute_formatting(template):
    with pytest.raises(ValueError):
        build_listing_preview([product()], [stock()], [request(title=template)])


@pytest.mark.parametrize("change", [{"lots": True}, {"units_per_lot": 0}, {"platform": []}, {"language": "xx"}])
def test_invalid_requests_are_rejected(change):
    with pytest.raises(ValueError):
        build_listing_preview([product()], [stock()], [request(**change)])


def test_duplicate_stock_and_catalog_are_rejected():
    with pytest.raises(ValueError):
        build_listing_preview([product()], [stock(), stock()], [request()])
    with pytest.raises(ValueError):
        build_listing_preview([product(), product()], [stock()], [request()])


def test_price_below_cost_and_existing_title_are_blocked():
    p = replace(product(), sale_price=Decimal("4"))
    other = replace(product("p2"), name=p.name, funpay_lot_id="123", funpay_sets_per_item=1)
    row = build_listing_preview([p, other], [stock()], [request()])["rows"][0]
    assert not row["ready"]
    assert any("себестоимости" in issue for issue in row["issues"])
    assert any("название" in issue.lower() for issue in row["issues"])


def test_marketplace_draft_prices_are_independent_and_do_not_change_catalog():
    p = product()
    result = build_listing_preview([p], [stock()], [request(price="12.50"), request(platform="Playerok", price="4.99")])
    first, second = result["rows"]
    assert first["price"] == "12.50" and "12.50 RUB" in first["description"] and first["ready"]
    assert second["price"] == "4.99" and not second["ready"]
    assert any("себестоимости" in issue for issue in second["issues"])
    assert p.sale_price == Decimal("10")
    assert result["revision"] != build_listing_preview([p], [stock()], [request(), request(platform="Playerok")])["revision"]


@pytest.mark.parametrize("price", [None, 10, True, "-1", "NaN", "1e4", "1,20", "01", "9" * 16])
def test_invalid_marketplace_draft_prices_are_rejected(price):
    with pytest.raises(ValueError):
        build_listing_preview([product()], [stock()], [request(price=price)])

def test_bilingual_preview_and_journal_preserve_both_languages(tmp_path):
    from services.listing_draft_journal import save_listing_draft, read_listing_drafts
    translations = {"ru": {"title": "{name}", "description": "Цена {price} {currency}"},
                    "en": {"title": "Product {name}", "description": "Units {units}"}}
    item = request(translations=translations, **translations["ru"])
    first = build_listing_preview([product()], [stock()], [item])
    row = first["rows"][0]
    assert row["translations"]["ru"]["title"] == row["title"] == "Товар p1"
    assert row["translations"]["en"]["description"] == "Units 1"
    (tmp_path / "listing_snapshots.py").touch()
    saved = save_listing_draft(tmp_path, first, first["revision"])
    assert read_listing_drafts(tmp_path, saved["id"])[0]["rows"][0] == row
    translations["en"]["description"] = "Quantity {units}"
    second = build_listing_preview([product()], [stock()], [item])
    assert second["revision"] != first["revision"]
    saved = save_listing_draft(tmp_path, second, second["revision"])
    assert read_listing_drafts(tmp_path, saved["id"])[0]["changes"][0]["fields"] == ["translations"]


@pytest.mark.parametrize("translations", [
    None, {}, {"ru": {"title": "{name}", "description": "D"}},
    {"ru": {"title": "{name}", "description": "D"}, "en": {"title": "{name.__class__}", "description": "D"}},
    {"ru": {"title": "{name}", "description": "different"}, "en": {"title": "T", "description": "D"}},
    {"ru": {"title": "{name}", "description": "D"}, "en": {"title": "x" * 257, "description": "D"}},
])
def test_bilingual_preview_rejects_invalid_or_inconsistent_templates(translations):
    with pytest.raises(ValueError):
        build_listing_preview([product()], [stock()], [request(description="D", translations=translations)])
