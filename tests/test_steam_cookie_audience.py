import base64
import json

import bot


def _cookie(audience):
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    payload = base64.urlsafe_b64encode(json.dumps({"aud": [audience]}).encode()).decode().rstrip("=")
    return "76561198000000000%7C%7C" + header + "." + payload + ".signature"


def test_steam_cookie_audience_distinguishes_store_from_community():
    assert bot._steam_cookie_has_audience(_cookie("web:store"), "web:store")
    assert not bot._steam_cookie_has_audience(_cookie("web:store"), "web:community")
    assert bot._steam_cookie_has_audience(_cookie("web:community"), "web:community")
