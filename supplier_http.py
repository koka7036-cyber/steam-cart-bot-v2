"""Безопасный read-only HTTP-адаптер каталога поставщика.

Токены передаются только во время запуска. В репозитории они не хранятся,
ответы не логируются, а методы покупки/выдачи намеренно отсутствуют.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from typing import Any, Callable, Protocol
import json
import os
import re
import threading
import time
from urllib.parse import urlparse

import requests

from log_redaction import redact_text, register_secret
from supplier_model import (
    РезультатКаталога,
    СостояниеКаталога,
    СтупеньОптовойЦены,
    ТоварПоставщика,
)

_MAX_CATALOG_RESPONSE_BYTES = 2 * 1024 * 1024
_MAX_CATALOG_ITEMS = 10_000
_CATALOG_CHUNK_BYTES = 64 * 1024
_MAX_HEALTH_RESPONSE_BYTES = 128 * 1024
_MAX_PROVIDER_REGISTRY_CHARS = 16 * 1024
_BALANCE_LOCK = threading.Lock()
_BALANCE_LAST_REQUEST = {}
_ACCOUNT_RETRY_UNTIL = {}


class SupplierBalanceRateLimit(RuntimeError):
    """Повторный запрос аккаунта пока ограничен."""


def _reserve_account_request(token, interval):
    from hashlib import sha256
    key = sha256(token.encode("utf-8")).digest()
    with _BALANCE_LOCK:
        now = time.monotonic()
        if now < _ACCOUNT_RETRY_UNTIL.get(key, 0):
            raise SupplierBalanceRateLimit("LittleFox ограничил частоту запросов. Повторите позже.")
        last = _BALANCE_LAST_REQUEST.get(key)
        if last is not None and now - last < interval:
            raise SupplierBalanceRateLimit("Повторите запрос LittleFox через несколько секунд")
        if len(_BALANCE_LAST_REQUEST) >= 128:
            expired = [k for k, at in _BALANCE_LAST_REQUEST.items()
                       if now - at >= 60 and now >= _ACCOUNT_RETRY_UNTIL.get(k, 0)]
            for old in expired:
                del _BALANCE_LAST_REQUEST[old]
                _ACCOUNT_RETRY_UNTIL.pop(old, None)
            if len(_BALANCE_LAST_REQUEST) >= 128 and key not in _BALANCE_LAST_REQUEST:
                raise SupplierBalanceRateLimit("Лимит запросов LittleFox исчерпан")
        _BALANCE_LAST_REQUEST[key] = now
    return key


def _defer_account_request(key, headers):
    value = headers.get("Retry-After") or headers.get("retry-after") or "60"
    if isinstance(value, str) and value.isascii() and value.isdigit():
        seconds = 86400 if len(value) > 5 else min(int(value), 86400)
    else:
        seconds = 60
    with _BALANCE_LOCK:
        _ACCOUNT_RETRY_UNTIL[key] = time.monotonic() + max(1, seconds)


def _history_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9:_-]{1,128}", value, re.ASCII):
        raise ValueError("Некорректный ID заказа LittleFox")
    return value


def _history_date(value):
    if not isinstance(value, str) or len(value) != 19:
        raise ValueError("Некорректное время LittleFox")
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").isoformat() + "Z"


def _history_amount(value, *, signed=False):
    if type(value) is not int or not (-10**15 if signed else 0) <= value <= 10**15:
        raise ValueError("Некорректная сумма LittleFox")
    return value


def _history_page(data, kind, page, currency):
    limit = 20 if kind == "orders" else 50
    if (type(data.get("page")) is not int or data["page"] != page
            or type(data.get("limit")) is not int or data["limit"] != limit
            or type(data.get("has_more")) is not bool or data.get("currency") != currency
            or not isinstance(data.get("items"), list) or len(data["items"]) > limit):
        raise ValueError("Некорректная страница истории LittleFox")
    items = []
    for row in data["items"]:
        if not isinstance(row, dict):
            raise ValueError("Некорректная запись истории LittleFox")
        if kind == "orders":
            product = row.get("product")
            product_id = product.get("id") if isinstance(product, dict) else None
            if type(product_id) is not int or not 1 <= product_id <= 2**31 - 1:
                raise ValueError("Некорректный ID товара LittleFox")
            quantity = row.get("quantity")
            if type(quantity) is not int or not 1 <= quantity <= 100:
                raise ValueError("Некорректное количество LittleFox")
            status = row.get("status")
            if not isinstance(status, str) or status not in {"processing", "recovering", "delivered", "failed", "refunded"}:
                status = "unknown"
            items.append({"id": _history_id(row.get("id")), "product_id": product_id, "quantity": quantity,
                          "status": status, "created_at": _history_date(row.get("created_at")),
                          "total_minor": _history_amount(row.get("total_kopeks")),
                          "charged_minor": _history_amount(row.get("charged_kopeks")),
                          "held_minor": _history_amount(row.get("held_kopeks")),
                          "refunded_minor": _history_amount(row.get("refunded_kopeks"))})
        else:
            identity = row.get("id")
            if type(identity) is not int or not 1 <= identity <= 2**53 - 1:
                raise ValueError("Некорректный ID операции LittleFox")
            kind_value = row.get("type")
            if not isinstance(kind_value, str) or kind_value not in {"purchase", "purchase_hold", "purchase_refund"}:
                kind_value = "other"
            order_id = row.get("order_id")
            items.append({"id": identity, "type": kind_value, "order_id": _history_id(order_id) if order_id else None,
                          "created_at": _history_date(row.get("created_at")),
                          "amount_minor": _history_amount(row.get("amount_kopeks"), signed=True)})
    return {"kind": kind, "page": page, "has_more": data["has_more"], "currency": currency, "items": items}


def _read_catalog_payload(
    response: Any,
    *,
    deadline: float,
    max_bytes: int = _MAX_CATALOG_RESPONSE_BYTES,
) -> object:
    headers = getattr(response, "headers", {})
    content_length = headers.get("Content-Length") or headers.get("content-length")
    if content_length is not None:
        try:
            declared_size = int(content_length)
        except (TypeError, ValueError):
            declared_size = None
        if declared_size is not None and declared_size > max_bytes:
            raise ValueError("supplier catalog response exceeds size limit")

    body = bytearray()
    for chunk in response.iter_content(chunk_size=_CATALOG_CHUNK_BYTES):
        if time.monotonic() >= deadline:
            raise TimeoutError("supplier catalog total deadline exceeded")
        if not chunk:
            continue
        if not isinstance(chunk, (bytes, bytearray)):
            raise ValueError("supplier catalog response is not binary")
        if len(body) + len(chunk) > max_bytes:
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
    токен: str = field(default="", repr=False)
    таймаут_сек: float = 10.0
    monitor_interval_seconds: int | None = None
    adapter_type: str = "default"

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
        interval = self.monitor_interval_seconds
        if interval is not None and (
            isinstance(interval, bool)
            or not isinstance(interval, int)
            or not 900 <= interval <= 86_400
        ):
            raise ValueError("интервал фоновой проверки должен быть от 900 до 86400 секунд")
        if self.adapter_type not in {"default", "littlefox"}:
            raise ValueError("тип адаптера поставщика не поддерживается")


def _normalize_item(source: str, raw: dict[str, Any]) -> ТоварПоставщика:
    if not isinstance(raw, dict):
        raise ValueError("запись каталога должна быть объектом")
    required = ("id", "name", "price", "currency", "available")
    if any(key not in raw for key in required):
        raise ValueError("запись каталога содержит неполные поля")
    if any(not isinstance(raw[key], str) for key in ("id", "name", "currency")):
        raise ValueError("текстовые поля записи каталога должны быть строками")
    available = raw["available"]
    if available is not None and (
        not isinstance(available, int) or isinstance(available, bool) or available < 0
    ):
        raise ValueError("поле available должно быть null или неотрицательным целым числом")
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

    def catalog_page_urls(self, settings: "HTTPНастройкиПоставщика") -> tuple[str, ...]: ...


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

    def catalog_page_urls(self, settings: "HTTPНастройкиПоставщика") -> tuple[str, ...]:
        return (settings.url_каталога,)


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
    max_pages: int = 100

    def __post_init__(self) -> None:
        if not isinstance(self.page_size, int) or isinstance(self.page_size, bool) or not 1 <= self.page_size <= 100:
            raise ValueError("размер страницы LittleFox должен быть от 1 до 100")
        if not isinstance(self.max_pages, int) or isinstance(self.max_pages, bool) or not 1 <= self.max_pages <= 1000:
            raise ValueError("лимит страниц LittleFox должен быть от 1 до 1000")

    def catalog_page_urls(self, settings: "HTTPНастройкиПоставщика") -> tuple[str, ...]:
        from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

        parsed = urlsplit(settings.url_каталога)
        pairs = parse_qsl(parsed.query, keep_blank_values=True)
        query = dict(pairs)
        if len(query) != len(pairs):
            raise ValueError("LittleFox URL содержит повторяющиеся query-параметры")
        if "page" not in query:
            query["page"] = "1"
        query["limit"] = str(self.page_size)
        try:
            start_page = int(query["page"])
        except ValueError:
            raise ValueError("LittleFox page должен быть положительным целым числом") from None
        if start_page != 1:
            raise ValueError("полная синхронизация LittleFox должна начинаться со страницы 1")
        urls = []
        for page in range(start_page, start_page + self.max_pages):
            query["page"] = str(page)
            urls.append(urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), "")))
        return tuple(urls)

    def build_headers(self, settings: "HTTPНастройкиПоставщика") -> dict[str, str]:
        return {"Authorization": f"Bearer {settings.токен}"} if settings.токен else {}

    def extract_rows(self, payload: object) -> list[object]:
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            raise ValueError("LittleFox вернул ответ без ok=true")
        data = payload.get("data")
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise ValueError("ответ каталога LittleFox не содержит data.items")
        if not isinstance(data.get("has_more"), bool):
            raise ValueError("ответ каталога LittleFox не содержит корректный has_more")
        return data["items"]

    def has_more(self, payload: object) -> bool:
        data = payload.get("data") if isinstance(payload, dict) else None
        return isinstance(data, dict) and data.get("has_more") is True

    def expected_total(self, payload: object) -> int | None:
        data = payload.get("data") if isinstance(payload, dict) else None
        total = data.get("total") if isinstance(data, dict) else None
        if not isinstance(total, int) or isinstance(total, bool) or total < 0:
            raise ValueError("ответ каталога LittleFox не содержит корректный total")
        return total

    def expected_pages(self, payload: object) -> int | None:
        data = payload.get("data") if isinstance(payload, dict) else None
        pages = data.get("pages") if isinstance(data, dict) else None
        if not isinstance(pages, int) or isinstance(pages, bool) or pages < 0:
            raise ValueError("ответ каталога LittleFox не содержит корректный pages")
        return pages

    def validate_page(self, payload: object, url: str) -> None:
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            raise ValueError("ответ каталога LittleFox не содержит data")
        from urllib.parse import parse_qs, urlsplit

        query = parse_qs(urlsplit(url).query)
        page = data.get("page")
        limit = data.get("limit")
        if (
            not isinstance(page, int) or isinstance(page, bool)
            or not isinstance(limit, int) or isinstance(limit, bool)
            or page != int(query.get("page", ["1"])[0]) or limit != self.page_size
        ):
            raise ValueError("LittleFox вернул страницу или limit, не совпадающие с запросом")
        total = data.get("total")
        pages = data.get("pages")
        if (
            isinstance(total, int) and not isinstance(total, bool)
            and isinstance(pages, int) and not isinstance(pages, bool)
            and pages != (total + self.page_size - 1) // self.page_size
        ):
            raise ValueError("LittleFox pages не соответствует total и limit")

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
            available = None
        else:
            available = stock
        item = _normalize_item(source, {
            "id": str(raw.get("id")) if isinstance(raw.get("id"), int) and not isinstance(raw.get("id"), bool) else raw.get("id"),
            "name": raw.get("name"),
            "price": raw.get("price"),
            "currency": raw.get("currency"),
            "available": available,
        })
        raw_tiers = raw.get("wholesale_tiers", [])
        if not isinstance(raw_tiers, list):
            raise ValueError("оптовые цены LittleFox должны быть списком")
        tiers = []
        for raw_tier in raw_tiers:
            if not isinstance(raw_tier, dict):
                raise ValueError("оптовая ступень LittleFox должна быть объектом")
            required = ("min_quantity", "unit_price", "currency", "unit_price_kopeks")
            if any(field not in raw_tier for field in required):
                raise ValueError("оптовая ступень LittleFox содержит неполные поля")
            tier = СтупеньОптовойЦены(
                минимальное_количество=raw_tier["min_quantity"],
                цена_единицы=Decimal(str(raw_tier["unit_price"])),
                валюта=raw_tier["currency"],
                цена_в_копейках=raw_tier["unit_price_kopeks"],
            )
            tiers.append(tier)
        category = raw.get("category")
        if category is None:
            category = {}
        if not isinstance(category, dict):
            raise ValueError("Категория LittleFox должна быть объектом")
        category_id = category.get("id")
        if category_id is None:
            category_id = ""
        elif type(category_id) is int and category_id > 0:
            category_id = str(category_id)
        elif not isinstance(category_id, str):
            raise ValueError("Некорректный ID категории LittleFox")
        name = category.get("name")
        description = raw.get("description")
        return replace(item, оптовые_цены=tuple(tiers), категория_id=category_id,
                       категория_название="" if name is None else name,
                       описание="" if description is None else description)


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

    def проверить_доступность(self) -> bool:
        """Проверить только первую HTTPS-страницу каталога, не сохраняя товары."""
        response = None
        try:
            deadline = time.monotonic() + min(self.настройки.таймаут_сек, 5.0)
            headers = self._adapter.build_headers(self.настройки)
            urls = self._adapter.catalog_page_urls(self.настройки)
            if not isinstance(headers, dict) or not urls or len(urls) > 1000:
                return False
            url = urls[0]
            response = self._get(
                url,
                headers=headers,
                timeout=(min(self.настройки.таймаут_сек, 3.0), 0.5),
                allow_redirects=False,
                stream=True,
            )
            if time.monotonic() >= deadline:
                return False
            response.raise_for_status()
            if 300 <= response.status_code < 400:
                return False
            payload = _read_catalog_payload(
                response,
                deadline=deadline,
                max_bytes=_MAX_HEALTH_RESPONSE_BYTES,
            )
            rows = self._adapter.extract_rows(payload)
            if not isinstance(rows, list) or len(rows) > _MAX_CATALOG_ITEMS:
                return False
            if hasattr(self._adapter, "validate_page"):
                self._adapter.expected_total(payload)
                self._adapter.expected_pages(payload)
                self._adapter.validate_page(payload, url)
            return True
        except Exception:
            return False
        finally:
            if response is not None:
                try:
                    response.close()
                except Exception:
                    pass

    def каталог_результат(self) -> РезультатКаталога:
        deadline = time.monotonic() + self.настройки.таймаут_сек
        responses = []
        try:
            headers = self._adapter.build_headers(self.настройки)
            if not isinstance(headers, dict) or any(
                not isinstance(name, str) or not name.strip() or "\r" in name or "\n" in name
                or not isinstance(value, str) or "\r" in value or "\n" in value
                for name, value in headers.items()
            ):
                raise ValueError("supplier adapter returned invalid request headers")
            urls = self._adapter.catalog_page_urls(self.настройки)
            if not urls or len(urls) > 1000:
                raise ValueError("supplier adapter returned invalid catalog page count")
            rows = []
            expected_total = expected_pages = None
            saw_terminal_page = False
            for url in urls:
                if time.monotonic() >= deadline:
                    raise TimeoutError("supplier catalog total deadline exceeded")
                response = self._get(
                    url,
                    headers=headers,
                    timeout=(self.настройки.таймаут_сек, min(self.настройки.таймаут_сек, 1.0)),
                    allow_redirects=False,
                    stream=True,
                )
                responses.append(response)
                if time.monotonic() >= deadline:
                    raise TimeoutError("supplier catalog total deadline exceeded")
                response.raise_for_status()
                if 300 <= response.status_code < 400:
                    raise ValueError("supplier catalog redirect refused")
                payload = _read_catalog_payload(response, deadline=deadline)
                page_rows = self._adapter.extract_rows(payload)
                if not isinstance(page_rows, list):
                    raise ValueError("supplier adapter returned invalid rows")
                rows.extend(page_rows)
                if len(rows) > _MAX_CATALOG_ITEMS:
                    raise ValueError("supplier catalog contains too many items")
                has_more = getattr(self._adapter, "has_more", lambda _payload: False)(payload)
                if hasattr(self._adapter, "expected_total"):
                    page_total = self._adapter.expected_total(payload)
                    page_count = self._adapter.expected_pages(payload)
                    self._adapter.validate_page(payload, url)
                    if page_total > _MAX_CATALOG_ITEMS or page_count > len(urls):
                        raise ValueError("LittleFox catalog exceeds configured import-free read limit")
                    if expected_total is None:
                        expected_total, expected_pages = page_total, page_count
                    elif (page_total, page_count) != (expected_total, expected_pages):
                        raise ValueError("LittleFox catalog changed during pagination")
                if not has_more:
                    saw_terminal_page = True
                    break
            if not saw_terminal_page:
                raise ValueError("supplier catalog pagination limit exceeded")
            if expected_total is not None and len(rows) != expected_total:
                raise ValueError("LittleFox catalog is incomplete or changed during pagination")
            if expected_pages is not None and expected_pages > len(responses):
                raise ValueError("LittleFox catalog is incomplete")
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
            for response in responses:
                try:
                    response.close()
                except Exception:
                    pass


class LittleFoxПоставщикТолькоЧтение(HTTPПоставщикТолькоЧтение):
    """Одна страница LittleFox API v1; URL задаётся оператором из документации."""

    def __init__(self, settings: HTTPНастройкиПоставщика, *, get=None, adapter=None) -> None:
        super().__init__(settings, get=get, adapter=adapter or LittleFoxCatalogAdapter())

    def _account_get(self, endpoint, currency, page=None):
        """Читать только разрешённые методы официального API без перенаправлений."""
        parsed = urlparse(self.настройки.url_каталога)
        if (parsed.scheme != "https" or parsed.hostname != "littlefox-api.ru"
                or parsed.port not in (None, 443) or parsed.path != "/api/v1/products"
                or not self.настройки.токен or currency not in ("RUB", "USD")
                or endpoint not in ("me", "orders", "transactions")):
            raise ValueError("Метод доступен только для официального API LittleFox")
        if endpoint == "me":
            if page is not None:
                raise ValueError("Некорректная страница")
            query = "currency=" + currency
        else:
            if type(page) is not int or not 1 <= page <= 1000:
                raise ValueError("Некорректная страница")
            limit = 20 if endpoint == "orders" else 50
            query = f"page={page}&limit={limit}&currency={currency}"
        key = _reserve_account_request(self.настройки.токен, 2 if endpoint == "me" else 5)
        deadline = time.monotonic() + min(self.настройки.таймаут_сек, 10)
        response = None
        try:
            response = self._get(
                "https://littlefox-api.ru/api/v1/" + endpoint + "?" + query,
                headers={"Authorization": "Bearer " + self.настройки.токен},
                timeout=(min(self.настройки.таймаут_сек, 10), 1),
                allow_redirects=False, stream=True)
            if response.status_code == 429:
                _defer_account_request(key, getattr(response, "headers", {}))
                raise SupplierBalanceRateLimit("LittleFox ограничил частоту запросов. Повторите позже.")
            if not 200 <= response.status_code < 300:
                raise RuntimeError("LittleFox не подтвердил запрос")
            payload = _read_catalog_payload(response, deadline=deadline, max_bytes=_MAX_HEALTH_RESPONSE_BYTES)
            if not isinstance(payload, dict) or payload.get("ok") is not True or not isinstance(payload.get("data"), dict):
                raise ValueError("Некорректный ответ LittleFox")
            return payload["data"]
        finally:
            if response is not None:
                response.close()

    def баланс(self, валюта="RUB"):
        """Прочитать только баланс и лимит аккаунта по документированному GET /me."""
        data = self._account_get("me", валюта)
        if data.get("currency") != валюта:
            raise ValueError("Некорректный ответ баланса LittleFox")
        available, held = data.get("balance_kopeks"), data.get("held_kopeks")
        limits = data.get("limits")
        rate = limits.get("requests_per_minute") if isinstance(limits, dict) else None
        if (any(type(n) is not int or not 0 <= n <= 10**15 for n in (available, held))
                or (rate is not None and (type(rate) is not int or not 1 <= rate <= 10**6))):
            raise ValueError("Некорректные суммы или лимит LittleFox")
        return {"currency": валюта, "available_minor": available, "held_minor": held,
                "requests_per_minute": rate}

    def история(self, вид, страница=1, валюта="RUB"):
        """Вернуть ограниченную сводку без данных выдачи и полных ответов API."""
        if вид not in ("orders", "transactions"):
            raise ValueError("Неизвестный вид истории LittleFox")
        return _history_page(self._account_get(вид, валюта, страница), вид, страница, валюта)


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


def настройки_поставщиков_из_окружения() -> tuple[HTTPНастройкиПоставщика, ...]:
    """Загрузить JSON-реестр из окружения с совместимостью legacy env-настроек."""
    registry = os.getenv("SUPPLIER_PROVIDERS_JSON")
    legacy_present = any(
        os.getenv(f"SUPPLIER_{name}", "").strip()
        for name in ("NAME", "CATALOG_URL", "TOKEN", "TIMEOUT")
    )
    if registry is None or not registry.strip():
        legacy = настройки_из_окружения()
        return (legacy,) if legacy is not None else ()
    if len(registry) > _MAX_PROVIDER_REGISTRY_CHARS:
        raise ValueError("размер JSON-реестра поставщиков превышает допустимый предел")
    if legacy_present:
        raise ValueError("нельзя одновременно задавать JSON-реестр и одиночную конфигурацию поставщика")

    def reject_duplicate_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("JSON-реестр поставщиков содержит повторяющиеся поля")
            result[key] = value
        return result

    try:
        raw_entries = json.loads(registry, object_pairs_hook=reject_duplicate_keys)
    except (TypeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("JSON-реестр поставщиков повреждён") from exc
    if not isinstance(raw_entries, list) or not 1 <= len(raw_entries) <= 32:
        raise ValueError("JSON-реестр должен содержать от 1 до 32 поставщиков")

    allowed_fields = {
        "name", "catalog_url", "token", "timeout_seconds", "monitor_interval_seconds", "adapter",
    }
    settings = []
    for item in raw_entries:
        if not isinstance(item, dict) or set(item) - allowed_fields:
            raise ValueError("запись JSON-реестра поставщиков имеет неверный формат")
        name, url = item.get("name"), item.get("catalog_url")
        token = item.get("token", "")
        timeout = item.get("timeout_seconds", 10.0)
        interval = item.get("monitor_interval_seconds")
        adapter_type = item.get("adapter", "default")
        if (
            not isinstance(name, str)
            or not isinstance(url, str)
            or not isinstance(token, str)
            or len(name) > 100
            or len(url) > 2048
            or len(token) > 4096
            or any(char in token for char in "\r\n")
            or isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not isinstance(adapter_type, str)
        ):
            raise ValueError("поля JSON-реестра поставщиков имеют неверный тип")
        if timeout <= 0 or timeout > 60:
            raise ValueError("таймаут поставщика должен быть в диапазоне 0..60 секунд")
        provider = HTTPНастройкиПоставщика(
            name,
            url,
            token,
            float(timeout),
            interval,
            adapter_type,
        )
        settings.append(provider)

    from supplier_health import отпечаток_конфигурации_поставщика
    fingerprints = [отпечаток_конфигурации_поставщика(item) for item in settings]
    if len(fingerprints) != len(set(fingerprints)):
        raise ValueError("конфигурации поставщиков не должны дублироваться")
    for provider in settings:
        if provider.токен:
            register_secret("supplier_api_token", provider.токен)
    return tuple(settings)


def безопасное_описание(настройки: HTTPНастройкиПоставщика | None) -> str:
    """Сформировать описание без токена, заголовков и параметров URL."""
    if настройки is None:
        return "Внешний поставщик не настроен."
    host = urlparse(настройки.url_каталога).hostname or "неизвестный домен"
    token_state = "задан" if настройки.токен else "не задан"
    return f"Поставщик: {redact_text(настройки.имя)}\nДомен: {redact_text(host)}\nТокен: {token_state}"
