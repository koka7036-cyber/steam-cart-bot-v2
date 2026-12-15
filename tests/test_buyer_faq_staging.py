import json
import urllib.error

import pytest

from buyer_consultant import BuyerKnowledge
from services.buyer_faq_staging import BuyerFaqStaging, FaqConflict
from tests.test_store_assistants_dashboard import demo_server, request


def entry(identity="delivery"):
    return {"id": identity, "product_id": "p1", "approved": True,
            "questions": {"ru": ["Как получить товар?"], "en": ["How do I receive it?"]},
            "answers": {"ru": "Ответ оператора.", "en": "Operator answer."}}


def test_staging_preserves_baseline_and_rejects_stale_or_invalid_changes(tmp_path):
    (tmp_path / "listing_snapshots.py").touch()
    store = BuyerFaqStaging(tmp_path)
    baseline = BuyerKnowledge({"version": 1, "entries": [entry()]}, ["p1"])
    status = store.operate({"action": "status"}, ["p1"], baseline)
    assert not (tmp_path / "var").exists()
    saved = store.operate({"action": "upsert", "entry": entry("second"),
                           "revision": status["revision"]}, ["p1"], baseline)
    assert len(saved["document"]["entries"]) == 2
    with pytest.raises(FaqConflict):
        BuyerFaqStaging(tmp_path).operate({"action": "delete", "id": "delivery",
                                          "revision": status["revision"]}, ["p1"], baseline)
    with pytest.raises(ValueError):
        store.operate({"action": "upsert", "entry": {**entry("bad"), "approved": False},
                       "revision": saved["revision"]}, ["p1"], baseline)
    assert store.operate({"action": "status"}, ["p1"], baseline) == saved
    deleted = store.operate({"action": "delete", "id": "second", "revision": saved["revision"]}, ["p1"], baseline)
    assert deleted["document"] == baseline.document()
    assert not (tmp_path / "buyer_faq.json").exists()


def test_staging_api_requires_auth_and_never_changes_active_answers(monkeypatch):
    with demo_server(monkeypatch) as base:
        path = "/api/catalog/faq-staging"
        with pytest.raises(urllib.error.HTTPError) as error:
            request(base, path, {"action": "status"}, authorized=False)
        assert error.value.code == 401
        status = request(base, path, {"action": "status"})
        item = {**entry("new"), "product_id": "DEMO-CARD-001"}
        saved = request(base, path, {"action": "upsert", "entry": item, "revision": status["revision"]})
        assert len(saved["document"]["entries"]) == 2
        with pytest.raises(urllib.error.HTTPError) as error:
            request(base, path, {"action": "delete", "id": "new", "revision": status["revision"]})
        assert error.value.code == 409
        answer = request(base, "/api/catalog/faq-preview", {
            "товар_id": "DEMO-CARD-001", "вопрос": "Как получить товар?", "источник": "approved", "язык": "ru"})
        assert answer["ответ"].startswith("ДЕМО:")
        assert json.loads(json.dumps(saved["document"], ensure_ascii=False))["version"] == 1


def test_rebase_preserves_independent_active_and_draft_edits(tmp_path):
    (tmp_path / "listing_snapshots.py").touch()
    store = BuyerFaqStaging(tmp_path)
    original = BuyerKnowledge({"version": 1, "entries": [entry()]}, ["p1"])
    status = store.operate({"action": "status"}, ["p1"], original)
    saved = store.operate({"action": "upsert", "entry": entry("draft"),
                           "revision": status["revision"]}, ["p1"], original)
    live = BuyerKnowledge({"version": 1, "entries": [entry(), entry("live")]}, ["p1"])
    changed = store.operate({"action": "status"}, ["p1"], live)
    assert changed["comparison"] == "changed"
    with pytest.raises(FaqConflict):
        store.operate({"action": "rebase", "revision": saved["revision"],
                       "active_revision": status["active_revision"]}, ["p1"], live)
    merged = store.operate({"action": "rebase", "revision": changed["revision"],
                            "active_revision": changed["active_revision"]}, ["p1"], live)
    assert merged["comparison"] == "current"
    assert {e["id"] for e in merged["document"]["entries"]} == {"delivery", "draft", "live"}
    assert BuyerFaqStaging(tmp_path).operate({"action": "status"}, ["p1"], live) == merged


def test_rebase_never_overwrites_conflicting_changes_or_legacy_drafts(tmp_path):
    (tmp_path / "listing_snapshots.py").touch()
    store = BuyerFaqStaging(tmp_path)
    original = BuyerKnowledge({"version": 1, "entries": [entry()]}, ["p1"])
    status = store.operate({"action": "status"}, ["p1"], original)
    local = {**entry(), "answers": {"ru": "Черновик", "en": "Draft"}}
    store.operate({"action": "upsert", "entry": local, "revision": status["revision"]}, ["p1"], original)
    live_entry = {**entry(), "answers": {"ru": "Рабочий", "en": "Live"}}
    live = BuyerKnowledge({"version": 1, "entries": [live_entry]}, ["p1"])
    status = store.operate({"action": "status"}, ["p1"], live)
    assert status["comparison"] == "conflict" and status["conflicts"] == ["delivery"]
    assert status["conflict_entries"][0]["active"] == live_entry
    with pytest.raises(FaqConflict):
        store.operate({"action": "rebase", "revision": status["revision"],
                       "active_revision": status["active_revision"]}, ["p1"], live)
    import sqlite3
    with sqlite3.connect(tmp_path / "var" / "buyer-faq-staging.sqlite3") as connection:
        connection.execute("DELETE FROM base")
    legacy = store.operate({"action": "status"}, ["p1"], live)
    assert legacy["comparison"] == "unknown"
