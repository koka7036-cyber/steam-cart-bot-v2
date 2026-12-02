"""Адаптер ответа Steam Trade поверх одноразового HTTP-транспорта."""
from __future__ import annotations

from typing import Any

from services.steam_trade_response import (
    РезультатОтветаSteam,
    классифицировать_ответ_создания_предложения,
)


class SteamTradeAdapter:
    """Создаёт одно предложение и нормализует ответ без повтора запроса."""

    def __init__(self, transport: Any) -> None:
        if not callable(getattr(transport, "send_offer_form", None)):
            raise TypeError("Транспорт Steam должен поддерживать отправку формы предложения")
        self._transport = transport

    def create_offer(
        self,
        *,
        data: dict[str, Any],
        cookies: dict[str, str],
        headers: dict[str, str],
    ) -> РезультатОтветаSteam:
        """Отправить форму ровно один раз и вернуть безопасный нормализованный исход."""
        try:
            response = self._transport.send_offer_form(data=data, cookies=cookies, headers=headers)
            status_code = response.status_code
            if status_code in {408, 409, 429} or status_code >= 500:
                return классифицировать_ответ_создания_предложения(status_code, None)

            try:
                body = response.json()
            except Exception:
                return классифицировать_ответ_создания_предложения(
                    status_code, None, ошибка_разбора=True
                )
            return классифицировать_ответ_создания_предложения(
                status_code, body
            )
        except Exception:
            # POST мог завершиться на стороне Steam до сетевой ошибки; сохраняем
            # неизвестный исход и не повторяем запрос и не раскрываем исключение.
            return РезультатОтветаSteam(
                "unknown",
                "Связь со Steam прервалась; результат неясен. Повтор запрещён.",
            )
