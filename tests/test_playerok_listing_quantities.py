from datetime import datetime, timedelta, timezone
from decimal import Decimal
import sqlite3

import pytest

from product_model import Product
from services.funpay_reviewed_bindings import BindingConflict
from services.playerok_listing_quantities import PlayerokListingQuantities, resolve_listing_binding, validate_history


def product():
    return Product("p", "Категория", "Товар", "manual", "p", Decimal("1"), Decimal("2"),
                   "RUB", 20, "manual", "low", playerok_item_id="item-1",
                   playerok_units_per_item=1, catalog_active=True)


def attest(revision=0, **changes):
    return dict({"action": "attest", "product_id": "p", "quantity": 3, "reference": "review-123",
                 "revision": revision, "confirm": True}, **changes)


def test_persistence_expiry_revocation_and_backup(tmp_path):
    (tmp_path / "bot.py").touch()
    store = PlayerokListingQuantities(tmp_path)
    assert resolve_listing_binding([product()], "p") == "item-1"
    result = store.change("p", "item-1", attest())
    reopened = PlayerokListingQuantities(tmp_path)
    assert reopened.observations((("p", "item-1"),))[("Playerok", "item-1")].listings[0]["quantity"] == 3
    assert not reopened.observations((("p", "other"),))
    future = datetime.now(timezone.utc) + timedelta(hours=25)
    assert not reopened.status("p", "item-1", now=future)["entry"]["usable"]
    with pytest.raises(BindingConflict):
        reopened.change("p", "item-1", attest())
    with pytest.raises(BindingConflict):
        reopened.change("p", "item-1", attest(result["revision"]))
    reopened.change("p", "item-1", {"action": "revoke", "product_id": "p",
                                    "revision": result["revision"], "confirm": True})
    assert reopened.observations((("p", "item-1"),))[("Playerok", "item-1")].listings == ()
    path = tmp_path / "var" / "playerok-listing-quantities.sqlite3"
    from services.listing_backup import _validate
    _validate(path.name, path.read_bytes())
    with sqlite3.connect(path) as db:
        validate_history(db)
        db.execute("UPDATE attestations SET quantity=7 WHERE action='revoke'")
        with pytest.raises(ValueError):
            validate_history(db)


@pytest.mark.parametrize("changes", [{"confirm": False}, {"quantity": True}, {"quantity": -1},
                                     {"quantity": 100001}, {"reference": "x"}])
def test_invalid_requests_do_not_create_storage(tmp_path, changes):
    (tmp_path / "bot.py").touch()
    with pytest.raises(ValueError):
        PlayerokListingQuantities(tmp_path).change("p", "item-1", attest(**changes))
    assert not (tmp_path / "var").exists()


def test_binding_must_be_unique_and_active():
    from dataclasses import replace
    with pytest.raises(ValueError):
        resolve_listing_binding([product(), replace(product(), product_id="other")], "p")
    with pytest.raises(ValueError):
        resolve_listing_binding([replace(product(), catalog_active=False)], "p")


def test_register_reports_expiry_binding_changes_and_revocations(tmp_path):
    from dataclasses import replace

    (tmp_path / "bot.py").touch()
    store = PlayerokListingQuantities(tmp_path)
    assert store.register([product()]) == {"entries": [], "total": 0}
    assert not (tmp_path / "var").exists()
    saved = store.change("p", "item-1", attest())
    assert store.register([product()])["entries"][0]["state"] == "current"
    future = datetime.now(timezone.utc) + timedelta(hours=25)
    assert store.register([product()], now=future)["entries"][0]["state"] == "expired"
    changed = replace(product(), playerok_item_id="item-2")
    entry = store.register([changed])["entries"][0]
    assert (entry["state"], entry["can_open"]) == ("binding_changed", True)
    duplicate = replace(product(), product_id="other")
    assert not store.register([product(), duplicate])["entries"][0]["can_open"]
    store.change("p", "item-1", {"action": "revoke", "product_id": "p",
                                 "revision": saved["revision"], "confirm": True})
    result = store.register([product()])
    assert result["total"] == 1
    assert result["entries"][0]["state"] == "revoked"


def test_register_pages_are_bounded_and_do_not_overlap():
    store = PlayerokListingQuantities()
    created = datetime.now(timezone.utc).isoformat()
    store.memory.executemany(
        "INSERT INTO attestations(product_id,item_id,quantity,reference,action,created_at) VALUES(?,?,?,?,?,?)",
        [(f"p{i}", f"item-{i}", i, "review-123", "attest", created) for i in range(101)],
    )
    store.memory.commit()
    first = store.register([])
    second = store.register([], offset=100)
    assert first["total"] == second["total"] == 101
    assert len(first["entries"]) == 100
    assert [entry["product_id"] for entry in second["entries"]] == ["p0"]
    assert not {entry["product_id"] for entry in first["entries"]} & {"p0"}
    for offset in (-1, True, 10001, "100"):
        with pytest.raises(ValueError):
            store.register([], offset=offset)


def test_encrypted_backup_restores_listing_marks(tmp_path):
    from services import listing_backup

    project = tmp_path / "project"
    project.mkdir()
    (project / "bot.py").touch()
    store = PlayerokListingQuantities(project)
    store.change("p", "item-1", attest())
    archive = tmp_path / "backup.scbkp"
    phrase = "test-only-passphrase-32-characters"
    listing_backup.create(project, archive, phrase)
    destination = tmp_path / "restored"
    listing_backup.restore(archive, destination, phrase)
    (destination / "bot.py").touch()
    restored = PlayerokListingQuantities(destination)
    assert restored.status("p", "item-1")["entry"]["quantity"] == 3
