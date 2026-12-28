"""Подготовка товаров поставщика в отдельном локальном каталоге."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import threading
import time
import unicodedata

from product_model import Product
from product_catalog import catalog_record, load_catalog, save_catalog
from services.listing_storage import listing_storage_path
from supplier_model import ТоварПоставщика


class LittleFoxRequiresQuote(ValueError):
    """Для LittleFox требуется отдельный расчёт количества."""


class StagingConflict(ValueError):
    """Данные изменились после предпросмотра."""


class ConfiguredSupplierCatalogs:
    """Читает только заранее настроенные HTTPS-каталоги через существующие адаптеры."""

    def __init__(self, gengine=None, littlefox=None):
        self.gengine = gengine
        self.littlefox = littlefox

    def _settings(self):
        import os
        from supplier_http import настройки_из_окружения, настройки_поставщиков_из_окружения

        if os.getenv("SUPPLIER_PROVIDERS_JSON", "").strip():
            return настройки_поставщиков_из_окружения()
        settings = настройки_из_окружения()
        return (settings,) if settings is not None else ()

    def names(self):
        names = [s.имя.strip() for s in self._settings()]
        if self.gengine is not None:
            names.extend(self.gengine.names())
        if self.littlefox is not None:
            names.extend(self.littlefox.names())
        if len(set(names)) != len(names):
            raise ValueError("Имена поставщиков должны быть уникальны")
        return [_field(name, 128) for name in names]

    def littlefox_names(self):
        settings = self._settings()
        names = [_field(s.имя, 128) for s in settings]
        if len(set(names)) != len(names):
            raise ValueError("Имена поставщиков должны быть уникальны")
        return [_field(s.имя, 128) for s in settings if s.adapter_type == "littlefox"]

    def read(self, source):
        from supplier_http import HTTPПоставщикТолькоЧтение, LittleFoxПоставщикТолькоЧтение
        from supplier_model import СостояниеКаталога

        self.names()  # Проверка неоднозначных имён до чтения любого источника.
        if self.gengine is not None and source in self.gengine.names():
            return self.gengine.read(source)
        if self.littlefox is not None and source in self.littlefox.names():
            return self.littlefox.read(source)
        settings = [s for s in self._settings() if s.имя.strip() == source]
        if len(settings) != 1:
            raise ValueError("Поставщик не настроен или его имя неоднозначно")
        config = settings[0]
        adapter = LittleFoxПоставщикТолькоЧтение if config.adapter_type == "littlefox" else HTTPПоставщикТолькоЧтение
        result = adapter(config).каталог_результат()
        if result.состояние != СостояниеКаталога.УСПЕХ:
            raise RuntimeError("Каталог поставщика недоступен")
        return result.товары

    def balance_names(self):
        from urllib.parse import urlparse
        result = []
        for config in self._settings():
            url = urlparse(config.url_каталога)
            if (config.adapter_type == "littlefox" and config.токен and url.hostname == "littlefox-api.ru"
                    and url.port in (None, 443) and url.path == "/api/v1/products"):
                result.append(_field(config.имя, 128))
        return result

    def balance(self, source, currency):
        from supplier_http import LittleFoxПоставщикТолькоЧтение
        settings = [s for s in self._settings() if s.имя.strip() == source]
        if len(settings) != 1 or settings[0].adapter_type != "littlefox":
            raise ValueError("Баланс поставщика недоступен")
        return LittleFoxПоставщикТолькоЧтение(settings[0]).баланс(currency)

    def history(self, source, kind, page, currency):
        from supplier_http import LittleFoxПоставщикТолькоЧтение
        settings = [s for s in self._settings() if s.имя.strip() == source]
        if len(settings) != 1 or settings[0].adapter_type != "littlefox":
            raise ValueError("История поставщика недоступна")
        return LittleFoxПоставщикТолькоЧтение(settings[0]).история(kind, page, currency)


def _field(value: object, limit: int) -> str:
    if (not isinstance(value, str) or not value.strip() or len(value) > limit
            or any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in value)):
        raise ValueError("Некорректное поле товара")
    return value.strip()


def _revision(data: dict) -> str:
    return sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":")).encode("utf-8")).hexdigest()


def _record(product, archived=False, metadata=None):
    metadata = _validate_metadata(metadata)
    state = {"product": product, "archived": archived, "supplier_metadata": metadata}
    return {**state, "revision": _revision(state)}


def _validate_metadata(metadata):
    if metadata is None:
        return {"category_id": "", "category_name": "", "description": ""}
    limits = {"category_id": 128, "category_name": 256, "description": 8192}
    if not isinstance(metadata, dict) or set(metadata) != set(limits):
        raise ValueError("Некорректные сведения о товаре поставщика")
    for key, limit in limits.items():
        value = metadata[key]
        if (not isinstance(value, str) or len(value) > limit or any(
                unicodedata.category(c) in {"Cc", "Cf", "Cs"} and not (key == "description" and ord(c) in (9, 10, 13))
                for c in value)):
            raise ValueError("Некорректные сведения о товаре поставщика")
    return dict(metadata)


def _change_record(record, operation, changes, revision):
    if revision != record["revision"]:
        raise StagingConflict("Подготовленный товар изменился. Обновите список")
    if operation == "edit":
        if record["archived"] or not isinstance(changes, dict) or set(changes) != {
                "category", "sale_price", "delivery_method", "risk_level"}:
            raise ValueError("Некорректное изменение товара")
        product = dict(record["product"])
        for field, limit in (("category", 128), ("delivery_method", 80), ("risk_level", 80)):
            product[field] = _field(changes[field], limit)
        product["sale_price"] = changes["sale_price"]
        product = catalog_record(Product(**product))
        if Product(**product).sale_price <= 0:
            raise ValueError("Цена продажи должна быть положительной")
        return _record(product, metadata=record["supplier_metadata"])
    if operation not in {"archive", "restore"} or changes is not None:
        raise ValueError("Некорректное действие")
    archived = operation == "archive"
    if record["archived"] == archived:
        raise StagingConflict("Товар уже находится в указанном состоянии")
    return _record(record["product"], archived, record["supplier_metadata"])


def _timestamp():
    return datetime.now(timezone.utc).isoformat()


def _supplier_metadata(item):
    return {"category_id": item.категория_id, "category_name": item.категория_название,
            "description": item.описание}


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
    result = {"product": catalog_record(product), "supplier_available": item.доступно,
              "supplier_metadata": _supplier_metadata(item)}
    return {**result, "revision": _revision(result)}


class SupplierCatalogStaging:
    """Не изменяет products.json, торговое ядро, склад и внешние площадки."""

    def __init__(self, project: Path, read_source, read_products, source_names=None, read_balance=None, balance_names=None,
                 read_supplier_history=None, littlefox_sources=None):
        self._littlefox_sources = littlefox_sources
        self.project = project
        self.read_source = read_source
        self.read_products = read_products
        self.source_names = source_names
        self.read_balance = read_balance
        self.balance_names = balance_names
        self.read_supplier_history = read_supplier_history
        from services.supplier_listing_drafts import SupplierListingDraftJournal
        self.listing_journal = SupplierListingDraftJournal(project)

    def sources(self):
        return self.source_names() if self.source_names is not None else []

    def balance_sources(self):
        return self.balance_names() if self.balance_names is not None else []

    def littlefox_sources(self):
        return self._littlefox_sources() if self._littlefox_sources is not None else []

    def _littlefox_catalog(self, source, quantity):
        if type(quantity) is not int or not 1 <= quantity <= 100:
            raise ValueError("Количество LittleFox должно быть от 1 до 100")
        source = _field(source, 128)
        if source not in self.littlefox_sources() or source not in self.sources():
            raise ValueError("Источник LittleFox не настроен")
        return self.read_source(source)

    def littlefox_preview(self, source, external_id, mapping, quantity):
        from services.supplier_littlefox_staging import prepare_littlefox_staging
        return prepare_littlefox_staging(self, self._littlefox_catalog(source, quantity), source, external_id, mapping, quantity)

    def littlefox_save(self, source, external_id, mapping, quantity, revision, *, confirm):
        from services.supplier_littlefox_staging import save_littlefox_staging
        if confirm is not True:
            raise ValueError("Требуется подтверждение подготовки")
        return save_littlefox_staging(self, self._littlefox_catalog(source, quantity), source, external_id,
                                      mapping, quantity, revision, confirm=confirm)

    def littlefox_preview_batch(self, source, entries):
        from services.supplier_littlefox_staging import prepare_littlefox_batch, validate_littlefox_batch
        source = _field(source, 128)
        validate_littlefox_batch(entries)
        return prepare_littlefox_batch(self, self._littlefox_catalog(source, 1), source, entries)

    def littlefox_save_batch(self, source, entries, revision, *, confirm):
        from services.supplier_littlefox_staging import save_littlefox_batch, validate_littlefox_batch
        if confirm is not True:
            raise ValueError("Требуется подтверждение подготовки")
        source = _field(source, 128)
        validate_littlefox_batch(entries)
        return save_littlefox_batch(self, self._littlefox_catalog(source, 1), source, entries, revision, confirm=confirm)

    def balance(self, source, currency):
        source = _field(source, 128)
        if source not in self.balance_sources() or currency not in ("RUB", "USD") or self.read_balance is None:
            raise ValueError("Баланс поставщика недоступен")
        return self.read_balance(source, currency)

    def supplier_history(self, source, kind, page, currency):
        source = _field(source, 128)
        if (source not in self.balance_sources() or kind not in ("orders", "transactions")
                or type(page) is not int or not 1 <= page <= 1000 or currency not in ("RUB", "USD")
                or self.read_supplier_history is None):
            raise ValueError("История поставщика недоступна")
        return self.read_supplier_history(source, kind, page, currency)

    def _path(self, create=False):
        return listing_storage_path(self.project, "supplier-catalog-staging.sqlite3", create=create)

    def _require_standard_source(self, source):
        if source in self.littlefox_sources():
            raise LittleFoxRequiresQuote("Для LittleFox используйте поштучную подготовку с расчётом количества.")

    def _prepare(self, source, external_id, mapping):
        source = _field(source, 128)
        self._require_standard_source(source)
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
                 "currency": _field(i.валюта, 12), "available": i.доступно, **_supplier_metadata(i)}
                for i in items if isinstance(i, ТоварПоставщика) and i.поставщик == source]

    def preview(self, source, external_id, mapping):
        result = self._prepare(source, external_id, mapping)
        self._check_staged(result["product"])
        return result

    def _prepare_batch(self, source, entries):
        source = _field(source, 128)
        self._require_standard_source(source)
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
        staged = [r["product"] for r in self.records()]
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
        self._persist([item["product"] for item in result["items"]],
                      {item["product"]["product_id"]: item["supplier_metadata"] for item in result["items"]})
        return result

    def _check_staged(self, product, db=None):
        if db is None:
            rows = [r["product"] for r in self.records()]
            exists = any(p["product_id"] == product["product_id"] or
                         (p["source"], p["source_product_id"]) ==
                         (product["source"], product["source_product_id"]) for p in rows)
        else:
            exists = db.execute("SELECT 1 FROM products WHERE id=? OR (source=? AND external_id=?)",
                                (product["product_id"], product["source"], product["source_product_id"])).fetchone()
        if exists:
            raise StagingConflict("Товар уже есть в подготовленном каталоге")

    def records(self):
        try:
            path = self._path()
        except FileNotFoundError:
            return []
        if not path.exists():
            return []
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (1, 2):
                raise ValueError("Версия каталога не поддерживается")
            archived = "archived" if version == 2 else "0"
            rows = db.execute(f"SELECT id,payload,{archived} FROM products ORDER BY id LIMIT 1001").fetchall()
            metadata = self._read_metadata(db)
        if len(rows) > 1000:
            raise ValueError("Превышен лимит подготовленных товаров")
        result = []
        for identity, payload, archived in rows:
            record = self._decode_record(identity, payload, archived, metadata.get(identity))
            result.append(record)
        return result

    @staticmethod
    def _decode_record(identity, payload, archived, metadata=None):
        if len(payload) > 8192 or archived not in (0, 1):
            raise ValueError("Повреждённая запись каталога")
        product = catalog_record(Product(**json.loads(payload)))
        if product["product_id"] != identity or product["quantity"] != 0:
            raise ValueError("Повреждённая запись каталога")
        return _record(product, bool(archived), metadata)

    @staticmethod
    def _read_metadata(db):
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='supplier_metadata'").fetchone():
            return {}
        rows = db.execute("SELECT product_id,payload FROM supplier_metadata LIMIT 1001").fetchall()
        if len(rows) > 1000 or any(len(payload) > 65536 for _, payload in rows):
            raise ValueError("Повреждены сведения о товарах поставщика")
        return {identity: _validate_metadata(json.loads(payload)) for identity, payload in rows}

    def list(self):
        return [r["product"] for r in self.records() if not r["archived"]]

    def listing_preview(self, product_id, revision, rules, options):
        """Подготовить текст лотов без складского остатка и публикации."""
        from listing_preview import build_listing_preview, listing_price
        from services.listing_rules import prepare_mapped_listings
        from services.supplier_listing_drafts import draft_revision

        product_id = _field(product_id, 128)
        records = [r for r in self.records() if r["product"]["product_id"] == product_id]
        if len(records) != 1 or records[0]["archived"] or records[0]["revision"] != revision:
            raise StagingConflict("Подготовленный товар изменился. Обновите список")
        required = {"platforms", "units_per_lot", "lots", "language"}
        if not isinstance(options, dict) or set(options) not in (required, required | {"prices"}):
            raise ValueError("Некорректные параметры предпросмотра")
        prices = options.get("prices", {})
        if not isinstance(prices, dict) or any(p not in ("FunPay", "Playerok") for p in prices):
            raise ValueError("Некорректные цены площадок")
        for price in prices.values():
            listing_price(price)
        product = Product(**records[0]["product"])
        items = prepare_mapped_listings([product], rules, {**{k: options[k] for k in required}, "product_ids": [product_id]})
        if set(prices) - set(options["platforms"]):
            raise ValueError("Цена задана для невыбранной площадки")
        for item in items:
            if item["platform"] in prices:
                item["price"] = prices[item["platform"]]
        result = build_listing_preview([product], [], items)
        snapshot = {"product_id": product_id, "product_revision": revision, "options": options,
                    "rows": result["rows"], "dry_run": True,
                    "notice": "Предпросмотр подготовленного товара. Локальный склад не подтверждён, публикация недоступна."}
        return {**snapshot, "revision": draft_revision(snapshot)}

    def save_listing_preview(self, product_id, revision, rules, options, expected):
        result = self.listing_preview(product_id, revision, rules, options)
        actual = result.pop("revision")
        if actual != expected:
            raise StagingConflict("Предпросмотр изменился. Проверьте тексты заново")
        return self.listing_journal.save(result, actual)

    @staticmethod
    def _event(db, record, operation):
        db.execute("INSERT INTO history(product_id,operation,payload,archived,at) VALUES (?,?,?,?,?)", (
            record["product"]["product_id"], operation, json.dumps(record["product"], ensure_ascii=False),
            int(record["archived"]), _timestamp()))

    def _schema(self, db):
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
                raise ValueError("Неизвестная структура каталога")
            db.execute("CREATE TABLE products (id TEXT PRIMARY KEY, source TEXT NOT NULL, "
                       "external_id TEXT NOT NULL, payload TEXT NOT NULL, UNIQUE(source,external_id))")
            version = 1
        if version == 1:
            db.execute("ALTER TABLE products ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")
            db.execute("CREATE TABLE history (seq INTEGER PRIMARY KEY AUTOINCREMENT, product_id TEXT NOT NULL, "
                       "operation TEXT NOT NULL, payload TEXT NOT NULL, archived INTEGER NOT NULL, at TEXT NOT NULL)")
            for identity, payload in db.execute("SELECT id,payload FROM products").fetchall():
                self._event(db, self._decode_record(identity, payload, 0), "initial")
            db.execute("PRAGMA user_version=2")
        elif version != 2:
            raise ValueError("Версия каталога не поддерживается")
        db.execute("CREATE TABLE IF NOT EXISTS supplier_metadata (product_id TEXT PRIMARY KEY, payload TEXT NOT NULL)")

    @staticmethod
    def _backup_v1(db, path):
        if db.execute("PRAGMA user_version").fetchone()[0] != 1:
            return
        fd, name = tempfile.mkstemp(prefix="supplier-catalog-v1-backup-", suffix=".sqlite3", dir=path.parent)
        os.close(fd)
        target = Path(name)
        keep = False
        try:
            deadline = time.monotonic() + 15
            def progress(_status, _remaining, _total):
                if time.monotonic() > deadline:
                    raise TimeoutError("Резервное копирование каталога не завершилось")
            with closing(sqlite3.connect(target)) as backup:
                db.backup(backup, pages=128, progress=progress, sleep=0.05)
                version = backup.execute("PRAGMA user_version").fetchone()[0]
                if version == 2:
                    return
                if version != 1 or backup.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError("Резервная копия каталога не прошла проверку")
            keep = True
        finally:
            if not keep:
                target.unlink(missing_ok=True)

    def change(self, product_id, operation, changes, revision):
        product_id = _field(product_id, 128)
        try:
            path = self._path()
        except FileNotFoundError:
            raise StagingConflict("Подготовленный товар не найден") from None
        if not path.exists():
            raise StagingConflict("Подготовленный товар не найден")
        with closing(sqlite3.connect(path, timeout=5)) as db, db:
            self._backup_v1(db, path)
            db.execute("BEGIN IMMEDIATE")
            self._schema(db)
            row = db.execute("SELECT payload,archived FROM products WHERE id=?", (product_id,)).fetchone()
            if not row:
                raise StagingConflict("Подготовленный товар не найден")
            current = self._decode_record(product_id, *row, self._read_metadata(db).get(product_id))
            updated = _change_record(current, operation, changes, revision)
            db.execute("UPDATE products SET payload=?,archived=? WHERE id=?", (
                json.dumps(updated["product"], ensure_ascii=False), int(updated["archived"]), product_id))
            self._event(db, updated, operation)
        return updated

    def history(self, product_id):
        product_id = _field(product_id, 128)
        try:
            path = self._path()
        except FileNotFoundError:
            return []
        if not path.exists():
            return []
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 1:
                row = db.execute("SELECT payload FROM products WHERE id=?", (product_id,)).fetchone()
                return [{"operation": "initial", "at": None, **self._decode_record(product_id, row[0], 0)}] if row else []
            if version != 2:
                raise ValueError("Версия каталога не поддерживается")
            rows = db.execute("SELECT operation,at,payload,archived FROM history WHERE product_id=? "
                              "ORDER BY seq DESC LIMIT 100", (product_id,)).fetchall()
            metadata = self._read_metadata(db).get(product_id)
        return [{"operation": op, "at": at, **self._decode_record(product_id, payload, archived, metadata)}
                for op, at, payload, archived in rows]

    def save(self, source, external_id, mapping, revision):
        result = self._prepare(source, external_id, mapping)
        if not isinstance(revision, str) or revision != result["revision"]:
            raise StagingConflict("Данные поставщика изменились. Повторите предпросмотр")
        self._persist([result["product"]], {result["product"]["product_id"]: result["supplier_metadata"]})
        return result

    def _persist(self, products, metadata):
        path = self._path(create=True)
        with closing(sqlite3.connect(path, timeout=5)) as db, db:
            self._backup_v1(db, path)
            db.execute("BEGIN IMMEDIATE")
            self._schema(db)
            if db.execute("SELECT count(*) FROM products").fetchone()[0] + len(products) > 1000:
                raise ValueError("Достигнут лимит подготовленных товаров")
            for product in products:
                self._check_staged(product, db)
                db.execute("INSERT INTO products(id,source,external_id,payload) VALUES (?,?,?,?)", (
                    product["product_id"], product["source"], product["source_product_id"],
                    json.dumps(product, ensure_ascii=False)))
                info = _validate_metadata(metadata.get(product["product_id"]))
                db.execute("INSERT INTO supplier_metadata VALUES (?,?)", (
                    product["product_id"], json.dumps(info, ensure_ascii=False)))
                self._event(db, _record(product, metadata=info), "create")

    def export(self):
        """Создать снимок в формате каталога проекта для последующего ручного переноса."""
        records = [r for r in self.records() if not r["archived"]]
        if not records:
            raise ValueError("Нет подготовленных товаров")
        rows = [r["product"] for r in records]
        metadata = {r["product"]["product_id"]: r["supplier_metadata"] for r in records}
        revision = _revision({"products": rows, "metadata": metadata})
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
        metadata_target = folder / (revision + ".metadata.json")
        contents = json.dumps({"version": 1, "products": metadata}, ensure_ascii=False, sort_keys=True,
                              indent=2).encode("utf-8")
        if metadata_target.exists() or metadata_target.is_symlink():
            info = metadata_target.lstat()
            if (not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
                    or info.st_size > 40 * 1024 * 1024
                    or metadata_target.read_bytes() != contents):
                raise ValueError("Снимок сведений поставщика повреждён")
        else:
            fd, temporary = tempfile.mkstemp(prefix=".metadata-", dir=folder)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(contents)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, metadata_target)
            finally:
                Path(temporary).unlink(missing_ok=True)
        prefix = "var/supplier-catalog-exports/"
        return {"path": prefix + target.name, "metadata_path": prefix + metadata_target.name, "count": len(products)}


class DemoSupplierCatalogStaging(SupplierCatalogStaging):
    """Изолированное хранилище демонстрации, живёт только в памяти сервера."""

    def __init__(self, items, *, littlefox_source=None):
        self._items = tuple(items)
        self._records = {}
        self._history = {}
        self._lock = threading.RLock()
        super().__init__(None, self._read, lambda: (), lambda: list(dict.fromkeys(i.поставщик for i in self._items)),
                         littlefox_sources=lambda: [littlefox_source] if littlefox_source is not None else [])

    def _read(self, source):
        return tuple(i for i in self._items if i.поставщик == source)

    def balance_sources(self):
        return self.sources()

    def balance(self, source, currency):
        if source not in self.balance_sources() or currency not in ("RUB", "USD"):
            raise ValueError("Баланс поставщика недоступен")
        return {"currency": currency, "available_minor": 123450, "held_minor": 5000, "requests_per_minute": 60}

    def supplier_history(self, source, kind, page, currency):
        if (source not in self.balance_sources() or kind not in ("orders", "transactions")
                or type(page) is not int or not 1 <= page <= 1000 or currency not in ("RUB", "USD")):
            raise ValueError("История поставщика недоступна")
        if kind == "orders":
            items = [{"id": "DEMO-ORDER-1", "product_id": 42, "quantity": 1, "status": "delivered",
                      "created_at": "2026-12-01T10:00:00Z", "total_minor": 19900, "charged_minor": 19900,
                      "held_minor": 0, "refunded_minor": 0}]
        else:
            items = [{"id": 1042, "type": "purchase", "order_id": "DEMO-ORDER-1",
                      "created_at": "2026-12-01T10:00:00Z", "amount_minor": -19900}]
        return {"kind": kind, "page": page, "has_more": False, "currency": currency, "items": items if page == 1 else []}

    def records(self):
        with self._lock:
            return [_record(dict(r["product"]), r["archived"], r["supplier_metadata"]) for r in self._records.values()]

    def _remember(self, record, operation):
        identity = record["product"]["product_id"]
        self._history.setdefault(identity, []).insert(0, {
            "operation": operation, "at": _timestamp(),
            **_record(dict(record["product"]), record["archived"], record["supplier_metadata"])})

    def history(self, product_id):
        with self._lock:
            return json.loads(json.dumps(self._history.get(_field(product_id, 128), [])[:100]))

    def change(self, product_id, operation, changes, revision):
        with self._lock:
            current = self._records.get(_field(product_id, 128))
            if current is None:
                raise StagingConflict("Подготовленный товар не найден")
            updated = _change_record(current, operation, changes, revision)
            self._records[product_id] = updated
            self._remember(updated, operation)
            return _record(dict(updated["product"]), updated["archived"], updated["supplier_metadata"])

    def _persist(self, products, metadata):
        with self._lock:
            if len(self._records) + len(products) > 1000:
                raise ValueError("Достигнут лимит подготовленных товаров")
            for product in products:
                self._check_staged(product)
            for product in products:
                record = _record(dict(product), metadata=metadata.get(product["product_id"]))
                self._records[product["product_id"]] = record
                self._remember(record, "create")

    def export(self):
        products = self.list()
        if not products:
            raise ValueError("Нет подготовленных товаров")
        return {"path": "Демо, снимок в памяти", "count": len(products)}
