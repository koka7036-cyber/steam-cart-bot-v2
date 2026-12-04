import logging

from log_redaction import RedactingFormatter, redact_text, register_secret


def test_redacts_telegram_token_and_url():
    token = "123456789:" + "ABCDEFGHIJKLMNOPQRSTUVWXYZ" + "_123456"
    text = f"https://api.telegram.org/bot{token}/getUpdates?x=1"
    result = redact_text(text)
    assert token not in result
    assert "[REDACTED]" in result
    assert "getUpdates" in result


def test_redacts_steam_trade_url_token_but_preserves_diagnostic_context():
    secret = "SteamTradeSecret_012345"
    url = f"https://steamcommunity.com/tradeoffer/new/?partner=123456789&token={secret}"

    result = redact_text(f"failed to inspect trade URL {url}")

    assert secret not in result
    assert "partner=123456789" in result
    assert "token=[REDACTED]" in result


def test_formatter_redacts_steam_trade_url_token_from_exception_traceback():
    secret = "SteamTradeTraceSecret_012345"
    url = f"https://steamcommunity.com/tradeoffer/new/?partner=123456789&token={secret}"
    try:
        raise RuntimeError(f"request failed for {url}")
    except RuntimeError:
        record = logging.LogRecord("test", logging.ERROR, __file__, 1, "failed", (), None)
        record.exc_info = __import__("sys").exc_info()

    output = RedactingFormatter("%(message)s\n%(exc_text)s").format(record)

    assert secret not in output
    assert "partner=123456789" in output
    assert "token=[REDACTED]" in output


def test_formatter_redacts_exception_text():
    token = "123456789:" + "ABCDEFGHIJKLMNOPQRSTUVWXYZ" + "_123456"
    try:
        raise RuntimeError(f"request failed for bot{token}")
    except RuntimeError:
        record = logging.LogRecord("test", logging.ERROR, __file__, 1, "failed", (), None)
        record.exc_info = __import__("sys").exc_info()
    output = RedactingFormatter("%(message)s\n%(exc_text)s").format(record)
    assert token not in output
    assert "[REDACTED]" in output


def test_redacts_asf_ipc_password_from_messages_and_tracebacks(monkeypatch):
    secret = "synthetic-asf-password-123"
    monkeypatch.setenv("ASF_IPC_PASSWORD", secret)
    try:
        raise RuntimeError(f"Authentication: {secret}")
    except RuntimeError:
        record = logging.LogRecord("test", logging.ERROR, __file__, 1, "failed", (), None)
        record.exc_info = __import__("sys").exc_info()

    result = RedactingFormatter("%(message)s\n%(exc_text)s").format(record)

    assert secret not in result
    assert "[REDACTED]" in result


def test_redacts_registered_runtime_credentials_from_bare_error_text():
    golden_key = "synthetic-funpay-golden-key-123"
    steam_cookie = "76561198000000000%7C%7Csynthetic-steam-session-cookie"
    register_secret("test_funpay_key", golden_key)
    register_secret("test_steam_cookie", steam_cookie)

    result = RedactingFormatter("%(message)s").format(
        logging.LogRecord(
            "test", logging.ERROR, __file__, 1,
            f"request failed {golden_key} {steam_cookie}", (), None,
        )
    )

    assert golden_key not in result
    assert steam_cookie not in result
    assert result.count("[REDACTED]") == 2


def test_registering_rotated_credential_drops_previous_value():
    register_secret("test_rotating_credential", "synthetic-old-credential")
    register_secret("test_rotating_credential", "synthetic-new-credential")

    result = redact_text("synthetic-old-credential synthetic-new-credential")

    assert "synthetic-old-credential" in result
    assert "synthetic-new-credential" not in result


def test_registered_secret_is_redacted_after_case_normalization():
    secret = "Synthetic-Currency-Secret"
    register_secret("test_case_normalized_secret", secret)
    try:
        result = redact_text(f"{secret.lower()} {secret.upper()}")
    finally:
        register_secret("test_case_normalized_secret", "")

    assert secret.lower() not in result
    assert secret.upper() not in result
    assert result == "[REDACTED] [REDACTED]"
