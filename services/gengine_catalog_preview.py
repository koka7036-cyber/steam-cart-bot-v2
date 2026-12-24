"""Предпросмотр локального снимка G-Engine без сети и записи данных."""
from __future__ import annotations

import json

from services.gengine_catalog_reader import декодировать_каталог_gengine

MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024
MAX_REQUEST_BYTES = 2 * MAX_SNAPSHOT_BYTES + 8192
_PAGE_SIZE = 50


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повторяющееся поле JSON")
        result[key] = value
    return result


def _invalid_constant(_):
    raise ValueError("Недопустимое число JSON")


def preview_gengine_snapshot(data):
    """Проверить снимок и вернуть страницу предложений в указанной валюте."""
    if not isinstance(data, dict) or set(data) != {"snapshot", "currency", "search", "offset"}:
        raise ValueError("Некорректный запрос предпросмотра")
    raw, search, offset = data["snapshot"], data["search"], data["offset"]
    if (not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_SNAPSHOT_BYTES
            or not isinstance(search, str) or len(search) > 64 or (search and not search.isprintable())
            or type(offset) is not int or not 0 <= offset <= 100_000):
        raise ValueError("Некорректные параметры предпросмотра")
    offers = decode_gengine_snapshot(raw, data["currency"])
    query = search.strip().casefold()
    filtered = [offer for offer in offers if not query or query in offer.название.casefold()
                or query in str(offer.товар_id) or query in str(offer.номинал_id)]
    filtered.sort(key=lambda offer: (offer.цена is None, offer.цена or 0, offer.предложение_id))
    if offset and offset >= len(filtered):
        raise ValueError("Страница отсутствует")
    rows = []
    for offer in filtered[offset:offset + _PAGE_SIZE]:
        rows.append({
            "product": str(offer.товар_id), "name": offer.название,
            "denomination": format(offer.номинал, "f") + " " + offer.единица,
            "listing": str(offer.предложение_id),
            "key": f"{offer.товар_id}:{offer.номинал_id}:{offer.предложение_id}",
            "price": None if offer.цена is None else format(offer.цена, "f"),
            "stock": None if offer.остаток is None else str(offer.остаток),
            "activation": offer.требуется_активация,
        })
    return {"items": rows, "total": len(filtered), "offset": offset, "page_size": _PAGE_SIZE,
            "currency": data["currency"], "offers": len(offers)}


def decode_gengine_snapshot(raw, currency):
    "Проверить полный локальный снимок без сетевых обращений."
    if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_SNAPSHOT_BYTES:
        raise ValueError("Некорректный размер снимка")
    pages = json.loads(raw, object_pairs_hook=_unique, parse_constant=_invalid_constant)
    if isinstance(pages, dict):
        pages = [pages]
    if not isinstance(pages, list):
        raise ValueError("Ожидается страница или массив страниц")
    return декодировать_каталог_gengine(pages, валюта=currency)
