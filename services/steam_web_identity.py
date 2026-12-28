"""Проверка личности Steam web-профиля по ответу сообщества."""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlsplit

from services.steam_session_registry import SteamSessionRegistry

_PROFILE_DATA = re.compile(r"\bvar\s+g_rgProfileData\s*=\s*")
_PROFILE_PATH = re.compile(r"/(?:profiles/[0-9]{17}|id/[^/]+)/?(?:$)")
_MAX_BYTES = 2 * 1024 * 1024


def _profile_id(html: str) -> str | None:
    matches = list(_PROFILE_DATA.finditer(html))
    if len(matches) != 1:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(html[matches[0].end():])
    except (ValueError, RecursionError):
        return None
    identity = data.get("steamid") if isinstance(data, dict) else None
    return identity if isinstance(identity, str) else None


def проверить_личность_веб_профиля(steamid64: str, cookie: str, *, get) -> bool:
    """Проверить ответ /my/profile. get должен поддерживать requests.get.

    Переходы разрешены только на HTTPS-хост сообщества. Ответ ограничен по
    размеру, cookie и содержимое ответа не журналируются. Вызывается явно.
    """
    if not callable(get) or not SteamSessionRegistry._cookie_matches(steamid64, cookie):
        return False
    url = "https://steamcommunity.com/my/profile"
    try:
        for _ in range(4):
            response = get(url, cookies={"steamLoginSecure": cookie}, timeout=10,
                           allow_redirects=False, stream=True)
            try:
                if response.status_code in {301, 302, 303, 307, 308}:
                    target = urljoin(url, response.headers.get("Location", ""))
                    parts = urlsplit(target)
                    if (parts.scheme != "https" or parts.netloc != "steamcommunity.com"
                            or not _PROFILE_PATH.fullmatch(parts.path) or parts.query or parts.fragment):
                        return False
                    url = target
                    continue
                parts = urlsplit(url)
                if (response.status_code != 200 or parts.path == "/my/profile"
                        or not _PROFILE_PATH.fullmatch(parts.path)):
                    return False
                if parts.path.startswith("/profiles/") and parts.path.strip("/").split("/")[1] != steamid64:
                    return False
                body = bytearray()
                for chunk in response.iter_content(chunk_size=16384):
                    body.extend(chunk)
                    if len(body) > _MAX_BYTES:
                        return False
                return _profile_id(body.decode("utf-8")) == steamid64
            finally:
                response.close()
    except Exception:
        return False
    return False

class SteamVerifiedSessionRegistry(SteamSessionRegistry):
    """Реестр с проверкой фактического SteamID в ответе сообщества.

    get передаётся явно. Создание реестра не выполняет запросов.
    """

    def __init__(self, *, get):
        if not callable(get):
            raise ValueError("Нужен транспорт проверки Steam-профиля")
        super().__init__(lambda owner, cookie: проверить_личность_веб_профиля(owner, cookie, get=get))
