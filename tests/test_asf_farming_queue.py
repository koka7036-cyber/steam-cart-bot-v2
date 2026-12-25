"""Проверки очереди фарма ASF без сети и реальных аккаунтов."""

import pytest

from services.asf_command_center import AsfCommandCenter
from services.asf_read_only_client import AsfReadOnlyClient


def payload(games, *, connected=True, extra=False):
    bot = {
        "IsConnectedAndLoggedOn": connected,
        "BotConfig": {"SteamPassword": "SECRET"},
        "CardsFarmer": {"NowFarming": True, "Paused": False,
                        "CurrentGamesFarming": [], "GamesToFarm": games},
    }
    result = {"TestBot": bot}
    if extra:
        result["OtherBot"] = bot
    return {"Success": True, "Result": result}


def client_for(monkeypatch, response):
    calls = []
    def read(_self, url, **kwargs):
        calls.append(url)
        return response
    monkeypatch.setattr(AsfReadOnlyClient, "_get_json", read)
    return AsfReadOnlyClient("http://127.0.0.1:1242/Api/Command"), calls


def test_queue_projects_only_bounded_app_ids(monkeypatch, tmp_path):
    games = [{"AppID": i + 1, "GameName": "SECRET", "Other": "SECRET"} for i in range(20)]
    client, calls = client_for(monkeypatch, payload(games))
    result = client.get_farming_queue("testbot")
    assert calls == ["http://127.0.0.1:1242/Api/Bot/testbot"]
    assert result == {"подключено": True, "игр_в_очереди": 20,
                      "app_ids": list(range(1, 17)), "неполная": True}
    center = AsfCommandCenter(lambda: {"accounts": {"one": {"asf_bot": "testbot"}}},
                              {"farming_queue": lambda *_: result}, tmp_path / "history.db")
    plan = center.preview("farming_queue", ["one"])
    rows = center.execute("farming_queue", ["one"], revision=plan["revision"])
    assert rows[0]["outcome"] == "успех"
    assert "AppID: 1, 2, 3" in rows[0]["summary"]
    assert "неполный" in rows[0]["summary"]
    assert "SECRET" not in str(center.history())


def test_empty_and_offline_queues(monkeypatch, tmp_path):
    client, _ = client_for(monkeypatch, payload([]))
    assert client.get_farming_queue("TestBot") == {
        "подключено": True, "игр_в_очереди": 0, "app_ids": [], "неполная": False,
    }
    client, _ = client_for(monkeypatch, payload([], connected=False))
    result = client.get_farming_queue("TestBot")
    assert result == {"подключено": False, "игр_в_очереди": None, "app_ids": [], "неполная": True}
    center = AsfCommandCenter(lambda: {"accounts": {"one": {"asf_bot": "TestBot"}}},
                              {"farming_queue": lambda *_: result}, tmp_path / "history.db")
    assert center.execute("farming_queue", ["one"])[0]["outcome"] == "недоступен"


@pytest.mark.parametrize("games", [
    [{"AppID": True}], [{"AppID": 0}], [{"AppID": 2**32}], [{"AppID": "SECRET"}],
    [{"AppID": 1}, {"AppID": 1}], [None], [{"AppID": {"secret": "SECRET"}}],
])
def test_invalid_queue_is_explicitly_incomplete(monkeypatch, games):
    client, _ = client_for(monkeypatch, payload(games))
    result = client.get_farming_queue("TestBot")
    assert result["app_ids"] == [] and result["неполная"] is True
    assert result["игр_в_очереди"] == len(games)
    assert "SECRET" not in str(result)


def test_queue_rejects_multiple_bot_results(monkeypatch):
    client, _ = client_for(monkeypatch, payload([], extra=True))
    with pytest.raises(ValueError):
        client.get_farming_queue("TestBot")


@pytest.mark.parametrize("result", [
    {"подключено": True, "игр_в_очереди": 2, "app_ids": [1], "неполная": False},
    {"подключено": True, "игр_в_очереди": 2, "app_ids": [1, 1], "неполная": False},
    {"подключено": True, "игр_в_очереди": 1, "app_ids": [True], "неполная": False},
    {"подключено": True, "игр_в_очереди": 0, "app_ids": [], "неполная": True},
    {"подключено": False, "игр_в_очереди": 1, "app_ids": [1], "неполная": False},
    {"подключено": "true", "игр_в_очереди": 0, "app_ids": [], "неполная": False},
])
def test_command_rejects_inconsistent_projection(tmp_path, result):
    center = AsfCommandCenter(lambda: {"accounts": {"one": {"asf_bot": "TestBot"}}},
                              {"farming_queue": lambda *_: result}, tmp_path / "history.db")
    assert center.execute("farming_queue", ["one"])[0]["outcome"] == "ошибка"


@pytest.mark.parametrize("bot", [None, "all", "Online", "OFFLINE", "*", "one,two", "one/two", " testbot", "one;two"])
def test_ambiguous_bot_selector_is_rejected_before_io(monkeypatch, tmp_path, bot):
    client, calls = client_for(monkeypatch, payload([]))
    with pytest.raises(ValueError):
        client.get_farming_queue(bot)
    center = AsfCommandCenter(lambda: {"accounts": {"one": {"asf_bot": bot}}},
                              {"farming_queue": lambda *_: calls.append("called")}, tmp_path / "history.db")
    with pytest.raises(ValueError):
        center.preview("farming_queue", ["one"])
    assert calls == [] and center.history() == []


def test_duplicate_bot_bindings_are_rejected(monkeypatch, tmp_path):
    center = AsfCommandCenter(lambda: {"accounts": {"one": {"asf_bot": "Bot"}, "two": {"asf_bot": "bot"}}},
                              {"farming_queue": lambda *_: pytest.fail("unexpected read")}, tmp_path / "history.db")
    with pytest.raises(ValueError):
        center.preview("farming_queue", ["one", "two"])
