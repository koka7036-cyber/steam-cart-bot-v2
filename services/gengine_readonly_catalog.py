"""Ручное чтение каталога G-Engine по документированному GET /keys/storefront."""
from __future__ import annotations

import json
import time

import requests

from services.gengine_catalog_reader import _currency, декодировать_каталог_gengine, декодировать_страницу_gengine

_URL = "https://api.g-engine.net/v2.1/keys/storefront"
_LIMIT = 100
_MAX_RESPONSE = 2 * 1024 * 1024
_MAX_RAW = 16 * 1024 * 1024
_MAX_SNAPSHOT = 2 * 1024 * 1024


class GEngineCatalogError(ValueError):
    """Безопасное сообщение без ответа сервера и ключа."""


class GEngineRateLimit(GEngineCatalogError):
    def __init__(self, retry_after):
        super().__init__("G-Engine ограничил частоту запросов. Повторите позже.")
        self.retry_after = retry_after


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise GEngineCatalogError("Повторяющееся поле ответа G-Engine")
        result[key] = value
    return result


def _constant(_):
    raise GEngineCatalogError("Некорректное число в ответе G-Engine")


def _read(response, deadline):
    if response.status_code == 429:
        from services.http_retry import retry_after_seconds
        raise GEngineRateLimit(retry_after_seconds(response.headers.get("Retry-After")))
    if response.status_code != 200:
        raise GEngineCatalogError("G-Engine не подтвердил чтение каталога")
    length = response.headers.get("Content-Length")
    if length is not None and (not isinstance(length, str) or not length.isascii()
                               or not length.isdigit() or len(length) > 10 or int(length) > _MAX_RESPONSE):
        raise GEngineCatalogError("Ответ G-Engine превышает допустимый размер")
    body = bytearray()
    for chunk in response.iter_content(chunk_size=65536):
        if time.monotonic() >= deadline:
            raise GEngineCatalogError("Истекло время чтения G-Engine")
        if not isinstance(chunk, bytes) or len(body) + len(chunk) > _MAX_RESPONSE:
            raise GEngineCatalogError("Некорректный размер ответа G-Engine")
        body.extend(chunk)
    if time.monotonic() >= deadline:
        raise GEngineCatalogError("Истекло время чтения G-Engine")
    try:
        return json.loads(body.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_constant), len(body)
    except (UnicodeError, ValueError, RecursionError):
        raise GEngineCatalogError("Некорректный JSON G-Engine") from None


def _snapshot_page(page, offset):
    # Сохраняем только поля, нужные существующему локальному предпросмотру.
    products = []
    for product in page["items"]:
        denominations = []
        for denomination in product["denominations"]:
            listings = [{key: listing.get(key) for key in
                         ("id", "price", "stock", "delivery_seconds", "stability")}
                        for listing in denomination["listings"]]
            denominations.append({key: denomination.get(key, False if key == "activation_required" else None)
                                  for key in ("id", "amount", "unit", "activation_required")} | {"listings": listings})
        products.append({"id": product["id"], "name": product["name"], "denominations": denominations})
    return {"total": page["total"], "offset": offset, "limit": _LIMIT, "items": products}


class GEngineReadOnlyCatalog:
    def __init__(self, api_key, currency, *, access_confirmed=False, get=None):
        if access_confirmed is not True:
            raise GEngineCatalogError("Требуется подтверждение разрешённого доступа к G-Engine")
        if (not isinstance(api_key, str) or not 1 <= len(api_key) <= 4096
                or not api_key.isascii() or not all(33 <= ord(c) <= 126 for c in api_key)):
            raise GEngineCatalogError("Ключ G-Engine не задан или имеет неверный формат")
        try:
            self.currency = _currency(currency)
        except ValueError:
            raise GEngineCatalogError("Укажите подтверждённую валюту цены") from None
        self._key = api_key
        self._get = get or requests.get

    def snapshot(self, *, cancelled=None):
        """Получить полный проверенный снимок. Не выполняет закупок или активации."""
        deadline = time.monotonic() + 60
        pages, offset, total, raw_size = [], 0, None, 0
        try:
            while True:
                if cancelled is not None and cancelled():
                    raise GEngineCatalogError("Чтение каталога остановлено.")
                remaining = deadline - time.monotonic()
                if remaining <= 0 or len(pages) >= 100:
                    raise GEngineCatalogError("Превышен лимит чтения каталога G-Engine")
                response = self._get(
                    _URL, params={"limit": _LIMIT, "offset": offset},
                    headers={"X-API-Key": self._key}, timeout=(min(5, remaining), min(2, remaining)),
                    allow_redirects=False, stream=True,
                )
                try:
                    page, size = _read(response, deadline)
                finally:
                    response.close()
                if cancelled is not None and cancelled():
                    raise GEngineCatalogError("Чтение каталога остановлено.")
                raw_size += size
                if raw_size > _MAX_RAW:
                    raise GEngineCatalogError("Каталог G-Engine превышает допустимый размер")
                декодировать_страницу_gengine(page, валюта=self.currency)
                if (page.get("offset") != offset or page.get("limit") != _LIMIT
                        or not 0 <= page["total"] <= 10_000
                        or (total is not None and page["total"] != total)):
                    raise GEngineCatalogError("Пагинация G-Engine изменилась или не подтверждена")
                total = page["total"]
                if len(page["items"]) != min(_LIMIT, total - offset):
                    raise GEngineCatalogError("Страница G-Engine получена не полностью")
                pages.append(_snapshot_page(page, offset))
                offset += len(page["items"])
                if offset == total:
                    break
            декодировать_каталог_gengine(pages, валюта=self.currency)
            if len(json.dumps(pages, ensure_ascii=False).encode("utf-8")) > _MAX_SNAPSHOT:
                raise GEngineCatalogError("Снимок превышает 2 МиБ для локального предпросмотра")
            return pages
        except GEngineCatalogError:
            raise
        except Exception:
            # Исключения транспорта могут содержать заголовки и адреса.
            raise GEngineCatalogError("Не удалось безопасно прочитать каталог G-Engine") from None
