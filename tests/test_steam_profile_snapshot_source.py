import pytest

from services.steam_profile_snapshot_source import (
    прочитать_подтверждённые_снимки_профилей_steam,
)


STEAM_ID_A = "76561197960265729"
STEAM_ID_B = "76561197960265730"


def _config():
    return {
        "active": "first",
        "accounts": {
            "first": {
                "display_name": "Первый",
                "steam_id": STEAM_ID_A,
                "asf_bot": "first-asf",
            },
            "backup": {
                "display_name": "Резервный",
                "steam_id": STEAM_ID_B,
                "asf_bot": "backup-asf",
            },
        },
    }


def _empty_page():
    return {"success": True, "assets": [], "descriptions": [], "more_items": False}


def test_snapshot_source_checks_every_asf_identity_before_inventory_reads():
    identities = []
    inventory = []

    def check_identity(bot_name, steam_id):
        identities.append((bot_name, steam_id))
        return {"состояние": "подтверждено", "подключено": True, "совпадает": True}

    def read_inventory(bot_name):
        inventory.append(bot_name)
        return _empty_page()

    batch = прочитать_подтверждённые_снимки_профилей_steam(
        _config(), check_identity, read_inventory,
    )

    assert identities == [
        ("first-asf", STEAM_ID_A),
        ("backup-asf", STEAM_ID_B),
    ]
    assert inventory == ["first-asf", "backup-asf"]
    assert batch.порядок_профилей == ("first", "backup")
    assert batch.steamid64_по_профилям == (STEAM_ID_A, STEAM_ID_B)
    assert tuple(snapshot.steamid64 for snapshot in batch.снимки) == (STEAM_ID_A, STEAM_ID_B)
    assert dict(batch.имя_профиля_по_steamid64) == {
        STEAM_ID_A: "Первый",
        STEAM_ID_B: "Резервный",
    }


def test_snapshot_source_stops_before_all_inventory_reads_on_any_identity_mismatch():
    inventory = []

    def check_identity(bot_name, _steam_id):
        return {
            "состояние": "не_совпадает" if bot_name == "backup-asf" else "подтверждено",
            "подключено": True,
            "совпадает": bot_name != "backup-asf",
        }

    with pytest.raises(ValueError, match="не подтверждён"):
        прочитать_подтверждённые_снимки_профилей_steam(
            _config(), check_identity,
            lambda bot_name: inventory.append(bot_name) or _empty_page(),
        )

    assert inventory == []


def test_snapshot_source_rejects_duplicate_owners_before_asf_calls():
    config = _config()
    config["accounts"]["backup"]["steam_id"] = STEAM_ID_A
    calls = []

    with pytest.raises(ValueError, match="Привязка"):
        прочитать_подтверждённые_снимки_профилей_steam(
            config,
            lambda *_args: calls.append("identity"),
            lambda *_args: calls.append("inventory"),
        )

    assert calls == []
