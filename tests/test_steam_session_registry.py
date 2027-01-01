from concurrent.futures import ThreadPoolExecutor
import threading

import pytest

from services.steam_session_registry import SteamSessionRegistry


ACCOUNT_A = "76561197960265729"
ACCOUNT_B = "76561197960265730"
COOKIE_A = f"{ACCOUNT_A}%7C%7CFAKE-COOKIE-SECRET-A"
COOKIE_B = f"{ACCOUNT_B}%7C%7CFAKE-COOKIE-SECRET-B"


def test_registry_rejects_cookie_bound_to_another_profile_before_validation():
    calls = []
    registry = SteamSessionRegistry(lambda steam_id, cookie: calls.append((steam_id, cookie)) or True)

    with pytest.raises(ValueError, match="не совпадает"):
        registry.register(ACCOUNT_A, COOKIE_B)

    assert calls == []
    assert registry.get(ACCOUNT_A) is None


def test_registry_requires_successful_live_cookie_validator():
    registry = SteamSessionRegistry(lambda _steam_id, _cookie: False)

    with pytest.raises(ValueError, match="не подтверждена"):
        registry.register(ACCOUNT_A, COOKIE_A)

    assert registry.get(ACCOUNT_A) is None


def test_registry_revalidates_on_read_and_forgets_revoked_session():
    revoked = False

    def validate(_steam_id, _cookie):
        return not revoked

    registry = SteamSessionRegistry(validate)
    registered = registry.register(ACCOUNT_A, COOKIE_A)
    assert registry.get(ACCOUNT_A) == registered

    revoked = True

    assert registry.get(ACCOUNT_A) is None
    assert registry.get(ACCOUNT_A) is None


def test_registry_reports_registered_session_without_revalidating_cookie():
    calls = 0

    def validate(_steam_id, _cookie):
        nonlocal calls
        calls += 1
        return calls == 1

    registry = SteamSessionRegistry(validate)
    registry.register(ACCOUNT_A, COOKIE_A)

    assert registry.содержит_зарегистрированную_сессию(ACCOUNT_A) is True
    assert registry.содержит_зарегистрированную_сессию(ACCOUNT_A) is True
    assert registry.содержит_зарегистрированную_сессию(ACCOUNT_B) is False
    assert calls == 1


def test_registry_stores_multiple_profiles_and_hides_cookies_from_repr():
    registry = SteamSessionRegistry(lambda _steam_id, _cookie: True)
    session_a = registry.register(ACCOUNT_A, COOKIE_A)
    registry.register(ACCOUNT_B, COOKIE_B)

    assert session_a.steamid64 == ACCOUNT_A
    assert session_a.cookie == COOKIE_A
    assert COOKIE_A not in repr(session_a)
    assert COOKIE_A not in repr(registry)
    assert registry.get(ACCOUNT_A) == session_a
    assert registry.get(ACCOUNT_B).cookie == COOKIE_B


def test_registry_replaces_only_the_requested_profile_and_removes_explicitly():
    registry = SteamSessionRegistry(lambda _steam_id, _cookie: True)
    registry.register(ACCOUNT_A, COOKIE_A)
    registry.register(ACCOUNT_B, COOKIE_B)
    updated_cookie = f"{ACCOUNT_A}%7C%7CFAKE-COOKIE-SECRET-ROTATED"

    updated = registry.register(ACCOUNT_A, updated_cookie)

    assert updated.cookie == updated_cookie
    assert registry.get(ACCOUNT_B).cookie == COOKIE_B
    assert registry.remove(ACCOUNT_A) is True
    assert registry.remove(ACCOUNT_A) is False
    assert registry.get(ACCOUNT_A) is None


def test_registry_serializes_concurrent_updates_without_losing_other_accounts():
    registry = SteamSessionRegistry(lambda _steam_id, _cookie: True)
    barrier = threading.Barrier(8, timeout=15)

    def register(index):
        account_id = str(76561197960265729 + index)
        cookie = f"{account_id}%7C%7CFAKE-{index}"
        barrier.wait()
        registry.register(account_id, cookie)

    with ThreadPoolExecutor(max_workers=8) as executor:
        try:
            list(executor.map(register, range(8)))
        finally:
            barrier.abort()

    assert all(registry.get(str(76561197960265729 + index)) for index in range(8))
