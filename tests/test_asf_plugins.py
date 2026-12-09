from types import SimpleNamespace

import pytest

from services.asf_read_only_client import AsfReadOnlyClient


class _Transport:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: self.payload,
        )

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
        },
    )]


@pytest.mark.parametrize("payload", [
    {"Success": False, "Result": [{"Name": "secret raw body"}]},
    {"Success": 1, "Result": []},
    {"Success": True, "Result": {}},
    {"Success": True, "Result": [{"Name": "ASFEnhance"}]},
    {"Success": True, "Result": [{"Name": "ASFEnhance", "Version": 3}]},
    {"Success": True, "Result": [{"Name": "bad\nname", "Version": "1.0"}]},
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
