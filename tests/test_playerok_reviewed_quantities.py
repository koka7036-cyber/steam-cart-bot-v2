"""Подтверждения количества Playerok, панель и резерв без внешней торговли."""
import json
import sqlite3
import threading
import urllib.error
import urllib.request

import pytest

from services.funpay_reviewed_bindings import BindingConflict
from services.playerok_reviewed_quantities import (
    PlayerokReviewedQuantities, validate_history, повторить_сверку_подтверждённой_сделки_playerok,
)


def attest(revision=0, **changes):
    return dict({"action": "attest", "deal_id": "deal-1", "item_id": "listing-1", "quantity": 2,
                 "reference": "review-123", "revision": revision, "confirm": True}, **changes)


def test_persistent_attest_revoke_and_restore_validation(tmp_path):
    (tmp_path / "bot.py").touch()
    store = PlayerokReviewedQuantities(tmp_path)
    assert store.lookup("deal-1", "listing-1") is None
    result = store.change(attest())
    reopened = PlayerokReviewedQuantities(tmp_path)
    assert reopened.lookup("deal-1", "listing-1").продаж == 2
    assert reopened.lookup("deal-1", "other") is None
    with sqlite3.connect(tmp_path / "var" / "playerok-reviewed-quantities.sqlite3") as db:
        validate_history(db)
    from services.listing_backup import _validate as validate_backup
    backup_path = tmp_path / "var" / "playerok-reviewed-quantities.sqlite3"
    validate_backup(backup_path.name, backup_path.read_bytes())
    with pytest.raises(BindingConflict):
        reopened.change(attest())
    with pytest.raises(BindingConflict):
        reopened.change(attest(result["revision"]))
    reopened.change(dict(action="revoke", deal_id="deal-1", revision=result["revision"], confirm=True))
    assert store.lookup("deal-1", "listing-1") is None
    with sqlite3.connect(tmp_path / "var" / "playerok-reviewed-quantities.sqlite3") as db:
        validate_history(db)
        db.execute("UPDATE attestations SET quantity=7 WHERE action='revoke'")
        with pytest.raises(ValueError):
            validate_history(db)


@pytest.mark.parametrize("changes", [{"confirm": False}, {"quantity": True}, {"quantity": 0},
                                     {"item_id": "../bad/"}, {"reference": "x"}, {"deal_id": ""}])
def test_invalid_changes_do_not_create_database(tmp_path, changes):
    (tmp_path / "bot.py").touch()
    store = PlayerokReviewedQuantities(tmp_path)
    with pytest.raises(ValueError):
        store.change(attest(**changes))
    assert not (tmp_path / "var").exists()


def test_demo_api_auth_origin_confirmation_and_revision():
    from dashboard_demo import создать_демо_сервер, _ДЕМО_ТОКЕН
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/playerok/reviewed-quantities"
    def request(body=None, auth=True, origin=None):
        headers = {"Authorization": f"Bearer {_ДЕМО_ТОКЕН}"} if auth else {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if origin:
            headers["Origin"] = origin
        req = urllib.request.Request(url, headers=headers,
                                     data=json.dumps(body).encode() if body is not None else None)
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)
    try:
        for kwargs, code in (({"auth": False}, 401), ({"body": attest(confirm=False)}, 400),
                             ({"body": attest(), "origin": "https://example.com"}, 400)):
            with pytest.raises(urllib.error.HTTPError) as error:
                request(**kwargs)
            assert error.value.code == code
        assert request(attest())["entries"][0]["quantity"] == 2
        with pytest.raises(urllib.error.HTTPError) as error:
            request(attest())
        assert error.value.code == 409
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_retry_requires_review_and_rechecks_sdk_before_local_reservation(tmp_path, monkeypatch):
    from product_model import Product
    from services import playerok_deal_reader as reader
    from services.playerok_event_adapter import нормализовать_playerok_событие
    from services.playerok_inbox_consumer import PlayerokInboxConsumer
    from services.sqlite_trading_store import SQLiteТорговоеХранилище

    record = {"deal_id": "deal-1", "item_id": "listing-1", "platform_status": "paid",
              "fulfillment_status": "needs_review", "sets": None}
    (tmp_path / "playerok_orders.json").write_text(json.dumps({"orders": {"deal-1": record}}), encoding="utf-8")
    quantities = PlayerokReviewedQuantities()
    event = нормализовать_playerok_событие(dict(record, event_type="ITEM_PAID", status="paid"))
    product = Product("key-1", "keys", "Ключ", "local", "src", 1, 2, "RUB", 2,
                      "key", "low", catalog_active=True, playerok_item_id="listing-1", playerok_units_per_item=1)
    with SQLiteТорговоеХранилище(tmp_path / "core.sqlite3") as store:
        store.добавить_единицы("key-1", ("synthetic-1", "synthetic-2"))
        assert store.принять_событие(event)
        claim = store.забрать_события(1, источник="Playerok")[0]
        assert store.отправить_событие_на_проверку("Playerok", claim.идентификатор,
                                                 claim_token=claim.claim_token, причина="payment_unconfirmed")
        retry = lambda: повторить_сверку_подтверждённой_сделки_playerok(tmp_path, quantities, store, "deal-1", "listing-1")
        assert not retry()
        quantities.change(attest())
        assert retry()
        assert not retry()
        provider = reader.поставщик_подтверждённого_количества_playerok(tmp_path, tmp_path, источник_количества=quantities.lookup)
        monkeypatch.setattr(reader, "_сверить_оплаченную_сделку_playerok", lambda *args: {"подтверждено": True})
        result = PlayerokInboxConsumer(store, загрузить_ledger=lambda: {"orders": {"deal-1": record}},
            загрузить_каталог=lambda: (product,), загрузить_количество=provider).обработать(1)
        assert result.завершено == 1
        assert store.получить_резерв_заказа("Playerok", "deal-1") is not None
        assert store.получить_выдачу_заказа("Playerok", "deal-1") is None
        assert not retry()
