"""Контролируемое чтение площадок и локальная сверка. Транспорт выдачи не подключён."""
from __future__ import annotations

import asyncio
from contextlib import closing
from pathlib import Path
import re
import sqlite3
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
        self._states = {}
        self._retry = {}
        self._failures = {}
        self._supplier_lock = threading.Lock()
        self._supplier_results = {}
        self._supplier_retry = {}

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
        for source in ("gengine", "littlefox"):
            try:
                configured = not self.workspace.isolated and bool(self.workspace.secret(source))
            except (OSError, ValueError, RuntimeError, AttributeError):
                configured = False
            suppliers[source] = {"configured": configured, "result": self._supplier_results.get(source)}
        return {"running": running, "stopping": running and self._stop.is_set(),
                "states": states, "queues": queues, "orders": rows, "reviews": reviews, "suppliers": suppliers,
                "external_writes": False}

    def check_supplier(self, source, currency, confirm):
        if self.workspace.isolated or confirm is not True or source not in ("gengine", "littlefox"):
            raise ValueError("Подтвердите чтение каталога поставщика в рабочем профиле.")
        if not self._supplier_lock.acquire(blocking=False):
            raise ValueError("Каталог уже проверяется.")
        try:
            if time.monotonic() < self._supplier_retry.get(source, 0):
                raise ValueError("Повторите проверку позже с учётом лимита запросов.")
            from services.supplier_readonly import read_supplier, SupplierReadError
            try:
                from datetime import datetime, timezone
                self._supplier_results[source] = dict(read_supplier(source, self.workspace.secret(source), currency),
                                                      updated=datetime.now(timezone.utc).isoformat())
            except SupplierReadError as exc:
                self._supplier_results.pop(source, None)
                self._supplier_retry[source] = time.monotonic() + (exc.retry_after or 60)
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

    def retry_review(self, source, receipt, confirm):
        if confirm is not True or source not in ("FunPay", "Playerok") or type(receipt) is not int:
            raise ValueError("Подтвердите повторную сверку.")
        from services.sqlite_trading_store import SQLiteТорговоеХранилище
        with SQLiteТорговоеХранилище(self.root / "trading_core.sqlite3", без_миграций=True) as store:
            if not store.повторить_локальную_сверку_оплаты(source, receipt):
                raise ValueError("Повтор этой записи недоступен. Проверьте состояние заказа.")
        return self.status()

    def start(self, confirmed):
        if confirmed is not True or self.workspace.isolated:
            raise ValueError("Рабочее чтение требует подтверждения и недоступно в тестовом профиле.")
        if (not any(self.workspace.secret(s) for s in ("funpay", "playerok"))
                and not any(a["polling"] for a in self.workspace.accounts().list())):
            raise ValueError("Сначала подключите FunPay или Playerok.")
        from runtime.process_guards import acquire_store_data_lock
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise ValueError("Сверка уже запущена или останавливается.")
            guard = acquire_store_data_lock(self.root)
            if guard is None:
                raise ValueError("Профиль занят другим процессом. Остановите его перед сверкой.")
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
            self._stop.set()
            thread = self._thread
        if thread:
            thread.join(timeout)
        return thread is None or not thread.is_alive()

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
                from services.delivery_execution import ИсполнительВыдачи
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
                result, _ = ИсполнительВыдачи(store).выполнить(
                    order, reserve, "sandbox-delivery:SANDBOX01", ЛокальнаяВыдача().выполнить)
                if result.состояние is not СостояниеВыдачи.ВЫПОЛНЕНА:
                    raise ValueError("Результат тестовой выдачи требует проверки.")
                if not finance_path.exists():
                    with finance_path.open("x", encoding="utf-8") as out:
                        json.dump(record, out, ensure_ascii=False, indent=2)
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
            reserve = store.получить_резерв_заказа("FunPay", identity)
            return {"queue": store.сводка_очереди("FunPay"), "reserved": reserve is not None,
                    "delivered": action == "deliver", "financial": action == "deliver"}

    def _state(self, source, message):
        with self._lock:
            self._states[source] = message

    def _run(self, guard):
        try:
            while not self._stop.is_set():
                for source in ("FunPay", "Playerok"):
                    if self._stop.is_set():
                        break
                    if time.monotonic() < self._retry.get(source, 0):
                        continue
                    try:
                        key = self.workspace.secret(source.lower())
                        if not key:
                            self._state(source, "Не подключено")
                            continue
                        if source == "FunPay":
                            self._poll_funpay(key)
                        else:
                            asyncio.run(self._poll_playerok(key))
                        self._failures[source] = 0
                        self._state(source, "Чтение подтверждено · " + time.strftime("%H:%M:%S"))
                        self._reconcile(source, key)
                    except Exception as exc:
                        from services.playerok_key_client import PlayerokAccessError
                        from services.funpay_sales_history import FunPaySalesAccessError
                        n = self._failures.get(source, 0) + 1
                        self._failures[source] = n
                        delay = min(3600, self.interval * (2 ** min(n - 1, 5)))
                        if isinstance(exc, (PlayerokAccessError, FunPaySalesAccessError)):
                            delay = max(delay, exc.retry_after or 0)
                            message = str(exc)
                        else:
                            message = "Чтение или сверка не подтверждены. Проверьте доступ, сеть и настройки."
                        self._retry[source] = time.monotonic() + delay
                        self._state(source, message + f" Повтор через {int(delay)} сек.")
                if not self._stop.is_set():
                    for account in self.workspace.accounts().list():
                        if self._stop.is_set():
                            break
                        if not account["polling"]:
                            continue
                        try:
                            self.workspace.accounts().check(account["id"], True)
                        except ValueError:
                            # Состояние и задержка повторного чтения сохраняются в подключении.
                            continue
                self._stop.wait(self.interval)
        finally:
            guard.close()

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

    async def _poll_playerok(self, key):
        from PyPlayerokAPI.types.enums import ItemDealDirections
        from services.playerok_key_client import PlayerokKeyClient
        from services.playerok_event_adapter import нормализовать_playerok_событие
        from services.sqlite_trading_store import SQLiteТорговоеХранилище
        client = PlayerokKeyClient(key)
        try:
            cursor = self.observations.cursor("Playerok")
            pages = [await client.get_deals(count=24, direction=ItemDealDirections.OUT)]
            if cursor and not self._stop.is_set():
                pages.append(await client.get_deals(count=24, direction=ItemDealDirections.OUT, after_cursor=cursor))
            with SQLiteТорговоеХранилище(self.root / "trading_core.sqlite3", без_миграций=True) as store:
                for page in pages:
                    for deal in page.deals:
                        order, item = deal.id, deal.item.id
                        status = _STATUSES.get(deal.status.name, "unknown")
                        if deal.has_problem:
                            status = "problem"
                        kind = {"paid": "ITEM_PAID", "rolled_back": "DEAL_ROLLED_BACK"}.get(status)
                        event = None
                        if kind:
                            event = нормализовать_playerok_событие({
                                "deal_id": order, "item_id": item, "event_type": kind,
                                "status": status, "sets": None,
                            })
                        self._accept_observation(store, "Playerok", order, item, status, event)
            info = pages[-1].page_info
            self.observations.cursor("Playerok", info.end_cursor if info.has_next_page else None)
        finally:
            await client.close()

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
            if source == "FunPay":
                bindings = FunPayReviewedBindings(self.root)
                def verify(order, refund=False):
                    result = _прочитать_ответ_заказа_funpay(
                        order, self.root, session_factory=requests.Session, workspace_key=key)
                    fn = проверить_ответ_возврата_funpay if refund else проверить_цифровой_ответ_funpay
                    return fn(result[0], order, result[1], источник_связи=bindings.lookup)
                consumer = FunPayInboxConsumer(store, загрузить_каталог=catalog,
                    проверить_покупку=verify, проверить_возврат=lambda order: verify(order, True))
            else:
                from services.playerok_steam_runtime import создать_планировщик_steam_playerok
                quantities = PlayerokReviewedQuantities(self.root)
                def quantity(order):
                    record = self.observations.record("Playerok", order)
                    return quantities.lookup(order, record[0]) if record and record[0] and not record[2] else None
                def verify_deal(order, record, status):
                    async def read():
                        from services.playerok_key_client import PlayerokKeyClient
                        client = PlayerokKeyClient(key)
                        try:
                            deal = await client.get_deal(order)
                            return (deal.item.id == record["item_id"] and not deal.has_problem
                                    and deal.direction.name == "OUT" and _STATUSES.get(deal.status.name) == status)
                        finally:
                            await client.close()
                    return asyncio.run(read())
                consumer = PlayerokInboxConsumer(store, загрузить_каталог=catalog,
                    загрузить_ledger=self.observations.playerok_ledger,
                    загрузить_количество=quantity,
                    планировать_steam=создать_планировщик_steam_playerok(self.root, self.root, store),
                    проверить_оплату=lambda order, row: verify_deal(order, row, "paid"),
                    проверить_возврат=lambda order, row: verify_deal(order, row, "rolled_back"))
            # По одной задаче, чтобы остановка не начинала новую сетевую проверку.
            for _ in range(10):
                if self._stop.is_set() or consumer.обработать(limit=1).проверено == 0:
                    break
