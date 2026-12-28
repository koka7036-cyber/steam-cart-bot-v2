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
        if not any(
            callable(getattr(transport, method, None))
            for method in ("send_offer_form", "send_offer_form_for_account")
        ):
            raise TypeError("Транспорт Steam должен поддерживать отправку формы предложения")
        self._transport = transport

    def использует_реестр_профиля(self, registry) -> bool:
        """Подтвердить, что профильный транспорт использует тот же реестр."""
        from services.steam_profile_trade_transport import SteamProfileTradeTransport
        return (isinstance(self._transport, SteamProfileTradeTransport)
                and self._transport.использует_реестр(registry))

    @staticmethod
    def _classify_response(response: Any) -> РезультатОтветаSteam:
        status_code = response.status_code
        if status_code in {408, 409, 429} or status_code >= 500:
            return классифицировать_ответ_создания_предложения(status_code, None)

        try:
            body = response.json()
        except Exception:
            return классифицировать_ответ_создания_предложения(
                status_code, None, ошибка_разбора=True
            )
        return классифицировать_ответ_создания_предложения(status_code, body)

    @staticmethod
    def _unknown_result() -> РезультатОтветаSteam:
        return РезультатОтветаSteam(
            "unknown",
            "Связь со Steam прервалась; результат неясен. Повтор запрещён.",
        )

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
            return self._classify_response(response)
        except PermissionError:
            # Запрещённая локальная операция не является неизвестным исходом POST:
            # транспорт отказал до обращения к сети.
            raise
        except Exception:
            # POST мог завершиться на стороне Steam до сетевой ошибки; сохраняем
            # неизвестный исход и не повторяем запрос и не раскрываем исключение.
            return self._unknown_result()

    def create_offer_for_account(
        self,
        *,
        steamid64: str,
        expected_recipient_steamid64: str,
        data: dict[str, Any],
        headers: dict[str, str],
    ) -> РезультатОтветаSteam:
        """Создать предложение с cookie только выбранного проверенного профиля.

        Этот метод предназначен для изолированных профилей и не включён в
        runtime выдачи. Неопределённый результат никогда не повторяется.
        """
        try:
            response = self._transport.send_offer_form_for_account(
                steamid64=steamid64,
                expected_recipient_steamid64=expected_recipient_steamid64,
                data=data,
                headers=headers,
            )
            return self._classify_response(response)
        except PermissionError:
            # Запрещённая локальная операция не является неизвестным исходом POST:
            # транспорт отказал до обращения к сети.
            raise
        except Exception:
            return self._unknown_result()
