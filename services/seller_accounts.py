"""Отдельные подключения продавцов для чтения без изменения торгового ядра."""
from __future__ import annotations

import asyncio
from contextlib import closing
from datetime import datetime, timezone
import json
import re
import sqlite3
import threading
import time
from uuid import uuid4

from services.seller_workspace import _plain
from services.windows_connection_secrets import create_marketplace_secret, read_marketplace_secret

_ID = re.compile(r"[0-9a-f]{32}\Z")


def read_account(platform, key, root):
    if platform == "FunPayOfficial":
        from funpay_official_api import FunPayOfficialClient
        client = FunPayOfficialClient(key)
        try:
            account = client.account()
            owner = account.get("user_id")
            if type(owner) is not int or owner <= 0 or account.get("banned") is True or account.get("is_seller") is not True:
                raise ValueError("Аккаунт продавца FunPay не подтверждён.")
            # Официальный API не предоставляет список прежних продаж.
            return str(owner), []
        finally:
            client.close()
    if platform == "FunPay":
        raise ValueError("Старое подключение FunPay не используется. Добавьте официальный API.")
    if platform == "Playerok":
        from PyPlayerokAPI.types.enums import ItemDealDirections
        from services.playerok_key_client import PlayerokKeyClient
        async def read():
            client = PlayerokKeyClient(key)
            try:
                me = await client.get_me()
                page = await client.get_deal_summaries(count=10, direction=ItemDealDirections.OUT)
                return me.id, [{"id": d.id, "status": d.status.name} for d in page.deals]
            finally:
                await client.close()
        return asyncio.run(asyncio.wait_for(read(), 55))
    raise ValueError("Выберите площадку.")


class SellerAccounts:
    def __init__(self, workspace):
        self.workspace = workspace
        self.path = workspace.root / "var" / "seller-accounts.sqlite3"
        self.lock = threading.Lock()
        self.retry = {}

    def _db(self, write=False):
        _plain(self.path.parent)
        _plain(self.path)
        if not write:
            return sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True) if self.path.exists() else None
        db = sqlite3.connect(self.path, timeout=5)
        db.execute("CREATE TABLE IF NOT EXISTS accounts (id TEXT PRIMARY KEY, platform TEXT NOT NULL, "
                   "label TEXT NOT NULL, owner TEXT, checked TEXT, state TEXT NOT NULL DEFAULT 'Не проверено', "
                   "orders TEXT NOT NULL DEFAULT '[]', UNIQUE(platform,label), UNIQUE(platform,owner))")
        db.execute("CREATE TABLE IF NOT EXISTS account_polling (id TEXT PRIMARY KEY)")
        db.commit()
        return db

    def list(self):
        if self.workspace.isolated:
            return []
        db = self._db()
        if db is None:
            return []
        with closing(db):
            db.row_factory = sqlite3.Row
            has_polling = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='account_polling'").fetchone()
            polling = {r[0] for r in db.execute("SELECT id FROM account_polling")} if has_polling else set()
            return [dict(row, orders=json.loads(row["orders"]), polling=row["id"] in polling) for row in db.execute(
                "SELECT id,platform,label,owner,checked,state,orders FROM accounts ORDER BY platform,label")]

    def record_poll(self, identity, owner, success):
        """Обновить состояние чтения без повторного сетевого запроса и изменения ключа."""
        if (not isinstance(identity, str) or not _ID.fullmatch(identity)
                or not isinstance(owner, str) or type(success) is not bool):
            raise ValueError("Некорректное состояние подключения.")
        with self.lock:
            with closing(self._db(True)) as db, db:
                row = db.execute("SELECT owner FROM accounts WHERE id=?", (identity,)).fetchone()
                if not row or row[0] != owner:
                    raise ValueError("Владелец подключения изменился.")
                db.execute("UPDATE accounts SET checked=?,state=? WHERE id=?",
                           (datetime.now(timezone.utc).isoformat(),
                            "Чтение подтверждено" if success else "Доступ не подтверждён", identity))

    def set_polling(self, identity, enabled, confirmed):
        if (self.workspace.isolated or confirmed is not True or type(enabled) is not bool
                or not isinstance(identity, str) or not _ID.fullmatch(identity)):
            raise ValueError("Подтвердите настройку чтения аккаунта.")
        with self.lock:
            row = next((r for r in self.list() if r["id"] == identity), None)
            if not row or (enabled and (row["platform"] == "FunPay" or not row["owner"]
                                          or row["state"] != "Чтение подтверждено")):
                raise ValueError("Сначала подтвердите владельца и чтение аккаунта.")
            if enabled:
                self.workspace.require_plugin("funpay" if row["platform"] == "FunPayOfficial" else "playerok")
            with closing(self._db(True)) as db, db:
                if enabled:
                    db.execute("INSERT OR IGNORE INTO account_polling VALUES(?)", (identity,))
                else:
                    db.execute("DELETE FROM account_polling WHERE id=?", (identity,))
        return self.list()

    def add(self, platform, label, key, confirmed):
        if self.workspace.isolated or confirmed is not True or platform not in ("FunPayOfficial", "Playerok"):
            raise ValueError("Добавление аккаунта в этом режиме запрещено.")
        if (not isinstance(label, str) or not 1 <= len(label.strip()) <= 80
                or any(ord(c) < 32 for c in label)):
            raise ValueError("Укажите название аккаунта до 80 символов.")
        if not isinstance(key, str) or not 1 <= len(key) <= 2048 or any(not 33 <= ord(c) <= 126 for c in key):
            raise ValueError("Проверьте формат ключа.")
        identity = uuid4().hex
        with self.lock, closing(self._db(True)) as db, db:
            try:
                db.execute("INSERT INTO accounts(id,platform,label) VALUES(?,?,?)", (identity, platform, label.strip()))
            except sqlite3.IntegrityError:
                raise ValueError("Аккаунт с таким названием уже есть.") from None
            create_marketplace_secret(identity, key)
        return self.list()

    def check(self, identity, confirmed):
        if self.workspace.isolated or confirmed is not True or not isinstance(identity, str) or not _ID.fullmatch(identity):
            raise ValueError("Подтвердите чтение аккаунта.")
        if not self.lock.acquire(blocking=False):
            raise ValueError("Проверка уже выполняется.")
        try:
            if time.monotonic() < self.retry.get(identity, 0):
                raise ValueError("Повторите проверку позже с учётом лимита запросов.")
            row = next((r for r in self.list() if r["id"] == identity), None)
            if not row:
                raise ValueError("Аккаунт не найден.")
            self.workspace.require_plugin("funpay" if row["platform"] == "FunPayOfficial" else "playerok")
            try:
                key = read_marketplace_secret(identity)
                if not key:
                    raise ValueError("Ключ отсутствует.")
                from log_redaction import register_secret
                register_secret("MARKETPLACE_KEY_" + identity, key)
                owner, orders = read_account(row["platform"], key, self.workspace.root)
                if not isinstance(owner, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", owner):
                    raise ValueError("Владелец не подтверждён.")
                if row["owner"] and row["owner"] != owner:
                    raise ValueError("Владелец аккаунта изменился. Подключение оставлено без изменений.")
                safe = [{"id": str(o["id"])[:128], "status": str(o["status"])[:40]} for o in orders[:24]]
                checked = datetime.now(timezone.utc).isoformat()
                with closing(self._db(True)) as db, db:
                    try:
                        db.execute("UPDATE accounts SET owner=?,checked=?,state=?,orders=? WHERE id=?",
                                   (owner, checked, "Чтение подтверждено", json.dumps(safe, ensure_ascii=False), identity))
                    except sqlite3.IntegrityError:
                        raise ValueError("Этот продавец уже подключён другим аккаунтом.") from None
            except Exception as exc:
                from services.playerok_key_client import PlayerokAccessError
                from services.funpay_sales_history import FunPaySalesAccessError
                from funpay_official_api import FunPayReadError
                access_error = isinstance(exc, (PlayerokAccessError, FunPaySalesAccessError, FunPayReadError))
                delay = max(60, exc.retry_after or 0) if access_error else 60
                self.retry[identity] = time.monotonic() + delay
                with closing(self._db(True)) as db, db:
                    db.execute("UPDATE accounts SET state=? WHERE id=?", ("Доступ не подтверждён", identity))
                if isinstance(exc, ValueError) and str(exc) == "Этот продавец уже подключён другим аккаунтом.":
                    raise ValueError(str(exc)) from None
                if access_error or (isinstance(exc, ValueError) and str(exc) == "Владелец аккаунта изменился. Подключение оставлено без изменений."):
                    raise ValueError(str(exc)) from None
                raise ValueError("Чтение не подтверждено. Проверьте ключ, права и сеть, затем повторите позже.") from None
            self.retry[identity] = time.monotonic() + 15
            return self.list()
        finally:
            self.lock.release()
