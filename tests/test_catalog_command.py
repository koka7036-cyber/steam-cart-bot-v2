"""Behavioral tests for the read-only Telegram catalog command."""
from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parent / ".runtime-test"))

import bot  # noqa: E402
from product_model import Product  # noqa: E402


def _message(admin_id=42):
    return SimpleNamespace(
        chat=SimpleNamespace(id=admin_id, type="private"),
        from_user=SimpleNamespace(id=admin_id),
        text="/catalog",
        message_id=1,
    )


def _product(product_id="p1", quantity=3):
    return Product(
        product_id, "cards", "Card set", "local", "source-1",
        Decimal("10"), Decimal("20"), "RUB", quantity, "steam_trade", "low",
    )


def _prepare(monkeypatch):
    outputs = []
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default,
    )
    monkeypatch.setattr(bot, "build_admin_keyboard", lambda: None)
    monkeypatch.setattr(bot.bot, "send_message", lambda chat_id, text, *args, **kwargs: outputs.append(str(text)))
    return outputs


def test_catalog_command_reports_empty_local_catalog(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda path: ())
    bot.catalog_cmd(_message())
    assert outputs and "Каталог пуст" in outputs[-1]
    assert "Закупки и изменение склада не выполнялись" in outputs[-1]


def test_catalog_command_fails_closed_on_corrupt_catalog(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda path: (_ for _ in ()).throw(ValueError("bad")))
    bot.catalog_cmd(_message())
    assert outputs and "Каталог повреждён" in outputs[-1]
    assert "Изменения не выполнялись" in outputs[-1]


def test_catalog_command_renders_local_product_without_external_changes(monkeypatch):
    outputs = _prepare(monkeypatch)
    product = Product("cards", "cards", "Steam Cards", "local", "source", Decimal("10"), Decimal("20"), "RUB", 3, "manual", "low")
    monkeypatch.setattr(bot, "load_catalog", lambda path: (product,))
    bot.catalog_cmd(_message())
    assert outputs and "Steam Cards" in outputs[-1] and "cards" in outputs[-1]
    assert "локальное количество 3" in outputs[-1]
    assert "не синхронизируется с Steam-кэшем или PIN-выдачей" in outputs[-1]
    assert "реальный склад и цены не изменялись" in outputs[-1]


def test_catalog_command_redacts_registered_credentials_in_product_metadata(monkeypatch):
    from log_redaction import register_secret

    outputs = _prepare(monkeypatch)
    secret = "synthetic-catalog-metadata-secret"
    product = Product(secret, secret, secret, "local", "source", 10, 20, "RUB", 3, "manual", "low")
    register_secret("test_catalog_metadata_redaction", secret)
    try:
        monkeypatch.setattr(bot, "load_catalog", lambda _path: (product,))
        bot.catalog_cmd(_message())
    finally:
        register_secret("test_catalog_metadata_redaction", "")

    assert secret not in outputs[-1]
    assert outputs[-1].count("[REDACTED]") >= 2


def test_catalog_command_fails_closed_when_rendered_catalog_exceeds_message_limit(monkeypatch):
    outputs = _prepare(monkeypatch)
    oversized = Product("cards", "cards", "x" * 4000, "local", "source", 10, 20, "RUB", 3, "manual", "low")
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (oversized,))

    bot.catalog_cmd(_message())

    assert len(outputs[-1]) <= 3500
    assert "слишком велик" in outputs[-1]


def test_catalog_command_is_admin_only(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda path: (_ for _ in ()).throw(AssertionError("must not load")))
    bot.catalog_cmd(_message(admin_id=99))
    assert outputs == []


def test_catalog_quantity_set_updates_only_local_catalog_and_audits(monkeypatch):
    outputs = _prepare(monkeypatch)
    original = _product()
    saved = []
    audit = []
    loaded_state = []
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda path, default: loaded_state.append(path) or (
            {"admin_id": 42, "vouchers": {}} if path == bot.DB_FILE else default
        ),
    )
    monkeypatch.setattr(bot, "save_json", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("must not write JSON runtime state")))
    monkeypatch.setattr(bot, "send_trade_offer", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("must not send Steam offers")))
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (original,))
    monkeypatch.setattr(bot, "save_catalog", lambda path, values: saved.append((path, tuple(values))))
    monkeypatch.setattr(
        bot,
        "_append_catalog_audit",
        lambda *args: audit.append(args) or True,
    )
    message = _message()
    message.text = "/catalog_quantity_set p1|8"

    bot.catalog_quantity_set_cmd(message)

    assert len(saved) == 1
    path, (updated,) = saved[0]
    assert path == bot.PRODUCTS_FILE
    assert updated.quantity == 8
    assert updated.product_id == original.product_id
    assert updated.purchase_price == original.purchase_price
    assert updated.sale_price == original.sale_price
    assert audit == [("quantity_set", "p1", 42, {"quantity": 8})]
    assert loaded_state == [bot.DB_FILE]
    assert outputs and "локальное количество" in outputs[-1].lower()
    assert "Реальный склад и выдача не изменялись" in outputs[-1]


def test_catalog_funpay_bind_updates_only_local_metadata_and_audits(monkeypatch):
    outputs = _prepare(monkeypatch)
    original = _product()
    saved = []
    audit = []
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (original,))
    monkeypatch.setattr(bot, "save_catalog", lambda path, values: saved.append((path, tuple(values))))
    monkeypatch.setattr(bot, "_append_catalog_audit", lambda *args: audit.append(args) or True)
    monkeypatch.setattr(bot, "save_json", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("runtime JSON write")))
    monkeypatch.setattr(bot, "send_trade_offer", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("Steam POST")))
    message = _message()
    message.text = "/catalog_funpay_bind p1|123456|5|CONFIRM"

    bot.catalog_funpay_bind_cmd(message)

    assert len(saved) == 1
    assert saved[0][0] == bot.PRODUCTS_FILE
    assert saved[0][1][0].funpay_lot_id == "123456"
    assert saved[0][1][0].funpay_sets_per_item == 5
    assert audit == [("funpay_lot_bind", "p1", 42, {"lot_id": "123456", "sets_per_item": 5})]
    assert "выдач" in outputs[-1].lower()


def test_catalog_playerok_bind_updates_only_local_metadata_and_audits(monkeypatch):
    outputs = _prepare(monkeypatch)
    original = _product()
    saved = []
    audit = []
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (original,))
    monkeypatch.setattr(bot, "save_catalog", lambda path, values: saved.append((path, tuple(values))))
    monkeypatch.setattr(bot, "_append_catalog_audit", lambda *args: audit.append(args) or True)
    monkeypatch.setattr(bot, "save_json", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("runtime JSON write")))
    monkeypatch.setattr(bot, "send_trade_offer", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("Steam POST")))
    message = _message()
    message.text = "/catalog_playerok_bind p1|listing-1|5|CONFIRM"

    bot.catalog_playerok_bind_cmd(message)

    assert saved[0][1][0].playerok_item_id == "listing-1"
    assert saved[0][1][0].playerok_sets_per_item == 5
    assert audit == [("playerok_item_bind", "p1", 42, {"item_id": "listing-1", "sets_per_item": 5})]
    assert "не изменено" in outputs[-1]


def test_playerok_core_preview_projects_ledger_read_only(monkeypatch):
    outputs = _prepare(monkeypatch)
    record = {
        "deal_id": "deal-42", "item_id": "listing-1", "sets": 5,
        "platform_status": "paid", "fulfillment_status": "awaiting_trade_url",
    }
    product = Product("cards-5", "cards", "Пять наборов", "local", "src", 1, 2,
                       "RUB", 0, "manual", "low", playerok_item_id="listing-1",
                       playerok_sets_per_item=5)
    monkeypatch.setattr(bot, "load_playerok_orders", lambda _path: {"orders": {"deal-42": record}})
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (product,))
    monkeypatch.setattr(bot, "save_playerok_orders", lambda *_a: (_ for _ in ()).throw(AssertionError("ledger write")))
    monkeypatch.setattr(bot, "save_catalog", lambda *_a: (_ for _ in ()).throw(AssertionError("catalog write")))
    message = _message()
    message.text = "/playerok_core_preview deal-42"

    bot.playerok_core_preview_cmd(message)

    assert "cards-5" in outputs[-1]
    assert "Количество: 5" in outputs[-1]
    assert "read-only" in outputs[-1]


def test_playerok_core_preview_reports_unmapped_listing_for_manual_review(monkeypatch):
    outputs = _prepare(monkeypatch)
    record = {
        "deal_id": "deal-43", "item_id": "unknown-listing", "sets": 1,
        "platform_status": "paid", "fulfillment_status": "awaiting_trade_url",
    }
    monkeypatch.setattr(bot, "load_playerok_orders", lambda _path: {"orders": {"deal-43": record}})
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (_product(),))
    message = _message()
    message.text = "/playerok_core_preview deal-43"

    bot.playerok_core_preview_cmd(message)

    assert "product_identity_missing" in outputs[-1]
    assert "ручная проверка" in outputs[-1].lower()


def test_playerok_dashboard_says_listener_is_stopped_after_failed_startup_sync(monkeypatch):
    _prepare(monkeypatch)
    monkeypatch.setattr(bot, "_get_playerok_monitor_status", lambda: {
        "state": "error", "last_sync_error": "IncompleteDealPage",
        "last_sync_at": 1_800_000_000, "last_sync_count": 2,
        "auto_delivery": False,
    })
    monkeypatch.setattr(bot, "load_playerok_orders", lambda _path: {"orders": {}})

    dashboard = bot.build_playerok_dashboard_text()

    assert "IncompleteDealPage" in dashboard
    assert "слушатель остановлен" in dashboard.lower()
    assert "поток событий продолжает работать" not in dashboard.lower()


def test_playerok_monitor_callback_mirrors_minimal_event_to_core_inbox(monkeypatch, tmp_path):
    outputs = _prepare(monkeypatch)
    ledger = {"orders": {}}
    product = Product("cards-one", "cards", "Один набор", "local", "src", 1, 2,
                       "RUB", 0, "manual", "low", playerok_item_id="listing-1",
                       playerok_sets_per_item=1)
    monkeypatch.setattr(bot, "load_playerok_orders", lambda _path, **_kwargs: ledger)
    monkeypatch.setattr(bot, "save_playerok_orders", lambda _data, _path: None)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (product,))
    monkeypatch.setattr(bot, "_playerok_core_store", None)
    monkeypatch.setattr(bot, "TRADING_CORE_DB_FILE", str(tmp_path / "trading_core.sqlite3"))

    result = bot.handle_playerok_event({
        "event_type": "ITEM_PAID", "deal_id": "deal-55", "status": "paid",
        "item_id": "listing-1", "item_name": "private title", "sets": 1,
        "chat_id": "private-chat", "message": "secret payload",
    })

    assert result is None
    store = bot._get_playerok_core_store()
    assert store.забрать_события() == ()
    assert store.получить_заказ("Playerok", "deal-55") is None
    assert store.получить_резерв_заказа("Playerok", "deal-55") is None
    assert not any("ручную проверку" in output.lower() for output in outputs)


def test_playerok_core_inbox_is_idempotent_and_does_not_reserve(monkeypatch, tmp_path):
    from services.sqlite_trading_store import SQLiteТорговоеХранилище

    monkeypatch.setattr(bot, "_playerok_core_store", None)
    monkeypatch.setattr(bot, "TRADING_CORE_DB_FILE", str(tmp_path / "trading_core.sqlite3"))
    event = {
        "event_type": "ITEM_PAID", "deal_id": "deal-56", "status": "paid",
        "item_id": "listing-1", "sets": 1, "item_name": "private title",
        "has_trade_url": True, "message": "secret payload",
    }

    assert bot._enqueue_playerok_core_event(event) is True
    assert bot._enqueue_playerok_core_event(event) is True
    store = SQLiteТорговоеХранилище(tmp_path / "trading_core.sqlite3")
    (saved,) = store.забрать_события()

    assert saved.источник == "Playerok"
    assert saved.заказ_id == "deal-56"
    assert "secret" not in repr(saved)
    assert store.забрать_события() == ()
    assert store.получить_резерв_заказа("Playerok", "deal-56") is None


def test_playerok_core_inbox_failure_is_not_acknowledged_after_legacy_save(monkeypatch):
    outputs = _prepare(monkeypatch)
    ledger = {"orders": {}}
    saved = []
    monkeypatch.setattr(bot, "load_playerok_orders", lambda _path: ledger)
    monkeypatch.setattr(bot, "save_playerok_orders", lambda data, path: saved.append((data, path)))
    monkeypatch.setattr(
        bot, "_enqueue_playerok_core_event",
        lambda _event: (_ for _ in ()).throw(OSError("synthetic SQLite failure")),
    )

    result = bot.handle_playerok_event({
        "event_type": "ITEM_PAID", "deal_id": "deal-57", "status": "paid",
        "item_id": "listing-1", "sets": 1,
    })

    assert result is False
    assert len(saved) == 1
    assert saved[0][0]["core_outbox"] == [{
        "deal_id": "deal-57", "event_type": "ITEM_PAID", "status": "paid",
    }]
    assert "сохранено в локальном журнале Playerok" in outputs[-1]


def test_playerok_core_outbox_recovers_inbox_write_after_legacy_save(monkeypatch, tmp_path):
    from playerok_orders import load_orders, save_orders
    from services.sqlite_trading_store import SQLiteТорговоеХранилище

    outputs = _prepare(monkeypatch)
    ledger_path = tmp_path / "playerok_orders.json"
    core_path = tmp_path / "trading_core.sqlite3"
    product = Product(
        "cards-1", "cards", "Набор", "local", "src", 1, 2, "RUB", 0,
        "manual", "low", playerok_item_id="listing-1", playerok_sets_per_item=1,
    )
    monkeypatch.setattr(bot, "PLAYEROK_ORDERS_FILE", ledger_path)
    monkeypatch.setattr(bot, "TRADING_CORE_DB_FILE", str(core_path))
    monkeypatch.setattr(bot, "load_playerok_orders", load_orders)
    monkeypatch.setattr(bot, "save_playerok_orders", save_orders)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (product,))
    monkeypatch.setattr(bot, "_playerok_core_store", None)
    monkeypatch.setenv("PLAYEROK_CORE_PAID_ORDER_INGEST", "1")
    enqueue = bot._enqueue_playerok_core_event
    attempts = []

    def fail_once(event):
        attempts.append(event)
        if len(attempts) == 1:
            raise OSError("synthetic SQLite outage")
        return enqueue(event)

    monkeypatch.setattr(bot, "_enqueue_playerok_core_event", fail_once)
    event = {
        "event_type": "ITEM_PAID", "deal_id": "deal-outbox", "status": "paid",
        "item_id": "listing-1", "sets": 1,
    }

    assert bot.handle_playerok_event(event) is False
    saved = load_orders(ledger_path)
    assert saved["core_outbox"] == [{
        "deal_id": "deal-outbox", "event_type": "ITEM_PAID", "status": "paid",
    }]

    result = bot._process_playerok_core_inbox(1)

    assert result.завершено == 1
    assert load_orders(ledger_path)["core_outbox"] == []
    store = SQLiteТорговоеХранилище(core_path)
    snapshot = store.получить_снимок_заказа("Playerok", "deal-outbox")
    assert snapshot is not None
    assert store.получить_заказ("Playerok", "deal-outbox").состояние.value == "paid"
    assert store.получить_резерв_заказа("Playerok", "deal-outbox") is None
    assert store.получить_выдачу_заказа("Playerok", "deal-outbox") is None
    assert len(attempts) == 2
    assert "ожидает синхронизации с очередью ядра" in outputs[-1].lower()


def test_playerok_core_outbox_replay_is_idempotent_if_ack_save_fails(monkeypatch, tmp_path):
    from playerok_orders import load_orders, save_orders
    from services.sqlite_trading_store import SQLiteТорговоеХранилище

    _prepare(monkeypatch)
    ledger_path = tmp_path / "playerok_orders.json"
    core_path = tmp_path / "trading_core.sqlite3"
    product = Product(
        "cards-1", "cards", "Набор", "local", "src", 1, 2, "RUB", 0,
        "manual", "low", playerok_item_id="listing-1", playerok_sets_per_item=1,
    )
    monkeypatch.setattr(bot, "PLAYEROK_ORDERS_FILE", ledger_path)
    monkeypatch.setattr(bot, "TRADING_CORE_DB_FILE", str(core_path))
    monkeypatch.setattr(bot, "load_playerok_orders", load_orders)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (product,))
    monkeypatch.setattr(bot, "_playerok_core_store", None)
    monkeypatch.setenv("PLAYEROK_CORE_PAID_ORDER_INGEST", "")
    saves = []

    def fail_ack_save_once(ledger, path):
        saves.append(ledger)
        if len(saves) == 2:
            raise OSError("synthetic JSON ack failure")
        save_orders(ledger, path)

    monkeypatch.setattr(bot, "save_playerok_orders", fail_ack_save_once)
    event = {
        "event_type": "ITEM_PAID", "deal_id": "deal-ack", "status": "paid",
        "item_id": "listing-1", "sets": 1,
    }

    assert bot.handle_playerok_event(event) is False
    assert load_orders(ledger_path)["core_outbox"]
    assert bot._process_playerok_core_inbox(1).завершено == 1

    store = SQLiteТорговоеХранилище(core_path)
    assert len(saves) == 3
    assert load_orders(ledger_path)["core_outbox"] == []
    assert store.получить_снимок_заказа("Playerok", "deal-ack").ревизия == 1
    assert store.получить_заказ("Playerok", "deal-ack") is None
    assert store.получить_резерв_заказа("Playerok", "deal-ack") is None


def test_playerok_initial_sync_projects_open_deal_without_buyer_notification(monkeypatch, tmp_path):
    from playerok_orders import load_orders, save_orders
    from services.sqlite_trading_store import SQLiteТорговоеХранилище
    from services.trading_core import СостояниеЗаказа

    outputs = _prepare(monkeypatch)
    ledger_path = tmp_path / "playerok_orders.json"
    core_path = tmp_path / "trading_core.sqlite3"
    product = Product(
        "cards-1", "cards", "Набор", "local", "src", 1, 2, "RUB", 0,
        "manual", "low", playerok_item_id="listing-1", playerok_sets_per_item=1,
    )
    monkeypatch.setattr(bot, "PLAYEROK_ORDERS_FILE", ledger_path)
    monkeypatch.setattr(bot, "TRADING_CORE_DB_FILE", str(core_path))
    monkeypatch.setattr(bot, "load_playerok_orders", load_orders)
    monkeypatch.setattr(bot, "save_playerok_orders", save_orders)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (product,))
    monkeypatch.setattr(bot, "_playerok_core_store", None)
    monkeypatch.setenv("PLAYEROK_CORE_PAID_ORDER_INGEST", "1")

    result = bot.handle_playerok_event({
        "event_type": "INITIAL_SYNC", "deal_id": "deal-sync", "status": "paid",
        "item_id": "listing-1", "item_name": "Тестовый лот", "sets": 1,
        "is_initial_sync": True,
    })

    store = SQLiteТорговоеХранилище(core_path)
    snapshot = store.получить_снимок_заказа("Playerok", "deal-sync")
    assert result is None
    assert snapshot is not None
    assert snapshot.заказ.состояние is СостояниеЗаказа.ОПЛАЧЕН
    assert load_orders(ledger_path)["core_outbox"] == []
    assert store.забрать_события(1, источник="Playerok") == ()
    assert store.получить_заказ("Playerok", "deal-sync") is None
    assert store.получить_резерв_заказа("Playerok", "deal-sync") is None
    assert not any("Новая сделка Playerok" in message for message in outputs)


def test_playerok_explicit_paid_after_initial_sync_enters_core_once(monkeypatch, tmp_path):
    from playerok_orders import load_orders, save_orders
    from services.sqlite_trading_store import SQLiteТорговоеХранилище
    from services.trading_core import СостояниеЗаказа

    _prepare(monkeypatch)
    ledger_path = tmp_path / "playerok_orders.json"
    core_path = tmp_path / "trading_core.sqlite3"
    product = Product(
        "cards-1", "cards", "Набор", "local", "src", 1, 2, "RUB", 0,
        "manual", "low", playerok_item_id="listing-1", playerok_sets_per_item=1,
    )
    monkeypatch.setattr(bot, "PLAYEROK_ORDERS_FILE", ledger_path)
    monkeypatch.setattr(bot, "TRADING_CORE_DB_FILE", str(core_path))
    monkeypatch.setattr(bot, "load_playerok_orders", load_orders)
    monkeypatch.setattr(bot, "save_playerok_orders", save_orders)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (product,))
    monkeypatch.setattr(bot, "_playerok_core_store", None)
    monkeypatch.setenv("PLAYEROK_CORE_PAID_ORDER_INGEST", "1")
    monkeypatch.setattr(
        bot,
        "send_trade_offer",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("Steam POST")),
    )
    deal = {
        "deal_id": "deal-sync-paid", "item_id": "listing-1", "item_name": "Набор",
        "sets": 1, "status": "paid",
    }

    bot.handle_playerok_event({"event_type": "INITIAL_SYNC", **deal, "is_initial_sync": True})
    bot.handle_playerok_event({"event_type": "ITEM_PAID", **deal})

    store = SQLiteТорговоеХранилище(core_path)
    assert store.получить_заказ("Playerok", "deal-sync-paid").состояние is СостояниеЗаказа.ОПЛАЧЕН
    assert store.получить_резерв_заказа("Playerok", "deal-sync-paid") is None
    assert store.получить_выдачу_заказа("Playerok", "deal-sync-paid") is None
    assert load_orders(ledger_path)["core_outbox"] == []


def test_catalog_quantity_and_price_updates_preserve_both_marketplace_bindings(monkeypatch):
    _prepare(monkeypatch)
    original = Product("p1", "cards", "Card", "local", "src", 10, 20, "RUB", 3,
                       "manual", "low", "123456", 5, "listing-1", 1)
    saved = []
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (original,))
    monkeypatch.setattr(bot, "save_catalog", lambda _path, values: saved.append(tuple(values)))
    monkeypatch.setattr(bot, "_append_catalog_audit", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(bot, "send_trade_offer", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("Steam POST")))

    quantity_message = _message()
    quantity_message.text = "/catalog_quantity_set p1|9"
    bot.catalog_quantity_set_cmd(quantity_message)
    price_message = _message()
    price_message.text = "/catalog_price_set p1|11|21"
    bot.catalog_price_set_cmd(price_message)

    assert len(saved) == 2
    for rows in saved:
        assert rows[0].funpay_lot_id == "123456"
        assert rows[0].playerok_item_id == "listing-1"


def test_catalog_funpay_bind_reports_and_audits_canonical_lot_id(monkeypatch):
    outputs = _prepare(monkeypatch)
    original = _product()
    saved = []
    audit = []
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (original,))
    monkeypatch.setattr(bot, "save_catalog", lambda path, values: saved.append(tuple(values)))
    monkeypatch.setattr(bot, "_append_catalog_audit", lambda *args: audit.append(args) or True)
    message = _message()
    message.text = "/catalog_funpay_bind p1|00123456|5|CONFIRM"

    bot.catalog_funpay_bind_cmd(message)

    assert saved[0][0].funpay_lot_id == "123456"
    assert audit == [("funpay_lot_bind", "p1", 42, {"lot_id": "123456", "sets_per_item": 5})]
    assert "123456" in outputs[-1]
    assert "00123456" not in outputs[-1]


def test_catalog_funpay_bind_is_admin_only(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (_ for _ in ()).throw(AssertionError("catalog access")))
    message = _message(admin_id=99)
    message.text = "/catalog_funpay_bind p1|123456|1|CONFIRM"

    bot.catalog_funpay_bind_cmd(message)

    assert outputs == []


def test_catalog_funpay_bind_can_remove_existing_local_binding(monkeypatch):
    outputs = _prepare(monkeypatch)
    original = Product("p1", "cards", "Card set", "local", "source-1", 10, 20, "RUB", 3,
                       "steam_trade", "low", "123456", 5)
    saved = []
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (original,))
    monkeypatch.setattr(bot, "save_catalog", lambda _path, rows: saved.append(tuple(rows)))
    monkeypatch.setattr(bot, "_append_catalog_audit", lambda *_args: True)
    message = _message()
    message.text = "/catalog_funpay_bind p1|remove|CONFIRM"

    bot.catalog_funpay_bind_cmd(message)

    assert saved[0][0].funpay_lot_id is None
    assert saved[0][0].funpay_sets_per_item is None
    assert "не запускались" in outputs[-1]


def test_catalog_funpay_bind_storage_failure_does_not_audit_or_report_success(monkeypatch):
    outputs = _prepare(monkeypatch)
    original = _product()
    audit = []
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (original,))
    monkeypatch.setattr(
        bot, "save_catalog",
        lambda *_args: (_ for _ in ()).throw(OSError("synthetic storage failure")),
    )
    monkeypatch.setattr(bot, "_append_catalog_audit", lambda *args: audit.append(args) or True)
    message = _message()
    message.text = "/catalog_funpay_bind p1|123456|5|CONFIRM"

    bot.catalog_funpay_bind_cmd(message)

    assert audit == []
    assert original.funpay_lot_id is None
    assert outputs and "привязка не изменена" in outputs[-1].lower()
    assert "записана только" not in outputs[-1].lower()


def test_catalog_funpay_preview_is_read_only_and_marks_candidate_unverified(monkeypatch):
    outputs = _prepare(monkeypatch)
    product = Product("p1", "cards", "Card set", "local", "source-1", 10, 20,
                      "RUB", 3, "steam_trade", "low", "123456", 5)
    record = {"status": "awaiting_input", "funpay_order_number": "ABC123",
              "sets_per_item": 5, "reservation": None}
    event = {"schema_version": 1, "order_id": "ABC123", "candidate_count": 1,
             "lot_id": "123456"}
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: {"orders": {"key": record}})
    monkeypatch.setattr(bot, "read_order_event", lambda *_args: event)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (product,))
    monkeypatch.setattr(bot, "save_json", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("ledger write")))
    monkeypatch.setattr(bot, "save_catalog", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("catalog write")))
    monkeypatch.setattr(bot, "send_trade_offer", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("Steam POST")))
    message = _message()
    message.text = "/catalog_funpay_preview ABC123"

    bot.catalog_funpay_preview_cmd(message)

    assert outputs and "кандидат" in outputs[-1].lower()
    assert "не подтверждено" in outputs[-1].lower()
    assert "не запускались" in outputs[-1].lower()
    assert record["status"] == "awaiting_input"


def test_catalog_funpay_preview_is_admin_only(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: (_ for _ in ()).throw(AssertionError("ledger read")))
    message = _message(admin_id=99)
    message.text = "/catalog_funpay_preview ABC123"

    bot.catalog_funpay_preview_cmd(message)

    assert outputs == []


@pytest.mark.parametrize("spool_error", (FileNotFoundError, ValueError))
def test_catalog_funpay_preview_fails_closed_for_missing_or_corrupt_spool(monkeypatch, spool_error):
    outputs = _prepare(monkeypatch)
    record = {"status": "awaiting_input", "funpay_order_number": "ABC123",
              "sets_per_item": 5, "reservation": None}
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: {"orders": {"key": record}})
    monkeypatch.setattr(bot, "read_order_event", lambda *_args: (_ for _ in ()).throw(spool_error()))
    monkeypatch.setattr(bot, "load_catalog", lambda *_args: (_ for _ in ()).throw(AssertionError("catalog access after bad event")))
    monkeypatch.setattr(bot, "save_json", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("ledger write")))
    message = _message()
    message.text = "/catalog_funpay_preview ABC123"

    bot.catalog_funpay_preview_cmd(message)

    assert outputs and "не найдено" in outputs[-1].lower()
    assert record["status"] == "awaiting_input"


def test_catalog_funpay_preview_distinguishes_corrupt_catalog_from_missing_mapping(monkeypatch):
    outputs = _prepare(monkeypatch)
    record = {"status": "awaiting_input", "funpay_order_number": "ABC123",
              "sets_per_item": 5, "reservation": None}
    event = {"schema_version": 1, "order_id": "ABC123", "candidate_count": 1,
             "lot_id": "123456"}
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: {"orders": {"key": record}})
    monkeypatch.setattr(bot, "read_order_event", lambda *_args: event)
    monkeypatch.setattr(bot, "load_catalog", lambda *_args: (_ for _ in ()).throw(ValueError("catalog unavailable")))
    monkeypatch.setattr(bot, "save_json", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("ledger write")))
    monkeypatch.setattr(bot, "save_catalog", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("catalog write")))
    message = _message()
    message.text = "/catalog_funpay_preview ABC123"

    bot.catalog_funpay_preview_cmd(message)

    assert outputs and "каталог" in outputs[-1].lower()
    assert "повреждён" in outputs[-1].lower() or "недоступен" in outputs[-1].lower()
    assert record["status"] == "awaiting_input"


def test_catalog_funpay_preview_rejects_duplicate_ledger_order_number(monkeypatch):
    outputs = _prepare(monkeypatch)
    record = {"status": "awaiting_input", "funpay_order_number": "ABC123",
              "sets_per_item": 5, "reservation": None}
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: {"orders": {"key-1": record, "key-2": dict(record)}})
    monkeypatch.setattr(bot, "read_order_event", lambda *_args: (_ for _ in ()).throw(AssertionError("event read for ambiguous order")))
    message = _message()
    message.text = "/catalog_funpay_preview ABC123"

    bot.catalog_funpay_preview_cmd(message)

    assert outputs and "не найдено" in outputs[-1].lower()


def test_catalog_quantity_change_preserves_funpay_binding(monkeypatch):
    _prepare(monkeypatch)
    original = Product("p1", "cards", "Card set", "local", "source-1", 10, 20, "RUB", 3,
                       "steam_trade", "low", "123456", 5)
    saved = []
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (original,))
    monkeypatch.setattr(bot, "save_catalog", lambda _path, rows: saved.append(tuple(rows)))
    monkeypatch.setattr(bot, "_append_catalog_audit", lambda *_args: True)
    message = _message()
    message.text = "/catalog_quantity_set p1|4"

    bot.catalog_quantity_set_cmd(message)

    assert saved[0][0].quantity == 4
    assert saved[0][0].funpay_lot_id == "123456"
    assert saved[0][0].funpay_sets_per_item == 5


def test_catalog_price_change_preserves_funpay_binding(monkeypatch):
    _prepare(monkeypatch)
    original = Product("p1", "cards", "Card set", "local", "source-1", 10, 20, "RUB", 3,
                       "steam_trade", "low", "123456", 5)
    saved = []
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (original,))
    monkeypatch.setattr(bot, "save_catalog", lambda _path, rows: saved.append(tuple(rows)))
    monkeypatch.setattr(bot, "_append_catalog_audit", lambda *_args: True)
    message = _message()
    message.text = "/catalog_price_set p1|11|25"

    bot.catalog_price_set_cmd(message)

    assert saved[0][0].purchase_price == Decimal("11")
    assert saved[0][0].sale_price == Decimal("25")
    assert saved[0][0].funpay_lot_id == "123456"
    assert saved[0][0].funpay_sets_per_item == 5


def test_catalog_update_preserves_funpay_binding(monkeypatch):
    _prepare(monkeypatch)
    original = Product("p1", "cards", "Card set", "local", "source-1", 10, 20, "RUB", 3,
                       "steam_trade", "low", "123456", 5)
    saved = []
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (original,))
    monkeypatch.setattr(bot, "save_catalog", lambda _path, rows: saved.append(tuple(rows)))
    monkeypatch.setattr(bot, "_append_catalog_audit", lambda *_args: True)
    message = _message()
    message.text = "/catalog_update p1|cards|Updated|local|source-1|10|20|RUB|3|steam_trade|low"

    bot.catalog_update_cmd(message)

    assert saved[0][0].name == "Updated"
    assert saved[0][0].funpay_lot_id == "123456"
    assert saved[0][0].funpay_sets_per_item == 5


def test_catalog_quantity_confirmation_redacts_registered_product_id(monkeypatch):
    from log_redaction import register_secret

    outputs = _prepare(monkeypatch)
    secret = "synthetic-catalog-quantity-secret"
    existing = _product(product_id=secret)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (existing,))
    monkeypatch.setattr(bot, "save_catalog", lambda *_args: None)
    monkeypatch.setattr(bot, "_append_catalog_audit", lambda *_args: True)
    message = _message()
    message.text = f"/catalog_quantity_set {secret}|4"
    register_secret("test_catalog_quantity_redaction", secret)
    try:
        bot.catalog_quantity_set_cmd(message)
    finally:
        register_secret("test_catalog_quantity_redaction", "")

    assert secret not in outputs[-1]
    assert "[REDACTED]" in outputs[-1]


@pytest.mark.parametrize("text", ("/catalog_quantity_set p1|-1", "/catalog_quantity_set p1|1.5", "/catalog_quantity_set missing|4"))
def test_catalog_quantity_set_rejects_invalid_or_unknown_values_without_save(monkeypatch, text):
    outputs = _prepare(monkeypatch)
    saved = []
    product_rows = (_product(),)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: product_rows)
    monkeypatch.setattr(bot, "save_catalog", lambda *args: saved.append(args))
    message = _message()
    message.text = text

    bot.catalog_quantity_set_cmd(message)

    assert saved == []
    assert outputs and "Количество не изменено" in outputs[-1]


def test_catalog_quantity_set_rejects_non_owner_without_catalog_access(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(
        bot,
        "load_catalog",
        lambda _path: (_ for _ in ()).throw(AssertionError("catalog must not load")),
    )
    message = _message(admin_id=99)
    message.text = "/catalog_quantity_set p1|8"

    bot.catalog_quantity_set_cmd(message)

    assert outputs == []


@pytest.mark.parametrize(
    ("command", "existing"),
    (("catalog_add", ()), ("catalog_update", None)),
)
def test_catalog_add_update_report_storage_failure_without_auditing(monkeypatch, command, existing):
    outputs = _prepare(monkeypatch)
    audit = []
    rows = (_product(),) if existing is None else existing
    monkeypatch.setattr(bot, "load_catalog", lambda _path: rows)

    def fail_save(*_args):
        raise OSError("synthetic disk failure")

    monkeypatch.setattr(bot, "save_catalog", fail_save)
    monkeypatch.setattr(bot, "_append_catalog_audit", lambda *args: audit.append(args) or True)
    message = _message()
    message.text = (
        f"/{command} p1|cards|Card set|local|source-1|10|20|RUB|3|steam_trade|low"
    )

    getattr(bot, f"{command}_cmd")(message)

    assert outputs and "локального хранилища" in outputs[-1]
    assert "добавлен в локальный каталог" not in outputs[-1]
    assert "обновлён в локальном каталоге" not in outputs[-1]
    assert audit == []


def test_catalog_audit_shows_pricing_proposals_and_bounds_large_history(monkeypatch):
    outputs = _prepare(monkeypatch)
    events = [
        {"event": "x" * 1000, "product_id": "p" * 1000, "details": {}}
        for _ in range(19)
    ]
    events.append({
        "event": "pricing_dry_run",
        "product_id": "manual-input",
        "details": {"status": "dry_run", "proposed_price": "142.857142"},
    })
    monkeypatch.setattr(bot, "load_catalog_events", lambda *_args: tuple(events))

    bot.catalog_audit_cmd(_message())

    assert len(outputs) == 1
    assert len(outputs[0]) <= 3500
    assert "pricing_dry_run" in outputs[0]
    assert "статус=dry_run" in outputs[0]
    assert "предложение=142.857142" in outputs[0]
