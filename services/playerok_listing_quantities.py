"""Ручные отметки количества лотов Playerok для локального расчёта."""
from datetime import datetime, timedelta, timezone
import re
import sqlite3
from threading import Lock

from listing_snapshots import ListingSnapshot
from services.funpay_reviewed_bindings import BindingConflict
from services.listing_storage import listing_storage_path

_FILE = "playerok-listing-quantities.sqlite3"
_PRODUCT = re.compile(r"[A-Za-z0-9._:-]{1,128}\Z", re.ASCII)
_ITEM = re.compile(r"[A-Za-z0-9_-]{1,128}\Z", re.ASCII)
_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{2,79}\Z", re.ASCII)
_TTL = timedelta(hours=24)
_SCHEMA = """CREATE TABLE IF NOT EXISTS attestations (
    id INTEGER PRIMARY KEY, product_id TEXT NOT NULL, item_id TEXT NOT NULL,
    quantity INTEGER NOT NULL, reference TEXT NOT NULL, action TEXT NOT NULL,
    created_at TEXT NOT NULL)"""
_INDEX = "CREATE INDEX IF NOT EXISTS listing_quantity_identity ON attestations(product_id,id)"


def _validate(product, item, quantity=None, reference=None):
    if type(product) is not str or not _PRODUCT.fullmatch(product):
        raise ValueError("Некорректный ID товара")
    if type(item) is not str or not _ITEM.fullmatch(item):
        raise ValueError("Некорректный ID лота Playerok")
    if quantity is not None and (type(quantity) is not int or not 0 <= quantity <= 100000):
        raise ValueError("Количество должно быть от 0 до 100 000")
    if reference is not None and (type(reference) is not str or not _REF.fullmatch(reference)):
        raise ValueError("Укажите номер проверки без секретов")


def resolve_listing_binding(products, product_id):
    """Проверить единственную активную привязку каталога перед ручной отметкой."""
    from product_model import Product

    if not isinstance(products, (list, tuple)) or any(not isinstance(p, Product) for p in products):
        raise ValueError("Каталог недоступен")
    matches = [p for p in products if p.product_id == product_id]
    if len(matches) != 1 or matches[0].catalog_active is not True:
        raise ValueError("Активный товар не подтверждён")
    item = matches[0].playerok_item_id
    _validate(product_id, item)
    if sum(p.playerok_item_id == item for p in products) != 1:
        raise ValueError("Привязка Playerok повторяется")
    return item


def validate_history(db):
    objects = set(db.execute("SELECT type,name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"))
    columns = tuple(row[1] for row in db.execute("PRAGMA table_info(attestations)"))
    if objects != {("table", "attestations"), ("index", "listing_quantity_identity")} or columns != (
        "id", "product_id", "item_id", "quantity", "reference", "action", "created_at",
    ):
        raise ValueError("Неизвестная схема отметок количества")
    rows = db.execute("SELECT * FROM attestations ORDER BY id").fetchall()
    if len(rows) > 10000:
        raise ValueError("История отметок переполнена")
    active = {}
    for identity, product, item, quantity, reference, action, created in rows:
        _validate(product, item, quantity, reference)
        if (type(identity) is not int or identity < 1 or quantity is None or reference is None
                or not isinstance(created, str) or len(created) > 40
                or datetime.fromisoformat(created).utcoffset() is None):
            raise ValueError("Некорректная отметка количества")
        value = (item, quantity, reference)
        if action == "attest" and product not in active:
            active[product] = value
        elif action == "revoke" and active.get(product) == value:
            del active[product]
        else:
            raise ValueError("Нарушена последовательность отметок")


class PlayerokListingQuantities:
    """Отметки оператора не подтверждают публикацию, оплату или право выдачи."""

    def __init__(self, project=None):
        self.project = project
        self.lock = Lock()
        self.memory = None
        if project is None:
            self.memory = sqlite3.connect(":memory:", check_same_thread=False)
            self.memory.execute(_SCHEMA)
            self.memory.execute(_INDEX)
            self.memory.commit()

    def _connect(self, write):
        if self.memory is not None:
            return self.memory, False
        try:
            path = listing_storage_path(self.project, _FILE, create=write)
        except FileNotFoundError:
            if not write:
                return None, False
            raise
        if not write and not path.exists():
            return None, False
        return sqlite3.connect(path.as_uri() + ("?mode=rwc" if write else "?mode=ro"),
                               uri=True, timeout=5), True

    @staticmethod
    def _status(db, product, item, now):
        revision = db.execute("SELECT COALESCE(MAX(id),0) FROM attestations").fetchone()[0] if db else 0
        row = db.execute("SELECT item_id,quantity,reference,action,created_at FROM attestations "
                         "WHERE product_id=? ORDER BY id DESC LIMIT 1", (product,)).fetchone() if db else None
        entry = None
        if row and row[3] == "attest":
            age = now - datetime.fromisoformat(row[4])
            entry = {"item_id": row[0], "quantity": row[1], "reference": row[2], "created_at": row[4],
                     "usable": row[0] == item and timedelta(0) <= age <= _TTL}
        return {"revision": revision, "entry": entry, "item_id": item}

    def status(self, product, item, *, now=None):
        _validate(product, item)
        now = now or datetime.now(timezone.utc)
        with self.lock:
            db, close = self._connect(False)
            try:
                if db:
                    validate_history(db)
                return self._status(db, product, item, now)
            finally:
                if close:
                    db.close()

    def register(self, products, *, offset=0, now=None):
        """Прочитать последние отметки и проверить привязки по текущему каталогу."""
        from collections import Counter
        from product_model import Product

        if type(offset) is not int or not 0 <= offset <= 10000:
            raise ValueError("Некорректная страница")
        if not isinstance(products, (list, tuple)) or any(not isinstance(p, Product) for p in products):
            raise ValueError("Каталог недоступен")
        product_counts = Counter(p.product_id for p in products)
        item_counts = Counter(p.playerok_item_id for p in products if p.playerok_item_id)
        bindings = {p.product_id: p.playerok_item_id for p in products
                    if p.catalog_active is True and p.playerok_item_id
                    and product_counts[p.product_id] == 1 and item_counts[p.playerok_item_id] == 1}
        now = now or datetime.now(timezone.utc)
        with self.lock:
            db, close = self._connect(False)
            try:
                if db is None:
                    return {"entries": [], "total": 0}
                db.execute("BEGIN")
                validate_history(db)
                latest = ("FROM attestations a JOIN "
                          "(SELECT product_id, MAX(id) AS id FROM attestations GROUP BY product_id) b "
                          "ON a.id=b.id")
                total = db.execute("SELECT COUNT(*) " + latest).fetchone()[0]
                rows = db.execute("SELECT a.product_id,a.item_id,a.quantity,a.reference,a.action,a.created_at "
                                  + latest + " ORDER BY a.id DESC LIMIT 100 OFFSET ?", (offset,)).fetchall()
                entries = []
                for product, item, quantity, reference, action, created in rows:
                    current_item = bindings.get(product)
                    bound = current_item == item
                    age = now - datetime.fromisoformat(created)
                    state = ("revoked" if action == "revoke" else "binding_changed" if not bound else
                             "current" if timedelta(0) <= age <= _TTL else "expired")
                    entries.append({"product_id": product, "item_id": item, "quantity": quantity,
                                    "reference": reference, "created_at": created, "state": state,
                                    "can_open": current_item is not None})
                return {"entries": entries, "total": total}
            finally:
                if db is not None and db.in_transaction:
                    db.rollback()
                if close:
                    db.close()

    def change(self, product, item, request):
        _validate(product, item)
        if not isinstance(request, dict) or request.get("confirm") is not True:
            raise ValueError("Требуется подтверждение оператора")
        action = request.get("action")
        fields = {"action", "product_id", "revision", "confirm"}
        if action == "attest":
            fields |= {"quantity", "reference"}
        elif action != "revoke":
            raise ValueError("Неизвестное действие")
        if set(request) != fields or type(request["revision"]) is not int or request["product_id"] != product:
            raise ValueError("Некорректные поля")
        quantity, reference = request.get("quantity"), request.get("reference")
        _validate(product, item, quantity, reference)
        if action == "attest" and (quantity is None or reference is None):
            raise ValueError("Заполните количество и номер проверки")
        now = datetime.now(timezone.utc)
        with self.lock:
            db, close = self._connect(True)
            try:
                db.execute(_SCHEMA)
                db.execute(_INDEX)
                db.commit()
                db.execute("BEGIN IMMEDIATE")
                validate_history(db)
                status = self._status(db, product, item, now)
                if status["revision"] != request["revision"]:
                    raise BindingConflict("История изменилась. Обновите отметку")
                if db.execute("SELECT COUNT(*) FROM attestations").fetchone()[0] >= 10000:
                    raise ValueError("История отметок заполнена")
                previous = status["entry"]
                if action == "attest" and previous:
                    raise BindingConflict("Сначала отзовите прежнюю отметку")
                if action == "revoke":
                    if not previous:
                        raise BindingConflict("Активная отметка отсутствует")
                    item, quantity, reference = (previous[k] for k in ("item_id", "quantity", "reference"))
                db.execute("INSERT INTO attestations(product_id,item_id,quantity,reference,action,created_at) "
                           "VALUES(?,?,?,?,?,?)", (product, item, quantity, reference, action, now.isoformat()))
                result = self._status(db, product, item, now)
                db.commit()
                return result
            except Exception:
                db.rollback()
                raise
            finally:
                if close:
                    db.close()

    def observations(self, bindings):
        """Прочитать свежие ручные отметки только для точных привязок."""
        if not isinstance(bindings, tuple) or len(bindings) > 100:
            raise ValueError("Некорректный список привязок")
        for product, item in bindings:
            _validate(product, item)
        now = datetime.now(timezone.utc)
        with self.lock:
            db, close = self._connect(False)
            try:
                if db is None:
                    return {}
                db.execute("BEGIN")
                validate_history(db)
                result = {}
                for product, item in bindings:
                    row = db.execute("SELECT item_id,quantity,action,created_at FROM attestations "
                                     "WHERE product_id=? ORDER BY id DESC LIMIT 1", (product,)).fetchone()
                    if not row or row[0] != item:
                        continue
                    captured = datetime.fromisoformat(row[3])
                    age = now - captured
                    if row[2] == "revoke":
                        result[("Playerok", item)] = ListingSnapshot("Playerok", captured, False, ())
                    elif timedelta(0) <= age <= _TTL:
                        result[("Playerok", item)] = ListingSnapshot(
                            "Playerok", captured, False, ({"id": item, "quantity": row[1]},),
                        )
                return result
            finally:
                if db is not None and db.in_transaction:
                    db.rollback()
                if close:
                    db.close()
