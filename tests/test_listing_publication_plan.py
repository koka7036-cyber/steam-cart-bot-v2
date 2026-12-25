from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json

import pytest

from listing_snapshots import ListingSnapshot, parse_listing_snapshots, reconcile_listing_preview
from services.listing_publication_plan import plan_listing_publication

NOW = datetime(2026, 12, 15, 8, tzinfo=timezone.utc)


def snapshot(*, complete=True, age=0, rows=None, platform="FunPay"):
    if rows is None:
        rows = [{"id": "123", "title": "Карточки", "category": "cat", "description": "Описание",
                 "price": "10", "currency": "RUB", "quantity": 2}]
    return parse_listing_snapshots({"version": 1, "platforms": [{
        "platform": platform, "captured_at": (NOW - timedelta(hours=age)).isoformat(),
        "complete": complete, "listings": rows}]})[0]


def preview(binding=None, title="Другой", platform="FunPay", **fields):
    row = {"platform": platform, "product_id": "p1", "binding": binding, "title": title,
           "category": "cat", "description": "Описание", "price": "10", "currency": "RUB",
           "lots": 2, "ready": True, "issues": [], **fields}
    return {"dry_run": True, "rows": [row]}


def plan(source, snapshots, observations=None):
    checked = reconcile_listing_preview(source, snapshots, now=NOW, observations=observations)
    return plan_listing_publication(checked, snapshots, now=NOW, observations=observations)


def action(result):
    return result["rows"][0]["publication_plan"]["action"]


def test_create_update_unchanged_and_no_mutation():
    snap = snapshot()
    source = preview()
    result = plan(source, (snap,))
    assert action(result) == "создание"
    assert result["dry_run"] is True and result["источник_подтвержден"] is False
    assert "publication_plan" not in source["rows"][0]
    assert action(plan(preview("123", "Карточки"), (snap,))) == "без изменений"
    assert action(plan(preview("123", "Карточки", price="12"), (snap,))) == "обновление"


@pytest.mark.parametrize("snap", [None, snapshot(complete=False), snapshot(age=25), snapshot(age=-1)])
def test_no_complete_fresh_snapshot_cannot_create(snap):
    assert action(plan(preview(), (snap,) if snap else None)) == "ручная проверка"


def test_duplicate_name_and_missing_binding_never_rebind():
    snap = snapshot()
    assert action(plan(preview(title="  КАРТОЧКИ "), (snap,))) == "ручная проверка"
    assert action(plan(preview("999", "Карточки"), (snap,))) == "ручная проверка"
    assert action(plan(preview(ready=False, issues=["Нет остатка"]), (snap,))) == "ручная проверка"


def test_partial_observation_and_localized_duplicate():
    snap = snapshot(rows=[])
    observed = snapshot(complete=False, rows=[{
        "id": "123", "title": "Карточки", "category": "cat", "description": "Описание",
        "price": "10", "currency": "RUB", "quantity": 2}])
    observations = {("FunPay", "123"): observed}
    assert action(plan(preview(title="Карточки"), (snap,), observations)) == "ручная проверка"
    assert action(plan(preview("123", "Карточки", price="12"), (snap,), observations)) == "обновление"
    partial = ListingSnapshot("FunPay", NOW, False, ({**observed.listings[0], "price": None},))
    assert action(plan(preview("123", "Карточки"), (snap,), {("FunPay", "123"): partial})) == "ручная проверка"


def test_playerok_requires_active_status():
    snap = snapshot(platform="Playerok")
    assert action(plan(preview("123", "Карточки", platform="Playerok"), (snap,))) == "ручная проверка"


def test_revision_and_changed_evidence_rejected_or_blocked():
    snap = snapshot()
    checked = reconcile_listing_preview(preview("123", "Карточки"), (snap,), now=NOW)
    checked["rows"][0]["title"] = "Изменено"
    with pytest.raises(ValueError):
        plan_listing_publication(checked, (snap,), now=NOW)
    checked = reconcile_listing_preview(preview("123", "Карточки"), (snap,), now=NOW)
    changed = snapshot(rows=[])
    assert action(plan_listing_publication(checked, (changed,), now=NOW)) == "ручная проверка"


def test_invalid_snapshots_and_naive_time_rejected():
    checked = reconcile_listing_preview(preview(), (snapshot(),), now=NOW)
    with pytest.raises(ValueError):
        plan_listing_publication(checked, (snapshot(), snapshot()), now=NOW)
    with pytest.raises(ValueError):
        plan_listing_publication(checked, (snapshot(),), now=NOW.replace(tzinfo=None))
    malformed = ListingSnapshot("FunPay", NOW, True, ({"id": "123", "title": "A"}, {"id": "123", "title": "B"}))
    with pytest.raises(ValueError):
        plan_listing_publication(checked, (malformed,), now=NOW)

def test_cross_language_batch_collisions_require_review():
    source = preview(title="Один", translations={
        "ru": {"title": "Один", "description": "Описание"},
        "en": {"title": "Same", "description": "Description"},
    })
    other = preview(title="Same")["rows"][0]
    other["product_id"] = "p2"
    source["rows"].append(other)
    result = plan(source, (snapshot(rows=[]),))
    assert [row["publication_plan"]["action"] for row in result["rows"]] == ["ручная проверка"] * 2
