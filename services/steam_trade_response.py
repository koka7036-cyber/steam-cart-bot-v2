"""Fail-closed классификация ответа Steam при создании Trade Offer."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class РезультатОтветаSteam:
    исход: str
    сообщение: str
    offer_id: str | None = None


def классифицировать_ответ_создания_предложения(
    status_code: int,
    body: Any,
    *,
    ошибка_разбора: bool = False,
) -> РезультатОтветаSteam:
    """Классифицировать HTTP/JSON ответ без повторов и раскрытия тела ответа."""
    if 300 <= status_code < 400:
        return РезультатОтветаSteam(
            "unknown", f"Steam перенаправил запрос (HTTP {status_code}); результат создания предложения неясен."
        )

    if status_code in {408, 409, 429} or status_code >= 500:
        if status_code == 429:
            message = "Steam вернул HTTP 429 (ограничение частоты); результат создания предложения неясен."
        elif status_code == 408:
            message = "Steam вернул HTTP 408 (тайм-аут запроса); результат создания предложения неясен."
        elif status_code == 409:
            message = "Steam вернул HTTP 409 (конфликт состояния); результат создания предложения неясен."
        else:
            message = f"Steam вернул HTTP {status_code}; результат создания предложения неясен."
        return РезультатОтветаSteam("unknown", message)

    if ошибка_разбора:
        if status_code >= 400:
            return РезультатОтветаSteam(
                "failed", f"Steam отклонил запрос (HTTP {status_code})."
            )
        return РезультатОтветаSteam(
            "unknown", "Steam вернул непонятный ответ; результат создания предложения неясен."
        )

    if status_code >= 400:
        return РезультатОтветаSteam(
            "failed", f"Steam отклонил запрос (HTTP {status_code})."
        )
    if not isinstance(body, dict):
        return РезультатОтветаSteam(
            "unknown", "Steam вернул ответ неподдерживаемого формата; результат создания предложения неясен."
        )
    if "tradeofferid" not in body:
        if str(body.get("strError") or "").strip():
            return РезультатОтветаSteam(
                "failed", "Steam отклонил создание предложения. Проверь trade-ссылку и доступность инвентаря."
            )
        return РезультатОтветаSteam(
            "unknown", "Steam не вернул ID предложения и не сообщил явный отказ; результат неясен."
        )

    offer_id = str(body["tradeofferid"])
    if not offer_id.isascii() or not offer_id.isdigit() or len(offer_id) > 32:
        return РезультатОтветаSteam(
            "unknown", "Steam вернул некорректный ID предложения; результат создания предложения неясен."
        )
    return РезультатОтветаSteam("created", "", offer_id)
