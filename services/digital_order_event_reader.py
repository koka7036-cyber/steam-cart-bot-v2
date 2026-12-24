"""Чтение сохранённого события оплаты Playerok для диагностики.

Событие подтверждает только наличие записи в inbox. Оно не подтверждает
число продаж, текущий статус площадки или разрешение на резерв и выдачу.
"""
from __future__ import annotations

from contextlib import closing
import os
from pathlib import Path
import re
import sqlite3
import stat
import time

from services.playerok_event_adapter import безопасный_тип_playerok
from services.sqlite_trading_store import ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ
from services.trading_core import ТорговоеСобытие


class ОшибкаЧтенияСобытияОплаты(RuntimeError):
    """База недоступна или её схема и записи не подтверждены."""


def _plain_database(path: Path):
    if str(path).startswith("\\\\"):
        raise ValueError("Сетевая база не поддерживается")
    for part in reversed((path, *path.parents)):
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Ссылки на базу не поддерживаются")
        if part != path and not stat.S_ISDIR(info.st_mode):
            raise ValueError("Недопустимый каталог базы")
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("База должна быть обычным файлом")
    return info


def прочитать_событие_оплаты_playerok(
    db_path: str | Path, deal_id: str,
) -> ТорговоеСобытие | None:
    """Прочитать однозначное событие оплаты без захвата очереди.

    При более позднем событии с неоплаченным или неизвестным статусом
    результат не возвращается. Данные события необходимо отдельно сверить
    с журналом сделки и доверенным источником количества продаж.
    """
    if not isinstance(deal_id, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", deal_id, re.ASCII):
        raise ValueError("Некорректный ID сделки Playerok")
    path = Path(os.path.abspath(os.fspath(db_path)))
    try:
        try:
            before = _plain_database(path)
        except FileNotFoundError:
            return None
        deadline = time.monotonic() + 2.0
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only = ON")
            db.execute("PRAGMA trusted_schema = OFF")
            db.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
            db.execute("BEGIN")
            if db.execute("PRAGMA user_version").fetchone()[0] != ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ:
                raise ValueError("Версия базы не подтверждена")
            table = db.execute(
                "SELECT type FROM sqlite_master WHERE name = ?",
                ("marketplace_events",),
            ).fetchone()
            if table is None or table["type"] != "table":
                raise ValueError("Таблица событий не подтверждена")
            rows = db.execute(
                "SELECT event_id, event_type, idempotency_key, order_id, state "
                "FROM marketplace_events WHERE source = ? AND order_id = ? "
                "ORDER BY receipt_id DESC LIMIT 101",
                ("Playerok", deal_id),
            ).fetchall()
        after = _plain_database(path)
        if not os.path.samestat(before, after):
            raise ValueError("База изменилась во время чтения")
        if len(rows) > 100:
            return None
        payments = []
        for row in rows:
            event_id, kind, key, order_id, state = tuple(row)
            if (not isinstance(event_id, str) or not re.fullmatch(r"[0-9a-f]{64}", event_id, re.ASCII)
                    or key != f"Playerok:{event_id}" or order_id != deal_id
                    or безопасный_тип_playerok(kind) is None
                    or state not in {"pending", "processing", "processed", "manual_review"}):
                return None
            status = kind.split(":", 1)[1]
            if status in {"sent", "confirmed", "rolled_back", "problem", "problem_resolved"}:
                # Поздняя доставка старого события оплаты не отменяет завершение или спор.
                return None
            if kind == "item_paid:paid":
                payments.append(ТорговоеСобытие("Playerok", event_id, kind, key, order_id))
            elif not payments and status != "paid":
                # Более поздняя запись не подтверждает сохранение оплаченного состояния.
                return None
        return payments[0] if len(payments) == 1 else None
    except (OSError, sqlite3.Error, TypeError, ValueError) as exc:
        raise ОшибкаЧтенияСобытияОплаты("Локальная очередь Playerok недоступна или повреждена") from exc
