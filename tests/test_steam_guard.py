import base64
import json

import pytest

from steam_guard import (
    SteamGuardMafileError,
    generate_steam_guard_code,
    steam_guard_code_from_mafile,
)


def _mafile(path, *, steam_id="76561198000000001", login="account", secret=None):
    payload = {
        "account_name": login,
        "Session": {"SteamID": steam_id},
        "shared_secret": base64.b64encode(secret or bytes(range(20))).decode("ascii"),
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_steam_guard_code_is_deterministic_and_uses_steam_alphabet():
    code = generate_steam_guard_code(bytes(range(20)), timestamp=1_700_000_000)

    assert len(code) == 5
    assert set(code) <= set("23456789BCDFGHJKMNPQRTVWXY")
    assert code == generate_steam_guard_code(bytes(range(20)), timestamp=1_700_000_000)


def test_mafile_code_requires_matching_account_identity(tmp_path):
    path = _mafile(tmp_path / "account.mafile")

    code = steam_guard_code_from_mafile(
        path,
        expected_steam_id="76561198000000001",
        expected_login="ACCOUNT",
        timestamp=1_700_000_000,
    )

    assert len(code) == 5
    with pytest.raises(SteamGuardMafileError, match="не принадлежит"):
        steam_guard_code_from_mafile(
            path,
            expected_steam_id="76561198000000002",
            expected_login="account",
            timestamp=1_700_000_000,
        )


def test_mafile_errors_never_include_secret(tmp_path):
    secret = b"local-test-secret"
    path = _mafile(tmp_path / "account.mafile", secret=secret)
    path.write_text('{"shared_secret":"malformed"}', encoding="utf-8")

    with pytest.raises(SteamGuardMafileError) as error:
        steam_guard_code_from_mafile(
            path,
            expected_steam_id="76561198000000001",
            expected_login="account",
        )

    assert secret.decode() not in str(error.value)
