"""Локальное расписание расчётов цен. Не выполняет сетевые запросы и публикацию."""
from __future__ import annotations

from contextlib import contextmanager, closing
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
from urllib.parse import parse_qsl, urlencode

from services.listing_storage import listing_storage_path
from services.platform_pricing_http import parse_query
from services.pricing_proposal_history import _decode, _encode

_MAX_TIME = 253402300799
_MAX_SCHEDULES = 100
_ERROR_CODES = frozenset({"source_unavailable", "invalid_result", "no_products", "calculation_failed"})


class PricingScheduleConflict(ValueError):
    """Расписание или аренда изменились."""


def _integer(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(label)
    return value


def _time(value):
    return _integer(int(time.time()) if value is None else value, 0, _MAX_TIME, "Некорректное время")


def _identity(value):
    return _integer(value, 1, 2147483647, "Некорректный номер расписания")


def _revision(value):
    if type(value) is not str or not re.fullmatch(r"[0-9a-f]{32}", value):
        raise ValueError("Некорректная версия расписания")
    return value


def _config(query):
    parse_query(query)
    values = parse_qsl(query, keep_blank_values=True, strict_parsing=True)
    if not any(key == "limit" for key, _ in values):
        values.append(("limit", "50"))
    return urlencode(sorted(values))


def _entry(row):
    return {"id": row["id"], "config": row["config"], "interval_seconds": row["interval_seconds"],
            "next_due": row["next_due"], "enabled": bool(row["enabled"]), "revision": row["revision"],
            "retry_at": row["retry_at"], "attempts": row["attempts"], "failures": row["failures"],
            "lease_until": row["lease_until"],
            "last_error": row["last_error"] if "last_error" in row.keys() else None,
            "error_at": row["error_at"] if "error_at" in row.keys() else None}


def _run_summary(row):
    return {"id": row["schedule_id"], "slot": row["slot"], "completed_at": row["completed_at"],
            "revision": row["result_revision"]}


class PricingScheduleStore:
    """SQLite расписаний. None создаёт отдельную in-memory БД для демо.

    claim выдаёт ограниченную аренду с fencing token. complete атомарно
    сохраняет проверенный результат и переносит срок. retry освобождает
    аренду без изменения слота. После истечения аренды слот можно забрать снова.
    """

    def __init__(self, project: Path | None):
        self.project = project
        self._lock = threading.RLock()
        self._memory = sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False) if project is None else None
        self._worker_memory = None
        if self._memory is not None:
            self._memory.row_factory = sqlite3.Row

    @contextmanager
    def _worker_connection(self, write=False):
        """Отдельная временная телеметрия не изменяет базу расписаний."""
        with self._lock:
            if self.project is None:
                if self._worker_memory is None and write:
                    self._worker_memory = sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False)
                    self._worker_memory.row_factory = sqlite3.Row
                db = self._worker_memory
            else:
                try:
                    path = listing_storage_path(self.project, "pricing-worker-health.sqlite3", create=write)
                except FileNotFoundError:
                    if write:
                        raise
                    yield None
                    return
                if not write and not path.exists():
                    yield None
                    return
                if path.exists() and path.stat().st_nlink != 1:
                    raise ValueError("Недопустимая ссылка на хранилище состояния")
                db = sqlite3.connect(path if write else path.as_uri() + "?mode=ro", uri=not write,
                                     isolation_level=None, timeout=5)
                db.row_factory = sqlite3.Row
            if db is None:
                yield None
                return
            try:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                version = db.execute("PRAGMA user_version").fetchone()[0]
                tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if version == 0 and not tables and write:
                    db.execute("CREATE TABLE workers (id TEXT PRIMARY KEY, seen INTEGER NOT NULL, "
                               "poll INTEGER NOT NULL, stopped INTEGER NOT NULL)")
                    db.execute("PRAGMA user_version=1")
                elif version != 1 or tables != {"workers"}:
                    raise ValueError("Хранилище состояния работника не подтверждено")
                yield db
                if write:
                    db.execute("COMMIT")
            except BaseException:
                if write and db.in_transaction:
                    db.execute("ROLLBACK")
                raise
            finally:
                if db is not self._worker_memory:
                    db.close()

    def worker_heartbeat(self, worker_id, poll_seconds, *, stopped=False, now=None):
        if type(worker_id) is not str or not re.fullmatch(r"[0-9a-f]{32}", worker_id) or type(stopped) is not bool:
            raise ValueError("Некорректный сигнал работника")
        _integer(poll_seconds, 1, 60, "Некорректный интервал работника")
        now = _time(now)
        with self._worker_connection(write=True) as db:
            db.execute("DELETE FROM workers WHERE seen < ?", (now - 86400,))
            if (not db.execute("SELECT 1 FROM workers WHERE id=?", (worker_id,)).fetchone()
                    and db.execute("SELECT count(*) FROM workers").fetchone()[0] >= 256):
                raise ValueError("Достигнут предел записей состояния работников")
            db.execute("INSERT OR REPLACE INTO workers(id,seen,poll,stopped) VALUES(?,?,?,?)",
                       (worker_id, now, poll_seconds, int(stopped)))

    def worker_status(self, now=None):
        now = _time(now)
        empty = {"state": "unknown", "fresh": 0, "last_seen": None}
        with self._worker_connection() as db:
            if db is None:
                return empty
            rows = db.execute("SELECT seen,poll,stopped FROM workers ORDER BY seen DESC LIMIT 256").fetchall()
        valid = [r for r in rows if type(r["seen"]) is int and 0 <= r["seen"] <= now + 30
                 and type(r["poll"]) is int and 1 <= r["poll"] <= 60 and r["stopped"] in (0, 1)]
        if not valid:
            return empty
        fresh = sum(not r["stopped"] and now - r["seen"] <= 3 * r["poll"] + 15 for r in valid)
        state = "active" if fresh else "stale" if any(not r["stopped"] for r in valid) else "stopped"
        return {"state": state, "fresh": fresh, "last_seen": max(r["seen"] for r in valid)}

    @staticmethod
    def _schema(db, create, target_version=2):
        version = db.execute("PRAGMA user_version").fetchone()[0]
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if version == 0 and not tables:
            if not create:
                return False
            db.execute("CREATE TABLE schedules (id INTEGER PRIMARY KEY, config TEXT NOT NULL, "
                       "interval_seconds INTEGER NOT NULL, next_due INTEGER NOT NULL, enabled INTEGER NOT NULL, "
                       "revision TEXT NOT NULL, retry_at INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0, "
                       "failures INTEGER NOT NULL DEFAULT 0, lease_token TEXT, lease_until INTEGER)")
            db.execute("CREATE TABLE runs (schedule_id INTEGER NOT NULL REFERENCES schedules(id), slot INTEGER NOT NULL, "
                       "completed_at INTEGER NOT NULL, token TEXT NOT NULL, result_revision TEXT NOT NULL, payload TEXT NOT NULL, "
                       "PRIMARY KEY(schedule_id, slot))")
            db.execute("PRAGMA user_version=1")
            version = 1
        elif version not in (1, 2) or tables != {"schedules", "runs"}:
            raise ValueError("Версия расписания цен не поддерживается")
        if version == 1 and create and target_version == 2:
            db.execute("ALTER TABLE schedules ADD COLUMN last_error TEXT")
            db.execute("ALTER TABLE schedules ADD COLUMN error_at INTEGER")
            db.execute("PRAGMA user_version=2")
        return True

    @contextmanager
    def _connection(self, write=False):
        with self._lock:
            db = self._memory
            if db is None:
                try:
                    path = listing_storage_path(self.project, "pricing-schedule.sqlite3", create=write)
                except FileNotFoundError:
                    if write:
                        raise
                    yield None
                    return
                if not write and not path.exists():
                    yield None
                    return
                db = sqlite3.connect(path if write else path.as_uri() + "?mode=ro", uri=not write,
                                     isolation_level=None, timeout=5)
                db.row_factory = sqlite3.Row
            try:
                db.execute("PRAGMA foreign_keys=ON")
                if write:
                    db.execute("BEGIN IMMEDIATE")
                try:
                    exists = self._schema(db, write)
                    yield db if exists else None
                    if write:
                        db.execute("COMMIT")
                except BaseException:
                    if write and db.in_transaction:
                        db.execute("ROLLBACK")
                    raise
            finally:
                if db is not self._memory:
                    db.close()

    def list(self):
        with self._connection() as db:
            if db is None:
                return []
            return [_entry(row) for row in db.execute("SELECT * FROM schedules ORDER BY id")]

    def save(self, id, config, interval_seconds, next_due, enabled, expected_revision):
        config = _config(config)
        _integer(interval_seconds, 60, 604800, "Интервал должен быть от 60 до 604800 секунд")
        _time(next_due)
        if next_due is None or type(enabled) is not bool:
            raise ValueError("Некорректное расписание")
        if id is None:
            if expected_revision is not None:
                raise ValueError("Новая запись не имеет версии")
        else:
            _identity(id)
            _revision(expected_revision)
        revision = secrets.token_hex(16)
        with self._connection(write=True) as db:
            if id is None:
                if db.execute("SELECT count(*) FROM schedules").fetchone()[0] >= _MAX_SCHEDULES:
                    raise ValueError("Достигнут лимит расписаний")
                cursor = db.execute("INSERT INTO schedules(config,interval_seconds,next_due,enabled,revision) "
                                    "VALUES (?,?,?,?,?)", (config, interval_seconds, next_due, int(enabled), revision))
                id = cursor.lastrowid
            else:
                row = db.execute("SELECT * FROM schedules WHERE id=?", (id,)).fetchone()
                if row is None or row["revision"] != expected_revision:
                    raise PricingScheduleConflict("Расписание изменилось. Обновите список")
                if db.execute("SELECT 1 FROM runs WHERE schedule_id=? AND slot>=?", (id, next_due)).fetchone():
                    raise PricingScheduleConflict("Срок должен быть позже последнего выполненного")
                db.execute("UPDATE schedules SET config=?,interval_seconds=?,next_due=?,enabled=?,revision=?, "
                           "retry_at=0,attempts=0,lease_token=NULL,lease_until=NULL,last_error=NULL,error_at=NULL WHERE id=?",
                           (config, interval_seconds, next_due, int(enabled), revision, id))
            return _entry(db.execute("SELECT * FROM schedules WHERE id=?", (id,)).fetchone())

    def claim(self, now=None, lease_seconds=60):
        now = _time(now)
        _integer(lease_seconds, 5, 3600, "Некорректная длительность аренды")
        if now + lease_seconds > _MAX_TIME:
            raise ValueError("Время аренды вне диапазона")
        with self._connection(write=True) as db:
            row = db.execute("SELECT * FROM schedules WHERE enabled=1 AND next_due<=? AND retry_at<=? "
                             "AND (lease_until IS NULL OR lease_until<=?) ORDER BY next_due,id LIMIT 1",
                             (now, now, now)).fetchone()
            if row is None:
                return None
            if db.execute("SELECT 1 FROM runs WHERE schedule_id=? AND slot=?",
                          (row["id"], row["next_due"])).fetchone():
                raise PricingScheduleConflict("Срок уже обработан")
            token = secrets.token_hex(16)
            db.execute("UPDATE schedules SET lease_token=?,lease_until=?,attempts=attempts+1 WHERE id=?",
                       (token, now + lease_seconds, row["id"]))
            return {"id": row["id"], "slot": row["next_due"], "token": token, "revision": row["revision"],
                    "config": row["config"], "lease_until": now + lease_seconds, "attempt": row["attempts"] + 1}

    @staticmethod
    def _claim(claim):
        if type(claim) is not dict:
            raise ValueError("Некорректная аренда")
        try:
            slot = _integer(claim["slot"], 0, _MAX_TIME, "Некорректный срок")
            return (_identity(claim["id"]), slot, _revision(claim["token"]),
                    _revision(claim["revision"]))
        except KeyError:
            raise ValueError("Некорректная аренда") from None

    @staticmethod
    def _active(row, slot, token, revision, now):
        return (row is not None and row["enabled"] and row["next_due"] == slot
                and row["revision"] == revision and row["lease_token"] == token
                and row["lease_until"] is not None and now < row["lease_until"] and now >= slot)

    def complete(self, claim, preview, *, now=None):
        id, slot, token, revision = self._claim(claim)
        now = _time(now)
        with self._connection(write=True) as db:
            row = db.execute("SELECT * FROM schedules WHERE id=?", (id,)).fetchone()
            prior = db.execute("SELECT * FROM runs WHERE schedule_id=? AND slot=?", (id, slot)).fetchone()
            if prior is not None and prior["token"] == token:
                payload, digest = _encode(preview, _decode(prior["payload"], prior["result_revision"])["query"])
                if digest != prior["result_revision"]:
                    raise PricingScheduleConflict("Результат слота уже сохранён")
                return {**_run_summary(prior), "created": False}
            if not self._active(row, slot, token, revision, now):
                raise PricingScheduleConflict("Аренда истекла или расписание изменилось")
            payload, digest = _encode(preview, row["config"])
            next_due = slot + (max(0, now - slot) // row["interval_seconds"] + 1) * row["interval_seconds"]
            if next_due > _MAX_TIME:
                raise ValueError("Следующий срок вне диапазона")
            db.execute("INSERT INTO runs(schedule_id,slot,completed_at,token,result_revision,payload) VALUES (?,?,?,?,?,?)",
                       (id, slot, now, token, digest, payload))
            db.execute("UPDATE schedules SET next_due=?,revision=?,retry_at=0,attempts=0,lease_token=NULL,lease_until=NULL,"
                       "last_error=NULL,error_at=NULL "
                       "WHERE id=?", (next_due, secrets.token_hex(16), id))
            return {"id": id, "slot": slot, "completed_at": now, "revision": digest,
                    "created": True, "next_due": next_due}

    def retry(self, claim, *, now=None, delay_seconds=60, reason="calculation_failed"):
        id, slot, token, revision = self._claim(claim)
        now = _time(now)
        _integer(delay_seconds, 1, 86400, "Некорректная задержка повтора")
        if type(reason) is not str or reason not in _ERROR_CODES:
            raise ValueError("Некорректная причина повтора")
        if now + delay_seconds > _MAX_TIME:
            raise ValueError("Срок повтора вне диапазона")
        with self._connection(write=True) as db:
            row = db.execute("SELECT * FROM schedules WHERE id=?", (id,)).fetchone()
            if not self._active(row, slot, token, revision, now):
                return False
            db.execute("UPDATE schedules SET retry_at=?,failures=failures+1,lease_token=NULL,lease_until=NULL,"
                       "last_error=?,error_at=? WHERE id=?",
                       (now + delay_seconds, reason, now, id))
            return True

    def history(self, limit=50):
        _integer(limit, 1, 100, "Некорректный лимит истории")
        with self._connection() as db:
            if db is None:
                return []
            return [_run_summary(row) for row in db.execute(
                "SELECT schedule_id,slot,completed_at,result_revision FROM runs ORDER BY completed_at DESC,schedule_id DESC LIMIT ?",
                (limit,))]

    def get_run(self, id, slot):
        _identity(id)
        _time(slot)
        if slot is None:
            raise ValueError("Некорректный срок")
        with self._connection() as db:
            row = None if db is None else db.execute("SELECT * FROM runs WHERE schedule_id=? AND slot=?", (id, slot)).fetchone()
            if row is None:
                return None
            return {**_run_summary(row), **_decode(row["payload"], row["result_revision"])}

    def summary(self, now=None):
        now = _time(now)
        with self._connection() as db:
            if db is None:
                return {"total": 0, "enabled": 0, "due": 0, "leased": 0, "deferred": 0, "completed": 0, "failures": 0}
            rows = db.execute("SELECT enabled,next_due,retry_at,lease_until,failures FROM schedules").fetchall()
            active = [r for r in rows if r["enabled"]]
            leased = lambda r: r["lease_until"] is not None and r["lease_until"] > now
            return {"total": len(rows), "enabled": len(active),
                    "due": sum(r["next_due"] <= now and r["retry_at"] <= now and not leased(r) for r in active),
                    "leased": sum(leased(r) for r in active),
                    "deferred": sum(r["retry_at"] > now for r in active),
                    "completed": db.execute("SELECT count(*) FROM runs").fetchone()[0],
                    "failures": sum(r["failures"] for r in rows)}
