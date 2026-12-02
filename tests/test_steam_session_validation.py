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


def test_saved_session_cookie_for_another_steam_profile_is_rejected_before_network(monkeypatch):
    import bot

    expected_id = "76561198000000001"
    wrong_cookie = "76561198000000000%7C%7Csynthetic-token"
    calls = []

    class FakeWeb:
        headers = {}

        class Cookies:
            @staticmethod
            def set(*_args, **_kwargs):
                return None

        cookies = Cookies()

        def get(self, *_args, **_kwargs):
            calls.append("get")
            return type("Response", (), {
                "status_code": 200,
                "url": "https://steamcommunity.com/my/profile",
                "text": "g_rgProfileData = {}",
            })()

    monkeypatch.setattr(bot, "STEAM_ID", expected_id)
    monkeypatch.setattr(bot.requests, "Session", FakeWeb)

    assert bot._steam_session_cookie_is_valid(wrong_cookie) is False
    assert calls == []


def test_steam_session_cookie_profile_binding_accepts_matching_id_encodings(monkeypatch):
    import bot

    steam_id64 = "76561197960265729"
    monkeypatch.setattr(bot, "STEAM_ID", steam_id64)

    assert bot._steam_cookie_matches_configured_profile(f"{steam_id64}%7c%7csynthetic-token") is True
    assert bot._steam_cookie_matches_configured_profile("1||synthetic-token") is True
    assert bot._steam_cookie_matches_configured_profile("not-a-steam-id%7C%7Csynthetic-token") is False


def test_steam_cookie_can_be_checked_against_an_explicit_selected_account(monkeypatch):
    import bot

    configured_id = "76561198000000001"
    selected_id = "76561198000000002"
    monkeypatch.setattr(bot, "STEAM_ID", configured_id)
    selected_cookie = f"{selected_id}%7C%7Csynthetic-token"
    configured_cookie = f"{configured_id}%7C%7Csynthetic-token"

    assert bot._steam_cookie_matches_configured_profile(
        selected_cookie, expected_steam_id=selected_id
    ) is True
    assert bot._steam_cookie_matches_configured_profile(
        configured_cookie, expected_steam_id=selected_id
    ) is False
    assert bot._steam_cookie_matches_configured_profile(selected_cookie) is False


def test_explicit_account_cookie_mismatch_is_rejected_before_network(monkeypatch):
    import bot

    calls = []

    class FakeWeb:
        def __init__(self):
            self.headers = {}
            self.cookies = type("Cookies", (), {"set": lambda *_args, **_kwargs: None})()

        def get(self, *_args, **_kwargs):
            calls.append("get")
            raise AssertionError("network must not be used for a mismatched account")

    monkeypatch.setattr(bot, "STEAM_ID", "76561198000000001")
    monkeypatch.setattr(bot.requests, "Session", FakeWeb)
    cookie = "76561198000000001%7C%7Csynthetic-token"

    assert bot._steam_session_cookie_is_valid_for_profile(
        cookie, "76561198000000002"
    ) is False
    assert calls == []


def test_new_auth_session_rejects_a_profile_id_mismatch_before_steam_guard(monkeypatch):
    from unittest.mock import Mock

    import bot

    class FakeResponse:
        def json(self):
            return {"response": {
                "publickey_mod": "11",
                "publickey_exp": "3",
                "timestamp": "1",
                "client_id": "synthetic-client",
                "request_id": "synthetic-request",
                "steamid": "76561198000000000",
            }}

    twofa = Mock(return_value=(False, "synthetic 2FA path reached"))
    finalize = Mock(return_value=("synthetic-cookie", None))
    monkeypatch.setattr(bot, "STEAM_ID", "76561198000000001")
    monkeypatch.setattr(bot, "STEAM_LOGIN", "synthetic-login")
    monkeypatch.setattr(bot, "STEAM_PASSWORD", "synthetic-password")
    monkeypatch.setattr(bot, "load_json", lambda *_args: {})
    monkeypatch.setattr(bot.requests, "get", lambda *_args, **_kwargs: FakeResponse())
    monkeypatch.setattr(bot.requests, "post", lambda *_args, **_kwargs: FakeResponse())
    monkeypatch.setattr(bot.rsa, "encrypt", lambda *_args: b"synthetic-encrypted-password")
    monkeypatch.setattr(bot, "получить_код_2фа_asf", twofa)
    monkeypatch.setattr(bot, "_finalize_steam_web_session", finalize)

    cookie, error = bot.get_steam_session(force_new=True)

    assert cookie is None
    assert "STEAM_ID" in error
    twofa.assert_not_called()
    finalize.assert_not_called()


def test_asf_guard_error_response_is_not_echoed_to_caller(monkeypatch):
    from unittest.mock import Mock

    import bot

    monkeypatch.setattr(bot, "load_json", lambda *_args: {})
    monkeypatch.setattr(bot, "STEAM_LOGIN", "test-login")
    monkeypatch.setattr(bot, "STEAM_PASSWORD", "test-password")
    monkeypatch.setattr(bot, "STEAM_ID", "76561198000000000")
    monkeypatch.setattr(bot, "requests", type("Requests", (), {
        "get": staticmethod(lambda *_args, **_kwargs: type("Response", (), {
            "json": lambda self: {"response": {"publickey_mod": "11", "publickey_exp": "3", "timestamp": "1"}}
        })()),
        "post": staticmethod(lambda *_args, **_kwargs: type("Response", (), {
            "json": lambda self: {"response": {"client_id": "client", "request_id": "request", "steamid": "76561198000000000"}}
        })()),
    }))
    monkeypatch.setattr(bot.rsa, "encrypt", lambda *_args: b"encrypted")
    monkeypatch.setattr(bot, "_steam_asf_bot_for_configured_session", lambda: "bound-asf-account")
    get_code = Mock(return_value=(False, "Steam Guard code=ASF_SECRET"))
    monkeypatch.setattr(bot, "получить_код_2фа_asf", get_code)

    cookie, error = bot.get_steam_session(force_new=True)

    assert cookie is None
    assert "ASF_SECRET" not in error
    assert error == "Не удалось получить код Steam Guard из ASF. Проверь состояние ASF и повтори авторизацию."
    get_code.assert_called_once_with("bound-asf-account")


def test_steam_password_is_not_used_if_telegram_cannot_delete_message(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    import bot

    secret = "SYNTHETIC_STEAM_PASSWORD"
    send = Mock()
    authenticate = Mock()
    monkeypatch.setattr(bot.bot, "delete_message", Mock(side_effect=RuntimeError("synthetic delete failure")))
    monkeypatch.setattr(bot.bot, "send_message", send)
    monkeypatch.setattr(bot, "get_steam_session", authenticate)
    monkeypatch.setattr(bot, "build_admin_keyboard", lambda: "keyboard")
    monkeypatch.setattr(bot, "logging", Mock())
    monkeypatch.setattr(bot, "pending_steam_password_admin", {7})
    message = SimpleNamespace(chat=SimpleNamespace(id=7), message_id=88)

    bot._handle_steam_password_input(message, secret)

    authenticate.assert_not_called()
    assert 7 not in bot.pending_steam_password_admin
    assert secret not in send.call_args.args[1]
    assert secret not in str(bot.logging.mock_calls)


def test_steam_password_authentication_starts_only_after_successful_delete(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    import bot

    events = []
    secret = "SYNTHETIC_STEAM_PASSWORD"
    send = Mock(side_effect=lambda *_args, **_kwargs: (events.append("send") or SimpleNamespace(message_id=99)))
    authenticate = Mock(side_effect=lambda **_kwargs: (events.append("authenticate") or ("cookie", None)))
    monkeypatch.setattr(bot.bot, "delete_message", Mock(side_effect=lambda *_args: events.append("delete")))
    monkeypatch.setattr(bot.bot, "send_message", send)
    monkeypatch.setattr(bot, "get_steam_session", authenticate)
    monkeypatch.setattr(bot, "build_admin_keyboard", lambda: "keyboard")
    message = SimpleNamespace(chat=SimpleNamespace(id=7), message_id=88)

    bot._handle_steam_password_input(message, secret)

    assert events[:3] == ["delete", "send", "authenticate"]
    authenticate.assert_called_once_with(force_new=True, password_override=secret)
    assert all(secret not in str(args) for args in send.call_args_list)


def test_pending_steam_password_is_not_routed_from_group_or_non_admin_chat(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    import bot

    secret = "SYNTHETIC_STEAM_PASSWORD"
    password_handler = Mock()
    send = Mock()
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default,
    )
    monkeypatch.setattr(bot, "pending_steam_password_admin", {42})
    monkeypatch.setattr(bot, "_handle_steam_password_input", password_handler)
    monkeypatch.setattr(bot.bot, "send_message", send)

    messages = (
        SimpleNamespace(
            chat=SimpleNamespace(id=-10042, type="group"),
            from_user=SimpleNamespace(id=42), text=secret, message_id=1,
            reply_to_message=None,
        ),
        SimpleNamespace(
            chat=SimpleNamespace(id=99, type="private"),
            from_user=SimpleNamespace(id=99), text=secret, message_id=2,
            reply_to_message=None,
        ),
    )
    for message in messages:
        bot.handle_all_messages(message)

    password_handler.assert_not_called()
    assert all(secret not in str(call) for call in send.call_args_list)
    assert bot.pending_steam_password_admin == {42}
