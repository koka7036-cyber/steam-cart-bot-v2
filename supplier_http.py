"""Безопасный read-only HTTP-адаптер каталога поставщика.

Токены передаются только во время запуска. В репозитории они не хранятся,
ответы не логируются, а методы покупки/выдачи намеренно отсутствуют.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable, Protocol
import json
import os
import time
from urllib.parse import urlparse

import requests

from log_redaction import redact_text
from supplier_model import РезультатКаталога, СостояниеКаталога, ТоварПоставщика

_MAX_CATALOG_RESPONSE_BYTES = 2 * 1024 * 1024
_MAX_CATALOG_ITEMS = 10_000
_CATALOG_CHUNK_BYTES = 64 * 1024


def _read_catalog_payload(response: Any, *, deadline: float) -> object:
    headers = getattr(response, "headers", {})
    content_length = headers.get("Content-Length") or headers.get("content-length")
    if content_length is not None:
        try:
            declared_size = int(content_length)
        except (TypeError, ValueError):
            declared_size = None
        if declared_size is not None and declared_size > _MAX_CATALOG_RESPONSE_BYTES:
            raise ValueError("supplier catalog response exceeds size limit")

    body = bytearray()
    for chunk in response.iter_content(chunk_size=_CATALOG_CHUNK_BYTES):
        if time.monotonic() >= deadline:
            raise TimeoutError("supplier catalog total deadline exceeded")
        if not chunk:
            continue
        if not isinstance(chunk, (bytes, bytearray)):
            raise ValueError("supplier catalog response is not binary")
        if len(body) + len(chunk) > _MAX_CATALOG_RESPONSE_BYTES:
            raise ValueError("supplier catalog response exceeds size limit")
        body.extend(chunk)
    if time.monotonic() >= deadline:
        raise TimeoutError("supplier catalog total deadline exceeded")

    def reject_duplicate_json_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate supplier catalog JSON key")
            result[key] = value
        return result

    return json.loads(body.decode("utf-8"), object_pairs_hook=reject_duplicate_json_keys)


@dataclass(frozen=True)
class HTTPНастройкиПоставщика:
    имя: str
    url_каталога: str
    токен: str = ""
    таймаут_сек: float = 10.0

    def __post_init__(self) -> None:
        if not self.имя.strip() or not self.url_каталога.strip():
            raise ValueError("имя и URL каталога обязательны")
        try:
            parsed = urlparse(self.url_каталога)
            port = parsed.port
        except ValueError:
            raise ValueError("URL каталога содержит некорректный HTTPS authority") from None
        if parsed.scheme.lower() != "https" or not parsed.hostname:
            raise ValueError("URL каталога должен быть HTTPS-адресом")
        if parsed.netloc.endswith(":") or (port is not None and not 1 <= port <= 65535):
            raise ValueError("URL каталога содержит некорректный HTTPS port")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("URL каталога не должен содержать встроенные credentials")
        if not (0 < self.таймаут_сек <= 60):
            raise ValueError("таймаут должен быть в диапазоне 0..60 секунд")


def _normalize_item(source: str, raw: dict[str, Any]) -> ТоварПоставщика:
    if not isinstance(raw, dict):
        raise ValueError("запись каталога должна быть объектом")
    required = ("id", "name", "price", "currency", "available")
    if any(key not in raw for key in required):
        raise ValueError("запись каталога содержит неполные поля")
    if any(not isinstance(raw[key], str) for key in ("id", "name", "currency")):
        raise ValueError("текстовые поля записи каталога должны быть строками")
    available = raw["available"]
    if not isinstance(available, int) or isinstance(available, bool) or available < 0:
        raise ValueError("поле available должно быть неотрицательным целым числом")
    return ТоварПоставщика(
        source,
        raw["id"].strip(),
        raw["name"].strip(),
        Decimal(str(raw["price"])),
        raw["currency"].strip(),
        available,
    )


class SupplierCatalogAdapter(Protocol):
    """Supplier-specific mapping/auth hooks; HTTP safety stays in the shared client."""

    def build_headers(self, settings: "HTTPНастройкиПоставщика") -> dict[str, str]: ...

    def extract_rows(self, payload: object) -> list[object]: ...

    def normalize_item(self, source: str, raw: object) -> ТоварПоставщика: ...


@dataclass(frozen=True)
class DefaultSupplierAdapter:
    """Default JSON shape: list or `{products: [...]}` with canonical field names."""

    def build_headers(self, settings: "HTTPНастройкиПоставщика") -> dict[str, str]:
        return {"Authorization": f"Bearer {settings.токен}"} if settings.токен else {}

    def extract_rows(self, payload: object) -> list[object]:
        rows = payload.get("products", payload) if isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            raise ValueError("supplier catalog must contain a products list")
        return rows

    def normalize_item(self, source: str, raw: object) -> ТоварПоставщика:
        return _normalize_item(source, raw)


@dataclass(frozen=True)
class JSONFieldMapSupplierAdapter(DefaultSupplierAdapter):
    """Declarative JSON path/field map for common vendor catalog APIs."""

    rows_path: tuple[str, ...] = ("products",)
    id_field: str = "id"
    name_field: str = "name"
    price_field: str = "price"
    currency_field: str = "currency"
    available_field: str = "available"
    auth_header: str = "Authorization"
    auth_prefix: str = "Bearer "

    def __post_init__(self) -> None:
        if (
            not isinstance(self.rows_path, tuple)
            or any(not isinstance(part, str) or not part for part in self.rows_path)
        ):
            raise ValueError("supplier rows path must be a tuple of non-empty keys")
        field_names = (
            self.id_field, self.name_field, self.price_field,
            self.currency_field, self.available_field,
        )
        if any(not isinstance(field, str) or not field for field in field_names):
            raise ValueError("supplier JSON field names must be non-empty strings")
        if (
            not isinstance(self.auth_header, str) or not self.auth_header.strip()
            or any(char in self.auth_header for char in "\r\n:")
            or not isinstance(self.auth_prefix, str)
            or "\r" in self.auth_prefix or "\n" in self.auth_prefix
        ):
            raise ValueError("supplier auth header configuration is invalid")

    def build_headers(self, settings: "HTTPНастройкиПоставщика") -> dict[str, str]:
        if not settings.токен:
            return {}
        return {self.auth_header: f"{self.auth_prefix}{settings.токен}"}

    def extract_rows(self, payload: object) -> list[object]:
        value = payload
        for key in self.rows_path:
            if not isinstance(value, dict) or key not in value:
                raise ValueError("supplier catalog rows path is missing")
            value = value[key]
        if not isinstance(value, list):
            raise ValueError("supplier catalog rows path must resolve to a list")
        return value

    def normalize_item(self, source: str, raw: object) -> ТоварПоставщика:
        if not isinstance(raw, dict):
            raise ValueError("supplier item must be an object")
        mapped = {
            "id": raw.get(self.id_field),
            "name": raw.get(self.name_field),
            "price": raw.get(self.price_field),
            "currency": raw.get(self.currency_field),
            "available": raw.get(self.available_field),
        }
        return _normalize_item(source, mapped)


@dataclass(frozen=True)
class LittleFoxCatalogAdapter(DefaultSupplierAdapter):
    """Подтверждённое отображение read-only каталога LittleFox API v1."""

    page_size: int = 100

    def __post_init__(self) -> None:
        if not isinstance(self.page_size, int) or isinstance(self.page_size, bool) or not 1 <= self.page_size <= 100:
            raise ValueError("размер страницы LittleFox должен быть от 1 до 100")

    def build_headers(self, settings: "HTTPНастройкиПоставщика") -> dict[str, str]:
        return {"Authorization": f"Bearer {settings.токен}"} if settings.токен else {}

    def extract_rows(self, payload: object) -> list[object]:
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            raise ValueError("LittleFox вернул ответ без ok=true")
        data = payload.get("data")
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise ValueError("ответ каталога LittleFox не содержит data.items")
        if data.get("has_more") is True:
            raise ValueError("каталог LittleFox неполный: требуется следующая страница")
        return data["items"]

    def normalize_item(self, source: str, raw: object) -> ТоварПоставщика:
        if not isinstance(raw, dict):
            raise ValueError("товар LittleFox должен быть объектом")
        unlimited = raw.get("stock_unlimited")
        if not isinstance(unlimited, bool):
            raise ValueError("поле LittleFox stock_unlimited должно быть логическим")
        stock = raw.get("stock")
        if unlimited:
            if stock is not None:
                raise ValueError("неограниченный остаток LittleFox должен быть null")
            raise ValueError("общая модель пока не поддерживает неограниченный остаток LittleFox")
        available = stock
        return _normalize_item(source, {
            "id": str(raw.get("id")) if isinstance(raw.get("id"), int) and not isinstance(raw.get("id"), bool) else raw.get("id"),
            "name": raw.get("name"),
            "price": raw.get("price"),
            "currency": raw.get("currency"),
            "available": available,
        })


class HTTPПоставщикТолькоЧтение:
    """Получает JSON-каталог методом GET; другие HTTP-операции отсутствуют."""

    def __init__(
        self,
        settings: HTTPНастройкиПоставщика,
        *,
        get: Callable[..., Any] | None = None,
        adapter: SupplierCatalogAdapter | None = None,
    ) -> None:
        self.настройки = settings
        self._get = get or requests.get
        self._adapter = adapter or DefaultSupplierAdapter()

    def каталог_результат(self) -> РезультатКаталога:
        response = None
        deadline = time.monotonic() + self.настройки.таймаут_сек
        try:
            headers = self._adapter.build_headers(self.настройки)
            if not isinstance(headers, dict) or any(
                not isinstance(name, str) or not name.strip() or "\r" in name or "\n" in name
                or not isinstance(value, str) or "\r" in value or "\n" in value
                for name, value in headers.items()
            ):
                raise ValueError("supplier adapter returned invalid request headers")
            response = self._get(
                self.настройки.url_каталога,
                headers=headers,
                timeout=(self.настройки.таймаут_сек, min(self.настройки.таймаут_сек, 1.0)),
                allow_redirects=False,
                stream=True,
            )
            if time.monotonic() >= deadline:
                raise TimeoutError("supplier catalog total deadline exceeded")
            response.raise_for_status()
            if 300 <= response.status_code < 400:
                raise ValueError("supplier catalog redirect refused")
            payload = _read_catalog_payload(response, deadline=deadline)
            rows = self._adapter.extract_rows(payload)
            if not isinstance(rows, list):
                raise ValueError("supplier adapter returned invalid rows")
            if len(rows) > _MAX_CATALOG_ITEMS:
                raise ValueError("supplier catalog contains too many items")
            items = tuple(self._adapter.normalize_item(self.настройки.имя, row) for row in rows)
            if any(not isinstance(item, ТоварПоставщика) for item in items):
                raise ValueError("supplier adapter returned invalid catalog items")
            identifiers = [item.идентификатор_товара for item in items]
            if len(identifiers) != len(set(identifiers)):
                raise ValueError("каталог поставщика содержит дублирующиеся ID")
            return РезультатКаталога(СостояниеКаталога.УСПЕХ, items)
        except Exception as exc:
            return РезультатКаталога(СостояниеКаталога.ОШИБКА, ошибка=type(exc).__name__)
        finally:
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass


class LittleFoxПоставщикТолькоЧтение(HTTPПоставщикТолькоЧтение):
    """Одна страница LittleFox API v1; URL задаётся оператором из документации."""

    def __init__(self, settings: HTTPНастройкиПоставщика, *, get=None, adapter=None) -> None:
        super().__init__(settings, get=get, adapter=adapter or LittleFoxCatalogAdapter())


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
    return f"Поставщик: {redact_text(настройки.имя)}\nДомен: {redact_text(host)}\nТокен: {token_state}"
