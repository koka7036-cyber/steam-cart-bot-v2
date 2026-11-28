import os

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


def test_accepted_offer_is_completed_only_after_partner_and_asset_count_match(monkeypatch):
    import bot

    key = "fp-order-TEST123"
    data = {"orders": {key: {
        "key": key,
        "status": "offer_sent",
        "steam_trade_offer_id": "111",
        "steam_trade_partner_id": "716429282",
        "reservation": {"asset_ids": ["1", "2"]},
    }}, "terminal_order_keys": {}}
    saved = []
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: data)
    monkeypatch.setattr(bot, "save_json", lambda _path, value: saved.append(value))
    monkeypatch.setattr(bot, "log_funpay_audit", lambda *args, **kwargs: None)

    changed = bot._strictly_reconcile_accepted_offers([{
        "offer_id": "111", "status": "accepted", "partner_id": "716429282", "asset_count": 2,
    }])

    assert changed == [(key, "offer_sent", "111")]
    assert data["orders"][key]["status"] == "completed"
    assert data["orders"][key]["reservation"] is None
    assert saved


def test_accepted_offer_with_mismatch_stays_pending(monkeypatch):
    import bot

    key = "fp-order-TEST123"
    data = {"orders": {key: {
        "key": key,
        "status": "offer_sent",
        "steam_trade_offer_id": "111",
        "steam_trade_partner_id": "716429282",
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
