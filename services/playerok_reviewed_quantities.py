"""История ручного подтверждения числа продаж Playerok."""
from __future__ import annotations

from datetime import datetime, timezone
import re
import sqlite3
from threading import Lock

from services.funpay_reviewed_bindings import BindingConflict
from services.listing_storage import listing_storage_path
from services.playerok_verified_digital import ПодтверждённоеКоличествоPlayerok

_ID = re.compile(r"[A-Za-z0-9._-]{1,128}\Z", re.ASCII)
_REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{2,79}\Z", re.ASCII)
_SCHEMA = """CREATE TABLE IF NOT EXISTS attestations (
    id INTEGER PRIMARY KEY, deal_id TEXT NOT NULL, item_id TEXT NOT NULL,
    quantity INTEGER NOT NULL, reference TEXT NOT NULL, action TEXT NOT NULL,
    created_at TEXT NOT NULL)"""
_INDEX = "CREATE INDEX IF NOT EXISTS attestation_identity ON attestations(deal_id,id)"


def _validate(deal, item=None, quantity=None, reference=None):
    if type(deal) is not str or not _ID.fullmatch(deal):
        raise ValueError("Некорректный ID сделки")
    if item is not None and (type(item) is not str or not _ID.fullmatch(item)):
        raise ValueError("Некорректный ID объявления")
    if quantity is not None and (type(quantity) is not int or not 1 <= quantity <= 10_000):
        raise ValueError("Некорректное число продаж")
    if reference is not None and (type(reference) is not str or not _REFERENCE.fullmatch(reference)):
        raise ValueError("Укажите номер независимой проверки без секретов")


def validate_history(db):
    """Проверить структуру и последовательность при восстановлении копии."""
    objects = set(db.execute("SELECT type,name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"))
    columns = tuple(row[1] for row in db.execute("PRAGMA table_info(attestations)"))
    if objects != {("table", "attestations"), ("index", "attestation_identity")} or columns != (
        "id", "deal_id", "item_id", "quantity", "reference", "action", "created_at",
    ):
        raise ValueError("Неизвестная схема подтверждений Playerok")
    rows = db.execute("SELECT * FROM attestations ORDER BY id").fetchall()
    if len(rows) > 10_000:
        raise ValueError("История подтверждений переполнена")
    active = {}
    for identity, deal, item, quantity, reference, action, created in rows:
        _validate(deal, item, quantity, reference)
        if (type(identity) is not int or identity < 1 or None in (item, quantity, reference)
                or not isinstance(created, str) or len(created) > 40
                or datetime.fromisoformat(created).tzinfo is None):
            raise ValueError("Некорректное подтверждение Playerok")
        value = (item, quantity, reference)
        if action == "attest" and deal not in active:
            active[deal] = value
        elif action == "revoke" and active.get(deal) == value:
            del active[deal]
        else:
            raise ValueError("Нарушена последовательность подтверждений Playerok")


class PlayerokReviewedQuantities:
    """Хранит подтверждения оператора. Самостоятельно оплату не подтверждает."""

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
            path = listing_storage_path(self.project, "playerok-reviewed-quantities.sqlite3", create=write)
        except FileNotFoundError:
            if not write:
                return None, False
            raise
        if not write and not path.exists():
            return None, False
        return sqlite3.connect(path.as_uri() + ("?mode=rwc" if write else "?mode=ro"), uri=True, timeout=5), True

    @staticmethod
    def _latest(db, deal):
        return db.execute("SELECT item_id,quantity,reference,action FROM attestations "
                          "WHERE deal_id=? ORDER BY id DESC LIMIT 1", (deal,)).fetchone()

    def lookup(self, deal, item):
        _validate(deal, item)
        with self.lock:
            db, close = self._connect(False)
            try:
                row = self._latest(db, deal) if db is not None else None
                if row is None or row[3] != "attest" or row[0] != item:
                    return None
                _validate(deal, *row[:3])
                return ПодтверждённоеКоличествоPlayerok(deal, item, row[1])
            finally:
                if close:
                    db.close()
    @staticmethod
    def _status(db):
        if db is None:
            return {"revision": 0, "entries": []}
        revision = db.execute("SELECT COALESCE(MAX(id),0) FROM attestations").fetchone()[0]
        rows = db.execute("""SELECT deal_id,item_id,quantity,reference,action,created_at FROM attestations a
            WHERE id=(SELECT MAX(id) FROM attestations b WHERE b.deal_id=a.deal_id)
            ORDER BY id DESC LIMIT 100""").fetchall()
        keys = ("deal_id", "item_id", "quantity", "reference", "action", "created_at")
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
            raise ValueError("Требуется подтверждение оператора")
        action = request.get("action")
        fields = {"action", "deal_id", "revision", "confirm"}
        if action == "attest":
            fields |= {"item_id", "quantity", "reference"}
        elif action != "revoke":
            raise ValueError("Неизвестное действие")
        if set(request) != fields or type(request["revision"]) is not int:
            raise ValueError("Некорректные поля")
        deal = request["deal_id"]
        item, quantity, reference = (request.get(k) for k in ("item_id", "quantity", "reference"))
        _validate(deal, item, quantity, reference)
        if action == "attest" and None in (item, quantity, reference):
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
                    raise ValueError("История подтверждений заполнена")
                previous = self._latest(db, deal)
                if action == "attest":
                    if previous is not None and previous[3] == "attest":
                        raise BindingConflict("Сначала отзовите прежнее подтверждение")
                else:
                    if previous is None or previous[3] != "attest":
                        raise BindingConflict("Активное подтверждение отсутствует")
                    item, quantity, reference = previous[:3]
                db.execute("INSERT INTO attestations(deal_id,item_id,quantity,reference,action,created_at) "
                           "VALUES(?,?,?,?,?,?)", (deal, item, quantity, reference, action,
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


def повторить_сверку_подтверждённой_сделки_playerok(data_root, подтверждения, store, deal, item):
    """Вернуть прежнюю проверку оплаты в очередь после подтверждения количества.

    Не выполняет сетевых запросов. Работник повторно проверит сделку через SDK.
    """
    from services.digital_order_review import _read_record
    from services.playerok_event_adapter import нормализовать_playerok_событие

    _validate(deal, item)
    if подтверждения.lookup(deal, item) is None:
        return False
    record = _read_record(data_root, "Playerok", deal)
    if (not record or record.get("item_id") != item or record.get("platform_status") != "paid"
            or record.get("mapping_conflict", False) is not False):
        return False
    event = нормализовать_playerok_событие({
        "deal_id": deal, "item_id": item, "sets": record.get("sets"),
        "event_type": "ITEM_PAID", "status": "paid",
    })
    return bool(event and store.повторить_сверку_оплаты_playerok(event))
