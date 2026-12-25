"""История локальных предложений цен. Публикация цен отсутствует."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import threading
from urllib.parse import parse_qs, urlencode

from log_redaction import redact_text
from services.listing_storage import listing_storage_path
from services.platform_pricing_http import parse_query, validate_response

_MAX_BYTES = 512 * 1024
_MAX_ENTRIES = 1000


def _query(query):
    if type(query) is not str or len(query) > 2048 or not query.isascii():
        raise ValueError("Некорректные параметры расчёта")
    limit, mode, _, fees, _, _ = parse_query(query)
    values = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=8)
    values["limit"] = [str(limit)]
    normalized = urlencode(sorted((key, value[0]) for key, value in values.items()))
    return normalized, limit, mode, fees


def _encode(preview, query):
    query, limit, mode, fees = _query(query)
    preview = validate_response(preview, limit, mode, fees)
    from services.platform_pricing_http import parse_product_filter
    product_id = parse_product_filter(query)
    if product_id is not None and any(row["товар_id"] != product_id for row in preview["строки"]):
        raise ValueError("Расчёт относится к другому товару")
    def check_text(value):
        if isinstance(value, str) and (redact_text(value) != value or re.search(r"(?i)\b(?:token|password|secret|api[_-]?key|authorization)\s*[:=]\s*\S+", value)):
            raise ValueError("Расчёт содержит закрытые сведения")
        if isinstance(value, dict):
            for item in value.values():
                check_text(item)
        if isinstance(value, list):
            for item in value:
                check_text(item)
    check_text(preview)
    payload = json.dumps({"query": query, "preview": preview}, ensure_ascii=False,
                         sort_keys=True, separators=(",", ":"), allow_nan=False)
    if len(payload.encode("utf-8")) > _MAX_BYTES:
        raise ValueError("Расчёт превышает допустимый размер")
    return payload, sha256(payload.encode("utf-8")).hexdigest()


def _decode(payload, revision):
    if type(payload) is not str or len(payload.encode("utf-8")) > _MAX_BYTES:
        raise ValueError("Запись истории повреждена")
    data = json.loads(payload)
    if type(data) is not dict or set(data) != {"query", "preview"}:
        raise ValueError("Запись истории повреждена")
    encoded, digest = _encode(data["preview"], data["query"])
    if encoded != payload or digest != revision:
        raise ValueError("Контрольная сумма истории не совпадает")
    return data


def _summary(identity, created_at, revision, data):
    return {"id": identity, "created_at": created_at, "revision": revision,
            "mode": data["preview"]["режим"], "row_count": len(data["preview"]["строки"]),
            "truncated": data["preview"]["обрезано"]}


def _changes(before, after):
    def index(rows):
        return {(r["товар_id"], r["площадка"]): r for r in rows}
    old, new = index(before), index(after)
    changes = []
    for key in sorted(old.keys() | new.keys()):
        if key not in old or key not in new:
            changes.append({"product_id": key[0], "platform": key[1],
                            "action": "добавлен" if key in new else "удалён", "fields": [],
                            "before": old[key]["предложенная_цена"] if key in old else None,
                            "before_currency": old[key]["валюта"] if key in old else None})
        else:
            fields = sorted(f for f in old[key].keys() | new[key].keys()
                            if old[key].get(f) != new[key].get(f))
            changes.append({"product_id": key[0], "platform": key[1],
                            "action": "изменён" if fields else "без изменений", "fields": fields,
                            "before": old[key]["предложенная_цена"],
                            "before_currency": old[key]["валюта"]})
    return changes


def _detail(record, previous):
    identity, created_at, revision, payload = record
    data = _decode(payload, revision)
    from services.platform_pricing_http import parse_product_filter
    prior = _decode(previous[3], previous[2]) if previous else None
    comparable = bool(prior and parse_product_filter(prior["query"]) == parse_product_filter(data["query"])
                      and prior["preview"]["лимит"] == data["preview"]["лимит"])
    rows = data["preview"]["строки"]
    old = prior["preview"]["строки"] if comparable else []
    return {**_summary(identity, created_at, revision, data), "query": data["query"],
            "rows": rows, "changes": _changes(old, rows) if comparable or prior is None else [],
            "comparison_available": comparable}


def _identity(identity):
    if type(identity) is not int or not 1 <= identity <= _MAX_ENTRIES:
        raise ValueError("Некорректный номер записи")


def _schema(db, create=False):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    if create and version == 0 and not tables:
        db.execute("CREATE TABLE proposals (id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, "
                   "revision TEXT NOT NULL, payload TEXT NOT NULL)")
        db.execute("PRAGMA user_version=1")
    elif version != 1 or tables != [("proposals",)]:
        raise ValueError("Версия истории расчётов не поддерживается")


class PricingProposalHistory:
    """Сохраняет только результат серверного расчёта, переданный вызывающим кодом."""
    def __init__(self, project: Path):
        self.project = project

    def _path(self, create=False):
        return listing_storage_path(self.project, "pricing-proposal-history.sqlite3", create=create)

    def append(self, preview, query):
        payload, revision = _encode(preview, query)
        data = _decode(payload, revision)
        path = self._path(create=True)
        with closing(sqlite3.connect(path, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            _schema(db, create=True)
            last = db.execute("SELECT id,created_at,revision,payload FROM proposals ORDER BY id DESC LIMIT 1").fetchone()
            if last:
                _decode(last[3], last[2])
                if last[2] == revision:
                    return {**_summary(*last[:3], data), "created": False}
            if db.execute("SELECT count(*) FROM proposals").fetchone()[0] >= _MAX_ENTRIES:
                raise ValueError("История расчётов заполнена")
            created_at = datetime.now(timezone.utc).isoformat()
            cursor = db.execute("INSERT INTO proposals(created_at,revision,payload) VALUES (?,?,?)",
                                (created_at, revision, payload))
            return {**_summary(cursor.lastrowid, created_at, revision, data), "created": True}

    def _read_path(self):
        try:
            path = self._path()
        except FileNotFoundError:
            return None
        return path if path.exists() else None

    def list(self):
        path = self._read_path()
        if path is None:
            return []
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
            _schema(db)
            rows = db.execute("SELECT id,created_at,revision,payload FROM proposals ORDER BY id DESC LIMIT 50").fetchall()
        return [_summary(i, t, r, _decode(p, r)) for i, t, r, p in rows]

    def get(self, identity):
        _identity(identity)
        path = self._read_path()
        if path is None:
            return None
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
            _schema(db)
            record = db.execute("SELECT id,created_at,revision,payload FROM proposals WHERE id=?", (identity,)).fetchone()
            if not record:
                return None
            previous = db.execute("SELECT id,created_at,revision,payload FROM proposals WHERE id < ? "
                                  "ORDER BY id DESC LIMIT 1", (identity,)).fetchone()
        return _detail(record, previous)


class DemoPricingProposalHistory:
    """Изолированная история демонстрации в памяти."""
    def __init__(self):
        self._records = []
        self._lock = threading.RLock()

    def append(self, preview, query):
        payload, revision = _encode(preview, query)
        data = _decode(payload, revision)
        with self._lock:
            if self._records and self._records[-1][2] == revision:
                return {**_summary(*self._records[-1][:3], data), "created": False}
            if len(self._records) >= _MAX_ENTRIES:
                raise ValueError("История расчётов заполнена")
            record = (len(self._records) + 1, datetime.now(timezone.utc).isoformat(), revision, payload)
            self._records.append(record)
            return {**_summary(*record[:3], data), "created": True}

    def list(self):
        with self._lock:
            return [_summary(i, t, r, _decode(p, r)) for i, t, r, p in reversed(self._records[-50:])]

    def get(self, identity):
        _identity(identity)
        with self._lock:
            if identity > len(self._records):
                return None
            record = self._records[identity - 1]
            return _detail(record, self._records[identity - 2] if identity > 1 else None)
