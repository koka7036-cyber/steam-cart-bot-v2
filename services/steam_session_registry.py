"""Потокобезопасное in-memory хранилище проверенных Steam web-сессий."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import re
from threading import RLock
from urllib.parse import unquote

from services.steam_asset_identity import сформировать_идентификатор_единицы
from services.steam_offer_service import normalize_steam_account_id


_РАЗДЕЛИТЕЛЬ_COOKIE = re.compile(r"%7c%7c|\|\|", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class SteamWebSession:
    """Проверенная сессия; секрет cookie скрыт в repr экземпляра."""

    steamid64: str
    cookie: str = field(repr=False)


class SteamSessionRegistry:
    """Хранит несколько подтверждённых cookie только в памяти процесса.

    Внешний validator отвечает за проверку актуальности сессии. Реестр не
    выполняет сетевые запросы, авторизацию или постоянное сохранение секретов.
    """

    def __init__(self, validator: Callable[[str, str], bool]) -> None:
        if not callable(validator):
            raise ValueError("Для реестра Steam-сессий обязателен валидатор")
        self._validator = validator
        self._sessions: dict[str, SteamWebSession] = {}
        self._lock = RLock()

    @staticmethod
    def _steamid64(value: str) -> str:
        try:
            return сформировать_идентификатор_единицы(value, "1").split(":")[2]
        except (TypeError, ValueError):
            raise ValueError("Для Steam-сессии требуется корректный SteamID64") from None

    @classmethod
    def _cookie_matches(cls, steamid64: str, cookie: str) -> bool:
        if not isinstance(cookie, str) or not cookie or len(cookie) > 16_384:
            return False
        parts = _РАЗДЕЛИТЕЛЬ_COOKIE.split(cookie, maxsplit=1)
        if len(parts) != 2 or not parts[1]:
            return False
        cookie_account = normalize_steam_account_id(unquote(parts[0]))
        requested_account = normalize_steam_account_id(steamid64)
        return bool(cookie_account and requested_account and cookie_account == requested_account)

    def register(self, steamid64: str, cookie: str) -> SteamWebSession:
        account = self._steamid64(steamid64)
        if not self._cookie_matches(account, cookie):
            raise ValueError("Профиль Steam-cookie не совпадает с запрошенным аккаунтом")
        session = SteamWebSession(account, cookie)
        with self._lock:
            try:
                valid = self._validator(account, cookie)
            except Exception:
                valid = False
            if valid is not True:
                raise ValueError("Steam web-сессия не подтверждена")
            self._sessions[account] = session
        return session

    def get(self, steamid64: str) -> SteamWebSession | None:
        account = self._steamid64(steamid64)
        with self._lock:
            session = self._sessions.get(account)
            if session is None:
                return None
            try:
                valid = self._validator(account, session.cookie)
            except Exception:
                valid = False
            if valid is not True:
                self._sessions.pop(account, None)
                return None
            return session

    def содержит_зарегистрированную_сессию(self, steamid64: str) -> bool:
        """Check the in-memory registration without exposing or revalidating its cookie.

        This only reports that registration succeeded previously; it does not
        prove the Steam session is still live. Use ``get`` at an operation
        boundary that requires current validation.
        """
        account = self._steamid64(steamid64)
        with self._lock:
            session = self._sessions.get(account)
            return session is not None and session.steamid64 == account

    def remove(self, steamid64: str) -> bool:
        account = self._steamid64(steamid64)
        with self._lock:
            return self._sessions.pop(account, None) is not None
