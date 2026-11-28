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
        {"offer_id": "111", "status": "accepted"},
        {"offer_id": "222", "status": "pending"},
        {"offer_id": "333", "status": "closed"},
    ]
