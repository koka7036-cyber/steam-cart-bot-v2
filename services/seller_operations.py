"""Контролируемое чтение площадок и локальная сверка. Транспорт выдачи не подключён."""
from __future__ import annotations

import asyncio
import logging
import os
from contextlib import closing
from pathlib import Path
import re
import sqlite3
import tempfile
import threading
import time

from services.seller_workspace import _plain

_STATUSES = {
    "PAID": "paid", "PENDING": "pending", "SENT": "sent",
    "CONFIRMED": "confirmed", "CONFIRMED_AUTOMATICALLY": "confirmed",
    "ROLLED_BACK": "rolled_back",
}
_LABELS = {
    "paid": "Оплачен", "pending": "Ожидает", "sent": "Отправлен",
    "confirmed": "Подтверждён", "rolled_back": "Возврат",
    "closed": "Закрыт", "refunded": "Возврат", "unknown": "Не подтверждён", "problem": "Спор",
}
_ID = re.compile(r"[A-Za-z0-9._-]{1,128}\Z", re.ASCII)


def _identity(value):
    return isinstance(value, str) and bool(_ID.fullmatch(value))


class ObservationStore:
    """Минимальные свидетельства чтения без сообщений, адресов и ключей."""

    def __init__(self, root):
        self.path = Path(root) / "var" / "seller-observations.sqlite3"

    def connect(self, *, write=False):
        _plain(self.path.parent)
        _plain(self.path)
        if not write:
            if not self.path.exists():
                return None
            return sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=5)
        db = sqlite3.connect(self.path, timeout=5)
        db.execute("CREATE TABLE IF NOT EXISTS observations (source TEXT NOT NULL, "
                   "order_id TEXT NOT NULL, item_id TEXT, status TEXT NOT NULL, "
                   "seen REAL NOT NULL, conflict INTEGER NOT NULL DEFAULT 0, "
                   "PRIMARY KEY(source, order_id))")
        db.execute("CREATE TABLE IF NOT EXISTS cursors (source TEXT PRIMARY KEY, cursor TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS official_accounts (account TEXT PRIMARY KEY, owner INTEGER NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS order_owners (source TEXT NOT NULL, order_id TEXT NOT NULL, "
                   "owner INTEGER NOT NULL, account TEXT NOT NULL, PRIMARY KEY(source,order_id))")
        db.execute("CREATE TABLE IF NOT EXISTS official_gaps (account TEXT PRIMARY KEY, owner INTEGER NOT NULL, "
                   "cursor TEXT NOT NULL, detected REAL NOT NULL, resolved REAL)")
        db.execute("CREATE TABLE IF NOT EXISTS playerok_accounts (account TEXT PRIMARY KEY, owner TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS playerok_owners (order_id TEXT PRIMARY KEY, "
                   "owner TEXT NOT NULL, account TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS playerok_holds (order_id TEXT PRIMARY KEY, "
                   "reason TEXT NOT NULL, seen REAL NOT NULL)")
        db.commit()
        return db

    def observe(self, source, order, item, status):
        if source not in ("FunPay", "Playerok") or not _identity(order) or status not in _LABELS:
            raise ValueError("Некорректное наблюдение")
        if item is not None and not _identity(item):
            raise ValueError("Некорректный лот")
        with closing(self.connect(write=True)) as db, db:
            old = db.execute("SELECT item_id,conflict FROM observations WHERE source=? AND order_id=?",
                             (source, order)).fetchone()
            conflict = bool(old and (old[1] or (old[0] and item and old[0] != item)))
            db.execute("INSERT INTO observations VALUES(?,?,?,?,?,?) ON CONFLICT(source,order_id) "
                       "DO UPDATE SET item_id=COALESCE(observations.item_id,excluded.item_id), "
                       "status=excluded.status, seen=excluded.seen, conflict=excluded.conflict",
                       (source, order, item, status, time.time(), int(conflict)))
            return not conflict

    def gap_pending(self, account=None):
        connection = self.connect()
        if connection is None:
            return [] if account is None else False
        with closing(connection) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='official_gaps'").fetchone():
                return [] if account is None else False
            if account is not None:
                return bool(db.execute("SELECT 1 FROM official_gaps WHERE account=? AND resolved IS NULL",
                                       (account,)).fetchone())
            return [{"account": a, "owner": o, "detected": d} for a, o, d in db.execute(
                "SELECT account,owner,detected FROM official_gaps WHERE resolved IS NULL ORDER BY detected")]

    def mark_official_gap(self, account, owner, cursor):
        from services.funpay_official_bridge import _ACCOUNT, _owner, _cursor
        if not isinstance(account, str) or not _ACCOUNT.fullmatch(account) or not _owner(owner):
            raise ValueError("Некорректный аккаунт FunPay.")
        _cursor(cursor)
        with closing(self.connect(write=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT owner FROM official_accounts WHERE account=?", (account,)).fetchone()
            saved = db.execute("SELECT cursor FROM cursors WHERE source=?", ("FunPayOfficial:" + account,)).fetchone()
            if row != (owner,) or saved != (cursor,):
                raise ValueError("Курсор или владелец FunPay изменился.")
            db.execute("INSERT INTO official_gaps VALUES(?,?,?,?,NULL) ON CONFLICT(account) DO UPDATE SET "
                       "owner=excluded.owner,cursor=excluded.cursor,detected=excluded.detected,resolved=NULL",
                       (account, owner, cursor, time.time()))

    def resolve_official_gap(self, account, owner, new_cursor):
        from services.funpay_official_bridge import _ACCOUNT, _owner, _cursor
        if not isinstance(account, str) or not _ACCOUNT.fullmatch(account) or not _owner(owner):
            raise ValueError("Некорректный аккаунт FunPay.")
        _cursor(new_cursor)
        with closing(self.connect(write=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            gap = db.execute("SELECT owner,cursor FROM official_gaps WHERE account=? AND resolved IS NULL",
                             (account,)).fetchone()
            bound = db.execute("SELECT owner FROM official_accounts WHERE account=?", (account,)).fetchone()
            saved = db.execute("SELECT cursor FROM cursors WHERE source=?", ("FunPayOfficial:" + account,)).fetchone()
            if not gap or gap[0] != owner or bound != (owner,) or saved != (gap[1],):
                raise ValueError("Нет подтверждённого истёкшего курсора этого владельца.")
            for key, value in (("FunPayOfficial:", new_cursor), ("FunPayRunner:", None), ("FunPayPending:", None)):
                db.execute("INSERT INTO cursors VALUES(?,?) ON CONFLICT(source) DO UPDATE SET cursor=excluded.cursor",
                           (key + account, value))
            db.execute("UPDATE official_gaps SET resolved=? WHERE account=?", (time.time(), account))

    def bind_official_account(self, account, owner):
        from services.funpay_official_bridge import _ACCOUNT, _owner
        if not isinstance(account, str) or not _ACCOUNT.fullmatch(account) or not _owner(owner):
            raise ValueError("Владелец FunPay не подтверждён.")
        with closing(self.connect(write=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT owner FROM official_accounts WHERE account=?", (account,)).fetchone()
            if row and row[0] != owner:
                raise ValueError("Владелец подключения FunPay изменился. Чтение остановлено.")
            db.execute("INSERT OR IGNORE INTO official_accounts VALUES(?,?)", (account, owner))

    def bind_official(self, order, owner, account):
        from services.funpay_official_bridge import _ACCOUNT, _UID, _owner
        if (not isinstance(order, str) or not _UID.fullmatch(order) or not _owner(owner)
                or not isinstance(account, str) or not _ACCOUNT.fullmatch(account)):
            raise ValueError("Некорректная принадлежность заказа FunPay.")
        with closing(self.connect(write=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT owner,account FROM order_owners WHERE source='FunPay' AND order_id=?",
                             (order,)).fetchone()
            if row and row != (owner, account):
                raise ValueError("Заказ FunPay связан с другим аккаунтом. Требуется проверка.")
            db.execute("INSERT OR IGNORE INTO order_owners VALUES('FunPay',?,?,?)", (order, owner, account))

    def official_owner(self, order):
        connection = self.connect()
        if connection is None:
            return None
        with closing(connection) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='order_owners'").fetchone():
                return None
            return db.execute("SELECT owner,account FROM order_owners WHERE source='FunPay' AND order_id=?",
                              (order,)).fetchone()

    def bind_playerok_account(self, account, owner):
        from services.funpay_official_bridge import _ACCOUNT
        if not isinstance(account, str) or not _ACCOUNT.fullmatch(account) or not _identity(owner):
            raise ValueError("Владелец Playerok не подтверждён.")
        with closing(self.connect(write=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT owner FROM playerok_accounts WHERE account=?", (account,)).fetchone()
            if row and row[0] != owner:
                raise ValueError("Владелец подключения Playerok изменился. Чтение остановлено.")
            db.execute("INSERT OR IGNORE INTO playerok_accounts VALUES(?,?)", (account, owner))

    def bind_playerok(self, order, owner, account):
        from services.funpay_official_bridge import _ACCOUNT
        if (not _identity(order) or not _identity(owner) or not isinstance(account, str)
                or not _ACCOUNT.fullmatch(account)):
            raise ValueError("Некорректная принадлежность заказа Playerok.")
        with closing(self.connect(write=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT owner,account FROM playerok_owners WHERE order_id=?", (order,)).fetchone()
            if row and row != (owner, account):
                raise ValueError("Заказ Playerok связан с другим аккаунтом. Требуется проверка.")
            db.execute("INSERT OR IGNORE INTO playerok_owners VALUES(?,?,?)", (order, owner, account))

    def playerok_owner(self, order):
        connection = self.connect()
        if connection is None:
            return None
        with closing(connection) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='playerok_owners'").fetchone():
                return None
            return db.execute("SELECT owner,account FROM playerok_owners WHERE order_id=?", (order,)).fetchone()

    def cursor(self, source, *value):
        connection = self.connect(write=bool(value))
        if connection is None:
            return None
        with closing(connection) as db:
            if value:
                with db:
                    db.execute("INSERT INTO cursors VALUES(?,?) ON CONFLICT(source) "
                               "DO UPDATE SET cursor=excluded.cursor", (source, value[0]))
                return value[0]
            row = db.execute("SELECT cursor FROM cursors WHERE source=?", (source,)).fetchone()
            return row[0] if row else None

    def rows(self):
        connection = self.connect()
        if connection is None:
            return []
        with closing(connection) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(
                "SELECT source,order_id,item_id,status,seen,conflict FROM observations "
                "ORDER BY seen DESC LIMIT 100")]

    def record(self, source, order):
        connection = self.connect()
        if connection is None:
            return None
        with closing(connection) as db:
            row = db.execute("SELECT item_id,status,conflict FROM observations WHERE source=? AND order_id=?",
                             (source, order)).fetchone()
            return row

    def playerok_holds(self):
        connection = self.connect()
        if connection is None:
            return {}
        with closing(connection) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='playerok_holds'").fetchone():
                return {}
            return dict(db.execute("SELECT order_id,reason FROM playerok_holds ORDER BY seen DESC LIMIT 10000"))

    def hold_playerok(self, order, reason):
        if not _identity(order) or reason not in ("lot_unverified", "time_unverified", "deal_changed"):
            raise ValueError("Некорректная причина ручной проверки.")
        with closing(self.connect(write=True)) as db, db:
            db.execute("INSERT INTO playerok_holds VALUES(?,?,?) ON CONFLICT(order_id) DO NOTHING",
                       (order, reason, time.time()))

    def release_playerok_hold(self, order):
        if not _identity(order):
            raise ValueError("Некорректный номер сделки.")
        with closing(self.connect(write=True)) as db, db:
            return db.execute("DELETE FROM playerok_holds WHERE order_id=?", (order,)).rowcount == 1

    def playerok_ledger(self):
        connection = self.connect()
        if connection is None:
            return {"orders": {}}
        with closing(connection) as db:
            rows = db.execute("SELECT order_id,item_id,status,conflict FROM observations WHERE source='Playerok'")
            return {"orders": {order: {
                "deal_id": order, "item_id": item, "platform_status": status,
                "fulfillment_status": "rolled_back" if status == "rolled_back" else "needs_review",
                "sets": None, "mapping_conflict": bool(conflict),
            } for order, item, status, conflict in rows}}


class SellerOperations:
    """Запуск только по подтверждению. После остановки приложения не возобновляется сам."""

    def __init__(self, workspace, *, interval=120):
        self.workspace = workspace
        self.root = workspace.root
        self.observations = ObservationStore(self.root)
        self.interval = interval
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._playerok_task = None
        self._states = {}
        self._retry = {}
        self._gap_retry = {}
        self._failures = {}
        self._supplier_lock = threading.Lock()
        from services.seller_supplier_catalogs import SupplierCatalogStore, SOURCES
        self.supplier_catalogs = SupplierCatalogStore(self.root)
        self._supplier_results = {name: result for name in SOURCES
                                  if (result := self.supplier_catalogs.load(name)) is not None}
        self._process_local = False
        self._supplier_retry = {}

    def supplier_results(self):
        # Другой экземпляр панели мог обновить или пометить снимок неудачным.
        from services.seller_supplier_catalogs import SOURCES
        return {name: result for name in SOURCES
                if (result := self.supplier_catalogs.load(name)) is not None}

    def status(self):
        from services.sqlite_trading_store import SQLiteТорговоеХранилище
        from services.sqlite_trading_read_model import прочитать_события_на_проверке
        with SQLiteТорговоеХранилище(self.root / "trading_core.sqlite3", только_чтение=True,
                                     без_миграций=True) as store:
            queues = {source: store.сводка_очереди(source) for source in ("FunPay", "Playerok")}
        with self._lock:
            running = self._thread is not None and self._thread.is_alive()
            states = dict(self._states)
        rows = self.observations.rows()
        for row in rows:
            row["status_label"] = _LABELS.get(row["status"], "Не подтверждён")
        reviews = {}
        for source in ("FunPay", "Playerok"):
            page = прочитать_события_на_проверке(self.root / "trading_core.sqlite3", source)
            reviews[source] = page["события"] if page else []
        suppliers = {}
        saved_results = self.supplier_results()
        for source in ("gengine", "littlefox"):
            try:
                configured = not self.workspace.isolated and bool(self.workspace.secret(source))
            except (OSError, ValueError, RuntimeError, AttributeError):
                configured = False
            suppliers[source] = {"configured": configured, "result": saved_results.get(source, self._supplier_results.get(source))}
        return {"running": running, "stopping": running and self._stop.is_set(),
                "states": states, "queues": queues, "orders": rows, "reviews": reviews, "suppliers": suppliers,
                "external_writes": False, "local_processing": running and self._process_local,
                "official_gaps": self.observations.gap_pending(),
                "playerok_holds": self.observations.playerok_holds()}

    def check_supplier(self, source, currency, confirm, *, cancelled=None):
        if cancelled is not None and not callable(cancelled):
            raise ValueError("Некорректный признак остановки.")
        if cancelled and cancelled():
            raise ValueError("Чтение каталога остановлено.")
        if self.workspace.isolated or confirm is not True or source not in ("gengine", "littlefox"):
            raise ValueError("Подтвердите чтение каталога поставщика в рабочем профиле.")
        self.workspace.require_plugin(source)
        if not self._supplier_lock.acquire(blocking=False):
            raise ValueError("Каталог уже проверяется.")
        try:
            if time.monotonic() < self._supplier_retry.get(source, 0):
                raise ValueError("Повторите проверку позже с учётом лимита запросов.")
            from services.supplier_readonly import read_supplier, SupplierReadError
            try:
                result = read_supplier(source, self.workspace.secret(source), currency, cancelled=cancelled)
                if cancelled and cancelled():
                    raise ValueError("Чтение каталога остановлено.")
                self._supplier_results[source] = self.supplier_catalogs.replace(source, result)
            except ValueError as exc:
                if cancelled and cancelled():
                    raise ValueError("Чтение каталога остановлено.") from None
                self.supplier_catalogs.mark_failed(source)
                old = self.supplier_catalogs.load(source)
                if old is not None:
                    self._supplier_results[source] = old
                delay = exc.retry_after if isinstance(exc, SupplierReadError) else 0
                self._supplier_retry[source] = time.monotonic() + (delay or 60)
                raise ValueError(str(exc)) from None
            return self.status()
        finally:
            self._supplier_lock.release()

    def attest(self, data):
        if self.workspace.isolated or not isinstance(data, dict) or data.get("confirm") is not True:
            raise ValueError("Требуется подтверждение независимой проверки.")
        source, order = data.get("source"), data.get("order")
        if source not in ("FunPay", "Playerok") or not _identity(order):
            raise ValueError("Проверьте заказ.")
        record = self.observations.record(source, order)
        if not record or record[1] != "paid" or record[2]:
            raise ValueError("Оплаченный заказ без конфликта не найден.")
        from services.funpay_reviewed_bindings import FunPayReviewedBindings
        from services.playerok_reviewed_quantities import PlayerokReviewedQuantities
        if source == "FunPay":
            store = FunPayReviewedBindings(self.root)
            store.change({"action": "attest", "order_id": order, "seller_id": data.get("seller"),
                          "lot_id": data.get("item"), "quantity": data.get("quantity"),
                          "reference": data.get("reference"), "confirm": True,
                          "revision": store.status()["revision"]})
        else:
            store = PlayerokReviewedQuantities(self.root)
            store.change({"action": "attest", "deal_id": order, "item_id": record[0],
                          "quantity": data.get("quantity"), "reference": data.get("reference"),
                          "confirm": True, "revision": store.status()["revision"]})
        return self.status()

    def retry_playerok_hold(self, order, confirmed):
        if confirmed is not True:
            raise ValueError("Подтвердите повторную проверку сделки.")
        if not self.observations.release_playerok_hold(order):
            raise ValueError("Сделка не найдена в списке ручной проверки.")
        return self.status()

    def retry_review(self, source, receipt, confirm):
        if confirm is not True or source not in ("FunPay", "Playerok") or type(receipt) is not int:
            raise ValueError("Подтвердите повторную сверку.")
        from services.sqlite_trading_store import SQLiteТорговоеХранилище
        with SQLiteТорговоеХранилище(self.root / "trading_core.sqlite3", без_миграций=True) as store:
            if not store.повторить_локальную_сверку_оплаты(source, receipt):
                raise ValueError("Повтор этой записи недоступен. Проверьте состояние заказа.")
        return self.status()

    def start(self, confirmed, *, process_local=False):
        if type(process_local) is not bool:
            raise ValueError("Подтверждение локальной обработки должно быть логическим.")
        if confirmed is not True or self.workspace.isolated:
            raise ValueError("Рабочее чтение требует подтверждения и недоступно в тестовом профиле.")
        if (not any(self.workspace.secret(s) for s in ("funpay_official", "playerok"))
                and not any(a["polling"] for a in self.workspace.accounts().list())):
            raise ValueError("Сначала подключите FunPay или Playerok.")
        from runtime.process_guards import acquire_store_data_lock
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise ValueError("Сверка уже запущена или останавливается.")
            guard = acquire_store_data_lock(self.root)
            if guard is None:
                raise ValueError("Профиль занят другим процессом. Остановите его перед сверкой.")
            if process_local:
                try:
                    # Только под эксклюзивной блокировкой профиля. Никаких внешних вызовов.
                    from services.sqlite_trading_store import SQLiteТорговоеХранилище
                    from services.trading_recovery import МенеджерВосстановленияТорговогоЯдра
                    with SQLiteТорговоеХранилище(self.root / "trading_core.sqlite3", без_миграций=True) as store:
                        МенеджерВосстановленияТорговогоЯдра(
                            store, пространства=("FunPay", "Playerok")
                        ).восстановить_перед_запуском(старый_процесс_остановлен=True)
                except BaseException:
                    guard.close()
                    raise
            self._process_local = process_local
            self._stop.clear()
            self._states = {}
            self._retry = {}
            self._failures = {}
            self._thread = threading.Thread(target=self._run, args=(guard,), daemon=True,
                                            name="seller-read-reconciliation")
            try:
                self._thread.start()
            except BaseException:
                guard.close()
                raise

    def stop(self, timeout=3):
        with self._lock:
            already_stopping = self._stop.is_set()
            self._stop.set()
            thread = self._thread
            if not already_stopping and self._playerok_task is not None:
                loop, task = self._playerok_task
                try:
                    loop.call_soon_threadsafe(task.cancel)
                except RuntimeError:
                    # Цикл уже закрыт.
                    pass
        if thread and thread is not threading.current_thread():
            thread.join(timeout)
        return thread is None or not thread.is_alive()

    def _poll_playerok_sync(self, key, account="primary", expected_owner=None):
        try:
            return asyncio.run(self._poll_playerok(key, account, expected_owner))
        except asyncio.CancelledError:
            if not self._stop.is_set():
                raise
            return None

    def sandbox_queue(self, action):
        """Проверить долговечную очередь на отдельном синтетическом профиле."""
        if not self.workspace.isolated or action not in ("seed", "process", "deliver"):
            raise ValueError("Действие доступно только в тестовом профиле.")
        from product_catalog import load_catalog, save_catalog
        from product_model import Product
        from services.delivery_plan import СпособВыдачи
        from services.sqlite_trading_store import SQLiteТорговоеХранилище
        from services.funpay_inbox_consumer import FunPayInboxConsumer, событие_оплаты_funpay
        from services.funpay_order_reader import проверить_цифровой_ответ_funpay
        from services.funpay_verified_digital import РезультатПроверкиFunPay
        marker = self.root / "var" / "sandbox-queue-fixture.txt"
        _plain(marker)
        path = self.root / "products.json"
        _plain(path)
        identity = "SANDBOX01"
        product = Product("sandbox-queue-product", "Тест", "Тестовый ключ", "fake", "bundle",
                          1, 1, "RUB", 2, СпособВыдачи.KEY.value, "low",
                          funpay_lot_id="900004", funpay_units_per_item=1, catalog_active=True)
        with SQLiteТорговоеХранилище(self.root / "trading_core.sqlite3", без_миграций=True) as store:
            if action == "seed":
                if marker.exists():
                    if marker.read_text(encoding="utf-8") != "sandbox-queue-v1":
                        raise ValueError("Тестовая отметка повреждена.")
                else:
                    if path.exists() or any(store.сводка_очереди("FunPay").values()):
                        raise ValueError("Для проверки откройте новый пустой тестовый профиль.")
                    with marker.open("x", encoding="utf-8") as out:
                        out.write("sandbox-queue-v1")
                    save_catalog(path, (product,))
                    store.добавить_единицы(product.product_id, ["synthetic-queue-1", "synthetic-queue-2"])
                store.принять_событие(событие_оплаты_funpay(identity))
            elif action == "process":
                if not marker.is_file() or marker.read_text(encoding="utf-8") != "sandbox-queue-v1":
                    raise ValueError("Сначала поставьте тестовый заказ.")
                def verify(order):
                    if order != identity:
                        return РезультатПроверкиFunPay(None, "order_invalid")
                    payload = {"status": "SUCCESS", "data": {identity: {
                        "order_uid": identity, "status": "paid", "seller": {"user_id": 42},
                        "type_data": {"offer_id": 900004, "amount": 1},
                    }}}
                    return проверить_цифровой_ответ_funpay(payload, identity, 42, использовать_поле_лота=True)
                FunPayInboxConsumer(store, проверить_покупку=verify,
                                    загрузить_каталог=lambda: load_catalog(path)).обработать(limit=1)
            else:
                if not marker.is_file() or marker.read_text(encoding="utf-8") != "sandbox-queue-v1":
                    raise ValueError("Сначала поставьте и обработайте тестовый заказ.")
                from services.checked_delivery import ШлюзПровереннойВыдачи, ключ_проверенной_выдачи
                from services.delivery_plan import СпособВыдачи
                from services.local_shop_sandbox import ЛокальнаяВыдача
                from services.trading_core import СостояниеВыдачи, СостояниеЗаказа
                from dataclasses import replace
                import json
                order = store.получить_заказ("FunPay", identity)
                reserve = store.получить_резерв_заказа("FunPay", identity)
                if (order is None or reserve is None or order.товар_id != product.product_id
                        or reserve.товар_id != product.product_id or len(reserve.единицы) != 1
                        or not set(reserve.единицы).issubset({"synthetic-queue-1", "synthetic-queue-2"})):
                    raise ValueError("Точный синтетический резерв не найден.")
                snapshot = store.получить_снимок_заказа("FunPay", identity)
                if snapshot is None or snapshot.заказ.состояние not in {
                    СостояниеЗаказа.ОПЛАЧЕН, СостояниеЗаказа.РЕЗЕРВ_СОЗДАН,
                    СостояниеЗаказа.ВЫДАЁТСЯ, СостояниеЗаказа.ВЫДАН,
                }:
                    raise ValueError("Снимок тестового заказа требует проверки.")
                finance_path = self.root / "financial_records.json"
                _plain(finance_path)
                record = [{"confirmed": True, "platform": "FunPay", "order_id": identity,
                           "product": "Тестовый ключ", "revenue": "2", "cost": "1",
                           "commission": "0", "currency": "RUB", "refunds": "0", "expenses": "0"}]
                if finance_path.exists() and (finance_path.stat().st_size > 8192
                        or json.loads(finance_path.read_text(encoding="utf-8")) != record):
                    raise ValueError("Тестовый финансовый журнал уже содержит другие записи. Он не изменён.")
                # Тот же допуск по каталогу, резерву и ревизии, что использует ядро.
                # Повтор читает сохранённый результат и не вызывает адаптер заново.
                previous = store.получить_выдачу_заказа("FunPay", identity)
                if previous is not None:
                    if (previous.заказ_id != f"FunPay:{identity}"
                            or previous.резерв_id != reserve.идентификатор
                            or previous.ключ_идемпотентности != ключ_проверенной_выдачи(order)):
                        raise ValueError("Сохранённая попытка не совпадает с тестовым резервом.")
                    result = previous
                else:
                    gateway = ШлюзПровереннойВыдачи(
                        store, lambda identity: next((p for p in load_catalog(path) if p.product_id == identity), None),
                        адаптеры={СпособВыдачи.KEY: ЛокальнаяВыдача().выполнить},
                        разрешить_исполнение=True,
                    )
                    result, _ = gateway.выполнить(gateway.составить("FunPay", identity))
                if result.состояние is not СостояниеВыдачи.ВЫПОЛНЕНА:
                    raise ValueError("Результат тестовой выдачи требует проверки.")
                for state in (СостояниеЗаказа.РЕЗЕРВ_СОЗДАН, СостояниеЗаказа.ВЫДАЁТСЯ, СостояниеЗаказа.ВЫДАН):
                    if snapshot.заказ.состояние is СостояниеЗаказа.ВЫДАН:
                        break
                    if state is СостояниеЗаказа.РЕЗЕРВ_СОЗДАН and snapshot.заказ.состояние is СостояниеЗаказа.ВЫДАЁТСЯ:
                        continue
                    if snapshot.заказ.состояние is state:
                        continue
                    if not store.сохранить_снимок_заказа(replace(snapshot.заказ, состояние=state),
                                                         ожидаемая_ревизия=snapshot.ревизия):
                        raise ValueError("Снимок заказа изменился. Повторите проверку.")
                    snapshot = store.получить_снимок_заказа("FunPay", identity)
                if snapshot is None or snapshot.заказ.состояние is not СостояниеЗаказа.ВЫДАН:
                    raise ValueError("Завершение тестового заказа требует проверки.")
                if not finance_path.exists():
                    # Незавершённая запись не должна появиться под именем журнала.
                    fd, temporary = tempfile.mkstemp(prefix=".sandbox-finance-", suffix=".tmp", dir=self.root)
                    try:
                        with os.fdopen(fd, "w", encoding="utf-8") as out:
                            json.dump(record, out, ensure_ascii=False, indent=2)
                            out.flush()
                            os.fsync(out.fileno())
                        # Windows rename не заменяет существующий файл. На POSIX
                        # hard link даёт атомарное создание с тем же запретом.
                        if os.name == "nt":
                            os.rename(temporary, finance_path)
                        else:
                            os.link(temporary, finance_path)
                    finally:
                        Path(temporary).unlink(missing_ok=True)
            reserve = store.получить_резерв_заказа("FunPay", identity)
            return {"queue": store.сводка_очереди("FunPay"), "reserved": reserve is not None,
                    "delivered": action == "deliver", "financial": action == "deliver"}

    def _state(self, source, message):
        with self._lock:
            self._states[source] = message

    def _run(self, guard):
        try:
            while not self._stop.is_set():
                for source in ("FunPayOfficial", "Playerok"):
                    if self._stop.is_set():
                        break
                    if time.monotonic() < self._retry.get(source, 0):
                        continue
                    try:
                        self.workspace.require_plugin("funpay" if source == "FunPayOfficial" else "playerok")
                        key = self.workspace.secret("funpay_official" if source == "FunPayOfficial" else "playerok")
                        if not key:
                            self._state(source, "Не подключено")
                            continue
                        if source == "FunPayOfficial":
                            self._poll_official(key, "primary")
                            if self._stop.is_set():
                                break
                            if self._process_local:
                                self._reconcile("FunPayOfficial", key)
                        else:
                            self._poll_playerok_sync(key)
                            if self._stop.is_set():
                                break
                            if self._process_local:
                                self._reconcile(source, key)
                        self._failures[source] = 0
                        self._state(source, "Чтение подтверждено · " + time.strftime("%H:%M:%S"))
                    except Exception as exc:
                        from services.playerok_key_client import PlayerokAccessError
                        from funpay_official_api import FunPayReadError
                        n = self._failures.get(source, 0) + 1
                        self._failures[source] = n
                        delay = min(3600, self.interval * (2 ** min(n - 1, 5)))
                        if isinstance(exc, (PlayerokAccessError, FunPayReadError)):
                            delay = max(delay, exc.retry_after or 0)
                            message = str(exc)
                        elif isinstance(exc, ValueError) and str(exc).startswith("Курсор FunPay"):
                            message = str(exc)
                        else:
                            message = "Чтение или сверка не подтверждены. Проверьте доступ, сеть и настройки."
                        self._retry[source] = time.monotonic() + delay
                        self._state(source, message + f" Повтор через {int(delay)} сек.")
                if not self._stop.is_set():
                    for account in self.workspace.accounts().list():
                        if self._stop.is_set():
                            break
                        identity = account["id"]
                        if (not account["polling"] or account.get("platform") not in ("FunPayOfficial", "Playerok")
                                or time.monotonic() < self._retry.get(identity, 0)):
                            continue
                        try:
                            self.workspace.require_plugin("funpay" if account["platform"] == "FunPayOfficial" else "playerok")
                            from services.windows_connection_secrets import read_marketplace_secret
                            key = read_marketplace_secret(identity)
                            if not key or not account.get("owner"):
                                raise ValueError("Подтверждённое подключение отсутствует.")
                            if account["platform"] == "FunPayOfficial":
                                owner = self._poll_official(key, identity, expected_owner=account["owner"])
                                if self._stop.is_set():
                                    break
                                if self._process_local:
                                    self._reconcile("FunPayOfficial", key)
                            else:
                                owner = self._poll_playerok_sync(key, identity, expected_owner=account["owner"])
                                if self._stop.is_set():
                                    break
                                if self._process_local:
                                    self._reconcile("Playerok", key)
                            self.workspace.accounts().record_poll(identity, owner, True)
                            self._failures[identity] = 0
                            self._state(identity, "Чтение подтверждено · " + time.strftime("%H:%M:%S"))
                        except Exception as exc:
                            from services.playerok_key_client import PlayerokAccessError
                            from funpay_official_api import FunPayReadError
                            n = self._failures.get(identity, 0) + 1
                            self._failures[identity] = n
                            delay = min(3600, self.interval * (2 ** min(n - 1, 5)))
                            if isinstance(exc, (PlayerokAccessError, FunPayReadError)):
                                delay = max(delay, exc.retry_after or 0)
                                message = str(exc)
                            elif isinstance(exc, ValueError) and str(exc).startswith("Курсор FunPay"):
                                message = str(exc)
                            else:
                                message = "Чтение не подтверждено. Проверьте подключение и сеть."
                            self._retry[identity] = time.monotonic() + delay
                            self._state(identity, message + f" Повтор через {int(delay)} сек.")
                            try:
                                self.workspace.accounts().record_poll(identity, account.get("owner"), False)
                            except Exception:
                                logging.getLogger(__name__).warning("Не удалось сохранить состояние аккаунта")
                self._stop.wait(self.interval)
        finally:
            guard.close()

    def acknowledge_funpay_gap(self, account, reviewed, confirmed):
        """Сбросить только курсор после ручной проверки пропусков и проверки владельца."""
        from services.funpay_official_bridge import _ACCOUNT, _cursor
        if (self.workspace.isolated or reviewed is not True or confirmed is not True
                or not isinstance(account, str) or not _ACCOUNT.fullmatch(account)):
            raise ValueError("Подтвердите ручную проверку пропущенных заказов.")
        with self._lock:
            remaining = self._gap_retry.get(account, 0) - time.monotonic()
            if remaining > 0:
                raise ValueError(f"Повторите проверку FunPay через {int(remaining) + 1} сек.")
            if self._thread is not None and self._thread.is_alive():
                raise ValueError("Сначала остановите сверку.")
            from runtime.process_guards import acquire_store_data_lock
            guard = acquire_store_data_lock(self.root)
            if guard is None:
                raise ValueError("Профиль занят. Сначала остановите сверку.")
            try:
                if not self.observations.gap_pending(account):
                    raise ValueError("Истёкший курсор для этого аккаунта не найден.")
                if account == "primary":
                    key = self.workspace.secret("funpay_official")
                else:
                    from services.windows_connection_secrets import read_marketplace_secret
                    key = read_marketplace_secret(account)
                if not key:
                    raise ValueError("Ключ официального подключения FunPay отсутствует.")
                from funpay_official_api import FunPayOfficialClient, FunPayReadError
                client = FunPayOfficialClient(key)
                try:
                    profile = client.account()
                    owner = profile.get("user_id")
                    if (type(owner) is not int or profile.get("banned") is True
                            or profile.get("is_seller") is not True):
                        raise ValueError("Владелец FunPay не подтверждён.")
                    page = client.events(after=None)
                    if (not isinstance(page, dict) or page.get("events") != []
                            or page.get("has_more") is not False or type(page.get("cursor_expired")) is not bool):
                        raise ValueError("Начальная страница FunPay не подтверждена.")
                    self.observations.resolve_official_gap(account, owner, _cursor(page.get("next_cursor")))
                except FunPayReadError as exc:
                    if exc.retry_after:
                        self._gap_retry[account] = time.monotonic() + exc.retry_after
                    raise ValueError(str(exc)) from None
                finally:
                    client.close()
            finally:
                guard.close()
        return self.status()

    def _poll_official(self, key, account, expected_owner=None):
        from funpay_official_api import FunPayOfficialClient
        from services.funpay_official_bridge import OfficialFunPayInbox
        from services.sqlite_trading_store import SQLiteТорговоеХранилище
        client = FunPayOfficialClient(key, cancelled=self._stop.is_set)
        try:
            profile = client.account()
            owner = profile.get("user_id")
            if (type(owner) is not int or owner <= 0 or profile.get("banned") is True
                    or profile.get("is_seller") is not True
                    or (expected_owner is not None and str(owner) != expected_owner)):
                raise ValueError("Аккаунт продавца FunPay не подтверждён.")
            with SQLiteТорговоеХранилище(self.root / "trading_core.sqlite3", без_миграций=True) as store:
                accept = lambda source, order, item, status, event: self._accept_observation(
                    store, source, order, item, status, event)
                OfficialFunPayInbox(self.observations, accept, wait=self._stop.wait,
                                    cancelled=self._stop.is_set).poll(client, account, owner)
            return str(owner)
        finally:
            client.close()

    def _verify_official(self, order, *, refund=False):
        from funpay_official_api import FunPayOfficialClient
        from services.funpay_official_bridge import read_verified
        from services.funpay_verified_digital import РезультатПроверкиFunPay
        from services.funpay_verified_refund import РезультатПроверкиВозвратаFunPay
        binding = self.observations.official_owner(order)
        result = РезультатПроверкиВозвратаFunPay if refund else РезультатПроверкиFunPay
        observed = self.observations.record("FunPay", order)
        if binding is None:
            return result(None, "order_invalid")
        if observed is None:
            raise TimeoutError("Наблюдение заказа FunPay ещё не сохранено.")
        if observed[2]:
            return result(None, "link_mismatch")
        if not observed[0]:
            return result(None, "link_missing")
        owner, account = binding
        if account == "primary":
            key = self.workspace.secret("funpay_official")
        else:
            from services.windows_connection_secrets import read_marketplace_secret
            key = read_marketplace_secret(account)
        if not key:
            raise ValueError("Ключ официального подключения FunPay отсутствует.")
        client = FunPayOfficialClient(key, cancelled=self._stop.is_set)
        try:
            checked = read_verified(client, order, owner, refund=refund)
            proof = checked.возврат if refund else checked.покупка
            if proof is not None and proof.лот_id != observed[0]:
                return result(None, "link_mismatch")
            return checked
        finally:
            client.close()

    def _poll_funpay(self, key):
        from services.funpay_sales_history import поставщик_истории_продаж_funpay
        from services.funpay_inbox_consumer import событие_оплаты_funpay, событие_возврата_funpay
        from services.sqlite_trading_store import SQLiteТорговоеХранилище
        read = поставщик_истории_продаж_funpay(self.root, workspace_key=key)
        cursor = self.observations.cursor("FunPay")
        pages = [read()]
        if cursor and not self._stop.is_set():
            pages.append(read(cursor))
        with SQLiteТорговоеХранилище(self.root / "trading_core.sqlite3", без_миграций=True) as store:
            for page in pages:
                for row in page["заказы"]:
                    order, status = row["заказ_id"], row["статус"]
                    event = (событие_оплаты_funpay(order) if status == "paid" else
                             событие_возврата_funpay(order) if status == "refunded" else None)
                    self._accept_observation(store, "FunPay", order, None, status, event)
        self.observations.cursor("FunPay", pages[-1]["следующий_курсор"])

    def _accept_observation(self, store, source, order, item, status, event):
        # Очередь и наблюдения хранятся в разных базах. Сначала принимаем событие.
        # Повтор после сбоя безопасен благодаря идемпотентности торгового хранилища.
        previous = self.observations.record(source, order)
        if previous and (previous[2] or (previous[0] and item and previous[0] != item)):
            self.observations.observe(source, order, item, status)
            return
        if event:
            store.принять_событие(event)
        self.observations.observe(source, order, item, status)

    async def _poll_playerok(self, key, account="primary", expected_owner=None):
        from services.playerok_key_client import PlayerokKeyClient
        from services.playerok_order_scan import scan_playerok_sales
        from services.playerok_event_adapter import нормализовать_playerok_событие
        from services.sqlite_trading_store import SQLiteТорговоеХранилище
        from datetime import datetime
        with self._lock:
            if self._stop.is_set():
                raise asyncio.CancelledError()
            self._playerok_task = (asyncio.get_running_loop(), asyncio.current_task())
        client = None
        try:
            client = PlayerokKeyClient(key)
            me = await client.get_me()
            owner = me.id
            if expected_owner is not None and owner != expected_owner:
                raise ValueError("Владелец подключения Playerok изменился.")
            self.observations.bind_playerok_account(account, owner)
            baseline_key = "PlayerokBaseline:" + account
            baseline = self.observations.cursor(baseline_key)
            # Полный снимок проверяется до изменения локальных наблюдений.
            first_poll = baseline is None
            if first_poll:
                baseline = str(time.time())
            summaries = await scan_playerok_sales(client, cancelled=self._stop.is_set)
            if first_poll:
                # После полного сетевого снимка фиксируем порог до локальных записей.
                # Если запись прервётся, следующий опрос сохранит тот же порог.
                self.observations.cursor(baseline_key, baseline)
            holds = self.observations.playerok_holds()
            with SQLiteТорговоеХранилище(self.root / "trading_core.sqlite3", без_миграций=True) as store:
                for summary in summaries:
                    if self._stop.is_set():
                        raise ValueError("Чтение Playerok остановлено.")
                    order = summary.id
                    if order in holds:
                        continue
                    status = _STATUSES.get(summary.status.name, "unknown")
                    if summary.has_problem:
                        status = "problem"
                    previous = self.observations.record("Playerok", order)
                    try:
                        dt = datetime.fromisoformat(summary.created_at.replace("Z", "+00:00"))
                        is_new = dt.tzinfo is not None and dt.timestamp() > float(baseline)
                    except (AttributeError, TypeError, ValueError, OverflowError):
                        is_new = False
                    changed_to_paid = bool(previous and previous[1] == "pending" and status == "paid")
                    has_local_order = (status == "rolled_back" and
                        store.получить_снимок_заказа("Playerok", order) is not None)
                    if (not first_poll and status == "paid" and not is_new and not changed_to_paid
                            and (previous is None or previous[1] == "unknown")):
                        # Неизвестное время или внезапно появившийся старый заказ
                        # нельзя считать новой продажей. Показываем ручную проверку.
                        self.observations.hold_playerok(order, "time_unverified")
                        self._accept_observation(store, "Playerok", order, None, "unknown", None)
                        continue
                    kind = {"paid": "ITEM_PAID", "rolled_back": "DEAL_ROLLED_BACK"}.get(status)
                    already_accepted = bool(previous and previous[0] and previous[1] == status)
                    should_queue = (not first_poll and not already_accepted
                                    and (is_new or changed_to_paid or has_local_order))
                    item, event = None, None
                    if kind and should_queue:
                        # Читаем детали лишь значимых сделок. Изменившийся или
                        # удалённый лот не позволяет подтвердить событие.
                        from services.playerok_key_client import PlayerokAccessError
                        try:
                            deal = await client.get_deal(order)
                        except PlayerokAccessError as exc:
                            if exc.code not in ("Лот сделки Playerok не подтверждён",
                                                "Лот сделки Playerok не совпадает",
                                                "Владелец лота Playerok не подтверждён",
                                                "Лот Playerok не подтверждён"):
                                # Сеть, авторизация и лимиты требуют общего backoff.
                                raise
                            self.observations.hold_playerok(order, "lot_unverified")
                            self._accept_observation(store, "Playerok", order, None, "unknown", None)
                            continue
                        if (deal.id != order or deal.direction.name != "OUT" or deal.has_problem
                                or _STATUSES.get(deal.status.name, "unknown") != status
                                or not getattr(deal, "item", None)):
                            self.observations.hold_playerok(order, "deal_changed")
                            self._accept_observation(store, "Playerok", order, None, "unknown", None)
                            continue
                        item = deal.item.id
                        event = нормализовать_playerok_событие({
                            "deal_id": order, "item_id": item, "event_type": kind,
                            "status": status, "sets": None,
                        })
                    self.observations.bind_playerok(order, owner, account)
                    self._accept_observation(store, "Playerok", order, item, status, event)
            return owner
        finally:
            try:
                if client is not None:
                    await client.close()
            finally:
                with self._lock:
                    self._playerok_task = None

    def _steam_planner(self, store):
        from services.playerok_steam_runtime import создать_планировщик_steam_playerok
        planner = создать_планировщик_steam_playerok(self.root, self.root, store)

        def plan(*args):
            # Выключенный модуль не должен обращаться к ASF при локальной сверке.
            self.workspace.require_plugin("steam")
            return planner(*args)
        return plan

    def _reconcile(self, source, key):
        from product_catalog import load_catalog
        from services.sqlite_trading_store import SQLiteТорговоеХранилище
        from services.funpay_reviewed_bindings import FunPayReviewedBindings
        from services.playerok_reviewed_quantities import PlayerokReviewedQuantities
        from services.funpay_inbox_consumer import FunPayInboxConsumer
        from services.playerok_inbox_consumer import PlayerokInboxConsumer
        from services.funpay_order_reader import (
            _прочитать_ответ_заказа_funpay, проверить_цифровой_ответ_funpay,
            проверить_ответ_возврата_funpay,
        )
        import requests
        catalog = lambda: load_catalog(self.root / "products.json")
        with SQLiteТорговоеХранилище(self.root / "trading_core.sqlite3", без_миграций=True) as store:
            if source == "FunPayOfficial":
                consumer = FunPayInboxConsumer(store, загрузить_каталог=catalog,
                    проверить_покупку=self._verify_official,
                    проверить_возврат=lambda order: self._verify_official(order, refund=True))
            elif source == "FunPay":
                bindings = FunPayReviewedBindings(self.root)
                def verify(order, refund=False):
                    result = _прочитать_ответ_заказа_funpay(
                        order, self.root, session_factory=requests.Session, workspace_key=key)
                    fn = проверить_ответ_возврата_funpay if refund else проверить_цифровой_ответ_funpay
                    return fn(result[0], order, result[1], источник_связи=bindings.lookup)
                consumer = FunPayInboxConsumer(store, загрузить_каталог=catalog,
                    проверить_покупку=verify, проверить_возврат=lambda order: verify(order, True))
            else:
                quantities = PlayerokReviewedQuantities(self.root)
                def quantity(order):
                    record = self.observations.record("Playerok", order)
                    return quantities.lookup(order, record[0]) if record and record[0] and not record[2] else None
                def verify_deal(order, record, status):
                    async def read():
                        from services.playerok_key_client import PlayerokKeyClient
                        binding = self.observations.playerok_owner(order)
                        if binding is None:
                            return False
                        owner, account = binding
                        if account == "primary":
                            selected_key = self.workspace.secret("playerok")
                        else:
                            from services.windows_connection_secrets import read_marketplace_secret
                            selected_key = read_marketplace_secret(account)
                        if not selected_key:
                            return False
                        client = PlayerokKeyClient(selected_key)
                        try:
                            me = await client.get_me()
                            if me.id != owner:
                                return False
                            deal = await client.get_deal(order)
                            return (deal.item.id == record["item_id"] and not deal.has_problem
                                    and deal.direction.name == "OUT" and _STATUSES.get(deal.status.name) == status)
                        finally:
                            await client.close()
                    return asyncio.run(read())
                consumer = PlayerokInboxConsumer(store, загрузить_каталог=catalog,
                    загрузить_ledger=self.observations.playerok_ledger,
                    загрузить_количество=quantity,
                    планировать_steam=self._steam_planner(store),
                    проверить_оплату=lambda order, row: verify_deal(order, row, "paid"),
                    проверить_возврат=lambda order, row: verify_deal(order, row, "rolled_back"))
            # По одной задаче, чтобы остановка не начинала новую сетевую проверку.
            for _ in range(10):
                if self._stop.is_set() or consumer.обработать(limit=1).проверено == 0:
                    break
