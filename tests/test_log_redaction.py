import logging

from log_redaction import RedactingFormatter, redact_text


def test_redacts_telegram_token_and_url():
    token = "123456789:" + "ABCDEFGHIJKLMNOPQRSTUVWXYZ" + "_123456"
    text = f"https://api.telegram.org/bot{token}/getUpdates?x=1"
    result = redact_text(text)
    assert token not in result
    assert "[REDACTED]" in result
    assert "getUpdates" in result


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
