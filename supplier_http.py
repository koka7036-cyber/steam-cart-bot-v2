"""Безопасный read-only HTTP-адаптер каталога поставщика.

Токены передаются только во время запуска. В репозитории они не хранятся,
ответы не логируются, а методы покупки/выдачи намеренно отсутствуют.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable
import os
from urllib.parse import urlparse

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
        parsed = urlparse(self.url_каталога)
        if parsed.scheme.lower() != "https" or not parsed.hostname:
            raise ValueError("URL каталога должен быть HTTPS-адресом")
        if not (0 < self.таймаут_сек <= 60):
            raise ValueError("таймаут должен быть в диапазоне 0..60 секунд")


def _normalize_item(source: str, raw: dict[str, Any]) -> ТоварПоставщика:
    if not isinstance(raw, dict):
        raise ValueError("запись каталога должна быть объектом")
    required = ("id", "name", "price", "currency", "available")
    if any(key not in raw for key in required):
        raise ValueError("запись каталога содержит неполные поля")
    available = raw["available"]
    if not isinstance(available, int) or isinstance(available, bool) or available < 0:
        raise ValueError("поле available должно быть неотрицательным целым числом")
    return ТоварПоставщика(
        source,
        str(raw["id"]).strip(),
        str(raw["name"]).strip(),
        Decimal(str(raw["price"])),
        str(raw["currency"]).strip(),
        available,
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
            identifiers = [item.идентификатор_товара for item in items]
            if len(identifiers) != len(set(identifiers)):
                raise ValueError("каталог поставщика содержит дублирующиеся ID")
            return РезультатКаталога(СостояниеКаталога.УСПЕХ, items)
        except Exception as exc:
            return РезультатКаталога(СостояниеКаталога.ОШИБКА, ошибка=f"{type(exc).__name__}: {exc}")


def настройки_из_окружения(prefix: str = "SUPPLIER_") -> HTTPНастройкиПоставщика | None:
    """Загрузить настройки без записи секрета и без сетевого запроса."""
    name = os.getenv(f"{prefix}NAME", "").strip()
    url = os.getenv(f"{prefix}CATALOG_URL", "").strip()
    if not name and not url:
        return None
    if not name or not url:
        raise ValueError("для поставщика нужны NAME и CATALOG_URL")
    timeout = float(os.getenv(f"{prefix}TIMEOUT", "10"))
    return HTTPНастройкиПоставщика(name, url, os.getenv(f"{prefix}TOKEN", ""), timeout)


def безопасное_описание(настройки: HTTPНастройкиПоставщика | None) -> str:
    """Сформировать описание без токена, заголовков и параметров URL."""
    if настройки is None:
        return "Внешний поставщик не настроен."
    host = urlparse(настройки.url_каталога).hostname or "неизвестный домен"
    token_state = "задан" if настройки.токен else "не задан"
    return f"Поставщик: {настройки.имя}\nДомен: {host}\nТокен: {token_state}"
