import pytest

from services.listing_backup_panel import DemoListingBackupPanel, ListingBackupPanel
from services.listing_rules import ListingRuleStore


PHRASE = "test-only-passphrase-32-characters-long"


def test_listing_backup_panel_creates_verifies_and_restores_without_overwrite(tmp_path):
    (tmp_path / "listing_snapshots.py").touch()
    rule = {"source_category": "Подписки", "platform": "FunPay", "category": "Подписки",
            "templates": {"ru": {"title": "{name}", "description": "{delivery}"},
                          "en": {"title": "{name}", "description": "{delivery}"}}}
    ListingRuleStore(tmp_path).change(rule, None)
    panel = ListingBackupPanel(tmp_path)
    assert panel.list() == []
    created = panel.execute("create", PHRASE)
    identity = created["id"]
    assert panel.list()[0]["id"] == identity
    assert panel.execute("verify", PHRASE, identity)["files"] == 1
    with pytest.raises(ValueError):
        panel.execute("verify", "incorrect-passphrase-32-characters-long", identity)
    result = panel.execute("restore", PHRASE, identity)
    assert (tmp_path / result["destination"] / "var" / "listing-rules.sqlite3").is_file()
    assert ListingRuleStore(tmp_path).list()[0]["rule"] == rule
    with pytest.raises(ValueError):
        panel.execute("restore", PHRASE, "../listing-rules.sqlite3")


def test_demo_backup_panel_stays_in_memory_and_checks_phrase():
    panel = DemoListingBackupPanel()
    identity = panel.execute("create", PHRASE)["id"]
    assert panel.execute("verify", PHRASE, identity)["demo"]
    assert "памяти" in panel.execute("restore", PHRASE, identity)["destination"]
    with pytest.raises(ValueError):
        panel.execute("verify", "incorrect-passphrase-32-characters-long", identity)
    assert len(panel.list()) == 1


def test_backup_endpoint_requires_auth_and_rejects_paths():
    import json
    import threading
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen
    from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер

    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/system/listing-backups"
    try:
        for token, payload, expected in ((None, {"action": "list"}, 401),
                                          (_ДЕМО_ТОКЕН, {"action": "restore", "id": "../x", "phrase": PHRASE}, 400)):
            headers = {"Content-Type": "application/json"}
            if token:
                headers["Authorization"] = "Bearer " + token
            request = Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
            with pytest.raises(HTTPError) as error:
                urlopen(request, timeout=5)
            assert error.value.code == expected
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
