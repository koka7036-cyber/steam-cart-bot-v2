"""Чтение FunPay-чата только на поддельных HTTP-ответах."""
import json

import pytest
import requests

from services.funpay_chat_reader import читать_чат_funpay


NODE = "123456789"
HOME = '<div data-app-data="{&quot;userId&quot;:42}"></div>'


def history(messages=None, node=NODE, name="private-42-77"):
    if messages is None:
        messages = [
            {"id": 4, "author": 99, "html": "<b>Неизвестный</b>"},
            {"id": 2, "author": 77, "html": "<b>Здравствуйте</b> &amp; привет"},
            {"id": 1, "author": 0, "html": "Заказ создан"},
            {"id": 3, "author": 42, "html": "Добрый день"},
        ]
    return {"chat": {"node": {"id": node, "name": name}, "messages": messages}}


class Response:
    def __init__(self, chunks, status=200):
        self.chunks, self.status_code, self.closed = chunks, status, False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    def iter_content(self, size):
        yield from self.chunks


class Cookies:
    def __init__(self):
        self.values = []

    def set(self, *args, **kwargs):
        self.values.append((args, kwargs))


class Session:
    def __init__(self, responses):
        self.cookies, self.responses, self.calls, self.closed = Cookies(), iter(responses), [], False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response


def response(body):
    if not isinstance(body, str):
        body = json.dumps(body, ensure_ascii=False)
    return Response([body.encode("utf-8")])


@pytest.fixture
def config(tmp_path):
    path = tmp_path / "funpay_config.json"
    path.write_text(json.dumps({"golden_key": "test-private-key"}), encoding="utf-8")
    return path


def test_read_only_projects_confirmed_authors_and_closes_everything(config):
    before = config.read_bytes()
    home, chat = response(HOME), response(history())
    session = Session([home, chat])
    result = читать_чат_funpay(NODE, каталог_данных=config.parent, session_factory=lambda: session)
    assert result == {"чат_id": NODE, "сообщения": [
        {"сообщение_id": "1", "отправитель": "Системное событие", "текст": "Заказ создан", "дата": ""},
        {"сообщение_id": "2", "отправитель": "Покупатель", "текст": "Здравствуйте & привет", "дата": ""},
        {"сообщение_id": "3", "отправитель": "Продавец", "текст": "Добрый день", "дата": ""},
        {"сообщение_id": "4", "отправитель": "Неизвестный отправитель", "текст": "Неизвестный", "дата": ""},
    ]}
    assert session.closed and home.closed and chat.closed and config.read_bytes() == before
    assert session.cookies.values == [(("golden_key", "test-private-key"), {"domain": "funpay.com", "path": "/", "secure": True})]
    assert [url for url, _ in session.calls] == ["https://funpay.com/", "https://funpay.com/chat/history"]
    assert all(kw["allow_redirects"] is False and kw["stream"] is True and 0 < kw["timeout"] <= 8 for _, kw in session.calls)
    assert session.calls[1][1]["params"]["node"] == NODE
    assert "test-private-key" not in repr(result)


def test_last_24_are_selected_after_sorting(config):
    messages = [{"id": i, "author": 77, "html": str(i)} for i in range(30, 0, -1)]
    session = Session([response(HOME), response(history(messages))])
    result = читать_чат_funpay(NODE, каталог_данных=config.parent, session_factory=lambda: session)
    assert [m["сообщение_id"] for m in result["сообщения"]] == [str(i) for i in range(7, 31)]


@pytest.mark.parametrize("node", ["", "0", "012", "１２", "1/../2", "1234567890123456", None, 123, True])
def test_invalid_node_does_not_read_config_or_connect(tmp_path, node):
    def forbidden():
        pytest.fail("Запрос не должен выполняться")

    with pytest.raises(ValueError):
        читать_чат_funpay(node, каталог_данных=tmp_path, session_factory=forbidden)


@pytest.mark.parametrize("payload", [
    {}, history(node="987"), history(node=None), history(name="unknown"), history(name="private-42-42"),
    history([{"id": 1, "author": 77}, {"id": 1, "author": 77}]),
    history([{"id": True, "author": 77}]), history([{"id": 1, "author": False}]),
    history([{"id": 1, "author": None}]), history([{"id": 1, "author": 77, "html": "<" * 257}]),
    history([{"id": 1, "author": 77, "html": "x" * 8193}]), history([{}] * 101),
])
def test_unconfirmed_history_is_rejected_without_raw_data(config, payload):
    session = Session([response(HOME), response(payload)])
    with pytest.raises(ValueError, match="Не удалось подтвердить чтение") as error:
        читать_чат_funpay(NODE, каталог_данных=config.parent, session_factory=lambda: session)
    assert session.closed and "test-private-key" not in str(error.value)


@pytest.mark.parametrize("bad", [
    Response([b"redirect"], 302), Response([b"x" * (1024 * 1024 + 1)]),
    response('<div data-app-data="{&quot;userId&quot;:0}"></div>'),
    response('<div data-app-data="{&quot;userId&quot;:42,&quot;userId&quot;:43}"></div>'),
    requests.ConnectionError("test-private-key"),
])
def test_failed_auth_or_transport_never_reads_history(config, bad):
    session = Session([bad])
    with pytest.raises(ValueError, match="Не удалось подтвердить чтение") as error:
        читать_чат_funpay(NODE, каталог_данных=config.parent, session_factory=lambda: session)
    assert session.closed and len(session.calls) == 1 and "test-private-key" not in str(error.value)


def test_missing_or_invalid_config_does_not_connect(tmp_path):
    def forbidden():
        pytest.fail("Запрос не должен выполняться")

    with pytest.raises(ValueError, match="Не удалось подтвердить чтение"):
        читать_чат_funpay(NODE, каталог_данных=tmp_path, session_factory=forbidden)
    (tmp_path / "funpay_config.json").write_text('{"golden_key":"a","golden_key":"b"}', encoding="utf-8")
    with pytest.raises(ValueError, match="Не удалось подтвердить чтение"):
        читать_чат_funpay(NODE, каталог_данных=tmp_path, session_factory=forbidden)


def test_known_key_is_redacted_if_echoed_in_message(config):
    session = Session([response(HOME), response(history([{"id": 1, "author": 77, "html": "test-private-key"}]))])
    result = читать_чат_funpay(NODE, каталог_данных=config.parent, session_factory=lambda: session)
    assert result["сообщения"][0]["текст"] == "***REDACTED***"
