"""Подготовка товаров поставщика в отдельном локальном каталоге."""
from __future__ import annotations

from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import stat
import threading
import unicodedata

from product_model import Product
from product_catalog import load_catalog, save_catalog
from services.listing_storage import listing_storage_path
from supplier_model import ТоварПоставщика


class StagingConflict(ValueError):
    """Данные изменились после предпросмотра."""


class ConfiguredSupplierCatalogs:
    """Читает только заранее настроенные HTTPS-каталоги через существующие адаптеры."""

    def _settings(self):
        import os
        from supplier_http import настройки_из_окружения, настройки_поставщиков_из_окружения

        if os.getenv("SUPPLIER_PROVIDERS_JSON", "").strip():
            return настройки_поставщиков_из_окружения()
        settings = настройки_из_окружения()
        return (settings,) if settings is not None else ()

    def names(self):
        names = [s.имя.strip() for s in self._settings()]
        if len(set(names)) != len(names):
            raise ValueError("Имена поставщиков должны быть уникальны")
        return [_field(name, 128) for name in names]

    def read(self, source):
        from supplier_http import HTTPПоставщикТолькоЧтение, LittleFoxПоставщикТолькоЧтение
        from supplier_model import СостояниеКаталога

        settings = [s for s in self._settings() if s.имя.strip() == source]
        if len(settings) != 1:
            raise ValueError("Поставщик не настроен или его имя неоднозначно")
        config = settings[0]
        adapter = LittleFoxПоставщикТолькоЧтение if config.adapter_type == "littlefox" else HTTPПоставщикТолькоЧтение
        result = adapter(config).каталог_результат()
        if result.состояние != СостояниеКаталога.УСПЕХ:
            raise RuntimeError("Каталог поставщика недоступен")
        return result.товары


def _field(value: object, limit: int) -> str:
    if (not isinstance(value, str) or not value.strip() or len(value) > limit
            or any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in value)):
        raise ValueError("Некорректное поле товара")
    return value.strip()


def _payload(product: Product) -> dict:
    data = asdict(product)
    data["purchase_price"] = str(product.purchase_price)
    data["sale_price"] = str(product.sale_price)
    return data


def _revision(data: dict) -> str:
    return sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":")).encode("utf-8")).hexdigest()


def prepare_supplier_product(item: ТоварПоставщика, mapping: dict) -> dict:
    """Проверить явное сопоставление. Остаток поставщика не зачисляется на склад."""
    keys = {"product_id", "category", "sale_price", "currency", "delivery_method", "risk_level"}
    if not isinstance(item, ТоварПоставщика) or not isinstance(mapping, dict) or set(mapping) != keys:
        raise ValueError("Некорректное сопоставление")
    currency = _field(mapping["currency"], 12).upper()
    if currency != item.валюта:
        raise ValueError("Валюта продажи должна совпадать с валютой поставщика")
    product = Product(
        product_id=_field(mapping["product_id"], 128),
        category=_field(mapping["category"], 128),
        name=_field(item.название, 256),
        source=_field(item.поставщик, 128),
        source_product_id=_field(item.идентификатор_товара, 256),
        purchase_price=item.цена_единицы, sale_price=mapping["sale_price"],
        currency=currency, quantity=0,
        delivery_method=_field(mapping["delivery_method"], 80),
        risk_level=_field(mapping["risk_level"], 80),
    )
    if product.sale_price <= 0:
        raise ValueError("Цена продажи должна быть положительной")
    result = {"product": _payload(product), "supplier_available": item.доступно}
    return {**result, "revision": _revision(result)}


class SupplierCatalogStaging:
    """Не изменяет products.json, торговое ядро, склад и внешние площадки."""

    def __init__(self, project: Path, read_source, read_products, source_names=None):
        self.project = project
        self.read_source = read_source
        self.read_products = read_products
        self.source_names = source_names

    def sources(self):
        return self.source_names() if self.source_names is not None else []

    def _path(self, create=False):
        return listing_storage_path(self.project, "supplier-catalog-staging.sqlite3", create=create)

    def _prepare(self, source, external_id, mapping):
        source = _field(source, 128)
        external_id = _field(external_id, 256)
        matches = [item for item in self.read_source(source)
                   if isinstance(item, ТоварПоставщика) and item.поставщик == source
                   and item.идентификатор_товара == external_id]
        if len(matches) != 1:
            raise ValueError("Товар поставщика отсутствует или неоднозначен")
        result = prepare_supplier_product(matches[0], mapping)
        if any(p.product_id == result["product"]["product_id"] or
               (p.source == source and p.source_product_id == external_id)
               for p in self.read_products()):
            raise StagingConflict("Товар уже есть в рабочем каталоге")
        return result

    def catalog(self, source):
        source = _field(source, 128)
        items = self.read_source(source)
        if len(items) > 500:
            raise ValueError("Каталог превышает лимит 500 товаров")
        return [{"id": _field(i.идентификатор_товара, 256),
                 "name": _field(i.название, 256), "price": str(i.цена_единицы),
                 "currency": _field(i.валюта, 12), "available": i.доступно}
                for i in items if isinstance(i, ТоварПоставщика) and i.поставщик == source]

    def preview(self, source, external_id, mapping):
        result = self._prepare(source, external_id, mapping)
        self._check_staged(result["product"])
        return result

    def _prepare_batch(self, source, entries):
        source = _field(source, 128)
        if not isinstance(entries, list) or not 1 <= len(entries) <= 100:
            raise ValueError("В пакете должно быть от 1 до 100 товаров")
        requested = []
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) != {"external_id", "mapping"}:
                raise ValueError("Некорректная запись пакета")
            requested.append(_field(entry["external_id"], 256))
        if len(set(requested)) != len(requested):
            raise ValueError("Повторный ID поставщика в пакете")
        by_id = {}
        for item in self.read_source(source):
            if not isinstance(item, ТоварПоставщика) or item.поставщик != source:
                raise ValueError("Некорректный каталог поставщика")
            if item.идентификатор_товара in by_id:
                raise ValueError("Повторный ID в каталоге поставщика")
            by_id[item.идентификатор_товара] = item
        if any(identity not in by_id for identity in requested):
            raise StagingConflict("Часть товаров отсутствует в каталоге поставщика")
        items = [prepare_supplier_product(by_id[identity], entry["mapping"])
                 for identity, entry in zip(requested, entries)]
        products = [item["product"] for item in items]
        ids = [p["product_id"] for p in products]
        if len(set(ids)) != len(ids):
            raise ValueError("Повторный локальный ID в пакете")
        local = self.read_products()
        local_ids = {p.product_id for p in local}
        local_sources = {(p.source, p.source_product_id) for p in local}
        if any(p["product_id"] in local_ids or (p["source"], p["source_product_id"]) in local_sources
               for p in products):
            raise StagingConflict("Часть товаров уже есть в рабочем каталоге")
        result = {"source": source, "items": items}
        return {**result, "revision": _revision(result)}

    def preview_batch(self, source, entries):
        result = self._prepare_batch(source, entries)
        staged = self.list()
        ids = {p["product_id"] for p in staged}
        sources = {(p["source"], p["source_product_id"]) for p in staged}
        products = [item["product"] for item in result["items"]]
        if any(p["product_id"] in ids or (p["source"], p["source_product_id"]) in sources for p in products):
            raise StagingConflict("Часть товаров уже есть в подготовленном каталоге")
        if len(staged) + len(products) > 1000:
            raise ValueError("Превышен лимит подготовленных товаров")
        return result

    def save_batch(self, source, entries, revision):
        result = self._prepare_batch(source, entries)
        if not isinstance(revision, str) or revision != result["revision"]:
            raise StagingConflict("Данные поставщика изменились. Повторите предпросмотр")
        self._persist([item["product"] for item in result["items"]])
        return result

    def _check_staged(self, product, db=None):
        if db is None:
            rows = self.list()
            exists = any(p["product_id"] == product["product_id"] or
                         (p["source"], p["source_product_id"]) ==
                         (product["source"], product["source_product_id"]) for p in rows)
        else:
            exists = db.execute("SELECT 1 FROM products WHERE id=? OR (source=? AND external_id=?)",
                                (product["product_id"], product["source"], product["source_product_id"])).fetchone()
        if exists:
            raise StagingConflict("Товар уже есть в подготовленном каталоге")

    def list(self):
        try:
            path = self._path()
        except FileNotFoundError:
            return []
        if not path.exists():
            return []
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise ValueError("Версия каталога не поддерживается")
            rows = db.execute("SELECT payload FROM products ORDER BY id LIMIT 1001").fetchall()
        if len(rows) > 1000:
            raise ValueError("Превышен лимит подготовленных товаров")
        result = []
        for (payload,) in rows:
            if len(payload) > 8192:
                raise ValueError("Повреждённая запись каталога")
            result.append(_payload(Product(**json.loads(payload))))
        return result

    def save(self, source, external_id, mapping, revision):
        result = self._prepare(source, external_id, mapping)
        if not isinstance(revision, str) or revision != result["revision"]:
            raise StagingConflict("Данные поставщика изменились. Повторите предпросмотр")
        self._persist([result["product"]])
        return result

    def _persist(self, products):
        path = self._path(create=True)
        with closing(sqlite3.connect(path, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
                    raise ValueError("Неизвестная структура каталога")
                db.execute("CREATE TABLE products (id TEXT PRIMARY KEY, source TEXT NOT NULL, "
                           "external_id TEXT NOT NULL, payload TEXT NOT NULL, UNIQUE(source,external_id))")
                db.execute("PRAGMA user_version=1")
            elif version != 1:
                raise ValueError("Версия каталога не поддерживается")
            if db.execute("SELECT count(*) FROM products").fetchone()[0] + len(products) > 1000:
                raise ValueError("Достигнут лимит подготовленных товаров")
            for product in products:
                self._check_staged(product, db)
                db.execute("INSERT INTO products VALUES (?,?,?,?)", (
                    product["product_id"], product["source"], product["source_product_id"],
                    json.dumps(product, ensure_ascii=False)))

    def export(self):
        """Создать снимок в формате каталога проекта для последующего ручного переноса."""
        rows = self.list()
        if not rows:
            raise ValueError("Нет подготовленных товаров")
        revision = _revision({"products": rows})
        base = self._path(create=True).parent
        folder = base / "supplier-catalog-exports"
        folder.mkdir(exist_ok=True)
        info = folder.lstat()
        if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & 0x400):
            raise ValueError("Недопустимый путь экспорта")
        target = folder / (revision + ".json")
        products = tuple(Product(**row) for row in rows)
        if target.exists() or target.is_symlink():
            info = target.lstat()
            if (not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
                    or load_catalog(target) != products):
                raise ValueError("Существующий снимок экспорта повреждён")
        else:
            save_catalog(target, products)
        return {"path": "var/supplier-catalog-exports/" + target.name, "count": len(products)}


class DemoSupplierCatalogStaging(SupplierCatalogStaging):
    """Изолированное хранилище демонстрации, живёт только в памяти сервера."""

    def __init__(self, items):
        self._items = tuple(items)
        self._products = []
        self._lock = threading.RLock()
        super().__init__(None, self._read, lambda: (), lambda: sorted({i.поставщик for i in self._items}))

    def _read(self, source):
        return tuple(i for i in self._items if i.поставщик == source)

    def list(self):
        with self._lock:
            return [dict(p) for p in self._products]

    def _persist(self, products):
        with self._lock:
            if len(self._products) + len(products) > 1000:
                raise ValueError("Достигнут лимит подготовленных товаров")
            for product in products:
                self._check_staged(product)
            self._products.extend(dict(product) for product in products)

    def export(self):
        products = self.list()
        if not products:
            raise ValueError("Нет подготовленных товаров")
        return {"path": "Демо, снимок в памяти", "count": len(products)}
