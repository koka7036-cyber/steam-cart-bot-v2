"""Проверки снимка локальных привязок на временных файлах."""
import json

import pytest

from services.steam_asf_binding_snapshot import read_binding_snapshot


def test_snapshot_preserves_invalid_bindings_without_exposing_other_fields(tmp_path):
    path = tmp_path / "steam_accounts.json"
    path.write_text(json.dumps({"accounts": {
        "one": {"asf_bot": "Bot", "steam_id": "76561198000000001", "password": "private"},
        "two": {"asf_bot": "bot", "steam_id": "invalid"},
        "broken": None,
    }}), encoding="utf-8")
    result = read_binding_snapshot(path)
    assert result == {
        "one": {"asf_bot": "Bot", "steam_id": "76561198000000001"},
        "two": {"asf_bot": "bot", "steam_id": "invalid"}, "broken": None,
    }
    assert "private" not in repr(result)


def test_missing_snapshot_is_empty(tmp_path):
    assert read_binding_snapshot(tmp_path / "missing.json") == {}


@pytest.mark.parametrize("content", [
    b'{"accounts":{},"accounts":{}}', b'{"accounts":[]}', b'not-json', b'\xff',
    b'x' * (4 * 1024 * 1024 + 1),
], ids=["duplicate", "shape", "json", "encoding", "oversized"])
def test_corrupt_or_oversized_snapshot_is_rejected(tmp_path, content):
    path = tmp_path / "accounts.json"
    path.write_bytes(content)
    with pytest.raises((ValueError, UnicodeError)):
        read_binding_snapshot(path)


def test_redirected_snapshot_is_rejected(tmp_path):
    target = tmp_path / "target.json"
    target.write_text('{"accounts":{}}', encoding="utf-8")
    link = tmp_path / "link.json"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("Создание символических ссылок недоступно")
    with pytest.raises(ValueError):
        read_binding_snapshot(link)
