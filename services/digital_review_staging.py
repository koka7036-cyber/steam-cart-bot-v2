"""Локальные отметки ручной сверки. Отметки никогда не разрешают выдачу."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import threading

from product_model import Product
from services.delivery_plan import СпособВыдачи
from services.digital_order_review import _IDS, _read_record
from services.listing_storage import listing_storage_path
from services.sqlite_trading_read_model import ОстаткиТовараЯдра


class ReviewConflict(ValueError):
    """Заказ, каталог или отметка изменились после загрузки."""


def _digest(value):
    raw = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(raw.encode("utf-8")).hexdigest()


def _identity(platform, order_id):
    if (not isinstance(platform, str) or platform not in _IDS or not isinstance(order_id, str)
            or not _IDS[platform].fullmatch(order_id)):
        raise ValueError("Некорректная площадка или номер заказа")


def _lot(platform, lot_id):
    pattern = r"[1-9][0-9]{0,31}" if platform == "FunPay" else r"[A-Za-z0-9._-]{1,128}"
    if not isinstance(lot_id, str) or not re.fullmatch(pattern, lot_id, re.ASCII):
        raise ValueError("Некорректный идентификатор лота")


def _validate_mark(mark, platform, order_id):
    fields = {"площадка", "заказ_id", "лот_id", "продаж", "товар_id", "количество", "создано_utc"}
    if (not isinstance(mark, dict) or set(mark) not in (fields, fields | {"контекст"})
            or ("контекст" in mark and (not isinstance(mark["контекст"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", mark["контекст"], re.ASCII)))):
        raise ValueError("Повреждённая отметка сверки")
    _lot(platform, mark["лот_id"])
    if (mark["площадка"] != platform or mark["заказ_id"] != order_id
            or type(mark["продаж"]) is not int or not 1 <= mark["продаж"] <= 10_000
            or type(mark["количество"]) is not int or not 1 <= mark["количество"] <= 1_000_000
            or not isinstance(mark["товар_id"], str) or not 1 <= len(mark["товар_id"]) <= 128
            or not isinstance(mark["создано_utc"], str) or len(mark["создано_utc"]) > 64):
        raise ValueError("Повреждённая отметка сверки")


def _public_mark(mark):
    return None if mark is None else {key: value for key, value in mark.items() if key != "контекст"}


class DigitalReviewStaging:
    """Отдельный журнал заявлений оператора, не связанный с выдачей и резервом."""

    def __init__(self, project=None, root=None, read_catalog=None, *, read_record=None, read_stock=None, read_funpay=None, read_playerok=None):
        self.project = Path(project) if project is not None else None
        self.root = Path(root) if root is not None else None
        self.read_catalog = read_catalog
        self.read_record = read_record
        self.read_stock = read_stock
        self.read_funpay = read_funpay
        self.read_playerok = read_playerok
        self._lock = threading.RLock()
        self._memory = sqlite3.connect(":memory:", check_same_thread=False) if project is None else None

    @contextmanager
    def _connection(self, write):
        if self._memory is not None:
            yield self._memory
            return
        try:
            path = listing_storage_path(self.project, "digital-review-staging.sqlite3", create=write)
        except FileNotFoundError:
            if write:
                raise
            yield None
            return
        if not write and not path.exists():
            yield None
            return
        if path.exists() and path.stat().st_nlink != 1:
            raise ValueError("Недопустимый файл журнала")
        uri = path.as_uri() + ("?mode=rwc" if write else "?mode=ro")
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
            yield db

    @staticmethod
    def _schema(db, create=False):
        if db is None:
            return False
        # Версия и таблицы должны читаться из одного снимка при первом сохранении.
        rows = db.execute("SELECT v.user_version, m.name FROM pragma_user_version AS v "
                          "LEFT JOIN sqlite_master AS m ON m.type='table' AND m.name NOT LIKE 'sqlite_%' "
                          "ORDER BY m.name").fetchall()
        version = rows[0][0]
        tables = [(name,) for _, name in rows if name is not None]
        if version == 0 and not tables:
            if not create:
                return False
            db.execute("CREATE TABLE marks (seq INTEGER PRIMARY KEY, platform TEXT NOT NULL, "
                       "order_id TEXT NOT NULL, document TEXT NOT NULL)")
            db.execute("CREATE INDEX marks_order ON marks(platform, order_id, seq)")
            db.execute("PRAGMA user_version=1")
        elif version != 1 or tables != [("marks",)]:
            raise ValueError("Неизвестная схема журнала сверки")
        return True

    def _mark(self, db, platform, order_id):
        if not self._schema(db):
            return None, 0
        row = db.execute("SELECT seq, document FROM marks WHERE platform=? AND order_id=? ORDER BY seq DESC LIMIT 1",
                         (platform, order_id)).fetchone()
        if row is None:
            return None, 0
        seq, document = row
        if type(seq) is not int or seq <= 0 or not isinstance(document, str) or len(document) > 4096:
            raise ValueError("Повреждённый журнал сверки")
        try:
            mark = json.loads(document)
        except (ValueError, RecursionError):
            raise ValueError("Повреждённый журнал сверки") from None
        _validate_mark(mark, platform, order_id)
        return mark, seq

    def _context(self, platform, order_id):
        if self.read_record is not None:
            record = self.read_record(platform, order_id)
        elif self.root is not None:
            record = _read_record(self.root, platform, order_id)
        else:
            raise ValueError("Источник заказов не подключён")
        if not isinstance(record, dict):
            raise ValueError("Заказ отсутствует в локальном журнале")
        if platform == "FunPay":
            if (record.get("funpay_order_number") != order_id
                    or record.get("key", "fp-order-" + order_id) != "fp-order-" + order_id
                    or record.get("status") != "awaiting_input"
                    or record.get("steam_trade_offer_id") or record.get("reservation")):
                raise ValueError("Состояние заказа FunPay требует отдельной проверки")
            known_lot = None
        else:
            known_lot = record.get("item_id")
            _lot(platform, known_lot)
            sets = record.get("sets")
            if (record.get("deal_id") != order_id or record.get("mapping_conflict", False) is not False
                    or record.get("platform_status") != "paid"
                    or not ((record.get("fulfillment_status") == "needs_review" and sets is None)
                            or (record.get("fulfillment_status") == "awaiting_trade_url"
                                and type(sets) is int and sets in (1, 5)))
                    or record.get("steam_trade_offer_id") or record.get("reservation")):
                raise ValueError("Состояние сделки Playerok требует отдельной проверки")
        if not callable(self.read_catalog):
            raise ValueError("Каталог не подключён")
        products = tuple(self.read_catalog())
        if len(products) > 100_000 or any(not isinstance(p, Product) for p in products):
            raise ValueError("Некорректный каталог")
        field = "funpay_lot_id" if platform == "FunPay" else "playerok_item_id"
        units = "funpay_units_per_item" if platform == "FunPay" else "playerok_units_per_item"
        bindings = sorted((p.product_id, getattr(p, field) or "", getattr(p, units) or 0,
                           p.catalog_active is True, p.delivery_method) for p in products)
        # Отпечаток не возвращает содержимое журнала и не сохраняет его в базе.
        return record, products, known_lot, field, units, _digest([record, bindings])

    @staticmethod
    def _match(products, field, units, lot_id, sales):
        matches = [p for p in products if getattr(p, field) == lot_id]
        if len(matches) != 1:
            raise ValueError("Привязка лота отсутствует или неоднозначна")
        product = matches[0]
        if (sum(p.product_id == product.product_id for p in products) != 1
                or product.catalog_active is not True
                or product.delivery_method not in {m.value for m in СпособВыдачи if m != СпособВыдачи.STEAM_TRADE}
                or len(product.product_id) > 128):
            raise ValueError("Требуется активный однозначный цифровой товар")
        unit_count = getattr(product, units)
        if type(unit_count) is not int or not 1 <= unit_count <= 100_000 or unit_count * sales > 1_000_000:
            raise ValueError("Количественная привязка товара некорректна")
        return product.product_id, unit_count * sales

    @staticmethod
    def _version(context_hash, mark, seq):
        return _digest([context_hash, mark, seq])

    def _checked_mark(self, platform, order_id, version):
        """Проверить актуальность отметки под блокировкой."""
        _, products, known_lot, field, units, context_hash = self._context(platform, order_id)
        with self._connection(False) as db:
            mark, seq = self._mark(db, platform, order_id)
        if (mark is None or mark.get("контекст") != context_hash
                or self._version(context_hash, mark, seq) != version):
            raise ReviewConflict("Отметка устарела. Загрузите данные заново.")
        if known_lot is not None and known_lot != mark["лот_id"]:
            raise ReviewConflict("Лот сделки изменился.")
        product_id, quantity = self._match(products, field, units, mark["лот_id"], mark["продаж"])
        if product_id != mark["товар_id"] or quantity != mark["количество"]:
            raise ReviewConflict("Привязка изменилась.")
        return mark

    def _verify_marketplace(self, platform, order_id, version):
        """Сверить оплату только по явному запросу. Отметка остаётся ручной."""
        reader = self.read_funpay if platform == "FunPay" else self.read_playerok
        if not callable(reader):
            raise RuntimeError("Чтение площадки не подключено")
        with self._lock:
            mark = self._checked_mark(platform, order_id, version)
        # Сетевое чтение не удерживает блокировку журнала.
        result = reader(order_id)
        if not isinstance(result, dict):
            raise RuntimeError("Некорректный ответ площадки")
        flag = result.get("оплата" if platform == "FunPay" else "подтверждено")
        if type(flag) is not bool:
            raise RuntimeError("Некорректный статус площадки")
        paid = flag
        sales = result.get("продаж") if platform == "FunPay" and paid else None
        if sales is not None and (type(sales) is not int or not 1 <= sales <= 10_000):
            raise RuntimeError("Некорректное число продаж площадки")
        if platform == "FunPay" and paid and sales is None:
            raise RuntimeError("Число продаж FunPay не подтверждено")
        with self._lock:
            try:
                self._checked_mark(platform, order_id, version)
            except ValueError as exc:
                raise ReviewConflict("Заказ или отметка изменились во время сверки.") from exc
        return {"оплата_подтверждена": paid, "лот_подтвержден": paid and platform == "Playerok",
                "продаж_площадки": sales, "число_совпало": sales == mark["продаж"] if sales is not None else None,
                "выдача_разрешена": False}

    def _report(self, platform, order_id, version):
        """Сопоставить ручную отметку с текущей оплатой и складом без выдачи."""
        with self._lock:
            mark = self._checked_mark(platform, order_id, version)
        marketplace = self._verify_marketplace(platform, order_id, version)
        stock = self.operate({"action": "preview", "площадка": platform,
                              "заказ_id": order_id, "версия": version})
        with self._lock:
            try:
                current = self._checked_mark(platform, order_id, version)
            except ValueError as exc:
                raise ReviewConflict("Заказ или отметка изменились во время проверки.") from exc
            if current != mark:
                raise ReviewConflict("Отметка изменилась во время проверки.")
        if not marketplace["оплата_подтверждена"]:
            status = "оплата_не_подтверждена"
        elif marketplace["число_совпало"] is False:
            status = "число_не_совпало"
        elif not stock["достаточно"]:
            status = "недостаточно_на_складе"
        else:
            status = "ручная_проверка"
        return marketplace | {
            "отметка": {key: mark[key] for key in ("лот_id", "продаж", "товар_id", "количество")},
            "склад": stock, "статус": status, "выдача_разрешена": False,
        }

    def operate(self, request):
        if not isinstance(request, dict) or request.get("action") not in ("status", "save", "preview", "marketplace", "report"):
            raise ValueError("Некорректное действие")
        action = request["action"]
        expected = {"action", "площадка", "заказ_id"}
        if action == "save":
            expected |= {"лот_id", "продаж", "версия", "подтверждение"}
        elif action in ("preview", "marketplace", "report"):
            expected.add("версия")
        if set(request) != expected:
            raise ValueError("Некорректные поля")
        platform, order_id = request["площадка"], request["заказ_id"]
        _identity(platform, order_id)
        if action == "save":
            _lot(platform, request["лот_id"])
            if (type(request["продаж"]) is not int or not 1 <= request["продаж"] <= 10_000
                    or request["подтверждение"] is not True
                    or not isinstance(request["версия"], str)
                    or not re.fullmatch(r"[0-9a-f]{64}", request["версия"], re.ASCII)):
                raise ValueError("Нужно явное подтверждение и корректное количество")
        if action in ("preview", "marketplace", "report") and (not isinstance(request["версия"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", request["версия"], re.ASCII)):
            raise ValueError("Требуется версия отметки")
        if action == "marketplace":
            return self._verify_marketplace(platform, order_id, request["версия"])
        if action == "report":
            return self._report(platform, order_id, request["версия"])
        with self._lock:
            _, products, known_lot, field, units, context_hash = self._context(platform, order_id)
            with self._connection(False) as db:
                mark, seq = self._mark(db, platform, order_id)
            version = self._version(context_hash, mark, seq)
            if action == "status":
                return {"версия": version, "отметка": _public_mark(mark)}
            if request["версия"] != version:
                raise ReviewConflict("Заказ, каталог или отметка изменились. Загрузите данные заново.")
            if action == "preview":
                if mark is None or mark.get("контекст") != context_hash:
                    raise ReviewConflict("Отметка устарела. Проверьте заказ и сохраните её заново.")
                if known_lot is not None and known_lot != mark["лот_id"]:
                    raise ReviewConflict("Лот сделки изменился.")
                product_id, quantity = self._match(products, field, units, mark["лот_id"], mark["продаж"])
                if product_id != mark["товар_id"] or quantity != mark["количество"]:
                    raise ReviewConflict("Привязка изменилась. Сохраните отметку заново.")
                if not callable(self.read_stock):
                    raise RuntimeError("Источник остатков не подключён")
                stock = self.read_stock(product_id)
                if type(stock) is not ОстаткиТовараЯдра or stock.товар_id != product_id:
                    raise RuntimeError("Остаток склада недоступен")
                return {"товар_id": product_id, "требуется": quantity, "доступно": stock.доступно,
                        "зарезервировано": stock.зарезервировано, "ручная_проверка": stock.ручная_проверка,
                        "достаточно": stock.доступно >= quantity}
            lot_id, sales = request["лот_id"], request["продаж"]
            if known_lot is not None and known_lot != lot_id:
                raise ValueError("Лот не совпадает с записью сделки")
            product_id, quantity = self._match(products, field, units, lot_id, sales)
            with self._connection(True) as db:
                try:
                    db.execute("BEGIN IMMEDIATE")
                    self._schema(db, create=True)
                    current, current_seq = self._mark(db, platform, order_id)
                    *_, current_hash = self._context(platform, order_id)
                    if self._version(current_hash, current, current_seq) != request["версия"]:
                        raise ReviewConflict("Заказ, каталог или отметка изменились. Загрузите данные заново.")
                    mark = {"площадка": platform, "заказ_id": order_id, "лот_id": lot_id,
                            "продаж": sales, "товар_id": product_id, "количество": quantity,
                            "создано_utc": datetime.now(timezone.utc).isoformat(), "контекст": context_hash}
                    cursor = db.execute("INSERT INTO marks(platform,order_id,document) VALUES(?,?,?)",
                                        (platform, order_id, json.dumps(mark, ensure_ascii=False, sort_keys=True)))
                    seq = cursor.lastrowid
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
            return {"версия": self._version(context_hash, mark, seq), "отметка": _public_mark(mark)}
