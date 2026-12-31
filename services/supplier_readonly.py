"""Проверка каталогов поставщиков. Разрешены только документированные GET."""
from __future__ import annotations

import json
import math
import time
import requests
from services.http_retry import retry_after_seconds


class SupplierReadError(ValueError):
    def __init__(self, message, retry_after=0):
        super().__init__(message)
        self.retry_after = retry_after


def _check_read(cancelled, deadline):
    if cancelled is not None and cancelled():
        raise SupplierReadError("Чтение каталога остановлено.")
    if deadline is not None and time.monotonic() >= deadline:
        raise SupplierReadError("Превышено время чтения каталога.")


def _unique_json(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повторяющееся поле ответа.")
        result[key] = value
    return result


def _invalid_constant(_):
    raise ValueError("Некорректное число в ответе.")


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Некорректное число в ответе.")
    return number


def _littlefox_get(key, path, params, get, *, cancelled=None, deadline=None):
    if path not in ("/me", "/products"):
        raise ValueError("Недопустимый метод LittleFox.")
    try:
        _check_read(cancelled, deadline)
        response = get("https://littlefox-api.ru/api/v1" + path, params=params,
                       headers={"Authorization": "Bearer " + key}, timeout=(5, 10),
                       allow_redirects=False, stream=True)
        try:
            if response.status_code in (401, 403):
                raise SupplierReadError("LittleFox отклонил доступ. Проверьте ключ.")
            if response.status_code == 429:
                raise SupplierReadError("Достигнут лимит LittleFox.",
                                        retry_after_seconds(response.headers.get("Retry-After")))
            if response.status_code != 200:
                raise SupplierReadError("LittleFox не подтвердил чтение.")
            chunks, size = [], 0
            for chunk in response.iter_content(65536):
                _check_read(cancelled, deadline)
                if not isinstance(chunk, bytes):
                    raise SupplierReadError("Некорректный ответ LittleFox.")
                size += len(chunk)
                if size > 2 * 1024 * 1024:
                    raise SupplierReadError("Ответ LittleFox превышает допустимый размер.")
                chunks.append(chunk)
            _check_read(cancelled, deadline)
            data = json.loads(b"".join(chunks).decode("utf-8"), object_pairs_hook=_unique_json,
                              parse_constant=_invalid_constant, parse_float=_finite_float)
            if not isinstance(data, dict) or data.get("ok") is not True:
                raise SupplierReadError("Ответ LittleFox не подтверждён.")
            return data
        finally:
            response.close()
    except SupplierReadError:
        raise
    except Exception:
        raise SupplierReadError("Не удалось прочитать LittleFox. Проверьте сеть и доступ.") from None


def read_supplier(source, key, currency, *, get=None, cancelled=None):
    if source not in ("gengine", "littlefox") or currency not in ("RUB", "USD"):
        raise ValueError("Выберите поставщика и валюту RUB или USD.")
    if not isinstance(key, str) or not key or not key.isascii() or any(not 33 <= ord(c) <= 126 for c in key):
        raise ValueError("Сначала настройте ключ поставщика.")
    _check_read(cancelled, None)
    if source == "gengine":
        from services.gengine_readonly_catalog import GEngineReadOnlyCatalog, GEngineRateLimit
        from services.gengine_catalog_reader import декодировать_каталог_gengine
        try:
            pages = GEngineReadOnlyCatalog(key, currency, access_confirmed=True, get=get).snapshot(cancelled=cancelled)
            offers = декодировать_каталог_gengine(pages, валюта=currency)
            rows = [{"id": str(o.предложение_id), "name": o.название, "price": str(o.цена),
                     "stock": o.остаток, "activation": o.требуется_активация}
                    for o in offers if o.цена is not None]
        except GEngineRateLimit as exc:
            raise SupplierReadError("Достигнут лимит G-Engine.", exc.retry_after) from None
        except Exception:
            raise SupplierReadError("G-Engine не подтвердил каталог. Проверьте ключ, разрешённый IP и валюту.") from None
    else:
        from services.littlefox_snapshots import decode_littlefox_snapshot
        get = get or requests.get
        deadline = time.monotonic() + 60
        profile = _littlefox_get(key, "/me", {"currency": currency}, get,
                                 cancelled=cancelled, deadline=deadline).get("data")
        if not isinstance(profile, dict) or profile.get("api_access") != "enabled":
            raise SupplierReadError("LittleFox не подтвердил доступ к API.")
        pages = []
        for page in range(1, 101):
            _check_read(cancelled, deadline)
            payload = _littlefox_get(key, "/products", {"page": page, "limit": 100, "lang": "ru",
                                                        "currency": currency}, get,
                                     cancelled=cancelled, deadline=deadline)
            pages.append(payload)
            data = payload.get("data")
            if not isinstance(data, dict) or type(data.get("has_more")) is not bool:
                raise SupplierReadError("Пагинация LittleFox не подтверждена.")
            if not data["has_more"]:
                break
        try:
            offers = decode_littlefox_snapshot(json.dumps(pages, ensure_ascii=False), currency)
            unlimited = {str(item["id"]) for page in pages for item in page["data"]["items"]
                         if item.get("stock_unlimited") is True}
            rows = [{"id": o.идентификатор_товара, "name": o.название, "price": str(o.цена_единицы),
                     "stock": o.доступно, "stock_unlimited": o.идентификатор_товара in unlimited} for o in offers]
        except Exception:
            raise SupplierReadError("Каталог LittleFox не подтверждён полностью.") from None
    # Ограничение отображения применяется в интерфейсе. Поиск и проверка
    # выбранного товара должны видеть весь подтверждённый каталог.
    return {"count": len(rows), "currency": currency, "offers": rows}
