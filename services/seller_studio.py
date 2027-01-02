"""Локальная студия предложений. Внешние записи отсутствуют."""
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING
import hashlib
import json
import re
import sqlite3
from uuid import uuid4

from services.seller_workspace import _plain


def _number(value, maximum, *, places=4):
    if not isinstance(value, str) or not re.fullmatch(rf"[0-9]{{1,10}}(?:\.[0-9]{{1,{places}}})?", value):
        raise ValueError("Введите неотрицательное число без экспоненты.")
    number = Decimal(value)
    if number > maximum:
        raise ValueError("Число превышает допустимый предел.")
    return number


def calculate(cost, price, fee, margin, quantity, *, units_per_sale=1):
    cost, price = _number(cost, 10**9, places=8), _number(price, 10**9)
    fee, margin = _number(fee, 100), _number(margin, 100)
    if not cost:
        raise ValueError("Укажите подтверждённую закупочную цену больше нуля.")
    if (not price or fee + margin >= 100 or type(quantity) is not int or not 1 <= quantity <= 100000
            or type(units_per_sale) is not int or not 1 <= units_per_sale <= 100000
            or price * units_per_sale > 10**9):
        raise ValueError("Проверьте цену, количество и проценты комиссии и маржи.")
    profit = price * (1 - fee / 100) - cost
    floor = (cost / (1 - (fee + margin) / 100)).quantize(Decimal(".01"), rounding=ROUND_CEILING)
    # Цена и себестоимость заданы за единицу, количество обозначает число продаж.
    units = quantity * units_per_sale
    return {"profit": str((profit * units).quantize(Decimal(".01"))),
            "margin": str((profit / price * 100).quantize(Decimal(".01"))),
            "minimum": str(floor), "risk": price < floor, "total": format(cost * units, "f")}


class SellerStudio:
    def __init__(self, workspace):
        self.workspace = workspace
        self.path = workspace.root / "var" / "seller-studio.sqlite3"

    def _open(self):
        _plain(self.path.parent)
        _plain(self.path)
        if self.path.exists() and self.path.stat().st_nlink != 1:
            raise ValueError("Файл студии должен быть обычным локальным файлом.")
        db = sqlite3.connect(self.path, timeout=5)
        db.execute("CREATE TABLE IF NOT EXISTS proposals (id TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, "
                   "created TEXT NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL, product TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS listing_actions (id TEXT PRIMARY KEY, proposal TEXT UNIQUE NOT NULL, "
                   "payload TEXT NOT NULL, state TEXT NOT NULL, receipt TEXT, expected_revision INTEGER NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS sandbox_listings (platform TEXT NOT NULL, listing TEXT NOT NULL, "
                   "payload TEXT NOT NULL, revision INTEGER NOT NULL, PRIMARY KEY(platform,listing))")
        db.commit()
        return db

    def sources(self):
        from product_catalog import load_catalog
        from services.sqlite_trading_read_model import прочитать_остатки_склада
        path = self.workspace.root / "products.json"
        _plain(path)
        products = load_catalog(path) if path.exists() else ()
        stock = прочитать_остатки_склада(self.workspace.root / "trading_core.sqlite3", лимит=100)
        available = {row.товар_id: row.доступно for row in (stock or ())}
        local = [{"id": p.product_id, "name": p.name, "price": format(p.purchase_price, "f"),
                  "source": p.source, "source_product_id": p.source_product_id,
                  "currency": p.currency, "active": p.catalog_active is True,
                  "bindable": p.catalog_active is True and p.delivery_method in ("key", "digital_material", "instructions"),
                  "stock": available.get(p.product_id, 0 if len(available) < 100 else None)
                  if stock is not None else None}
                 for p in products]
        lots = [{"id": p.product_id + ":" + platform, "name": p.name + " · " + platform + " #" + str(identity),
                 "listing": identity, "platform": platform, "product_id": p.product_id,
                 "currency": p.currency, "price": str(p.sale_price), "units": units,
                 "sets": sets} for p in products
                for platform, identity, units, sets in (
                    ("FunPay", p.funpay_lot_id, p.funpay_units_per_item, p.funpay_sets_per_item),
                    ("Playerok", p.playerok_item_id, p.playerok_units_per_item, p.playerok_sets_per_item))
                if identity]
        ops = self.workspace.operations()
        suppliers = {}
        for name, result in (ops._supplier_results | ops.supplier_results()).items():
            suppliers[name] = result
        return {"local": local, "lots": lots, "suppliers": suppliers,
                "isolated": self.workspace.isolated}

    def summary(self):
        from services.sqlite_trading_read_model import прочитать_сводку_склада, прочитать_сводку_заказов
        from financial_preview import load_financial_records, build_financial_dashboard_snapshot
        path = self.workspace.root / "trading_core.sqlite3"
        stock = прочитать_сводку_склада(path)
        finance_path = self.workspace.root / "financial_records.json"
        _plain(finance_path)
        try:
            from services.seller_financial_ledger import financial_records_with_ledger
            records = financial_records_with_ledger(self.workspace.root, load_financial_records(finance_path))
            finance = build_financial_dashboard_snapshot(records)
            finance = {k: finance.get(k) for k in ("статус", "заказов", "валюта", "выручка", "прибыль", "чистая_прибыль")}
        except ValueError:
            finance = {"статус": "нужна_проверка"}
        return {"stock": {"available": stock.доступно, "reserved": stock.зарезервировано,
                          "review": stock.ручная_проверка} if stock else None,
                "orders": прочитать_сводку_заказов(path), "finance": finance}

    def preview(self, data):
        required = {"source", "offer", "lot", "name", "description", "price", "fee", "margin", "quantity"}
        if not isinstance(data, dict) or set(data) not in (required, required | {"method"}):
            raise ValueError("Заполните поля черновика.")
        if data.get("method", "key") not in ("key", "digital_material", "instructions", "steam_trade", "manual"):
            raise ValueError("Выберите способ выдачи черновика.")
        sources = self.sources()
        source = data["source"]
        if source == "local":
            offer = next((x for x in sources["local"] if x["id"] == data["offer"]), None)
            stamp = "Локальный каталог"
        elif source in ("gengine", "littlefox"):
            result = sources["suppliers"].get(source)
            offer = next((x for x in (result or {}).get("offers", []) if x["id"] == data["offer"]), None)
            if offer:
                offer = dict(offer, currency=result["currency"])
            stamp = (result or {}).get("updated", "")
        else:
            raise ValueError("Выберите источник.")
        if not offer:
            raise ValueError("Предложение не найдено. Обновите каталог источника.")
        lot = next((x for x in sources["lots"] if x["id"] == data["lot"]), None) if data["lot"] else None
        if data["lot"] and not lot:
            raise ValueError("Локальная привязка изменилась. Выберите товар заново.")
        for key, limit in (("name", 160), ("description", 2000)):
            value = data[key]
            if not isinstance(value, str) or not value.strip() or len(value) > limit or "\x00" in value:
                raise ValueError("Проверьте название и описание.")
        from product_model import BuyerDetails
        try:
            BuyerDetails(description_ru=data["description"])
        except ValueError:
            raise ValueError("Описание содержит недопустимые знаки.") from None
        if lot and (lot.get("sets") is not None or type(lot.get("units")) is not int):
            raise ValueError("Размер Steam-набора требует отдельной проверки. Выберите цифровой лот с числом единиц.")
        units_per_sale = lot["units"] if lot else 1
        figures = calculate(offer["price"], data["price"], data["fee"], data["margin"], data["quantity"],
                            units_per_sale=units_per_sale)
        warnings = []
        if lot:
            target = next((p for p in sources["local"] if p["id"] == lot["product_id"]), None)
            if not target or target.get("active") is not True:
                warnings.append("Товар выбранного лота неактивен или его активность не подтверждена.")
            if source == "local":
                matches = offer["id"] == lot["product_id"]
            else:
                supplier_name = {"gengine": "G-Engine", "littlefox": "LittleFox"}[source]
                matches = any(p["id"] == lot["product_id"] and p["source"] == supplier_name
                              and p["source_product_id"] == offer["id"] for p in sources["local"])
            if not matches:
                warnings.append("Связь предложения с товаром выбранного лота не подтверждена.")
        if lot and lot["currency"] != offer["currency"]:
            warnings.append("Валюты товара и лота различаются. Конвертация не выполнена.")
        if figures["risk"]:
            warnings.append("Цена ниже минимальной маржи.")
        if source == "gengine" and offer.get("activation") is True:
            warnings.append("Предложение требует отдельной активации у поставщика. Проверьте условия вручную.")
        unlimited = source == "littlefox" and offer.get("stock_unlimited") is True
        if not unlimited and (offer.get("stock") is None or offer["stock"] < data["quantity"] * units_per_sale):
            warnings.append("Наличие не подтверждено или недостаточно.")
        if source != "local":
            from services.seller_supplier_catalogs import catalog_is_fresh
            if not catalog_is_fresh(result):
                warnings.append("Каталог устарел или последнее чтение не подтверждено. Прочитайте его заново.")
        return {"input": data, "offer": offer, "lot": lot, "updated": stamp,
                "figures": figures, "warnings": warnings}

    def save(self, data, confirmed):
        if confirmed is not True:
            raise ValueError("Подтвердите сохранение локального предложения.")
        preview = self.preview(data)
        payload = json.dumps(preview, ensure_ascii=False, sort_keys=True)
        digest = hashlib.sha256(payload.encode()).hexdigest()
        with closing(self._open()) as db, db:
            db.execute("INSERT OR IGNORE INTO proposals VALUES(?,?,?,?,?,NULL)",
                       (uuid4().hex, digest, datetime.now(timezone.utc).isoformat(), payload,
                        "paused" if preview["warnings"] else "pending"))
        return self.list()

    def list(self):
        with closing(self._open()) as db:
            rows = db.execute("SELECT id,created,payload,state,product FROM proposals ORDER BY created DESC LIMIT 100").fetchall()
        return [{"id": i, "created": t, "preview": json.loads(p), "state": s, "product": product}
                for i, t, p, s, product in rows]

    def apply_local(self, identity, confirmed):
        if confirmed is not True or not isinstance(identity, str) or not re.fullmatch(r"[0-9a-f]{32}", identity):
            raise ValueError("Подтвердите создание локального черновика.")
        from services.catalog_product_editor import CatalogProductEditor
        from services.digital_binding_editor import BindingBusy, BindingConflict, BindingStorageError
        editor = CatalogProductEditor(self.workspace.root / "products.json",
                                      self.workspace.root / "var" / "digital-binding-history")
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT payload,state,product FROM proposals WHERE id=?", (identity,)).fetchone()
            if not row:
                raise ValueError("Предложение не найдено.")
            if row[1] == "applied":
                return self._list_open(db)
            old = json.loads(row[0])
            current = self.preview(old["input"])
            if row[1] != "pending" or current["warnings"] or current["offer"] != old["offer"] or current["lot"] != old["lot"]:
                raise ValueError("Данные изменились или есть риски. Подготовьте новое предложение.")
            product_id = "studio-" + identity
            catalog = editor.status()
            if not any(p["товар_id"] == product_id for p in catalog["товары"]):
                fields = {"product_id": product_id, "name": old["input"]["name"],
                          "category": "Студия лотов", "purchase_price": old["offer"]["price"],
                          "sale_price": old["input"]["price"], "currency": old["offer"]["currency"],
                          "description": old["input"]["description"],
                          "delivery_method": old["input"].get("method", "key"), "risk_level": "medium"}
                source = {"littlefox": "LittleFox", "gengine": "G-Engine"}.get(old["input"]["source"])
                try:
                    if source:
                        editor.create_supplier_draft(fields, source, old["offer"]["id"], catalog["версия"])
                    else:
                        editor.create(fields, catalog["версия"])
                except BindingConflict as exc:
                    raise ValueError(str(exc)) from None
                except (BindingBusy, BindingStorageError):
                    raise ValueError("Каталог недоступен или занят. Проверьте торговый сервис и повторите позже.") from None
            db.execute("UPDATE proposals SET state='applied',product=? WHERE id=?", (product_id, identity))
        return self.list()

    def listing_actions(self):
        with closing(self._open()) as db:
            rows = db.execute("SELECT id,proposal,payload,state,receipt FROM listing_actions ORDER BY rowid DESC LIMIT 100").fetchall()
        return [{"id": i, "proposal": p, "payload": json.loads(data), "state": state, "receipt": receipt}
                for i, p, data, state, receipt in rows]

    def prepare_listing(self, identity, confirmed):
        """Зафиксировать предложение для проверки. Площадка не вызывается."""
        if confirmed is not True or not isinstance(identity, str) or not re.fullmatch(r"[0-9a-f]{32}", identity):
            raise ValueError("Подтвердите подготовку изменения лота.")
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT payload,state FROM proposals WHERE id=?", (identity,)).fetchone()
            if not row:
                raise ValueError("Предложение не найдено.")
            old = json.loads(row[0])
            current = self.preview(old["input"])
            if (row[1] != "pending" or current["warnings"] or not current["lot"]
                    or current["lot"] != old["lot"] or current["offer"] != old["offer"]):
                raise ValueError("Лот или товар изменился либо требует проверки. Подготовьте новое предложение.")
            payload = {"platform": current["lot"]["platform"], "listing": current["lot"]["listing"],
                       "product": current["lot"]["id"].rsplit(":", 1)[0],
                       "price": str(Decimal(current["input"]["price"]) * current["lot"]["units"]),
                       "quantity": current["input"]["quantity"], "currency": current["offer"]["currency"]}
            if payload["currency"] != current["lot"]["currency"]:
                raise ValueError("Валюты товара и лота различаются.")
            encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True)
            revision = 0
            if self.workspace.isolated:
                listing = db.execute("SELECT revision FROM sandbox_listings WHERE platform=? AND listing=?",
                                     (payload["platform"], payload["listing"])).fetchone()
                revision = listing[0] if listing else 0
            db.execute("INSERT INTO listing_actions VALUES(?,?,?,?,NULL,?) ON CONFLICT(proposal) DO UPDATE SET "
                       "expected_revision=excluded.expected_revision WHERE listing_actions.state='prepared'",
                       (uuid4().hex, identity, encoded, "prepared", revision))
        return self.listing_actions()

    def execute_listing_sandbox(self, identity, confirmed):
        """Выполнить подготовленное действие только на синтетическом лоте."""
        if (not self.workspace.isolated or confirmed is not True or not isinstance(identity, str)
                or not re.fullmatch(r"[0-9a-f]{32}", identity)):
            raise ValueError("Внешние изменения отключены. Проверка доступна только в тестовом профиле.")
        marker = self.workspace.root / "var" / "sandbox-queue-fixture.txt"
        _plain(marker)
        if not marker.is_file() or marker.read_text(encoding="utf-8") != "sandbox-queue-v1":
            raise ValueError("Сначала создайте синтетический тестовый заказ.")
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT payload,state,proposal,expected_revision FROM listing_actions WHERE id=?", (identity,)).fetchone()
            if not row:
                raise ValueError("Подготовленное действие не найдено.")
            payload, state = json.loads(row[0]), row[1]
            if (state not in ("prepared", "simulated") or payload["platform"] != "FunPay" or payload["listing"] != "900004"
                    or payload["product"] != "sandbox-queue-product"):
                raise ValueError("Разрешён только синтетический тестовый лот.")
            if state == "prepared":
                proposal = db.execute("SELECT payload,state FROM proposals WHERE id=?", (row[2],)).fetchone()
                if not proposal or proposal[1] != "pending":
                    raise ValueError("Исходное предложение изменилось.")
                old = json.loads(proposal[0])
                current = self.preview(old["input"])
                if current["warnings"] or current["lot"] != old["lot"] or current["offer"] != old["offer"]:
                    raise ValueError("Лот или товар изменился. Повторите подготовку.")
                from services.local_shop_sandbox import ЛокальныйАдаптерЛотов
                ЛокальныйАдаптерЛотов().применить(db, payload, row[0], row[3])
                receipt = "sandbox:" + identity
                db.execute("UPDATE listing_actions SET state='simulated',receipt=? WHERE id=? AND state='prepared'",
                           (receipt, identity))
        return self.listing_actions()

    def binding_read(self, platform, product):
        from services.digital_binding_editor import DigitalBindingEditor
        if not any(p["id"] == product and p["bindable"] for p in self.sources()["local"]):
            raise ValueError("Выберите активный цифровой товар.")
        editor = DigitalBindingEditor(self.workspace.root / "products.json", self.workspace.root / "var" / "digital-binding-history")
        return editor.read(platform, product)

    def binding_save(self, platform, product, listing, units, revision, confirmed):
        from services.digital_binding_editor import DigitalBindingEditor, BindingConflict, BindingBusy, BindingStorageError
        if confirmed is not True:
            raise ValueError("Подтвердите локальную привязку.")
        try:
            current = self.binding_read(platform, product)
            if current["лот_id"] and current["лот_id"] != listing:
                raise ValueError("У товара уже есть другая привязка. Измените её в разделе каталога.")
            editor = DigitalBindingEditor(self.workspace.root / "products.json", self.workspace.root / "var" / "digital-binding-history")
            return editor.save(platform, product, listing, units, revision)
        except (BindingConflict, BindingBusy, BindingStorageError):
            raise ValueError("Каталог изменился или занят. Загрузите привязку заново.") from None

    @staticmethod
    def _list_open(db):
        rows = db.execute("SELECT id,created,payload,state,product FROM proposals ORDER BY created DESC LIMIT 100").fetchall()
        return [{"id": i, "created": t, "preview": json.loads(p), "state": s, "product": product}
                for i, t, p, s, product in rows]
