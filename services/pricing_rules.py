"""Локальные правила DRY RUN по категориям и товарам."""
from contextlib import closing
from decimal import Decimal
from hashlib import sha256
import json
import re
import secrets
import sqlite3
import threading

from log_redaction import redact_text
from services.listing_storage import listing_storage_path

_FIELDS = {"scope", "key", "currency", "margin", "supplier_fee", "min_profit", "funpay_fee", "playerok_fee", "max_change"}


def validate_pricing_rule(rule):
    if not isinstance(rule, dict) or set(rule) != _FIELDS or rule["scope"] not in ("category", "product"):
        raise ValueError("Некорректные поля правила цен")
    key = rule["key"]
    if (type(key) is not str or not key or key != key.strip() or len(key) > 256
            or (rule["scope"] == "product" and len(key) > 128) or redact_text(key) != key
            or any(ord(c) < 32 or ord(c) == 127 for c in key)):
        raise ValueError("Некорректный ключ правила")
    if rule["currency"] not in ("*", "RUB", "USD", "EUR"):
        raise ValueError("Некорректная валюта правила")
    numbers = {}
    for field in ("margin", "supplier_fee", "min_profit", "funpay_fee", "playerok_fee", "max_change"):
        value = rule[field]
        if type(value) is not str or not re.fullmatch(r"(?:0|[1-9][0-9]{0,11})(?:[.][0-9]{1,8})?", value, re.ASCII):
            raise ValueError("Некорректное число правила")
        numbers[field] = Decimal(value)
    if (numbers["margin"] >= 1 or numbers["funpay_fee"] >= 1 or numbers["playerok_fee"] >= 1
            or any(numbers["margin"] + numbers[f] >= 1 for f in ("funpay_fee", "playerok_fee"))
            or numbers["max_change"] > 100 or (rule["currency"] == "*" and (numbers["supplier_fee"] != 0 or numbers["min_profit"] != 0))):
        raise ValueError("Комиссии, маржа или предел изменения вне диапазона")
    return dict(rule)


def _encode(rule):
    payload = json.dumps(rule, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return payload, sha256(payload.encode("utf-8")).hexdigest()


def _valid_revision(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _revision(expected, delete):
    if (type(delete) is not bool or (expected is not None and
            not _valid_revision(expected))
            or (delete and expected is None)):
        raise ValueError("Некорректная версия правила")


class PricingRuleConflict(ValueError):
    """Правило изменилось после чтения."""


class PricingRuleStore:
    def __init__(self, project):
        self.project = project

    def list(self):
        try:
            path = listing_storage_path(self.project, "pricing-rules.sqlite3", create=False)
        except FileNotFoundError:
            return []
        if not path.exists():
            return []
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise ValueError("Версия правил цен не поддерживается")
            rows = db.execute("SELECT scope,key,payload,revision,checksum FROM rules ORDER BY scope,key").fetchall()
        if len(rows) > 500:
            raise ValueError("Превышен лимит правил цен")
        result = []
        for scope, key, payload, revision, checksum in rows:
            if len(payload) > 4096:
                raise ValueError("Правило цен повреждено")
            rule = validate_pricing_rule(json.loads(payload))
            if (rule["scope"], rule["key"]) != (scope, key) or _encode(rule)[1] != checksum or not _valid_revision(revision):
                raise ValueError("Правило цен повреждено")
            result.append({"rule": rule, "revision": revision})
        return result

    def change(self, rule, expected, *, delete=False):
        rule = validate_pricing_rule(rule)
        _revision(expected, delete)
        if expected is not None:
            try:
                path = listing_storage_path(self.project, "pricing-rules.sqlite3", create=False)
            except FileNotFoundError:
                raise PricingRuleConflict("Правило изменилось") from None
            if not path.exists():
                raise PricingRuleConflict("Правило изменилось")
        path = listing_storage_path(self.project, "pricing-rules.sqlite3", create=True)
        payload, checksum = _encode(rule)
        revision = secrets.token_hex(32)
        with closing(sqlite3.connect(path, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            if version == 0 and not tables:
                db.execute("CREATE TABLE rules (scope TEXT NOT NULL,key TEXT NOT NULL,payload TEXT NOT NULL,"
                           "revision TEXT NOT NULL,checksum TEXT NOT NULL,PRIMARY KEY(scope,key))")
                db.execute("PRAGMA user_version=1")
            elif version != 1 or tables != [("rules",)]:
                raise ValueError("Версия правил цен не поддерживается")
            key = (rule["scope"], rule["key"])
            old = db.execute("SELECT revision FROM rules WHERE scope=? AND key=?", key).fetchone()
            if (old[0] if old else None) != expected:
                raise PricingRuleConflict("Правило изменилось")
            if delete:
                db.execute("DELETE FROM rules WHERE scope=? AND key=?", key)
                return {"deleted": True}
            if not old and db.execute("SELECT count(*) FROM rules").fetchone()[0] >= 500:
                raise ValueError("Достигнут лимит правил цен")
            db.execute("INSERT INTO rules VALUES (?,?,?,?,?) ON CONFLICT(scope,key) DO UPDATE SET "
                       "payload=excluded.payload,revision=excluded.revision,checksum=excluded.checksum",
                       (*key, payload, revision, checksum))
        return {"rule": rule, "revision": revision}


class DemoPricingRuleStore:
    """Изолированные правила демонстрации в памяти."""
    def __init__(self):
        self._lock = threading.RLock()
        self._rules = {}

    def list(self):
        with self._lock:
            return [{"rule": json.loads(payload), "revision": revision}
                    for payload, revision in self._rules.values()]

    def change(self, rule, expected, *, delete=False):
        rule = validate_pricing_rule(rule)
        _revision(expected, delete)
        key = (rule["scope"], rule["key"])
        payload, _ = _encode(rule)
        revision = secrets.token_hex(32)
        with self._lock:
            old = self._rules.get(key)
            if (old[1] if old else None) != expected:
                raise PricingRuleConflict("Правило изменилось")
            if delete:
                del self._rules[key]
                return {"deleted": True}
            if not old and len(self._rules) >= 500:
                raise ValueError("Достигнут лимит правил цен")
            self._rules[key] = (payload, revision)
        return {"rule": rule, "revision": revision}


def match_pricing_rules(entries):
    if not isinstance(entries, (list, tuple)) or len(entries) > 500:
        raise ValueError("Некорректный список правил цен")
    result = {}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"rule", "revision"}:
            raise ValueError("Некорректная запись правила цен")
        rule = validate_pricing_rule(entry["rule"])
        key = (rule["scope"], rule["key"])
        if key in result or not _valid_revision(entry["revision"]):
            raise ValueError("Повтор или повреждение правила цен")
        result[key] = {"rule": rule, "revision": entry["revision"]}
    return result
