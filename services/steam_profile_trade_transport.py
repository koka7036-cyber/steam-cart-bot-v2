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

    def __init__(
        self,
        post: Callable[..., Any],
        registry: SteamSessionRegistry,
        *,
        allow_live_offers: bool = False,
    ) -> None:
        if not callable(post):
            raise TypeError("HTTP transport Steam должен быть вызываемым")
        if not isinstance(registry, SteamSessionRegistry):
            raise TypeError("Для профильного транспорта нужен SteamSessionRegistry")
        if not isinstance(allow_live_offers, bool):
            raise TypeError("Флаг отправки Steam Trade Offer должен быть логическим")
        self._post = post
        self._registry = registry
        self._allow_live_offers = allow_live_offers

    def использует_реестр(self, registry: SteamSessionRegistry) -> bool:
        """Проверить привязку транспорта без чтения cookie."""
        return self._registry is registry

    @property
    def live_offers_allowed(self) -> bool:
        """Сообщает только о локальном флаге; не подтверждает разрешение владельца."""
        return self._allow_live_offers

    def send_offer_form_for_account(
        self,
        *,
        steamid64: str,
        expected_recipient_steamid64: str,
        data: dict[str, Any],
        headers: dict[str, str],
    ) -> Any:
        """Отправить форму для точного профиля; отсутствующая сессия закрывает путь."""
        if not self._allow_live_offers:
            raise PermissionError("Отправка реальных Steam Trade Offer выключена")
        if not isinstance(data, dict) or not isinstance(headers, dict):
            raise TypeError("Форма и заголовки Steam должны быть словарями")
        sessionid = data.get("sessionid")
        if not isinstance(sessionid, str) or not _SESSION_ID.fullmatch(sessionid):
            raise ValueError("Форма Trade Offer содержит некорректный session ID")
        _проверить_получателя(data, headers, expected_recipient_steamid64)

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


def _account_id_получателя(steamid64: object, *, поле: str) -> int:
    if (
        not isinstance(steamid64, str)
        or len(steamid64) != 17
        or not steamid64.isascii()
        or not steamid64.isdigit()
    ):
        raise ValueError(f"Steam: {поле} задан некорректно")
    account_id = int(steamid64) - _STEAM_ID64_BASE
    if not 0 < account_id <= _STEAM_ACCOUNT_ID_MAX:
        raise ValueError(f"Steam: {поле} задан некорректно")
    return account_id


def _проверить_получателя(
    data: dict[str, Any],
    headers: dict[str, str],
    expected_recipient_steamid64: str,
) -> None:
    """Сверить явного ожидаемого получателя, форму и ссылку до сетевого вызова."""
    expected_account_id = _account_id_получателя(
        expected_recipient_steamid64, поле="ожидаемый SteamID64 получателя",
    )
    raw_partner = data.get("partner")
    account_id = _account_id_получателя(raw_partner, поле="SteamID64 получателя в форме")
    if raw_partner != expected_recipient_steamid64:
        raise ValueError("Steam: получатель в форме не совпадает с ожидаемым получателем")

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
        or account_id != expected_account_id
        or partners[0] != str(expected_account_id)
        or len(tokens) != 1
        or not tokens[0]
        or not isinstance(access_token, str)
        or not access_token
        or access_token != tokens[0]
    ):
        raise ValueError("Steam: данные получателя в форме не совпадают со ссылкой запроса")
