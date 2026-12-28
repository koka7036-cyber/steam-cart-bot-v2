import json
import sqlite3
import threading
import urllib.error
import urllib.request
from contextlib import closing

import pytest

from services.funpay_reviewed_bindings import BindingConflict, FunPayReviewedBindings
from services.funpay_verified_digital import СвязьЗаказаСЛотомFunPay


def attest(revision=0, **changes):
    row = dict(action="attest", order_id="ABCD", seller_id=42, lot_id="456",
               quantity=2, reference="review-123", revision=revision, confirm=True)
    row.update(changes)
    return row


def test_attestation_is_scoped_revocable_and_durable(tmp_path):
    (tmp_path / "bot.py").touch()
    store = FunPayReviewedBindings(tmp_path)
    assert store.lookup("ABCD", 42) is None
    assert not (tmp_path / "var").exists()
    saved = store.change(attest())
    assert store.lookup("ABCD", 42) == СвязьЗаказаСЛотомFunPay("ABCD", 42, "456", 2)
    assert store.lookup("ABCD", 43) is None
    assert store.lookup("EFGH", 42) is None
    with pytest.raises(BindingConflict):
        store.change(attest(saved["revision"]))
    with pytest.raises(BindingConflict):
        store.change(dict(action="revoke", order_id="ABCD", seller_id=42, revision=0, confirm=True))
    revoked = store.change(dict(action="revoke", order_id="ABCD", seller_id=42,
                                revision=saved["revision"], confirm=True))
    assert revoked["entries"][0]["action"] == "revoke"
    assert FunPayReviewedBindings(tmp_path).lookup("ABCD", 42) is None
    store.change(attest(revoked["revision"], lot_id="789"))
    assert store.lookup("ABCD", 42).лот_id == "789"


@pytest.mark.parametrize("changes", [
    {"confirm": False}, {"confirm": 1}, {"seller_id": True}, {"quantity": 0},
    {"lot_id": "01"}, {"order_id": "abcd"}, {"reference": "https://secret.example"},
    {"reference": ""}, {"extra": "x"},
])
def test_invalid_attestation_never_written(changes):
    store = FunPayReviewedBindings()
    with pytest.raises(ValueError):
        store.change(attest(**changes))
    assert store.status()["revision"] == 0


def test_backup_restores_history_and_rejects_tampering(tmp_path):
    from services import listing_backup
    from runtime_backup import RuntimeBackupError
    project = tmp_path / "project"
    project.mkdir()
    (project / "bot.py").touch()
    store = FunPayReviewedBindings(project)
    store.change(attest())
    phrase = "synthetic-backup-passphrase-32-characters"
    archive = tmp_path / "review.scbkp"
    listing_backup.create(project, archive, phrase)
    restored = tmp_path / "restored"
    listing_backup.restore(archive, restored, phrase)
    (restored / "bot.py").touch()
    assert FunPayReviewedBindings(restored).lookup("ABCD", 42) == store.lookup("ABCD", 42)
    with closing(sqlite3.connect(project / "var" / "funpay-reviewed-bindings.sqlite3")) as db, db:
        db.execute("UPDATE attestations SET action='revoke'")
    with pytest.raises(RuntimeBackupError):
        listing_backup.create(project, tmp_path / "bad.scbkp", phrase)


def test_demo_api_requires_auth_and_confirmation():
    from dashboard_demo import создать_демо_сервер, _ДЕМО_ТОКЕН
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/funpay/reviewed-bindings"
    def request(body=None, auth=True, origin=None):
        headers = {"Authorization": f"Bearer {_ДЕМО_ТОКЕН}"} if auth else {}
        if origin:
            headers["Origin"] = origin
        if body is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, headers=headers,
                                     data=json.dumps(body).encode() if body is not None else None)
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            request(auth=False)
        assert error.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as error:
            request(attest(confirm=False))
        assert error.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as error:
            request(attest(), origin="https://example.com")
        assert error.value.code == 400
        assert request(attest())["entries"][0]["lot_id"] == "456"
        with pytest.raises(urllib.error.HTTPError) as error:
            request(attest())
        assert error.value.code == 409
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


@pytest.mark.parametrize("quantity,expected", [(2, True), (3, False)])
def test_full_order_validation_uses_attestation_not_candidate_field(quantity, expected):
    from services.funpay_order_reader import проверить_цифровой_ответ_funpay
    store = FunPayReviewedBindings()
    store.change(attest(quantity=quantity))
    payload = {"status": "SUCCESS", "data": {"ABCD": {
        "order_uid": "ABCD", "status": "paid", "seller": {"user_id": 42},
        "type_data": {"amount": 2, "offer_id": 999},
    }}}
    result = проверить_цифровой_ответ_funpay(payload, "ABCD", 42, источник_связи=store.lookup)
    if expected:
        assert result.покупка.лот_id == "456"
    else:
        assert result.причина == "quantity_mismatch"
    store.change(dict(action="revoke", order_id="ABCD", seller_id=42,
                      revision=store.status()["revision"], confirm=True))
    assert проверить_цифровой_ответ_funpay(payload, "ABCD", 42,
                                       источник_связи=store.lookup).причина == "link_missing"


def test_new_runtime_mode_requires_an_explicit_source():
    from services.funpay_reconciliation_runtime import FunPayReconciliationRuntime, РЕЖИМ_АТТЕСТАЦИЙ
    def forbidden(*args, **kwargs):
        pytest.fail("База и сеть не должны открываться")
    runtime = FunPayReconciliationRuntime(store_factory=forbidden, data_root=None, catalog_loader=forbidden)
    assert not runtime.start(РЕЖИМ_АТТЕСТАЦИЙ)


def test_runtime_uses_attestation_source_only_in_explicit_mode(monkeypatch):
    import services.funpay_reconciliation_runtime as module
    store = FunPayReviewedBindings()
    options = []
    def provider(root, **kwargs):
        options.append(kwargs)
        return lambda _: None
    class Consumer:
        def __init__(self, *args, **kwargs):
            pass
        def обработать(self, limit):
            pass
    class Worker:
        def __init__(self, *args, **kwargs):
            pass
        def run(self, stop):
            stop.wait(5)
    monkeypatch.setattr(module, "поставщик_цифровой_проверки_funpay", provider)
    monkeypatch.setattr(module, "поставщик_проверки_возврата_funpay", provider)
    monkeypatch.setattr(module, "FunPayInboxConsumer", Consumer)
    monkeypatch.setattr(module, "MarketplaceInboxWorker", Worker)
    source = store.lookup
    runtime = module.FunPayReconciliationRuntime(store_factory=lambda: object(), data_root=None,
        catalog_loader=lambda: (), источник_связи=source)
    try:
        assert runtime.start(module.РЕЖИМ_АТТЕСТАЦИЙ)
        assert not runtime.start(module.РЕЖИМ_ПРОВЕРЕННОГО_ЛОТА)
        assert options == [{"источник_связи": source}, {"источник_связи": source}]
    finally:
        assert runtime.stop()
