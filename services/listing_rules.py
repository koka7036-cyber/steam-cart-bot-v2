"""Локальные сопоставления категорий и двуязычные шаблоны лотов."""
from __future__ import annotations

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import threading

from listing_preview import _text, validate_listing_template
from product_model import Product
from services.listing_storage import listing_storage_path

PLATFORMS = ("FunPay", "Playerok")


class RuleConflict(ValueError):
    """Правило изменилось после открытия формы."""


class MissingListingRules(ValueError):
    def __init__(self, missing):
        super().__init__("Для части товаров нет сопоставления категорий")
        self.missing = missing


def validate_rule(rule: object) -> dict:
    if not isinstance(rule, dict) or set(rule) != {"source_category", "platform", "category", "templates"}:
        raise ValueError("Некорректные поля правила")
    if rule["platform"] not in PLATFORMS:
        raise ValueError("Неизвестная площадка")
    templates = rule["templates"]
    if not isinstance(templates, dict) or set(templates) != {"ru", "en"}:
        raise ValueError("Нужны русские и английские шаблоны")
    result = {"source_category": _text(rule["source_category"], 256), "platform": rule["platform"],
              "category": _text(rule["category"], 256), "templates": {}}
    for language, fields in templates.items():
        if not isinstance(fields, dict) or set(fields) != {"title", "description"}:
            raise ValueError("Некорректные поля шаблона")
        result["templates"][language] = {key: validate_listing_template(value) for key, value in fields.items()}
    return result


def _encoded(rule: dict) -> tuple[str, str]:
    payload = json.dumps(rule, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return payload, sha256(payload.encode("utf-8")).hexdigest()


class ListingRuleStore:
    def __init__(self, project: Path):
        self.project = project

    def list(self) -> list[dict]:
        try:
            path = listing_storage_path(self.project, "listing-rules.sqlite3", create=False)
        except FileNotFoundError:
            return []
        if not path.exists():
            return []
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise ValueError("Версия правил не поддерживается")
            records = db.execute("SELECT source,platform,payload,revision FROM rules ORDER BY source,platform").fetchall()
        if len(records) > 500:
            raise ValueError("Превышен лимит правил")
        result = []
        for source, platform, payload, revision in records:
            if len(payload) > 20000:
                raise ValueError("Правило превышает допустимый размер")
            rule = validate_rule(json.loads(payload))
            if (rule["source_category"], rule["platform"]) != (source, platform) or _encoded(rule)[1] != revision:
                raise ValueError("Запись правила повреждена")
            result.append({"rule": rule, "revision": revision})
        return result

    def change(self, rule: dict, expected: str | None, *, delete: bool = False) -> dict:
        rule = validate_rule(rule)
        if type(delete) is not bool or (expected is not None and (
                not isinstance(expected, str) or len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected))):
            raise ValueError("Некорректная версия правила")
        if delete and expected is None:
            raise ValueError("Для удаления нужна версия правила")
        payload, revision = _encoded(rule)
        if expected is not None:
            try:
                existing_path = listing_storage_path(self.project, "listing-rules.sqlite3", create=False)
            except FileNotFoundError:
                raise RuleConflict("Правило изменилось. Загрузите его заново.") from None
            if not existing_path.exists():
                raise RuleConflict("Правило изменилось. Загрузите его заново.")
        path = listing_storage_path(self.project, "listing-rules.sqlite3", create=True)
        with closing(sqlite3.connect(path, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            if version == 0 and not tables:
                db.execute("CREATE TABLE rules (source TEXT NOT NULL, platform TEXT NOT NULL, payload TEXT NOT NULL, "
                           "revision TEXT NOT NULL, PRIMARY KEY(source,platform))")
                db.execute("PRAGMA user_version=1")
            elif version != 1 or tables != [("rules",)]:
                raise ValueError("Версия правил не поддерживается")
            key = (rule["source_category"], rule["platform"])
            existing = db.execute("SELECT revision FROM rules WHERE source=? AND platform=?", key).fetchone()
            if (existing[0] if existing else None) != expected:
                raise RuleConflict("Правило изменилось. Загрузите его заново.")
            if delete:
                db.execute("DELETE FROM rules WHERE source=? AND platform=?", key)
                return {"deleted": True}
            if not existing and db.execute("SELECT count(*) FROM rules").fetchone()[0] >= 500:
                raise ValueError("Достигнут лимит правил")
            db.execute("INSERT INTO rules VALUES (?,?,?,?) ON CONFLICT(source,platform) DO UPDATE SET "
                       "payload=excluded.payload,revision=excluded.revision", (*key, payload, revision))
        return {"rule": rule, "revision": revision}


class DemoListingRuleStore:
    """Правила демонстрации существуют только в памяти сервера."""

    def __init__(self, rules=()):
        self._lock = threading.RLock()
        self._rules = {}
        for rule in rules:
            self.change(rule, None)

    def list(self):
        with self._lock:
            return [{"rule": json.loads(payload), "revision": revision}
                    for payload, revision in self._rules.values()]

    def change(self, rule, expected, *, delete=False):
        rule = validate_rule(rule)
        if type(delete) is not bool or (delete and expected is None):
            raise ValueError("Некорректное действие")
        key = (rule["source_category"], rule["platform"])
        payload, revision = _encoded(rule)
        with self._lock:
            current = self._rules.get(key)
            if (current[1] if current else None) != expected:
                raise RuleConflict("Правило изменилось. Загрузите его заново.")
            if delete:
                del self._rules[key]
                return {"deleted": True}
            if not current and len(self._rules) >= 500:
                raise ValueError("Достигнут лимит правил")
            self._rules[key] = (payload, revision)
        return {"rule": rule, "revision": revision}


def prepare_mapped_listings(products, rules: list[dict], request: dict) -> list[dict]:
    keys = {"product_ids", "platforms", "units_per_lot", "lots", "language"}
    if not isinstance(request, dict) or set(request) != keys:
        raise ValueError("Некорректные параметры подготовки")
    ids, platforms = request["product_ids"], request["platforms"]
    if (not isinstance(ids, list) or not ids or any(not isinstance(i, str) or _text(i, 256) != i for i in ids)
            or len(set(ids)) != len(ids) or not isinstance(platforms, list) or not platforms
            or any(p not in PLATFORMS for p in platforms) or len(set(platforms)) != len(platforms)
            or len(ids) * len(platforms) > 100 or request["language"] not in ("ru", "en")
            or any(type(request[k]) is not int or not 1 <= request[k] <= 100000 for k in ("units_per_lot", "lots"))):
        raise ValueError("Некорректные параметры подготовки")
    if not isinstance(products, (list, tuple)) or any(not isinstance(p, Product) for p in products):
        raise ValueError("Каталог недоступен")
    by_id = {p.product_id: p for p in products}
    if len(by_id) != len(products) or any(i not in by_id for i in ids):
        raise ValueError("Товар отсутствует в каталоге")
    by_key = {}
    for entry in rules:
        rule = validate_rule(entry["rule"])
        key = (rule["source_category"], rule["platform"])
        if key in by_key:
            raise ValueError("Повторное сопоставление категории")
        by_key[key] = rule
    missing, items = [], []
    for identity in ids:
        product = by_id[identity]
        for platform in platforms:
            rule = by_key.get((product.category, platform))
            if rule is None:
                key = {"source_category": product.category, "platform": platform}
                if key not in missing:
                    missing.append(key)
                continue
            template = rule["templates"][request["language"]]
            items.append({"product_id": identity, "platform": platform, "category": rule["category"],
                          "source_category": product.category, "units_per_lot": request["units_per_lot"],
                          "lots": request["lots"], "language": request["language"],
                          "translations": rule["templates"], **template})
    if missing:
        raise MissingListingRules(missing)
    return items
