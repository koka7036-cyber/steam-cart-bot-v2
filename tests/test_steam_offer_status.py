import os

import pytest

os.environ.setdefault("TG_TOKEN", "123456:TEST")


def test_sent_offer_statuses_are_read_only_and_classified(monkeypatch):
    import bot

    html = '''
    <div class="tradeoffer" id="tradeofferid_111">
      <div class="tradeoffer_items_banner accepted">Обмен принят</div>
    </div>
    <div class="tradeoffer" id="tradeofferid_222">
      <div class="tradeoffer_items primary">Ожидает</div>
    </div>
    <div class="tradeoffer" id="tradeofferid_333">
      <div class="tradeoffer_items_banner canceled">Отменено</div>
    </div>
    '''

    class Response:
        text = html

        def raise_for_status(self):
            return None

    monkeypatch.setattr(bot, "get_steam_session", lambda: ("cookie", None))
    monkeypatch.setattr(bot.requests, "get", lambda *args, **kwargs: Response())

    statuses, error = bot.get_sent_steam_offer_statuses()

    assert error is None
    assert statuses == [
        {"offer_id": "111", "status": "accepted", "partner_id": None, "asset_count": 0},
        {"offer_id": "222", "status": "pending", "partner_id": None, "asset_count": 0},
        {"offer_id": "333", "status": "closed", "partner_id": None, "asset_count": 0},
    ]


def test_steam_offer_status_message_is_escaped_and_bounded(monkeypatch):
    from types import SimpleNamespace

    import bot

    statuses = [
        {"offer_id": str(index), "status": "pending", "partner_id": None, "asset_count": 1}
        for index in range(100)
    ]
    orders = {
        f"order-{index}": {
            "key": f"order-{index}",
            "funpay_order_number": "<buyer>&" * 100,
            "steam_trade_offer_id": str(index),
        }
        for index in range(100)
    }
    sent = []
    monkeypatch.setattr(bot, "get_sent_steam_offer_statuses", lambda: (statuses, None))
    monkeypatch.setattr(bot, "_strictly_reconcile_accepted_offers", lambda _statuses: [])
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: {"orders": orders})
    monkeypatch.setattr(bot, "build_admin_keyboard", lambda: "keyboard")
    monkeypatch.setattr(bot.bot, "send_message", lambda _chat, text, **_kwargs: sent.append(str(text)))

    bot.steam_offers_status_cmd(SimpleNamespace(chat=SimpleNamespace(id=7)))

    assert len(sent) == 1
    assert len(sent[0]) <= 3500
    assert "&lt;buyer&gt;&amp;" in sent[0]
    assert "<buyer>" not in sent[0]
    assert "Остальные предложения опущены" in sent[0]


def test_steam_offer_status_redacts_secret_from_error_text(monkeypatch):
    from types import SimpleNamespace

    import bot
    from log_redaction import register_secret

    secret = "synthetic-steam-status-secret"
    register_secret("test_steam_status_error", secret)
    sent = []
    monkeypatch.setattr(
        bot,
        "get_sent_steam_offer_statuses",
        lambda: (None, f"upstream error {secret} <unsafe>"),
    )
    monkeypatch.setattr(bot, "build_admin_keyboard", lambda: None)
    monkeypatch.setattr(bot.bot, "send_message", lambda _chat, text, **_kwargs: sent.append(str(text)))

    try:
        bot.steam_offers_status_cmd(SimpleNamespace(chat=SimpleNamespace(id=7)))
    finally:
        register_secret("test_steam_status_error", "")

    assert len(sent) == 1
    assert secret not in sent[0]
    assert "[REDACTED]" in sent[0]
    assert "&lt;unsafe&gt;" in sent[0]


@pytest.mark.parametrize(("actual_partner", "asset_count", "reason"), [
    ("999", 1, "wrong_recipient"),
    ("716429282", 2, "asset_count_mismatch"),
])
def test_accepted_offer_status_exposes_unverified_delivery_manual_review(
    monkeypatch, actual_partner, asset_count, reason,
):
    from types import SimpleNamespace

    import bot

    key = "fp-order-TEST123"
    record = {
        "key": key,
        "funpay_order_number": "TEST123",
        "status": "offer_sent",
        "steam_trade_offer_id": "111",
        "expected_steam_partner_id": "716429282",
        "reservation": {"asset_ids": ["asset-1"]},
    }
    data = {"orders": {key: record}, "terminal_order_keys": {}}
    sent = []
    monkeypatch.setattr(bot, "get_sent_steam_offer_statuses", lambda: ([{
        "offer_id": "111", "status": "accepted", "partner_id": actual_partner,
        "asset_count": asset_count,
    }], None))
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: data)
    monkeypatch.setattr(bot, "save_json", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(bot, "log_funpay_audit", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(bot, "build_admin_keyboard", lambda: None)
    monkeypatch.setattr(bot.bot, "send_message", lambda _chat, text, **_kwargs: sent.append(str(text)))

    bot.steam_offers_status_cmd(SimpleNamespace(chat=SimpleNamespace(id=7)))

    assert record["status"] == "delivery_uncertain"
    assert record["reservation"] == {"asset_ids": ["asset-1"]}
    assert record["manual_review_reason"] == reason
    assert len(sent) == 1
    assert "требуется ручная проверка" in sent[0].lower()
    if reason == "wrong_recipient":
        assert "получатель" in sent[0].lower()
    else:
        assert "количество активов" in sent[0].lower()


def test_accepted_offer_is_completed_only_after_partner_and_asset_count_match(monkeypatch):
    import bot

    key = "fp-order-TEST123"
    data = {"orders": {key: {
        "key": key,
        "status": "offer_sent",
        "steam_trade_offer_id": "111",
        "steam_trade_partner_id": "716429282",
        "expected_steam_partner_id": "716429282",
        "reservation": {"asset_ids": ["1", "2"]},
    }}, "terminal_order_keys": {}}
    saved = []
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: data)
    monkeypatch.setattr(bot, "save_json", lambda _path, value: saved.append(value))
    monkeypatch.setattr(bot, "log_funpay_audit", lambda *args, **kwargs: None)
    consumed = []
    monkeypatch.setattr(bot, "consume_reservation_from_cache", lambda reservation: consumed.append(reservation) or True)

    changed = bot._strictly_reconcile_accepted_offers([{
        "offer_id": "111", "status": "accepted", "partner_id": "716429282", "asset_count": 2,
    }])

    assert changed == [(key, "offer_sent", "111")]
    assert data["orders"][key]["status"] == "completed"
    assert data["orders"][key]["reservation"] is None
    assert saved
    assert consumed == [{"asset_ids": ["1", "2"]}]


def test_accepted_offer_reconciliation_removes_stale_cache_asset_before_closing_order(monkeypatch):
    from copy import deepcopy
    import bot
    from funpay_orders import filter_reserved_assets

    key = "fp-order-TEST123"
    reservation = {"asset_ids": ["1"]}
    data = {"orders": {key: {
        "key": key,
        "status": "offer_sent",
        "steam_trade_offer_id": "111",
        "expected_steam_partner_id": "716429282",
        "reservation": reservation,
    }}, "terminal_order_keys": {}}
    cache = {"games": {"Game": {"Card": ["1", "2"]}}, "total_cards": 2}
    saved_paths = []

    def load_json(_path, _default=None):
        return deepcopy(cache)

    def save_json(path, value):
        nonlocal cache
        saved_paths.append(path)
        if path == bot.CACHE_FILE:
            cache = deepcopy(value)

    monkeypatch.setattr(bot, "load_funpay_orders", lambda: data)
    monkeypatch.setattr(bot, "load_json", load_json)
    monkeypatch.setattr(bot, "save_json", save_json)
    monkeypatch.setattr(bot, "log_funpay_audit", lambda *args, **kwargs: None)

    changed = bot._strictly_reconcile_accepted_offers([{
        "offer_id": "111", "status": "accepted", "partner_id": "716429282", "asset_count": 1,
    }])

    assert changed == [(key, "offer_sent", "111")]
    assert cache["games"]["Game"]["Card"] == ["2"]
    assert cache["total_cards"] == 1
    assert data["orders"][key]["status"] == "completed"
    assert data["orders"][key]["reservation"] is None
    assert data["orders"][key]["consumed_asset_ids"] == ["1"]
    assert saved_paths[0] == bot.CACHE_FILE
    late_snapshot = {"games": {"Game": {"Card": ["1", "2"]}}, "total_cards": 2}
    available = filter_reserved_assets(late_snapshot, data["orders"], {})
    assert available["games"]["Game"]["Card"] == ["2"]


def test_accepted_offer_cache_write_failure_keeps_reservation_blocking_stale_asset(monkeypatch):
    from copy import deepcopy
    import bot
    from funpay_orders import filter_reserved_assets

    key = "fp-order-TEST123"
    reservation = {"asset_ids": ["1"]}
    data = {"orders": {key: {
        "key": key,
        "status": "offer_sent",
        "steam_trade_offer_id": "111",
        "expected_steam_partner_id": "716429282",
        "reservation": reservation,
    }}, "terminal_order_keys": {}}
    cache = {"games": {"Game": {"Card": ["1", "2"]}}, "total_cards": 2}
    saved_paths = []

    def save_json(path, value):
        saved_paths.append(path)
        if path == bot.CACHE_FILE:
            raise OSError("synthetic cache write failure")

    monkeypatch.setattr(bot, "load_funpay_orders", lambda: data)
    monkeypatch.setattr(bot, "load_json", lambda _path, _default=None: deepcopy(cache))
    monkeypatch.setattr(bot, "save_json", save_json)
    monkeypatch.setattr(bot, "log_funpay_audit", lambda *args, **kwargs: None)

    changed = bot._strictly_reconcile_accepted_offers([{
        "offer_id": "111", "status": "accepted", "partner_id": "716429282", "asset_count": 1,
    }])

    assert changed == []
    assert data["orders"][key]["status"] == "completion_review"
    assert data["orders"][key]["manual_review_reason"] == "cache_reconcile_failed"
    assert data["orders"][key]["reservation"] == reservation
    assert saved_paths == [bot.CACHE_FILE, bot.FP_ORDERS_FILE]
    available = filter_reserved_assets(cache, data["orders"], {})
    assert available["games"]["Game"]["Card"] == ["2"]


def test_accepted_offer_ledger_failure_retries_safely_after_restart(monkeypatch):
    from copy import deepcopy
    import bot
    from funpay_orders import filter_reserved_assets

    key = "fp-order-TEST123"
    reservation = {"asset_ids": ["1"]}
    persisted_ledger = {"orders": {key: {
        "key": key,
        "status": "offer_sent",
        "steam_trade_offer_id": "111",
        "expected_steam_partner_id": "716429282",
        "reservation": reservation,
    }}, "terminal_order_keys": {}}
    persisted_cache = {"games": {"Game": {"Card": ["1", "2"]}}, "total_cards": 2}
    fail_ledger_once = True

    def save_json(path, value):
        nonlocal fail_ledger_once, persisted_ledger, persisted_cache
        if path == bot.CACHE_FILE:
            persisted_cache = deepcopy(value)
        elif path == bot.FP_ORDERS_FILE:
            if fail_ledger_once:
                fail_ledger_once = False
                raise OSError("synthetic order ledger failure")
            persisted_ledger = deepcopy(value)

    monkeypatch.setattr(bot, "load_funpay_orders", lambda: deepcopy(persisted_ledger))
    monkeypatch.setattr(bot, "load_json", lambda _path, _default=None: deepcopy(persisted_cache))
    monkeypatch.setattr(bot, "save_json", save_json)
    monkeypatch.setattr(bot, "log_funpay_audit", lambda *args, **kwargs: None)
    status = [{"offer_id": "111", "status": "accepted", "partner_id": "716429282", "asset_count": 1}]

    import pytest
    with pytest.raises(OSError, match="synthetic order ledger failure"):
        bot._strictly_reconcile_accepted_offers(status)

    assert persisted_ledger["orders"][key]["status"] == "offer_sent"
    assert persisted_ledger["orders"][key]["reservation"] == reservation
    assert persisted_cache["games"]["Game"]["Card"] == ["2"]
    after_restart = filter_reserved_assets(persisted_cache, persisted_ledger["orders"], {})
    assert after_restart["games"]["Game"]["Card"] == ["2"]

    changed = bot._strictly_reconcile_accepted_offers(status)

    assert changed == [(key, "offer_sent", "111")]
    assert persisted_ledger["orders"][key]["status"] == "completed"
    assert persisted_ledger["orders"][key]["reservation"] is None
    assert persisted_ledger["orders"][key]["consumed_asset_ids"] == ["1"]
    late_snapshot = {"games": {"Game": {"Card": ["1", "2"]}}, "total_cards": 2}
    available = filter_reserved_assets(late_snapshot, persisted_ledger["orders"], {})
    assert available["games"]["Game"]["Card"] == ["2"]


def test_accepted_offer_with_mismatch_stays_pending(monkeypatch):
    import bot

    key = "fp-order-TEST123"
    data = {"orders": {key: {
        "key": key,
        "status": "offer_sent",
        "steam_trade_offer_id": "111",
        "steam_trade_partner_id": "716429282",
        "expected_steam_partner_id": "716429282",
        "reservation": {"asset_ids": ["1", "2"]},
    }}, "terminal_order_keys": {}}
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: data)
    monkeypatch.setattr(bot, "save_json", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "log_funpay_audit", lambda *args, **kwargs: None)

    changed = bot._strictly_reconcile_accepted_offers([{
        "offer_id": "111", "status": "accepted", "partner_id": "999", "asset_count": 2,
    }])

    assert changed == []
    assert data["orders"][key]["status"] == "delivery_uncertain"
    assert data["orders"][key]["manual_review_reason"] == "wrong_recipient"


def test_accepted_offer_without_independent_recipient_stays_uncertain(monkeypatch):
    import bot

    key = "fp-order-TEST123"
    reservation = {"asset_ids": ["1", "2"]}
    data = {"orders": {key: {
        "key": key,
        "status": "offer_sent",
        "steam_trade_offer_id": "111",
        "steam_trade_partner_id": "716429282",
        "recipient_authorization": {
            "source": "buyer_trade_url",
            "partner_id": "716429282",
            "authorized_by_auto_delivery": True,
        },
        "steam_recipient_verification": {
            "source": "buyer_directed",
            "partner_id": "716429282",
        },
        "reservation": reservation,
    }}, "terminal_order_keys": {}}
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: data)
    monkeypatch.setattr(bot, "save_json", lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "log_funpay_audit", lambda *args, **kwargs: None)

    changed = bot._strictly_reconcile_accepted_offers([{
        "offer_id": "111", "status": "accepted", "partner_id": "716429282", "asset_count": 2,
    }])

    assert changed == []
    assert data["orders"][key]["status"] == "delivery_uncertain"
    assert data["orders"][key]["manual_review_reason"] == "recipient_unverified"
    assert data["orders"][key]["reservation"] == reservation


def test_reconciliation_ignores_malformed_status_entries(monkeypatch):
    import bot

    key = "fp-order-TEST123"
    record = {
        "key": key,
        "status": "offer_sent",
        "steam_trade_offer_id": "111",
        "expected_steam_partner_id": "716429282",
        "reservation": {"asset_ids": ["1"]},
    }
    data = {"orders": {key: record}, "terminal_order_keys": {}}
    saved = []
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: data)
    monkeypatch.setattr(bot, "save_json", lambda *args: saved.append(args))
    monkeypatch.setattr(bot, "log_funpay_audit", lambda *args, **kwargs: None)

    assert bot._strictly_reconcile_accepted_offers([None, "malformed"]) == []
    assert record["status"] == "offer_sent"
    assert record["reservation"] == {"asset_ids": ["1"]}
    assert not saved
