"""Локальные снимки каталога LittleFox для сравнения без сети."""
from dataclasses import replace
import json

from services.gengine_catalog_preview import MAX_SNAPSHOT_BYTES, _unique, _invalid_constant
from services.gengine_snapshot_library import GEngineSnapshotLibrary, validate_snapshot_name
from services.gengine_sources import GEngineSources, GEngineSourceConflict, snapshot_revision
from supplier_http import LittleFoxCatalogAdapter


class LittleFoxSnapshotLibrary(GEngineSnapshotLibrary):
    folder_name = "littlefox-snapshots"


class DemoLittleFoxSnapshotLibrary:
    def list(self):
        return ["demo.json"]

    def read(self, name):
        if validate_snapshot_name(name) != "demo.json":
            raise ValueError("Снимок не найден")
        return json.dumps({"ok": True, "data": {"page": 1, "limit": 100, "total": 1,
            "pages": 1, "has_more": False, "items": [{"id": 123, "name": "Учебный ключ",
            "price": "12.50", "currency": "RUB", "stock": 5, "stock_unlimited": False}]}},
            ensure_ascii=False)


def decode_littlefox_snapshot(raw, currency):
    """Проверить все страницы через тот же адаптер, что используется для API."""
    if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_SNAPSHOT_BYTES:
        raise ValueError("Некорректный размер снимка LittleFox")
    pages = json.loads(raw, object_pairs_hook=_unique, parse_constant=_invalid_constant)
    if isinstance(pages, dict):
        pages = [pages]
    if not isinstance(pages, list) or not 1 <= len(pages) <= 100:
        raise ValueError("Ожидается полный список страниц LittleFox")
    adapter = LittleFoxCatalogAdapter()
    result, ids = [], set()
    expected_total = expected_limit = None
    for number, page in enumerate(pages, 1):
        rows = adapter.extract_rows(page)
        total, count = adapter.expected_total(page), adapter.expected_pages(page)
        data = page["data"]
        limit = data.get("limit")
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Некорректный размер страницы LittleFox")
        replace(adapter, page_size=limit).validate_page(page, f"https://littlefox-api.ru/api/v1/products?page={number}")
        if (total > 10000 or count != len(pages) or data["has_more"] != (number < len(pages))
                or (expected_total is not None and total != expected_total)
                or (expected_limit is not None and limit != expected_limit)
                or (number < len(pages) and len(rows) != limit) or len(rows) > limit):
            raise ValueError("Неполный или несогласованный снимок LittleFox")
        expected_total, expected_limit = total, limit
        for row in rows:
            item = adapter.normalize_item("LittleFox", row)
            if item.валюта != currency or item.идентификатор_товара in ids:
                raise ValueError("Валюта или ID товара LittleFox не согласованы")
            ids.add(item.идентификатор_товара)
            result.append(item)
    if len(result) != expected_total:
        raise ValueError("Число товаров LittleFox не совпадает с total")
    return tuple(result)


def littlefox_source_name(name):
    return "LittleFox · " + validate_snapshot_name(name)


class LittleFoxSources(GEngineSources):
    filename = "littlefox-sources.sqlite3"
    source_name = staticmethod(littlefox_source_name)

    def _offers(self, name, currency, digest):
        raw = self.library.read(name)
        if snapshot_revision(raw) != digest:
            raise GEngineSourceConflict("Снимок LittleFox изменился")
        return decode_littlefox_snapshot(raw, currency)

    def _validate_registration(self, name, currency, digest):
        from services.gengine_catalog_reader import _currency
        _currency(currency)
        if not self._offers(name, currency, digest):
            raise ValueError("В снимке LittleFox нет товаров")

    def read(self, source):
        rows = [r for r in self.status()["entries"] if self.source_name(r["name"]) == source]
        if len(rows) != 1:
            raise ValueError("Источник LittleFox не подключён")
        row = rows[0]
        return tuple(replace(item, поставщик=source) for item in
                     self._offers(row["name"], row["currency"], row["snapshot_revision"]))
