"""История предложений цен без публикации и доступа к торговым операциям."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from decimal import Decimal
import sqlite3
from urllib.parse import urlencode

import pytest

from platform_pricing_preview import build_platform_pricing_preview
from product_model import Product
from services.pricing_proposal_history import DemoPricingProposalHistory, PricingProposalHistory

PARAMS = {"mode": "safe", "margin": "0.2", "supplier_fee": "0", "max_change": "100",
          "funpay_fee": "0.1", "playerok_fee": "0.2", "limit": "1"}
QUERY = urlencode(PARAMS)


@pytest.fixture
def project(tmp_path):
    (tmp_path / "listing_snapshots.py").touch()
    return tmp_path


def preview(price="100"):
    item = Product("p1", "keys", "Ключ", "local", "src", Decimal("50"),
                   Decimal(price), "RUB", 1, "key", "low")
    return build_platform_pricing_preview(
        [item], "unused", mode="safe", margin="0.2",
        sale_fees={"FunPay": "0.1", "Playerok": "0.2"},
        supplier_fee="0", max_change_percent="100", limit=1, history_records=[])


@pytest.mark.parametrize("demo", [False, True])
def test_history_roundtrip_and_comparison(project, demo):
    store = DemoPricingProposalHistory() if demo else PricingProposalHistory(project)
    assert store.list() == []
    first = store.append(preview(), QUERY)
    assert first["created"] and first["id"] == 1 and first["row_count"] == 2
    assert not store.append(preview(), urlencode(dict(reversed(list(PARAMS.items())))))["created"]
    second = store.append(preview("110"), QUERY)
    assert second["id"] == 2 and second["created"]
    assert [r["id"] for r in store.list()] == [2, 1]
    detail = store.get(2)
    assert detail["rows"][0]["базовая_цена"] == "110"
    assert len(detail["changes"]) == 2
    assert all(c["action"] == "изменён" and "базовая_цена" in c["fields"] for c in detail["changes"])
    assert all(c["action"] == "добавлен" for c in store.get(1)["changes"])
    assert store.get(3) is None
    if not demo:
        assert PricingProposalHistory(project).get(2) == detail
    else:
        assert not (project / "var").exists()
        assert DemoPricingProposalHistory().list() == []


@pytest.mark.parametrize("demo", [False, True])
def test_concurrent_same_snapshot_is_single_record(project, demo):
    store = DemoPricingProposalHistory() if demo else PricingProposalHistory(project)
    data = preview()
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: store.append(data, QUERY), range(16)))
    assert sum(r["created"] for r in results) == 1
    assert len(store.list()) == 1


@pytest.mark.parametrize("demo", [False, True])
def test_invalid_preview_and_query_never_saved(project, demo):
    store = DemoPricingProposalHistory() if demo else PricingProposalHistory(project)
    malformed = deepcopy(preview())
    malformed["строки"][0]["комиссия_продажи"] = "0.9"
    for data, query in ((malformed, QUERY), (preview(), QUERY + "&mode=safe"),
                        (preview(), QUERY + "&price=999")):
        with pytest.raises(ValueError):
            store.append(data, query)
    assert store.list() == []
    for identity in (True, 0, -1, "1", 1001):
        with pytest.raises(ValueError):
            store.get(identity)


def test_tampered_payload_rejected_on_read_and_append(project):
    store = PricingProposalHistory(project)
    store.append(preview(), QUERY)
    with sqlite3.connect(project / "var" / "pricing-proposal-history.sqlite3") as db:
        db.execute("UPDATE proposals SET payload=replace(payload, 'Ключ', 'Другой')")
    with pytest.raises(ValueError):
        store.get(1)
    with pytest.raises(ValueError):
        store.list()
    with pytest.raises(ValueError):
        store.append(preview(), QUERY)


def test_unknown_schema_is_not_overwritten(project):
    folder = project / "var"
    folder.mkdir()
    with sqlite3.connect(folder / "pricing-proposal-history.sqlite3") as db:
        db.execute("CREATE TABLE unrelated (id INTEGER)")
    with pytest.raises(ValueError):
        PricingProposalHistory(project).append(preview(), QUERY)
    with sqlite3.connect(folder / "pricing-proposal-history.sqlite3") as db:
        assert db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [("unrelated",)]


def test_rejects_secret_in_preview(project):
    data = preview()
    for row in data["строки"]:
        row["название"] = "token=abc123456789012345678901234567890"
    with pytest.raises(ValueError):
        PricingProposalHistory(project).append(data, QUERY)

def test_pricing_rules_and_proposals_backup_restore(project, tmp_path):
    from services import listing_backup
    from services.pricing_rules import PricingRuleStore
    from services.pricing_proposal_history import PricingProposalHistory

    rules = PricingRuleStore(project)
    rule = {"scope": "category", "key": "keys", "currency": "RUB", "margin": "0.2",
            "supplier_fee": "0", "min_profit": "1", "funpay_fee": "0.1",
            "playerok_fee": "0.2", "max_change": "100"}
    saved_rule = rules.change(rule, None)
    history = PricingProposalHistory(project)
    saved = history.append(preview(), QUERY)
    archive = tmp_path / "pricing.scbkp"
    phrase = "synthetic-pricing-backup-passphrase-0001"
    assert listing_backup.create(project, archive, phrase)["files"] == 2
    restored = tmp_path / "restored"
    listing_backup.restore(archive, restored, phrase)
    (restored / "listing_snapshots.py").touch()
    assert PricingRuleStore(restored).list() == [saved_rule]
    assert PricingProposalHistory(restored).get(saved["id"]) == history.get(saved["id"])

def test_filtered_history_uses_exact_selection(project):
    from urllib.parse import quote
    store = PricingProposalHistory(project)
    store.append(preview(), QUERY)
    filtered = QUERY + "&product_id=" + quote("p1")
    second = store.append(preview("110"), filtered)
    assert store.get(second["id"])["comparison_available"] is False
    assert store.get(second["id"])["changes"] == []
    third = store.append(preview("120"), filtered)
    assert store.get(third["id"])["comparison_available"] is True
    with pytest.raises(ValueError):
        store.append(preview(), QUERY + "&product_id=another")
