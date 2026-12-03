import json
import pytest
from steam_accounts import загрузить_аккаунты, выбрать_аккаунт
from services.steam_account_service import asf_бот_для_steam_id

def test_accounts_are_redacted_and_invalid_entries_ignored(tmp_path):
    path = tmp_path / "accounts.json"
    path.write_text(json.dumps({"active": "main", "accounts": {"main": {"display_name": "Основной", "steam_id": "76561198716897350", "asf_bot": "main_bot", "password": "secret"}, "bad": {"steam_id": "1", "asf_bot": "bad"}}}), encoding="utf-8")
    config = загрузить_аккаунты(path)
    assert list(config["accounts"]) == ["main"]
    assert "password" not in config["accounts"]["main"]

def test_select_rejects_unknown_account():
    with pytest.raises(ValueError):
        выбрать_аккаунт({"accounts": {}}, "unknown")


def test_asf_bot_resolution_requires_profile_to_match_configured_steam_session():
    config = {
        "accounts": {
            "main": {
                "display_name": "Основной",
                "steam_id": "76561198000000001",
                "asf_bot": "primary-asf",
            }
        }
    }

    assert asf_бот_для_steam_id(config, "main", "76561198000000001") == "primary-asf"
    with pytest.raises(ValueError, match="не совпадает с настроенным STEAM_ID"):
        asf_бот_для_steam_id(config, "main", "76561198000000002")


def test_asf_bot_resolution_rejects_non_ascii_or_malformed_session_id():
    config = {
        "accounts": {
            "main": {
                "display_name": "Основной",
                "steam_id": "76561198000000001",
                "asf_bot": "primary-asf",
            }
        }
    }

    with pytest.raises(ValueError):
        asf_бот_для_steam_id(config, "main", "٧٦٥٦١١٩٨٠٠٠٠٠٠٠١")


def test_accounts_with_non_ascii_steam_id_digits_are_ignored(tmp_path):
    path = tmp_path / "accounts.json"
    path.write_text(
        json.dumps({"accounts": {"bad": {
            "steam_id": "٧٦٥٦١١٩٨٠٠٠٠٠٠١", "asf_bot": "secondary"
        }}}),
        encoding="utf-8",
    )

    assert загрузить_аккаунты(path)["accounts"] == {}


def test_accounts_with_out_of_range_personal_steam_id_are_ignored(tmp_path):
    path = tmp_path / "steam_accounts.json"
    path.write_text(json.dumps({
        "accounts": {
            "invalid": {
                "display_name": "Некорректный ID",
                "steam_id": "11111111111111111",
                "asf_bot": "invalid-asf",
            },
        },
    }), encoding="utf-8")

    assert загрузить_аккаунты(path) == {"active": None, "accounts": {}}


def test_duplicate_steam_identity_rejects_ambiguous_account_configuration(tmp_path):
    path = tmp_path / "steam_accounts.json"
    contents = json.dumps({
        "active": "first",
        "accounts": {
            "first": {
                "display_name": "Первый профиль",
                "steam_id": "76561198000000001",
                "asf_bot": "first-asf",
            },
            "alias": {
                "display_name": "Дублирующий профиль",
                "steam_id": "76561198000000001",
                "asf_bot": "second-asf",
            },
        },
    })
    path.write_text(contents, encoding="utf-8")

    with pytest.raises(ValueError, match="SteamID повторяется"):
        загрузить_аккаунты(path)

    assert path.read_text(encoding="utf-8") == contents


def test_duplicate_asf_profile_rejects_ambiguous_account_configuration(tmp_path):
    path = tmp_path / "steam_accounts.json"
    contents = json.dumps({
        "accounts": {
            "first": {
                "display_name": "Первый профиль",
                "steam_id": "76561198000000001",
                "asf_bot": "shared-asf",
            },
            "second": {
                "display_name": "Второй профиль",
                "steam_id": "76561198000000002",
                "asf_bot": "shared-asf",
            },
        },
    })
    path.write_text(contents, encoding="utf-8")

    with pytest.raises(ValueError, match="ASF-профиль повторяется"):
        загрузить_аккаунты(path)

    assert path.read_text(encoding="utf-8") == contents


@pytest.mark.parametrize("active", (["main"], {"name": "main"}))
def test_unhashable_active_value_falls_back_without_rewriting_config(tmp_path, active):
    path = tmp_path / "steam_accounts.json"
    contents = json.dumps({
        "active": active,
        "accounts": {
            "first": {
                "display_name": "Первый",
                "steam_id": "76561198000000001",
                "asf_bot": "first-asf",
            },
            "second": {
                "display_name": "Второй",
                "steam_id": "76561198000000002",
                "asf_bot": "second-asf",
            },
        },
    })
    path.write_text(contents, encoding="utf-8")

    config = загрузить_аккаунты(path)

    assert config["active"] == "first"
    assert tuple(config["accounts"]) == ("first", "second")
    assert path.read_text(encoding="utf-8") == contents


def test_bot_resolves_only_the_selected_asf_profile_bound_to_configured_steam_id(
    monkeypatch, tmp_path
):
    import bot

    accounts_path = tmp_path / "steam_accounts.json"
    selection_path = tmp_path / "steam_account_selection.json"
    accounts_path.write_text(json.dumps({
        "accounts": {
            "main": {
                "display_name": "Основной",
                "steam_id": "76561198000000001",
                "asf_bot": "primary-asf",
            },
            "secondary": {
                "display_name": "Второй",
                "steam_id": "76561198000000002",
                "asf_bot": "secondary-asf",
            },
        }
    }), encoding="utf-8")
    selection_path.write_text(json.dumps({"name": "main"}), encoding="utf-8")
    monkeypatch.setattr(bot, "STEAM_ACCOUNTS_FILE", str(accounts_path))
    monkeypatch.setattr(bot, "STEAM_SELECTION_FILE", str(selection_path))
    monkeypatch.setattr(bot, "STEAM_ID", "76561198000000001")
    monkeypatch.setattr(bot, "STEAM_LOGIN", "legacy-login")

    assert bot._steam_asf_bot_for_configured_session() == "primary-asf"

    selection_path.write_text(json.dumps({"name": "secondary"}), encoding="utf-8")
    with pytest.raises(ValueError, match="не совпадает с настроенным STEAM_ID"):
        bot._steam_asf_bot_for_configured_session()


@pytest.mark.parametrize(
    "contents",
    (
        '{"active":"first","active":"second","accounts":{}}',
        '{"active":"main","accounts":{"main":{"steam_id":"76561198716897350","steam_id":"76561198716897351","asf_bot":"main_bot"}}}',
    ),
)
def test_duplicate_json_keys_fail_closed_without_rewriting_file(tmp_path, contents):
    path = tmp_path / "accounts.json"
    path.write_text(contents, encoding="utf-8")

    with pytest.raises(ValueError, match="повторяющийся ключ"):
        загрузить_аккаунты(path)

    assert path.read_text(encoding="utf-8") == contents
