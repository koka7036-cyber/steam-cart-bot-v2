import json

import pytest

from services.steam_web_identity import SteamVerifiedSessionRegistry, проверить_личность_веб_профиля

OWNER = "76561198000000001"
OTHER = "76561198000000002"
COOKIE = f"{OWNER}||synthetic"


class Response:
    def __init__(self, status, body=b"", location=None):
        self.status_code = status
        self.body = body
        self.headers = {"Location": location} if location else {}
        self.closed = False

    def iter_content(self, chunk_size):
        yield self.body

    def close(self):
        self.closed = True


def profile(owner):
    return ("<script>var g_rgProfileData = " + json.dumps({"steamid": owner}) + ";</script>").encode()


@pytest.mark.parametrize("target,body,expected", [
    (f"/profiles/{OWNER}", profile(OWNER), True),
    ("/id/synthetic", profile(OWNER), True),
    ("/id/synthetic", profile(OTHER), False),
    (f"/profiles/{OTHER}", profile(OWNER), False),
    ("https://steamcommunity.com.evil.example/id/test", profile(OWNER), False),
    ("http://steamcommunity.com/id/test", profile(OWNER), False),
    ("/login/home", profile(OWNER), False),
    ("/id/synthetic?next=1", profile(OWNER), False),
    ("/id/synthetic", b"var g_rgProfileData = broken", False),
    ("/id/synthetic", profile(OWNER) * 2, False),
    ("/id/synthetic", b"x" * (2 * 1024 * 1024 + 1), False),
])
def test_identity_follows_only_safe_profile_redirects(target, body, expected):
    responses = [Response(302, location=target), Response(200, body)]
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs))
        return responses[len(calls) - 1]

    assert проверить_личность_веб_профиля(OWNER, COOKIE, get=get) is expected
    assert all(url.startswith("https://steamcommunity.com/") for url, _ in calls)
    assert all(args["allow_redirects"] is False for _, args in calls)
    assert all(response.closed for response in responses[:len(calls)])


def test_wrong_cookie_and_failed_transport_never_validate():
    calls = []

    def failing(*args, **kwargs):
        calls.append(args)
        raise TimeoutError("synthetic secret")

    assert not проверить_личность_веб_профиля(OTHER, COOKIE, get=failing)
    assert not calls
    assert not проверить_личность_веб_профиля(OWNER, COOKIE, get=failing)
    assert len(calls) == 1
    registry = SteamVerifiedSessionRegistry(get=failing)
    with pytest.raises(ValueError, match="не подтверждена") as error:
        registry.register(OWNER, COOKIE)
    assert "secret" not in str(error.value)
    assert not registry.содержит_зарегистрированную_сессию(OWNER)


def test_redirect_loop_is_bounded():
    calls = []

    def get(url, **kwargs):
        calls.append(url)
        return Response(302, location="/id/loop")

    assert not проверить_личность_веб_профиля(OWNER, COOKIE, get=get)
    assert len(calls) == 4
