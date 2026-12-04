import base64
import json
from types import SimpleNamespace

import bot


class _FakeResponse:
    def raise_for_status(self):
        return None


class _FakeWebSession:
    def __init__(self):
        self.headers = {}
        self.cookies = []
        self.posts = []

    def post(self, url, data=None, timeout=None, allow_redirects=None):
        self.posts.append({"url": url, "data": data, "timeout": timeout, "allow_redirects": allow_redirects})
        header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
        payload = base64.urlsafe_b64encode(json.dumps({"aud": ["web:community"]}).encode()).decode().rstrip("=")
        self.cookies.append(SimpleNamespace(name="steamLoginSecure", value=f"76561198000000000%7C%7C{header}.{payload}.signature"))
        return _FakeResponse()


def test_finalize_steam_web_session_posts_steam_id_to_each_transfer(monkeypatch):
    fake = _FakeWebSession()
    monkeypatch.setattr(bot.requests, "Session", lambda: fake)

    class _FinalizeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"transfer_info": [{"url": "https://steamcommunity.com/login", "params": {"auth": "x"}}]}

    fake.posts.clear()
    fake.cookies.clear()
    original_post = fake.post

    def post_with_finalize(url, data=None, timeout=None, allow_redirects=None):
        if url.endswith("/jwt/finalizelogin"):
            return _FinalizeResponse()
        return original_post(url, data, timeout, allow_redirects)

    fake.post = post_with_finalize
    cookie, error = bot._finalize_steam_web_session("76561198000000000", "refresh")

    assert error is None
    assert cookie.startswith("76561198000000000%7C%7C")
    assert fake.posts[-1]["data"]["steamID"] == "76561198000000000"
