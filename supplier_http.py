"""Безопасный read-only HTTP-адаптер каталога поставщика.

Токены передаются только во время запуска. В репозитории они не хранятся,
ответы не логируются, а методы покупки/выдачи намеренно отсутствуют.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable

import requests

from supplier_model import РезультатКаталога, СостояниеКаталога, ТоварПоставщика


@dataclass(frozen=True)
class HTTPНастройкиПоставщика:
    имя: str
    url_каталога: str
    токен: str = ""
    таймаут_сек: float = 10.0

    def __post_init__(self) -> None:
        if not self.имя.strip() or not self.url_каталога.strip():
            raise ValueError("имя и URL каталога обязательны")
        if not (0 < self.таймаут_сек <= 60):
            raise ValueError("таймаут должен быть в диапазоне 0..60 секунд")


def _normalize_item(source: str, raw: dict[str, Any]) -> ТоварПоставщика:
    return ТоварПоставщика(
        source,
        str(raw["id"]),
        str(raw["name"]),
        Decimal(str(raw["price"])),
        str(raw["currency"]),
        int(raw["available"]),
    )


class HTTPПоставщикТолькоЧтение:
    """Получает JSON-каталог методом GET; другие HTTP-операции отсутствуют."""

    def __init__(self, settings: HTTPНастройкиПоставщика, *, get: Callable[..., Any] | None = None) -> None:
        self.настройки = settings
        self._get = get or requests.get

    def каталог_результат(self) -> РезультатКаталога:
        headers = {"Authorization": f"Bearer {self.настройки.токен}"} if self.настройки.токен else {}
        try:
            response = self._get(self.настройки.url_каталога, headers=headers, timeout=self.настройки.таймаут_сек)
            response.raise_for_status()
            payload = response.json()
            rows = payload.get("products", payload) if isinstance(payload, dict) else payload
            if not isinstance(rows, list):
                raise ValueError("ответ каталога должен содержать список products")
            items = tuple(_normalize_item(self.настройки.имя, row) for row in rows)
            return РезультатКаталога(СостояниеКаталога.УСПЕХ, items)
        except Exception as exc:
            return РезультатКаталога(СостояниеКаталога.ОШИБКА, ошибка=f"{type(exc).__name__}: {exc}")
