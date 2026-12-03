"""Одноразовый HTTP транспорт Trade Offer с выбором сессии по SteamID64."""
from __future__ import annotations

from collections.abc import Callable
import re
from typing import Any

from services.steam_session_registry import SteamSessionRegistry


_URL = "https://steamcommunity.com/tradeoffer/new/send"
_SESSION_ID = re.compile(r"[0-9a-f]{24}\Z")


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
        )
