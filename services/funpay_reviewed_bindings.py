"""Ручные аттестации связи заказа FunPay с лотом. Источник проверки указывает оператор."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import re
import sqlite3
import threading

from services.funpay_verified_digital import СвязьЗаказаСЛотомFunPay
from services.listing_storage import listing_storage_path

_ORDER = re.compile(r"[A-Z0-9]{4,24}", re.ASCII)
_LOT = re.compile(r"[1-9][0-9]{0,31}", re.ASCII)
_REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{2,79}", re.ASCII)
_COLUMNS = ("id", "order_id", "seller_id", "lot_id", "quantity", "reference", "action", "created_at")
_SCHEMA = """CREATE TABLE IF NOT EXISTS attestations (
    id INTEGER PRIMARY KEY, order_id TEXT NOT NULL, seller_id INTEGER NOT NULL,
    lot_id TEXT NOT NULL, quantity INTEGER NOT NULL, reference TEXT NOT NULL,
    action TEXT NOT NULL, created_at TEXT NOT NULL)"""
_INDEX = "CREATE INDEX IF NOT EXISTS attestation_identity ON attestations(order_id,seller_id,id)"


class BindingConflict(ValueError):
    """История аттестаций изменилась."""


def validate_identity(order, seller, lot=None, quantity=None, reference=None):
    if (type(order) is not str or not _ORDER.fullmatch(order)
            or type(seller) is not int or not 1 <= seller <= 2**63 - 1):
        raise ValueError("Некорректный заказ или продавец")
    if lot is not None and (type(lot) is not str or not _LOT.fullmatch(lot)):
        raise ValueError("Некорректный лот")
    if quantity is not None and (type(quantity) is not int or not 1 <= quantity <= 10_000):
        raise ValueError("Некорректное количество")
    if reference is not None and (type(reference) is not str or not _REFERENCE.fullmatch(reference)):
        raise ValueError("Укажите ссылочный номер независимой проверки без секретов")


def validate_history(db):
    """Проверить структуру и последовательность событий перед восстановлением."""
    objects = set(db.execute("SELECT type,name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"))
    columns = tuple(row[1] for row in db.execute("PRAGMA table_info(attestations)"))
    if objects != {("table", "attestations"), ("index", "attestation_identity")} or columns != _COLUMNS:
        raise ValueError("Неизвестная схема аттестаций")
    rows = db.execute("SELECT * FROM attestations ORDER BY id").fetchall()
    if len(rows) > 10_000:
        raise ValueError("Слишком большая история аттестаций")
    active = {}
    for identity, order, seller, lot, quantity, reference, action, created in rows:
        validate_identity(order, seller, lot, quantity, reference)
        if (type(identity) is not int or identity < 1 or lot is None or quantity is None or reference is None
                or not isinstance(created, str) or len(created) > 40
                or datetime.fromisoformat(created).tzinfo is None):
            raise ValueError("Некорректная аттестация")
        key = (order, seller)
        value = (lot, quantity, reference)
        if action == "attest" and key not in active:
            active[key] = value
        elif action == "revoke" and active.get(key) == value:
            del active[key]
        else:
            raise ValueError("Нарушена последовательность аттестаций")


class FunPayReviewedBindings:
    def __init__(self, project=None):
        self.project = project
        self.lock = threading.Lock()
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
            path = listing_storage_path(self.project, "funpay-reviewed-bindings.sqlite3", create=write)
        except FileNotFoundError:
            if not write:
                return None, False
            raise
        if not write and not path.exists():
            return None, False
        return sqlite3.connect(path.as_uri() + ("?mode=rwc" if write else "?mode=ro"), uri=True, timeout=5), True

    @staticmethod
    def _latest(db, order, seller):
        return db.execute("SELECT lot_id,quantity,reference,action FROM attestations "
                          "WHERE order_id=? AND seller_id=? ORDER BY id DESC LIMIT 1", (order, seller)).fetchone()

    def lookup(self, order, seller):
        validate_identity(order, seller)
        with self.lock:
            db, close = self._connect(False)
            try:
                if db is None:
                    return None
                row = self._latest(db, order, seller)
                if row is None or row[3] != "attest":
                    return None
                lot, quantity, reference, _ = row
                validate_identity(order, seller, lot, quantity, reference)
                if lot is None or quantity is None or reference is None:
                    return None
                return СвязьЗаказаСЛотомFunPay(order, seller, lot, quantity)
            finally:
                if close:
                    db.close()

    def _status(self, db):
        if db is None:
            return {"revision": 0, "entries": []}
        revision = db.execute("SELECT COALESCE(MAX(id),0) FROM attestations").fetchone()[0]
        rows = db.execute("""SELECT order_id,seller_id,lot_id,quantity,reference,action,created_at
            FROM attestations a WHERE id=(SELECT MAX(id) FROM attestations b
            WHERE b.order_id=a.order_id AND b.seller_id=a.seller_id) ORDER BY id DESC LIMIT 100""").fetchall()
        keys = ("order_id", "seller_id", "lot_id", "quantity", "reference", "action", "created_at")
        return {"revision": revision, "entries": [dict(zip(keys, row)) for row in rows]}

    def status(self):
        with self.lock:
            db, close = self._connect(False)
            try:
                return self._status(db)
            finally:
                if close:
                    db.close()

    def change(self, request):
        if not isinstance(request, dict) or request.get("confirm") is not True:
            raise ValueError("Требуется явное подтверждение")
        action = request.get("action")
        fields = {"action", "order_id", "seller_id", "revision", "confirm"}
        if action == "attest":
            fields |= {"lot_id", "quantity", "reference"}
        elif action != "revoke":
            raise ValueError("Неизвестное действие")
        if set(request) != fields or type(request["revision"]) is not int:
            raise ValueError("Некорректные поля")
        order, seller = request["order_id"], request["seller_id"]
        validate_identity(order, seller, request.get("lot_id"), request.get("quantity"), request.get("reference"))
        if action == "attest" and any(request[key] is None for key in ("lot_id", "quantity", "reference")):
            raise ValueError("Заполните сведения проверки")
        with self.lock:
            db, close = self._connect(True)
            try:
                db.execute(_SCHEMA)
                db.execute(_INDEX)
                db.commit()
                db.execute("BEGIN IMMEDIATE")
                if self._status(db)["revision"] != request["revision"]:
                    raise BindingConflict("История изменилась. Обновите список")
                if db.execute("SELECT COUNT(*) FROM attestations").fetchone()[0] >= 10_000:
                    raise ValueError("История аттестаций заполнена")
                previous = self._latest(db, order, seller)
                if action == "attest":
                    if previous is not None and previous[3] == "attest":
                        raise BindingConflict("Сначала отзовите прежнюю аттестацию")
                    lot, quantity, reference = (request[key] for key in ("lot_id", "quantity", "reference"))
                else:
                    if previous is None or previous[3] != "attest":
                        raise BindingConflict("Активная аттестация отсутствует")
                    lot, quantity, reference = previous[:3]
                db.execute("INSERT INTO attestations(order_id,seller_id,lot_id,quantity,reference,action,created_at) "
                           "VALUES(?,?,?,?,?,?,?)", (order, seller, lot, quantity, reference, action,
                                                    datetime.now(timezone.utc).isoformat()))
                result = self._status(db)
                db.commit()
                return result
            except Exception:
                db.rollback()
                raise
            finally:
                if close:
                    db.close()
