import pytest

from notifications import отправить_телеграм


class Response:
    def raise_for_status(self):
        return None

    def json(self):
        return {"ok": True}


def test_notification_sends_once_without_logging_token():
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return Response()

    assert отправить_телеграм("secret", "123", "done", post=post) is True
    assert len(calls) == 1
    assert calls[0][1]["json"]["text"] == "done"


def test_notification_rejects_empty_fields():
    with pytest.raises(ValueError):
        отправить_телеграм("", "123", "done", post=lambda *a, **k: None)
