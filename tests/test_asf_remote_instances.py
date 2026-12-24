import json

import pytest

from services.asf_remote_instances import load_remote_instances


def entry(**changes):
    result = {
        "id": "east",
        "название": "Восточный ASF",
        "адрес": "https://asf.example.test/proxy/Api/Command",
        "переменная_пароля": "ASF_REMOTE_EAST_PASSWORD",
        "боты": ["Storage", "Farm_1"],
    }
    result.update(changes)
    return result


def write_config(tmp_path, entries):
    path = tmp_path / "remote.json"
    path.write_text(json.dumps({"экземпляры": entries}, ensure_ascii=False), encoding="utf-8")
    return path


class FakeResponse:
    status_code = 200
    headers = {}

    def __init__(self):
        self.closed = False

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        yield b'{"Success":true,"Result":{"Version":"7.0.0.0"}}'

    def close(self):
        self.closed = True


class FakeTransport:
    def __init__(self):
        self.calls = []
        self.response = FakeResponse()

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response

    def post(self, *args, **kwargs):
        raise AssertionError("Загрузка реестра не должна вызывать команды")


def test_registry_routes_only_explicit_bots_without_exposing_credentials(tmp_path):
    path = write_config(tmp_path, [
        entry(),
        entry(id="west", название="Западный ASF", адрес="https://west.example.test/Api/Command",
              переменная_пароля="ASF_REMOTE_WEST_PASSWORD", боты=["Trade"]),
    ])
    transport = FakeTransport()
    environment = {"ASF_REMOTE_EAST_PASSWORD": "fake-secret", "ASF_REMOTE_WEST_PASSWORD": "other-secret"}
    registry = load_remote_instances(path, environment=environment, transport=transport)
    assert transport.calls == []
    assert registry.list_public() == (
        {"id": "east", "название": "Восточный ASF", "боты": ("Storage", "Farm_1")},
        {"id": "west", "название": "Западный ASF", "боты": ("Trade",)},
    )
    client = registry.client_for_bot("sToRaGe")
    assert client is not None
    assert "fake-secret" not in repr(client) + repr(registry) + repr(registry.list_public())
    assert "example.test" not in repr(client) + repr(registry) + repr(registry.list_public())
    assert registry.client_for_bot("Unmapped") is None
    assert client.get_instance_status() == {"состояние": "доступен", "версия": "7.0.0.0"}
    assert transport.response.closed
    assert transport.calls == [(
        "https://asf.example.test/proxy/Api/ASF",
        {"headers": {"Authentication": "fake-secret"}, "timeout": 15, "allow_redirects": False, "stream": True},
    )]


@pytest.mark.parametrize("address", [
    "http://asf.example.test/Api/Command",
    "http://127.0.0.1/Api/Command",
    "https://user:password@asf.example.test/Api/Command",
    "https://asf.example.test/Api/Command?token=value",
    "https://asf.example.test/Api/Command?",
    "https://asf.example.test/Api/Command#",
    "https://asf.example.test/Api/Command#fragment",
    "https://asf.example.test:99999/Api/Command",
    "https://asf.example.test:/Api/Command",
    "https://asf.example.test/../Api/Command",
    "https://asf.example.test/%2e%2e/Api/Command",
    "https://asf.example.test/Api/Other",
    "https://asf.example.test\\@other.test/Api/Command",
    "https://[fe80::1%25eth0]/Api/Command",
    "https://asf.example.test/Api/Command\n",
])
def test_rejects_unsafe_urls(tmp_path, address):
    with pytest.raises(ValueError):
        load_remote_instances(write_config(tmp_path, [entry(адрес=address)]), environment={})


@pytest.mark.parametrize("bots", [
    [], ["*"], ["Bot,Other"], ["Bot;status"], ["Bot\nOther"], ["Bot", "bOT"],
    ["."], [".."], ["A" * 129], [None],
])
def test_rejects_invalid_or_duplicate_bots(tmp_path, bots):
    with pytest.raises(ValueError):
        load_remote_instances(write_config(tmp_path, [entry(боты=bots)]), environment={})


def test_rejects_bot_duplicate_across_instances(tmp_path):
    path = write_config(tmp_path, [entry(), entry(id="west", название="Другой", боты=["STORAGE"])])
    with pytest.raises(ValueError):
        load_remote_instances(path, environment={})


@pytest.mark.parametrize("environment", [
    {}, {"ASF_REMOTE_EAST_PASSWORD": ""}, {"ASF_REMOTE_EAST_PASSWORD": "  "},
    {"ASF_REMOTE_EAST_PASSWORD": "secret\r\nInjected: yes"},
    {"ASF_REMOTE_EAST_PASSWORD": "a", "asf_remote_east_password": "b"},
    {"ASF_REMOTE_EAST_PASSWORD": 42},
])
def test_missing_or_invalid_password_fails_only_on_client_creation(tmp_path, environment):
    transport = FakeTransport()
    registry = load_remote_instances(write_config(tmp_path, [entry()]), environment=environment, transport=transport)
    with pytest.raises(ValueError):
        registry.client_for_bot("Storage")
    assert transport.calls == []


@pytest.mark.parametrize("value", ["PASSWORD", "ASF_REMOTE_east_PASSWORD", "ASF_REMOTE_EAST_URL", ""])
def test_rejects_non_reference_password_fields(tmp_path, value):
    with pytest.raises(ValueError):
        load_remote_instances(write_config(tmp_path, [entry(переменная_пароля=value)]))


def test_rejects_invalid_lookup_without_falling_back(tmp_path):
    registry = load_remote_instances(write_config(tmp_path, [entry()]), environment={})
    with pytest.raises(ValueError):
        registry.client_for_bot("Storage,Other")


def test_rejects_duplicate_fields_invalid_encoding_and_oversized_file(tmp_path):
    path = tmp_path / "remote.json"
    for content in (
        b'{"x":1,"x":2}', b'\xff', b' ' * (64 * 1024 + 1), b'{}',
    ):
        path.write_bytes(content)
        with pytest.raises(ValueError):
            load_remote_instances(path, environment={})


def test_rejects_symlink_config(tmp_path):
    target = write_config(tmp_path, [entry()])
    link = tmp_path / "link.json"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("Создание символических ссылок недоступно.")
    with pytest.raises(ValueError):
        load_remote_instances(link, environment={})
def test_remote_command_response_cannot_reflect_password(tmp_path):
    class ReflectingTransport(FakeTransport):
        def post(self, url, **kwargs):
            self.calls.append((url, kwargs))

            class Response:
                status_code = 200

                def raise_for_status(self):
                    pass

                headers = {}

                def iter_content(self, chunk_size):
                    yield b'{"Success":true,"Result":"debug: fake-secret"}'

                def close(self):
                    pass

            return Response()

    transport = ReflectingTransport()
    registry = load_remote_instances(
        write_config(tmp_path, [entry()]),
        environment={"ASF_REMOTE_EAST_PASSWORD": "fake-secret"}, transport=transport,
    )
    success, result = registry.client_for_bot("Storage").get_bot_status("Storage")
    assert not success
    assert "fake-secret" not in result
    assert transport.calls[0][1]["allow_redirects"] is False
def test_remote_command_response_is_bounded_and_closed(tmp_path):
    class LargeTransport(FakeTransport):
        def post(self, url, **kwargs):
            self.calls.append((url, kwargs))
            return self.response

    class LargeResponse(FakeResponse):
        def iter_content(self, chunk_size):
            yield b"x" * (64 * 1024 + 1)

    transport = LargeTransport()
    transport.response = LargeResponse()
    client = load_remote_instances(
        write_config(tmp_path, [entry()]),
        environment={"ASF_REMOTE_EAST_PASSWORD": "fake-secret"}, transport=transport,
    ).client_for_bot("Storage")
    success, result = client.get_bot_status("Storage")
    assert not success and "fake-secret" not in result
    assert transport.response.closed
    assert transport.calls[0][1]["stream"] is True
    assert not client.get_bot_status("Storage,Other")[0]
    assert len(transport.calls) == 1

def test_remote_structured_responses_do_not_expose_password(tmp_path):
    class Response(FakeResponse):
        def __init__(self, payload):
            super().__init__()
            self.payload = payload

        def iter_content(self, chunk_size):
            yield json.dumps(self.payload).encode("utf-8")

    transport = FakeTransport()
    client = load_remote_instances(
        write_config(tmp_path, [entry()]),
        environment={"ASF_REMOTE_EAST_PASSWORD": "7.0.0.0"}, transport=transport,
    ).client_for_bot("Storage")
    assert client.get_instance_status() == {"состояние": "неверный ответ", "версия": None}
    transport.response = Response({"Success": True, "Result": [{"Name": "Plugin", "Version": "7.0.0.0"}]})
    with pytest.raises(ValueError):
        client.get_plugins()
    transport.response = Response({"Success": True, "Result": {"Storage": {"note": "7.0.0.0"}}})
    with pytest.raises(ValueError):
        client.check_steam_id_binding("Storage", "76561198000000001")
    assert transport.response.closed
