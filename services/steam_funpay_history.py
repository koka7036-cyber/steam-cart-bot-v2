"""Чтение прежних попыток FunPay без доступа к Steam, ASF и данным покупателя."""
from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import chain
from pathlib import Path
import re
import sqlite3
import stat
import time

from services.dashboard_order_read_model import (
    _MAX_LEDGER_BYTES, _MAX_ORDERS_PER_LEDGER, _safe_identifier, _timestamp,
)
from services.legacy_migration_audit import (
    МАКСИМАЛЬНЫЙ_РАЗМЕР_SQLITE_СНИМКА, _идентичность_файла, _ссылка_или_точка_перекрепления,
    прочитать_json_источник,
)
from services.sqlite_trading_read_model import (
    ОшибкаЧтенияСводкиСклада, _СОСТОЯНИЯ_ПРОФИЛЯ_STEAM, _проверить_состав_steam,
    _снимок_склада_steam, _состояние_привязки_обмена,
)
from services.steam_account_inventory_projection import _account, _asset_ids
from services.steam_offer_service import classify_recipient_match
from services.steam_asset_identity import разобрать_идентификатор_единицы, сформировать_идентификатор_единицы


_СТАТУСЫ = {
    "sending": "Отправка начата",
    "delivery_uncertain": "Исход неизвестен",
    "sent": "Предложение отправлено",
    "offer_sent": "Предложение отправлено",
    "offer_pending_confirmation": "Ожидает подтверждения",
    "completion_review": "Проверка завершения",
    "refund_review": "Проверка возврата",
    "completed": "Завершено",
    "delivered": "Выдано",
    "cancelled": "Отменено",
    "refunded": "Возврат",
    "refunded_cancelled": "Возврат",
    "retry_required": "Ожидает решения",
    "review": "На проверке",
}
_ПОПЫТКИ = {"sending", "delivery_uncertain", "sent", "offer_sent", "offer_pending_confirmation"}
_ПРИЧИНЫ_СТАТУСА = {
    "delivery_uncertain": "Результат отправки неизвестен",
    "offer_pending_confirmation": "Нет подтверждения ASF",
    "completion_review": "Нужна сверка завершения",
    "refund_review": "Нужна сверка возврата",
    "retry_required": "Нужно проверить предыдущую попытку",
    "review": "Статус требует уточнения",
}
_ПРИЧИНЫ_СВЕРКИ = {
    ("delivery_uncertain", "wrong_recipient"): "Получатель не совпадает",
    ("delivery_uncertain", "recipient_unverified"): "Получатель не подтверждён",
    ("delivery_uncertain", "asset_count_mismatch"): "Количество карт расходится",
    ("delivery_uncertain", "offer_result_persistence_failed"): "Не удалось сохранить результат обмена",
    ("completion_review", "cache_reconcile_failed"): "Не удалось сверить остатки",
    ("review", "wrong_recipient"): "Получатель не совпадает",
    ("review", "recipient_unverified"): "Получатель не подтверждён",
}
_ОПЛАТА = "Условия оплаты расходятся"
_БЕЗ_НОМЕРА = "В журнале нет номера обмена"
_ПОВТОР = "Повтор номера обмена"
_ПРИВЯЗКА = "Привязка обмена расходится"
_СОСТАВ = "Состав резерва расходится"
_ЯДРО = "Ядро ожидает сверки"
_НЕТ_СВЯЗИ = "Проверьте отметку об обмене"
ОТМЕТКИ_С_ДАТОЙ = frozenset({"Отмечено принятие", "Ручная сверка"})
ОТМЕТКИ_БЕЗ_ДАТЫ = frozenset({"До этой попытки", "Неполная отметка", "Нет привязки", "Нет отметки"})
ПРИЧИНЫ_БЕЗ_ПРИВЯЗКИ = frozenset({_ПОВТОР, _ПРИВЯЗКА, _СОСТАВ, _БЕЗ_НОМЕРА, _НЕТ_СВЯЗИ})
ДОПУСТИМЫЕ_ПРИЧИНЫ = frozenset({
    *_ПРИЧИНЫ_СТАТУСА.values(), *_ПРИЧИНЫ_СВЕРКИ.values(),
    _ОПЛАТА, _БЕЗ_НОМЕРА, _ПОВТОР, _ПРИВЯЗКА, _СОСТАВ, _ЯДРО, _НЕТ_СВЯЗИ,
})
ДОПУСТИМЫЕ_СОСТОЯНИЯ = frozenset(_СТАТУСЫ.values())
ДОПУСТИМАЯ_СВЕРКА = frozenset({"Есть в ядре", "Нет совпадения", "Нужна проверка", "Нет данных"})
МАКСИМУМ_КАРТ = 1_000_000


@dataclass(frozen=True)
class ЗаписьЖурналаFunPay:
    время: int | None
    состояние: str
    карт: int
    сверка: str
    причины: tuple[str, ...] = ()
    отметка: str = "Нет отметки"
    проверено: int | None = None

    @property
    def проверка(self) -> bool:
        return bool(self.причины)


@dataclass(frozen=True)
class СнимокЖурналаFunPay:
    состояние: str
    изменён: int | None
    ядро: str
    есть_пропуски: bool
    записи: tuple[ЗаписьЖурналаFunPay, ...]


@dataclass(frozen=True, repr=False)
class _Попытка:
    заказ: str
    обмен: str | None
    владелец: str
    карты: frozenset[str]
    строка: ЗаписьЖурналаFunPay


def _подпись(path: Path, limit: int):
    if ".." in path.parts:
        raise ValueError
    for parent in reversed(path.absolute().parents):
        if _ссылка_или_точка_перекрепления(parent.lstat()):
            raise ValueError
    info = path.lstat()
    if (_ссылка_или_точка_перекрепления(info) or not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1 or info.st_size > limit):
        raise ValueError
    return _идентичность_файла(info)


def _подпись_ядра(path: Path):
    # Даже mode=ro создаёт WAL/SHM для некоторых баз. Не трогаем незавершённые транзакции.
    signature = _подпись(path, МАКСИМАЛЬНЫЙ_РАЗМЕР_SQLITE_СНИМКА)
    for suffix in ("-wal", "-shm", "-journal"):
        try:
            path.with_name(path.name + suffix).lstat()
        except FileNotFoundError:
            continue
        raise ValueError
    with path.open("rb") as stream:
        header = stream.read(20)
    if header[:16] != b"SQLite format 3\x00" or header[18:20] != b"\x01\x01":
        raise ValueError
    return signature


def _состав(record: dict) -> tuple[str, frozenset[str]]:
    # Получатель, активный аккаунт и сводные списания не устанавливают владельца этого обмена.
    bindings = []
    reservation = record.get("reservation")
    if reservation is not None:
        if not isinstance(reservation, dict):
            raise ValueError
        bindings.append((reservation.get("steamid64"), reservation.get("asset_ids")))
    consumed = record.get("consumed_asset_ids", [])
    if consumed != [] or record.get("consumed_steamid64") is not None:
        bindings.append((record.get("consumed_steamid64"), consumed))
    confirmed = set()
    for owner, values in bindings:
        if not _account(owner) or not isinstance(values, list) or len(values) > МАКСИМУМ_КАРТ:
            raise ValueError
        assets = _asset_ids(values, strict=True)
        if not assets:
            raise ValueError
        confirmed.add((owner, frozenset(assets)))
    if len(confirmed) != 1:
        raise ValueError
    return confirmed.pop()


def _отметка(record: dict, status: str, offer: str | None, count: int, limit: int) -> tuple[str, int | None]:
    """Источник локального наблюдения, без вывода о получателе и фактической выдаче."""
    manual = record.get("manual_recipient_verification")
    automatic = "steam_offer_status" in record or "steam_offer_checked_at" in record
    if not automatic and manual is None:
        return "Нет отметки", None
    if not offer:
        return "Нет привязки", None

    def valid(value):
        return type(value) is int and 0 < value <= limit

    sent = record.get("trade_offer_created_at")
    reservation = record.get("reservation") or {}
    reserved = reservation.get("created_at")
    started = record.get("delivery_attempt_started_at")
    attempts = record.get("delivery_attempts", 1)
    if (not valid(sent) or type(attempts) is not int or attempts < 1
            or ("created_at" in reservation and not valid(reserved))
            or ((attempts > 1 or "delivery_attempt_started_at" in record) and not valid(started))):
        return "Неполная отметка", None
    if sent < (started or 0) or (started or sent) < (reserved or 0):
        return "Нет привязки", None

    checked = record.get("steam_offer_checked_at")
    if automatic and (record.get("steam_offer_status") != "accepted" or not valid(checked)):
        return "Неполная отметка", None
    if manual is not None:
        # В старом формате оператор записывает отдельно сверенные данные о получателе и числе карт.
        if (not isinstance(manual, dict) or manual.get("source") != "steam_offer_history"
                or not valid(manual.get("verified_at"))):
            return "Неполная отметка", None
        partner = classify_recipient_match(record.get("expected_steam_partner_id"), manual.get("partner_id"))
        if (status != "completed" or reservation or type(manual.get("asset_count")) is not int
                or manual["asset_count"] != count or partner != "same_profile"
                or (automatic and manual["verified_at"] < checked)):
            return "Нет привязки", None
        label, observed = "Ручная сверка", manual["verified_at"]
    else:
        label, observed = "Отмечено принятие", checked

    if observed < sent:
        return "До этой попытки", None
    if (status not in {"completed", "delivery_uncertain", "completion_review"}
            or (attempts > 1 and observed == sent)):
        return "Нет привязки", None
    return label, observed


def _попытка(key: str, record: dict, offer: str | None, limit: int) -> _Попытка | None:
    status = record.get("status")
    if not isinstance(status, str) or status not in _СТАТУСЫ:
        status = "review"
    attempts = record.get("delivery_attempts")
    if not (status in _ПОПЫТКИ or offer or record.get("consumed_asset_ids")
            or _timestamp(record.get("delivery_attempt_started_at"))
            or _timestamp(record.get("trade_offer_created_at"))
            or (type(attempts) is int and attempts > 0)):
        return None
    if not _safe_identifier(key) or record.get("key", key) != key:
        raise ValueError
    number = record.get("funpay_order_number")
    if number is not None and (not isinstance(number, str) or not re.fullmatch(r"[a-zA-Z0-9]{4,24}", number)
                               or key != "fp-order-" + number.upper()):
        raise ValueError
    order = key.removeprefix("fp-order-") if re.fullmatch(r"fp-order-[A-Z0-9]{4,24}", key) else key
    owner, cards = _состав(record)
    # При возврате резерва бот убирает номер предложения, но сохраняет даты прошлой попытки.
    # Более поздний резерв того же заказа может принадлежать другому аккаунту.
    reserved = _timestamp((record.get("reservation") or {}).get("created_at"))
    sent = _timestamp(record.get("trade_offer_created_at"))
    started = _timestamp(record.get("delivery_attempt_started_at"))
    if not offer and record.get("status") == "reserved":
        raise ValueError
    created = (sent or started) if offer else (started or sent)
    created = created or _timestamp(record.get("updated_at"))
    if reserved and created and created < reserved:
        raise ValueError
    label, observed = _отметка(record, status, offer, len(cards), limit)
    reasons = []
    if status in _ПРИЧИНЫ_СТАТУСА:
        code = record.get("manual_review_reason")
        checked = record.get("steam_offer_checked_at")
        # Проверки получателя до отправки могут не иметь отметки. При повторе нельзя наследовать
        # вывод о получателе из записи с неоднозначной датой.
        current = ("steam_offer_checked_at" not in record or
                   (type(checked) is int and max(reserved or 0, started or 0, sent or 0, 1) <= checked <= limit
                    and (attempts in (None, 1) or observed is not None)))
        detail = _ПРИЧИНЫ_СВЕРКИ.get((status, code)) if current and isinstance(code, str) else None
        reasons.append(detail or _ПРИЧИНЫ_СТАТУСА[status])
    if record.get("payment_terms_mismatch") is True:
        reasons.append(_ОПЛАТА)
    if not offer and status in {"sent", "offer_sent", "offer_pending_confirmation"}:
        reasons.append(_БЕЗ_НОМЕРА)
    if not reasons and label != "Нет отметки" and observed is None:
        reasons.append(_НЕТ_СВЯЗИ)
    return _Попытка(order, offer, owner, cards, ЗаписьЖурналаFunPay(
        created, _СТАТУСЫ[status], len(cards), "Нет данных", tuple(reasons), label, observed,
    ))


def _выбрать(orders: dict, owner: str, limit: int) -> tuple[list[_Попытка], bool]:
    selected = []
    gaps = False
    # Сначала сверяем повторы во всём файле. Иначе один обмен окажется у разных владельцев.
    offers: dict[str, _Попытка | None] = {}
    for key, record in orders.items():
        if not isinstance(record, dict):
            gaps = True
            continue
        raw = record.get("steam_trade_offer_id")
        if raw is not None and (type(raw) not in (int, str) or not re.fullmatch(r"[1-9][0-9]{0,31}", str(raw))):
            gaps = True
            continue
        offer = str(raw) if raw is not None else None
        try:
            attempt = _попытка(key, record, offer, limit)
        except ValueError:
            gaps = True
            if offer:
                offers[offer] = None
            continue
        if not attempt:
            continue
        if not offer:
            if attempt.владелец == owner:
                selected.append(attempt)
            continue
        if offer in offers:
            gaps = True
            previous = offers[offer]
            if not previous or previous.владелец != attempt.владелец or previous.карты != attempt.карты:
                offers[offer] = None
                continue
            reasons = tuple(dict.fromkeys((*previous.строка.причины, *attempt.строка.причины, _ПОВТОР)))
            repeated = (previous, attempt)
            mark = "Нет привязки" if any(item.строка.отметка != "Нет отметки" for item in repeated) else "Нет отметки"
            attempt = max(repeated, key=lambda item: item.строка.время or 0)
            attempt = replace(attempt, строка=replace(attempt.строка, причины=reasons, сверка="Нужна проверка",
                                                      отметка=mark, проверено=None))
        offers[offer] = attempt
    selected.extend(entry for entry in offers.values() if entry and entry.владелец == owner)
    selected.sort(key=lambda item: item.строка.время or 0, reverse=True)
    return selected, gaps


def _сверить(db: sqlite3.Connection, attempt: _Попытка) -> ЗаписьЖурналаFunPay:
    record = attempt.строка

    def disputed(*reasons: str) -> ЗаписьЖурналаFunPay:
        result = replace(record, сверка="Нужна проверка", причины=record.причины + reasons)
        if record.проверено is not None and (_ПРИВЯЗКА in reasons or _СОСТАВ in reasons):
            return replace(result, отметка="Нет привязки", проверено=None)
        return result

    if attempt.строка.сверка == "Нужна проверка":
        return record
    if attempt.обмен and db.execute("""
        SELECT 1 FROM delivery_attempts WHERE external_provider = 'steam_trade_offer'
          AND external_reference = ? AND external_provider <> '' AND external_reference <> ''
          AND (order_platform <> 'FunPay' OR order_id <> ?) LIMIT 1
    """, (attempt.обмен, attempt.заказ)).fetchone():
        return disputed(_ПРИВЯЗКА)
    row = db.execute("""
        SELECT d.external_provider, d.external_reference, d.state AS delivery_state,
               r.reservation_id, r.unit_count, r.state, o.state AS order_state,
               r.order_platform = o.platform AND r.order_id = o.order_id
               AND r.product_id = o.product_id AND r.quantity = o.quantity
               AND (SELECT count(*) FROM audit_log a WHERE a.order_platform = o.platform
                    AND a.order_id = o.order_id AND a.action = 'delivery_started') = 1
               AND (SELECT count(*) FROM audit_log a WHERE a.order_platform = o.platform
                    AND a.order_id = o.order_id AND a.action = 'delivery_external_reference_attached')
                   = (d.external_provider <> '') AS matches
        FROM delivery_attempts d
        LEFT JOIN reservations r ON r.reservation_id = d.reservation_id
        LEFT JOIN orders o ON o.platform = d.order_platform AND o.order_id = d.order_id
        WHERE d.order_platform = 'FunPay' AND d.order_id = ?
    """, (attempt.заказ,)).fetchone()
    if not row:
        return replace(record, сверка="Нет совпадения")
    if (not row["matches"]
            or (row["state"], row["order_state"], row["delivery_state"]) not in _СОСТОЯНИЯ_ПРОФИЛЯ_STEAM):
        raise ValueError
    provider, reference = row["external_provider"], row["external_reference"]
    _состояние_привязки_обмена(provider, reference)
    reasons = []
    if provider and (provider != "steam_trade_offer" or (attempt.обмен and reference != attempt.обмен)):
        reasons.append(_ПРИВЯЗКА)
    if type(row["unit_count"]) is not int or not 1 <= row["unit_count"] <= МАКСИМУМ_КАРТ:
        raise ValueError
    units = db.execute("""
        SELECT ru.unit_id, u.product_id = r.product_id AND u.reservation_id IS r.reservation_id
               AND u.state = r.state AND u.order_platform IS r.order_platform AND u.order_id IS r.order_id AS matches
        FROM reservations r JOIN reservation_units ru ON ru.reservation_id = r.reservation_id
        LEFT JOIN inventory_units u ON u.unit_id = ru.unit_id
        WHERE r.reservation_id = ? ORDER BY ru.unit_id
    """, (row["reservation_id"],))
    first = next(units, None)
    if not first:
        raise ValueError
    owner = разобрать_идентификатор_единицы(first["unit_id"]).steamid64
    expected = {сформировать_идентификатор_единицы(attempt.владелец, asset) for asset in attempt.карты}
    extra = _проверить_состав_steam(chain((first,), units), owner, row["unit_count"], expected)
    if extra or len(expected) != row["unit_count"]:
        reasons.append(_СОСТАВ)
    if row["state"] == "manual_review":
        reasons.append(_ЯДРО)
    return disputed(*reasons) if reasons else replace(record, сверка="Есть в ядре")


def _сверить_с_ядром(path: Path, attempts: list[_Попытка]) -> tuple[str, tuple[ЗаписьЖурналаFunPay, ...]]:
    rows = tuple(attempt.строка for attempt in attempts)
    if not attempts:
        return "не_проверялось", rows
    try:
        before = _подпись_ядра(path)
    except FileNotFoundError:
        return "нет_файла", rows
    except (OSError, ValueError):
        return "ошибка", rows
    try:
        with _снимок_склада_steam(path) as db:
            if db is None:
                raise ValueError
            checked = tuple(_сверить(db, attempt) for attempt in attempts)
        if before != _подпись_ядра(path):
            raise ValueError
        return "доступно", checked
    except (OSError, sqlite3.Error, TypeError, ValueError, ОшибкаЧтенияСводкиСклада):
        return "ошибка", rows


def прочитать_журнал_funpay(путь_журнала: Path, путь_ядра: Path, владелец: str) -> СнимокЖурналаFunPay:
    """Возвращает только обезличенные данные, не объединяя их с выдачами ядра."""
    if not _account(владелец):
        raise ValueError("Не подтверждён владелец профиля Steam")
    failure = СнимокЖурналаFunPay("ошибка", None, "не_проверялось", False, ())
    try:
        before = _подпись(путь_журнала, _MAX_LEDGER_BYTES)
    except FileNotFoundError:
        return replace(failure, состояние="нет_файла")
    except (OSError, ValueError):
        return failure
    try:
        data, _ = прочитать_json_источник(путь_журнала, "orders")
        orders = data.get("orders") if isinstance(data, dict) else None
        if not isinstance(orders, dict) or len(orders) > _MAX_ORDERS_PER_LEDGER:
            raise ValueError
        modified = _timestamp(before[-1] // 1_000_000_000)
        attempts, gaps = _выбрать(orders, владелец, min(modified or 0, int(time.time())))
        core, rows = _сверить_с_ядром(путь_ядра, attempts)
        if before != _подпись(путь_журнала, _MAX_LEDGER_BYTES):
            raise ValueError
        return СнимокЖурналаFunPay("готов", modified, core, gaps, rows)
    except (OSError, TypeError, ValueError, RecursionError):
        return failure
