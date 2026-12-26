"""Проверка выбранных профилей удалённого ASF без сети."""
import json
from urllib.parse import urlsplit

import pytest

from services.asf_remote_instances import _parse_remote_instances
from services.asf_remote_store import RemoteAsfStore


STEAM_ID = "76561198000000001"


class Response:
    status_code = 200
    headers = {}

    def __init__(self, payload):
        self.payload = payload
        self.closed = False

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        yield json.dumps(self.payload).encode()

    def close(self):
        self.closed = True


class Transport:
    def __init__(self, replies):
        self.replies = replies
        self.calls = []
        self.responses = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        path = urlsplit(url).path
        response = Response(self.replies[path])
        self.responses.append(response)
        return response

    def post(self, *args, **kwargs):
        raise AssertionError("Диагностика не должна отправлять команды")


def registry(transport, environment=None):
    return _parse_remote_instances([
        {"id": "east", "название": "Восток", "адрес": "https://east.example.test/Api/Command",
         "переменная_пароля": "ASF_REMOTE_EAST_PASSWORD", "боты": ["First", "Second", "Third"]},
        {"id": "west", "название": "Запад", "адрес": "https://west.example.test/Api/Command",
         "переменная_пароля": "ASF_REMOTE_WEST_PASSWORD", "боты": ["Other"]},
    ], environment=environment if environment is not None else {"ASF_REMOTE_EAST_PASSWORD": "private-test"},
       transport=transport)


def bot(name, connected=True, steam_id=STEAM_ID, **extra):
    return {"Success": True, "Result": {name: {"IsConnectedAndLoggedOn": connected,
                                                "s_SteamID": steam_id, **extra}}}


def test_selected_profiles_checked_only_on_explicit_instance():
    transport = Transport({"/Api/ASF": {"Success": True, "Result": {"Version": "7.0.1.0"}},
                           "/Api/Bot/First": bot("First"), "/Api/Bot/Second": bot("Second", False),
                           "/Api/Bot/Third": bot("Third", steam_id="76561198000000002")})
    result = registry(transport).inspect_instance("east", ["first", "Second", "Third"],
                                                 expected_ids={"First": STEAM_ID, "Third": STEAM_ID})
    assert result == {"id": "east", "состояние": "доступен", "версия": "7.0.1.0", "профили": [
        {"профиль": "First", "состояние": "подтверждено", "совпадает": True},
        {"профиль": "Second", "состояние": "не_подключен", "совпадает": None},
        {"профиль": "Third", "состояние": "не_совпадает", "совпадает": False},
    ]}
    assert [url for url, _ in transport.calls] == ["https://east.example.test/Api/ASF",
        "https://east.example.test/Api/Bot/First", "https://east.example.test/Api/Bot/Second",
        "https://east.example.test/Api/Bot/Third"]
    assert all(not opts["allow_redirects"] and opts["stream"] for _, opts in transport.calls)
    assert all(response.closed for response in transport.responses)
    assert STEAM_ID not in repr(result) and "private-test" not in repr(result)


def test_connected_without_expected_id_is_not_claimed_verified():
    transport = Transport({"/Api/ASF": {"Success": True, "Result": {"Version": "7.0.1.0"}},
                           "/Api/Bot/First": bot("First")})
    result = registry(transport).inspect_instance("east", ["First"])
    assert result["профили"] == [{"профиль": "First", "состояние": "подключен, владелец не сверялся",
                                  "совпадает": None}]
    assert STEAM_ID not in repr(result)


@pytest.mark.parametrize(("instance", "names", "expected"), [
    ("missing", ["First"], None), ("east", [], None), ("east", ["Other"], None),
    ("east", ["First", "first"], None), ("east", ["First,Other"], None),
    ("east", ["First"], {"Other": STEAM_ID}), ("east", ["First"], {"First": "invalid"}),
    ("east", ["First"] * 9, None),
])
def test_invalid_selection_rejected_before_network(instance, names, expected):
    transport = Transport({})
    with pytest.raises(ValueError):
        registry(transport).inspect_instance(instance, names, expected_ids=expected)
    assert transport.calls == []


def test_missing_credentials_and_unavailable_instance_skip_profile_requests():
    transport = Transport({"/Api/ASF": {"Success": False}})
    missing = registry(transport, {}).inspect_instance("east", ["First"])
    assert missing["состояние"] == "не настроен" and not transport.calls
    unavailable = registry(transport).inspect_instance("east", ["First"])
    assert unavailable["состояние"] == "неверный ответ"
    assert unavailable["профили"][0]["состояние"] == "не проверен"
    assert len(transport.calls) == 1


def test_bad_or_reflected_profile_does_not_expose_data_or_block_others():
    transport = Transport({"/Api/ASF": {"Success": True, "Result": {"Version": "7.0.1.0"}},
                           "/Api/Bot/First": bot("First", note="private-test"),
                           "/Api/Bot/Second": bot("Different")})
    result = registry(transport).inspect_instance("east", ["First", "Second"])
    assert [row["состояние"] for row in result["профили"]] == ["ошибка проверки", "ошибка проверки"]
    assert "private-test" not in repr(result)
    assert len(transport.calls) == 3


def test_store_uses_one_registry_snapshot_for_inspection(tmp_path, monkeypatch):
    transport = Transport({"/Api/ASF": {"Success": True, "Result": {"Version": "7.0.1.0"}},
                           "/Api/Bot/First": bot("First")})
    store = RemoteAsfStore(tmp_path)
    calls = []
    monkeypatch.setattr(store, "_registry", lambda: (calls.append(True), registry(transport))[1])
    assert store.inspect_instance("east", ["First"])["профили"][0]["совпадает"] is None
    assert calls == [True]
