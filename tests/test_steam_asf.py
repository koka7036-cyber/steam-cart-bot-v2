import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import steam_asf
from steam_inventory import SteamInventoryPaginationError


def test_команда_asf_отправляется_через_ipc(monkeypatch):
    запросы = []
    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", "http://127.0.0.1:1242/Api/Command")

    def post(url, **kwargs):
        запросы.append((url, kwargs))
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"Success": True, "Result": "ASF OK"},
        )

    monkeypatch.setattr(steam_asf.requests, "post", post)

    успешно, результат = steam_asf.выполнить_команду_asf("status")

    assert успешно is True
    assert результат == "ASF OK"
    assert запросы[0][0].endswith("/Api/Command")
    assert запросы[0][1]["json"] == {"Command": "status"}
    assert запросы[0][1]["timeout"] == 15


def test_freepackages_version_uses_only_fixed_read_only_command(monkeypatch):
    запросы = []
    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", "http://127.0.0.1:1242/Api/Command")
    monkeypatch.setattr(steam_asf, "ПАРОЛЬ_IPC_ASF", "synthetic-ipc-password")

    def post(url, **kwargs):
        запросы.append((url, kwargs))
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"Success": True, "Result": "FreePackages 1.7.2.4"},
        )

    monkeypatch.setattr(steam_asf.requests, "post", post)
    assert steam_asf.get_freepackages_version_for_dashboard("SteamBot") == (
        True, "FreePackages 1.7.2.4",
    )
    assert запросы == [(
        "http://127.0.0.1:1242/Api/Command",
        {
            "json": {"Command": "freepackages"},
            "headers": {"Authentication": "synthetic-ipc-password"},
            "timeout": 15,
            "allow_redirects": False,
        },
    )]


def test_freepackages_queue_uses_one_bound_read_only_command(monkeypatch):
    запросы = []
    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", "http://127.0.0.1:1242/Api/Command")
    monkeypatch.setattr(steam_asf, "ПАРОЛЬ_IPC_ASF", "synthetic-ipc-password")

    def post(url, **kwargs):
        запросы.append((url, kwargs))
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {
                "Success": True,
                "Result": "<SteamBot> Бесплатных пакетов в очереди: 2. Активаций использовано: 1/25.",
            },
        )

    monkeypatch.setattr(steam_asf.requests, "post", post)
    assert steam_asf.get_freepackages_queue_status_for_dashboard("SteamBot") == (
        True, "<SteamBot> Бесплатных пакетов в очереди: 2. Активаций использовано: 1/25.",
    )
    assert запросы == [(
        "http://127.0.0.1:1242/Api/Command",
        {
            "json": {"Command": "queuestatus SteamBot"},
            "headers": {"Authentication": "synthetic-ipc-password"},
            "timeout": 15,
            "allow_redirects": False,
        },
    )]
    запросы.clear()
    assert steam_asf.get_freepackages_queue_status_for_dashboard("SteamBot;clearqueue") == (
        False, "Некорректное имя профиля ASF для чтения очереди FreePackages.",
    )
    assert запросы == []


def test_команда_asf_использует_пароль_через_заголовок_без_вывода(monkeypatch):
    запросы = []
    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", "http://127.0.0.1:1242/Api/Command")
    monkeypatch.setattr(steam_asf, "ПАРОЛЬ_IPC_ASF", "***REDACTED***")

    def post(url, **kwargs):
        запросы.append(kwargs)
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"Success": True, "Result": "ok"},
        )

    monkeypatch.setattr(steam_asf.requests, "post", post)

    успешно, _ = steam_asf.выполнить_команду_asf("status")

    assert успешно is True
    assert запросы[0]["headers"] == {"Authentication": "***REDACTED***"}


def test_ошибка_http_asf_не_раскрывает_ответ(monkeypatch):
    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", "http://127.0.0.1:1242/Api/Command")
    class ОшибкаЗапроса(steam_asf.requests.RequestException):
        pass

    def post(*_args, **_kwargs):
        raise ОшибкаЗапроса("секретный ответ ASF")

    monkeypatch.setattr(steam_asf.requests, "post", post)

    успешно, результат = steam_asf.выполнить_команду_asf("status")

    assert успешно is False
    assert "секретный ответ ASF" not in результат
    assert результат == "ASF IPC недоступен: ОшибкаЗапроса"


def test_plain_http_remote_asf_endpoint_is_rejected_before_sending_password(monkeypatch):
    from unittest.mock import Mock

    post = Mock()
    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", "http://192.0.2.10:1242/Api/Command")
    monkeypatch.setattr(steam_asf, "ПАРОЛЬ_IPC_ASF", "synthetic-asf-password")
    monkeypatch.setattr(steam_asf.requests, "post", post)

    result = steam_asf.проверить_доступность_asf()

    assert result == (False, "Удалённый ASF IPC требует HTTPS.")
    post.assert_not_called()


def test_https_remote_asf_endpoint_remains_supported_with_password_header(monkeypatch):
    from unittest.mock import Mock

    post = Mock(return_value=SimpleNamespace(
        status_code=200,
        raise_for_status=lambda: None,
        json=lambda: {"Success": True, "Result": "ok"},
    ))
    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", "https://asf.example.test:1242/Api/Command")
    monkeypatch.setattr(steam_asf, "ПАРОЛЬ_IPC_ASF", "synthetic-asf-password")
    monkeypatch.setattr(steam_asf.requests, "post", post)

    assert steam_asf.проверить_доступность_asf() == (True, "ok")
    assert post.call_args.kwargs["headers"] == {"Authentication": "synthetic-asf-password"}


def test_read_only_clients_keep_multiple_asf_instances_isolated():
    client_type = getattr(steam_asf, "AsfReadOnlyClient", None)
    assert client_type is not None, "Добавьте клиент ASF с независимой конфигурацией экземпляра"

    requests_seen = []

    class Transport:
        @staticmethod
        def post(url, **kwargs):
            requests_seen.append((url, kwargs))
            return SimpleNamespace(
                status_code=200,
                raise_for_status=lambda: None,
                json=lambda: {"Success": True, "Result": url},
            )

        @staticmethod
        def get(*_args, **_kwargs):
            raise AssertionError("Для проверки статуса GET не ожидается")

    transport = Transport()
    first = client_type(
        "http://127.0.0.1:1242/Api/Command", "synthetic-secret-first", transport=transport,
    )
    second = client_type(
        "https://asf.example.test:1242/Api/Command", "synthetic-secret-second", transport=transport,
    )

    assert first.check_availability() == (True, "http://127.0.0.1:1242/Api/Command")
    assert second.get_bot_status("BotTwo") == (True, "https://asf.example.test:1242/Api/Command")
    assert requests_seen[0] == (
        "http://127.0.0.1:1242/Api/Command",
        {"json": {"Command": "status"}, "headers": {"Authentication": "synthetic-secret-first"}, "timeout": 15, "allow_redirects": False},
    )
    assert requests_seen[1] == (
        "https://asf.example.test:1242/Api/Command",
        {"json": {"Command": "status BotTwo"}, "headers": {"Authentication": "synthetic-secret-second"}, "timeout": 15, "allow_redirects": False},
    )


def test_read_only_asf_client_repr_does_not_expose_credentials():
    client_type = getattr(steam_asf, "AsfReadOnlyClient", None)
    assert client_type is not None, "Добавьте клиент ASF с безопасным представлением"
    client = client_type(
        "https://asf.example.test:1242/Api/Command", "synthetic-private-ipc-secret",
    )

    assert "synthetic-private-ipc-secret" not in repr(client)


def test_read_only_asf_client_rejects_remote_plain_http_before_transport():
    client_type = getattr(steam_asf, "AsfReadOnlyClient", None)
    assert client_type is not None, "Добавьте клиент ASF с проверкой транспорта"
    calls = []

    class Transport:
        @staticmethod
        def post(url, **kwargs):
            calls.append((url, kwargs))
            raise AssertionError("Удалённый HTTP не должен обращаться к transport")

        @staticmethod
        def get(*_args, **_kwargs):
            raise AssertionError("Для проверки статуса GET не ожидается")

    client = client_type(
        "http://192.0.2.10:1242/Api/Command", "synthetic-ipc-secret", transport=Transport(),
    )

    assert client.check_availability() == (False, "Удалённый ASF IPC требует HTTPS.")
    assert calls == []


def test_read_only_asf_status_does_not_follow_redirect_or_read_its_body():
    from unittest.mock import Mock

    client_type = getattr(steam_asf, "AsfReadOnlyClient", None)
    assert client_type is not None, "Добавьте клиент ASF с безопасной обработкой redirects"
    response = SimpleNamespace(
        status_code=302,
        raise_for_status=lambda: None,
        json=Mock(side_effect=AssertionError("redirect body must not be read")),
    )
    calls = []

    class Transport:
        @staticmethod
        def post(url, **kwargs):
            calls.append((url, kwargs))
            return response

        @staticmethod
        def get(*_args, **_kwargs):
            raise AssertionError("Для проверки статуса GET не ожидается")

    client = client_type(
        "https://asf.example.test:1242/Api/Command", "synthetic-secret", transport=Transport(),
    )

    assert client.check_availability() == (False, "ASF IPC вернул неожиданный HTTP-статус.")
    assert calls[0][1]["allow_redirects"] is False
    response.json.assert_not_called()


@pytest.mark.parametrize("payload", [
    {"Success": "false", "Result": "malformed status"},
    {"Success": 1, "Result": "malformed status"},
    {"Success": None, "Result": "malformed status"},
    {"Result": "missing Success field"},
])
def test_read_only_asf_status_requires_boolean_success(payload):
    client_type = getattr(steam_asf, "AsfReadOnlyClient", None)
    assert client_type is not None, "Добавьте read-only ASF клиент"

    class Transport:
        @staticmethod
        def post(_url, **_kwargs):
            return SimpleNamespace(
                status_code=200,
                raise_for_status=lambda: None,
                json=lambda: payload,
            )

        @staticmethod
        def get(*_args, **_kwargs):
            raise AssertionError("Для проверки статуса GET не ожидается")

    client = client_type(
        "https://asf.example.test:1242/Api/Command", transport=Transport(),
    )

    assert client.check_availability() == (
        False, "ASF IPC вернул неожиданный формат ответа.",
    )


def test_read_only_asf_bot_status_preserves_legacy_outer_whitespace_normalization():
    client_type = getattr(steam_asf, "AsfReadOnlyClient", None)
    assert client_type is not None, "Добавьте read-only ASF клиент"
    requests_seen = []

    class Transport:
        @staticmethod
        def post(url, **kwargs):
            requests_seen.append(kwargs["json"]["Command"])
            return SimpleNamespace(
                status_code=200,
                raise_for_status=lambda: None,
                json=lambda: {"Success": True, "Result": "ok"},
            )

        @staticmethod
        def get(*_args, **_kwargs):
            raise AssertionError("Для проверки статуса GET не ожидается")

    client = client_type(
        "https://asf.example.test:1242/Api/Command", transport=Transport(),
    )

    assert client.get_bot_status(" BotTwo ") == (True, "ok")
    assert requests_seen == ["status BotTwo"]


def test_специализированные_команды_asf(monkeypatch):
    команды = []

    def выполнить(команда):
        команды.append(команда)
        return True, "ok"

    class ReadOnlyClient:
        @staticmethod
        def check_availability():
            команды.append("status")
            return True, "ok"

        @staticmethod
        def get_bot_status(имя):
            команды.append(f"status {имя}")
            return True, "ok"

    monkeypatch.setattr(steam_asf, "выполнить_команду_asf", выполнить)
    monkeypatch.setattr(steam_asf, "_создать_read_only_клиент_asf", ReadOnlyClient)

    assert steam_asf.проверить_доступность_asf() == (True, "ok")
    assert steam_asf.получить_код_2фа_asf("SteamBot") == (True, "ok")
    assert steam_asf.подтвердить_2фа_asf("SteamBot") == (True, "ok")
    assert steam_asf.получить_статус_бота_asf("SteamBot") == (True, "ok")
    assert команды == ["status", "2fa SteamBot", "2faok SteamBot", "status SteamBot"]


def test_статус_бота_отбрасывает_опасные_имена(monkeypatch):
    monkeypatch.setattr(steam_asf, "выполнить_команду_asf", lambda *_: (_ for _ in ()).throw(AssertionError("IPC не должен вызываться")))
    assert steam_asf.получить_статус_бота_asf("SteamBot; 2fa") == (False, "Некорректное имя бота ASF.")


def test_команды_steam_guard_отбрасывают_опасные_имена_до_ipc(monkeypatch):
    monkeypatch.setattr(steam_asf, "выполнить_команду_asf", lambda *_: (_ for _ in ()).throw(AssertionError("IPC не должен вызываться")))
    for команда in (steam_asf.получить_код_2фа_asf, steam_asf.подтвердить_2фа_asf):
        for имя in ("SteamBot; 2fa", "SteamBot\n2fa", "   ", None):
            assert команда(имя) == (False, "Некорректное имя бота ASF.")


def test_read_only_asf_inventory_uses_exact_bot_route_and_shared_parser(monkeypatch):
    fixture_path = Path(__file__).parent / "fixtures" / "asf_inventory_response_v7_0_1_0.json"
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    raw = json.dumps(payload).encode("utf-8")
    response = SimpleNamespace(
        status_code=200,
        headers={"Content-Length": str(len(raw))},
        raise_for_status=lambda: None,
        iter_content=lambda chunk_size: (raw[offset:offset + chunk_size] for offset in range(0, len(raw), chunk_size)),
        close=lambda: None,
    )
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs))
        return response

    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", "http://127.0.0.1:1242/Api/Command")
    monkeypatch.setattr(steam_asf, "ПАРОЛЬ_IPC_ASF", "synthetic-asf-password")
    monkeypatch.setattr(steam_asf.requests, "get", get)

    page = steam_asf.получить_инвентарь_asf("demo_asf_bot")

    assert page["success"] is True
    assert page["assets"][0]["assetid"] == "10000000001"
    assert calls[0][0] == "http://127.0.0.1:1242/Api/Bot/demo_asf_bot/Inventory/753/6"
    assert calls[0][1]["headers"] == {"Authentication": "synthetic-asf-password"}
    assert calls[0][1]["timeout"] == 15
    assert calls[0][1]["allow_redirects"] is False


def test_asf_inventory_rejects_unsafe_bot_route_before_network(monkeypatch):
    from unittest.mock import Mock

    get = Mock()
    monkeypatch.setattr(steam_asf.requests, "get", get)

    with pytest.raises(SteamInventoryPaginationError):
        steam_asf.получить_инвентарь_asf("../private")

    get.assert_not_called()


@pytest.mark.parametrize("address", [
    "http://192.0.2.10:1242/Api/Command",
    "http://127.0.0.1:1242/Api/Command?token=secret",
    "http://127.0.0.1:1242/Api/Other",
])
def test_asf_inventory_rejects_unsafe_or_unexpected_ipc_address(address, monkeypatch):
    from unittest.mock import Mock

    get = Mock()
    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", address)
    monkeypatch.setattr(steam_asf.requests, "get", get)

    with pytest.raises(SteamInventoryPaginationError):
        steam_asf.получить_инвентарь_asf("demo_asf_bot")

    get.assert_not_called()


def test_asf_inventory_rejects_redirect_without_reading_redirect_body(monkeypatch):
    from unittest.mock import Mock

    response = SimpleNamespace(status_code=302, raise_for_status=lambda: None)
    response.json = Mock(side_effect=AssertionError("redirect body must not be read"))
    get = Mock(return_value=response)
    monkeypatch.setattr(steam_asf.requests, "get", get)

    with pytest.raises(SteamInventoryPaginationError):
        steam_asf.получить_инвентарь_asf("demo_asf_bot")

    get.assert_called_once()
    response.json.assert_not_called()


def test_asf_inventory_supports_https_reverse_proxy_prefix(monkeypatch):
    fixture_path = Path(__file__).parent / "fixtures" / "asf_inventory_response_v7_0_1_0.json"
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    raw = json.dumps(payload).encode("utf-8")
    response = SimpleNamespace(
        status_code=200,
        headers={"Content-Length": str(len(raw))},
        raise_for_status=lambda: None,
        iter_content=lambda chunk_size: (raw[offset:offset + chunk_size] for offset in range(0, len(raw), chunk_size)),
        close=lambda: None,
    )
    calls = []
    monkeypatch.setattr(steam_asf, "АДРЕС_IPC_ASF", "https://asf.example.test:1242/proxy/Api/Command")
    monkeypatch.setattr(steam_asf.requests, "get", lambda url, **kwargs: (calls.append((url, kwargs)), response)[1])

    page = steam_asf.получить_инвентарь_asf("demo_asf_bot")

    assert page["success"] is True
    assert calls[0][0] == "https://asf.example.test:1242/proxy/Api/Bot/demo_asf_bot/Inventory/753/6"


def test_asf_inventory_http_error_does_not_expose_server_body(monkeypatch):
    secret = "synthetic-private-error-body"
    response = SimpleNamespace(
        status_code=500,
        raise_for_status=lambda: (_ for _ in ()).throw(steam_asf.requests.HTTPError(secret)),
        json=lambda: {"Message": secret},
    )
    monkeypatch.setattr(steam_asf.requests, "get", lambda *_args, **_kwargs: response)

    with pytest.raises(SteamInventoryPaginationError) as error:
        steam_asf.получить_инвентарь_asf("demo_asf_bot")

    assert secret not in str(error.value)


def test_asf_inventory_rejects_oversized_content_length_before_reading(monkeypatch):
    import services.asf_read_only_client as asf_client
    from unittest.mock import Mock

    response = SimpleNamespace(
        status_code=200,
        headers={"Content-Length": str(asf_client._MAX_ASF_JSON_RESPONSE_BYTES + 1)},
        raise_for_status=lambda: None,
        iter_content=Mock(side_effect=AssertionError("oversized response must not be read")),
        close=Mock(),
    )
    monkeypatch.setattr(steam_asf.requests, "get", lambda *_args, **_kwargs: response)

    with pytest.raises(SteamInventoryPaginationError, match="превышает допустимый размер"):
        steam_asf.получить_инвентарь_asf("demo_asf_bot")

    response.iter_content.assert_not_called()
    response.close.assert_called_once()


def test_asf_inventory_caps_stream_without_content_length(monkeypatch):
    import services.asf_read_only_client as asf_client

    monkeypatch.setattr(asf_client, "_MAX_ASF_JSON_RESPONSE_BYTES", 32)
    reads = []

    class Response:
        status_code = 200
        headers = {}

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size):
            reads.append(chunk_size)
            yield b"{" * 32
            yield b"x"

        def close(self):
            self.closed = True

    response = Response()
    monkeypatch.setattr(steam_asf.requests, "get", lambda *_args, **_kwargs: response)

    with pytest.raises(SteamInventoryPaginationError, match="превышает допустимый размер"):
        steam_asf.получить_инвентарь_asf("demo_asf_bot")

    assert reads == [64 * 1024]
    assert response.closed is True
