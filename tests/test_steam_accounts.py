import json
import pytest
from steam_accounts import загрузить_аккаунты, выбрать_аккаунт

def test_accounts_are_redacted_and_invalid_entries_ignored(tmp_path):
    path = tmp_path / "accounts.json"
    path.write_text(json.dumps({"active": "main", "accounts": {"main": {"display_name": "Основной", "steam_id": "76561198716897350", "asf_bot": "main_bot", "password": "secret"}, "bad": {"steam_id": "1", "asf_bot": "bad"}}}), encoding="utf-8")
    config = загрузить_аккаунты(path)
    assert list(config["accounts"]) == ["main"]
    assert "password" not in config["accounts"]["main"]

def test_select_rejects_unknown_account():
    with pytest.raises(ValueError):
        выбрать_аккаунт({"accounts": {}}, "unknown")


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
