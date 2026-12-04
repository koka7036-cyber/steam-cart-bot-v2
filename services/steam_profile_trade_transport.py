"""Одноразовый HTTP транспорт Trade Offer с выбором сессии по SteamID64."""
from __future__ import annotations

from collections.abc import Callable
import json
import re
from typing import Any
from urllib.parse import parse_qs, urlsplit

from services.steam_session_registry import SteamSessionRegistry


_URL = "https://steamcommunity.com/tradeoffer/new/send"
_SESSION_ID = re.compile(r"[0-9a-f]{24}\Z")
_STEAM_ID64_BASE = 76561197960265728
_STEAM_ACCOUNT_ID_MAX = (1 << 32) - 1


class SteamProfileTradeTransport:
    """Берёт проверенную cookie выбранного профиля и делает один POST.

    HTTP callable внедряется для fake-тестов. Модуль сам не управляет
    авторизацией, не повторяет запрос и не сохраняет сессию.
    """

    def __init__(self, post: Callable[..., Any], registry: SteamSessionRegistry) -> None:
        if not callable(post):
            raise TypeError("HTTP transport Steam должен быть вызываемым")
        if not isinstance(registry, SteamSessionRegistry):
            raise TypeError("Для профильного транспорта нужен SteamSessionRegistry")
        self._post = post
        self._registry = registry

    def send_offer_form_for_account(
        self,
        *,
        steamid64: str,
        data: dict[str, Any],
        headers: dict[str, str],
    ) -> Any:
        """Отправить форму для точного профиля; отсутствующая сессия закрывает путь."""
        if not isinstance(data, dict) or not isinstance(headers, dict):
            raise TypeError("Форма и заголовки Steam должны быть словарями")
        sessionid = data.get("sessionid")
        if not isinstance(sessionid, str) or not _SESSION_ID.fullmatch(sessionid):
            raise ValueError("Форма Trade Offer содержит некорректный session ID")
        _проверить_получателя(data, headers)

        session = self._registry.get(steamid64)
        if session is None or session.steamid64 != steamid64:
            raise ValueError("Проверенная Steam-сессия выбранного профиля недоступна")
        if not isinstance(session.cookie, str) or not session.cookie:
            raise ValueError("Проверенная Steam-сессия выбранного профиля недоступна")

        return self._post(
            _URL,
            data=data,
            cookies={"sessionid": sessionid, "steamLoginSecure": session.cookie},
            headers=headers,
            timeout=20,
            allow_redirects=False,
        )


def _проверить_получателя(data: dict[str, Any], headers: dict[str, str]) -> None:
    """Сверить SteamID64 формы с account ID в ссылке до сетевого вызова."""
    raw_partner = data.get("partner")
    if not isinstance(raw_partner, str) or not raw_partner.isascii() or not raw_partner.isdigit():
        raise ValueError("Steam: в форме указан некорректный получатель")
    steamid64 = int(raw_partner)
    account_id = steamid64 - _STEAM_ID64_BASE
    if not 0 < account_id <= _STEAM_ACCOUNT_ID_MAX:
        raise ValueError("Steam: в форме указан некорректный получатель")

    referers = [value for key, value in headers.items() if key.lower() == "referer"]
    if len(referers) != 1 or not isinstance(referers[0], str):
        raise ValueError("Steam: ссылка запроса не подтверждает получателя")
    try:
        referer = urlsplit(referers[0])
        query = parse_qs(referer.query, keep_blank_values=True, strict_parsing=False)
        referer_port = referer.port
    except (TypeError, ValueError):
        raise ValueError("Steam: ссылка запроса не подтверждает получателя") from None
    partners = query.get("partner", [])
    tokens = query.get("token", [])
    raw_create_params = data.get("trade_offer_create_params")
    try:
        create_params = json.loads(raw_create_params) if isinstance(raw_create_params, str) else None
    except (TypeError, ValueError):
        create_params = None
    access_token = (
        create_params.get("trade_offer_access_token")
        if isinstance(create_params, dict)
        else None
    )
    if (
        referer.scheme != "https"
        or referer.hostname != "steamcommunity.com"
        or referer_port is not None
        or referer.username is not None
        or referer.password is not None
        or referer.path != "/tradeoffer/new/"
        or len(partners) != 1
        or partners[0] != str(account_id)
        or len(tokens) != 1
        or not tokens[0]
        or not isinstance(access_token, str)
        or not access_token
        or access_token != tokens[0]
    ):
        raise ValueError("Steam: данные получателя в форме не совпадают со ссылкой запроса")
