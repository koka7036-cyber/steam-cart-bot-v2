"""Единственная HTTP-граница создания Steam Trade Offer."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


class SteamTradeTransport:
    """Выполняет один POST создания предложения через переданный HTTP callable.

    Проверки заказа, получателя и резерва остаются ответственностью вызывающего
    `send_trade_offer`; транспорт не повторяет запрос и не журналирует параметры.
    """

    def __init__(self, post: Callable[..., Any]) -> None:
        if not callable(post):
            raise TypeError("HTTP transport Steam должен быть вызываемым")
        self._post = post

    def send_offer_form(
        self,
        *,
        data: dict[str, Any],
        cookies: dict[str, str],
        headers: dict[str, str],
    ) -> Any:
        """Один раз отправить подготовленную форму на фиксированный Steam endpoint."""
        return self._post(
            "https://steamcommunity.com/tradeoffer/new/send",
            data=data,
            cookies=cookies,
            headers=headers,
            timeout=20,
            allow_redirects=False,
        )
