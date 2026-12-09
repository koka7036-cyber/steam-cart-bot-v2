import json
from types import SimpleNamespace

import pytest

from services.asf_read_only_client import AsfReadOnlyClient


class _Transport:
    def __init__(self, payload=None, *, body=None, headers=None):
        self.payload = payload
        self.body = body if body is not None else json.dumps(payload).encode("utf-8")
        self.headers = headers if headers is not None else {
            "Content-Length": str(len(self.body)),
        }
        self.calls = []
        self.response = None

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        self.response = SimpleNamespace(
            status_code=200,
            headers=self.headers,
            raise_for_status=lambda: None,
            json=lambda: self.payload,
            closed=False,
            read_started=False,
            close=lambda: setattr(self.response, "closed", True),
        )
        def iter_content(chunk_size):
            self.response.read_started = True
            return iter(
                self.body[offset:offset + chunk_size]
                for offset in range(0, len(self.body), chunk_size)
            )
        self.response.iter_content = iter_content
        return self.response

    def post(self, *_args, **_kwargs):
        raise AssertionError("Чтение ASF-плагинов не должно вызывать POST")


def test_asf_plugins_use_documented_get_and_return_only_name_and_version():
    transport = _Transport({
        "Success": True,
        "Message": "OK",
        "Result": [{
            "Name": "ASFEnhance",
            "Version": "3.0.0.4",
            "WebPath": "/plugin/panel",
            "PrivatePath": "C:\\private",
        }],
    })
    client = AsfReadOnlyClient(
        "https://asf.example.test:1242/prefix/Api/Command",
        "synthetic-ipc-secret",
        transport=transport,
    )

    plugins = client.get_plugins()

    assert plugins == [{"название": "ASFEnhance", "версия": "3.0.0.4"}]
    assert transport.calls == [(
        "https://asf.example.test:1242/prefix/Api/Plugins",
        {
            "headers": {"Authentication": "synthetic-ipc-secret"},
            "timeout": 15,
            "allow_redirects": False,
            "stream": True,
        },
    )]


@pytest.mark.parametrize("payload", [
    {"Success": False, "Result": [{"Name": "secret raw body"}]},
    {"Success": 1, "Result": []},
    {"Success": True, "Result": {}},
    {"Success": True, "Result": [{"Name": "ASFEnhance"}]},
    {"Success": True, "Result": [{"Name": "ASFEnhance", "Version": 3}]},
    {"Success": True, "Result": [{"Name": "bad\nname", "Version": "1.0"}]},
    {"Success": True, "Result": [{"Name": "C:\\private\\key", "Version": "1.0"}]},
    {"Success": True, "Result": [{"Name": "Bearer synthetic-secret-token", "Version": "1.0"}]},
    {"Success": True, "Result": [{"Name": "0123456789abcdef0123456789abcdef", "Version": "1.0"}]},
    {"Success": True, "Result": [{"Name": "ASFEnhance", "Version": "../private"}]},
    {"Success": True, "Result": [{"Name": "ASFEnhance", "Version": "0123456789abcdef0123456789abcdef"}]},
    {"Success": True, "Result": [{"Name": "x" * 129, "Version": "1.0"}]},
    {"Success": True, "Result": [{"Name": "x", "Version": "v" * 65}]},
])
def test_asf_plugins_reject_malformed_or_unsafe_response_without_leaking_body(payload):
    client = AsfReadOnlyClient(
        "http://127.0.0.1:1242/Api/Command",
        transport=_Transport(payload),
    )

    with pytest.raises(ValueError) as error:
        client.get_plugins()

    assert "secret raw body" not in str(error.value)
    assert "bad\nname" not in str(error.value)


def test_asf_plugins_accept_empty_successful_list():
    client = AsfReadOnlyClient(
        "http://127.0.0.1:1242/Api/Command",
        transport=_Transport({"Success": True, "Result": []}),
    )

    assert client.get_plugins() == []


def test_asf_plugins_reject_oversized_content_length_before_reading_body():
    transport = _Transport(
        body=b"{}",
        headers={"Content-Length": str(64 * 1024 + 1)},
    )
    client = AsfReadOnlyClient(
        "http://127.0.0.1:1242/Api/Command",
        transport=transport,
    )

    with pytest.raises(ValueError):
        client.get_plugins()

    assert transport.response.read_started is False
    assert transport.response.closed is True


def test_asf_plugins_stream_is_bounded_even_without_content_length():
    transport = _Transport(
        body=b" " * (64 * 1024 + 1),
        headers={},
    )
    client = AsfReadOnlyClient(
        "http://127.0.0.1:1242/Api/Command",
        transport=transport,
    )

    with pytest.raises(ValueError):
        client.get_plugins()

    assert transport.response.read_started is True
    assert transport.response.closed is True
