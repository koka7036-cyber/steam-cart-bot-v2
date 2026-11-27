import os

os.environ.setdefault("TG_TOKEN", "123456:TEST")


def test_fresh_saved_cookie_is_validated_before_use(monkeypatch):
    import bot

    monkeypatch.setattr(bot, "load_json", lambda *_args: {
        "steamLoginSecure": "stale-cookie",
        "timestamp": 9999999999,
    })
    calls = []
    monkeypatch.setattr(
        bot,
        "_steam_session_cookie_is_valid",
        lambda value: calls.append(value) or False,
    )
    monkeypatch.setattr(bot, "STEAM_LOGIN", "")
    monkeypatch.setattr(bot, "STEAM_PASSWORD", "")

    cookie, error = bot.get_steam_session()

    assert cookie is None
    assert "логин Steam" in error
    assert calls == ["stale-cookie"]


def test_valid_saved_cookie_refreshes_timestamp(monkeypatch):
    import bot

    persisted = {"steamLoginSecure": "valid-cookie", "timestamp": 1}
    monkeypatch.setattr(bot, "load_json", lambda *_args: persisted.copy())
    monkeypatch.setattr(bot, "_steam_session_cookie_is_valid", lambda value: value == "valid-cookie")
    saved = []
    monkeypatch.setattr(bot, "save_json", lambda path, value: saved.append((path, value)))

    cookie, error = bot.get_steam_session()

    assert cookie == "valid-cookie"
    assert error is None
    assert saved and saved[0][1]["steamLoginSecure"] == "valid-cookie"
    assert saved[0][1]["timestamp"] > 1
