"""Read-only unified order projection for the local management dashboard."""
from __future__ import annotations

from dataclasses import dataclass, replace
import json
import math
from pathlib import Path
import re
from typing import Any

from playerok_orders import normalize_orders_for_reading
from services.steam_offer_service import normalize_steam_account_id
from services.trading_core import (
    СостояниеЗаказа, СОСТОЯНИЯ_ЗАКАЗА_В_РАБОТЕ, ФИЛЬТР_ЗАКАЗОВ_В_РАБОТЕ,
)


_MAX_ORDERS = 100
_MAX_LEDGER_BYTES = 8 * 1024 * 1024
_MAX_ORDERS_PER_LEDGER = 10_000
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_URL_OR_SECRET = re.compile(r"https?://|\b(?:token|access_token|session|cookie|jwt)\s*[=:]", re.IGNORECASE)
_FUNPAY_STATES = frozenset({
    "awaiting_input", "input_received", "reserved", "sending", "sent",
    "delivery_uncertain", "completed", "delivered", "cancelled", "refunded",
    "refunded_cancelled", "refund_review", "review", "retry_required",
    "completion_review", "unknown",
})
_PLAYEROK_PLATFORM_STATES = frozenset({
    "unknown", "paid", "pending", "sent", "confirmed", "rolled_back",
    "problem", "problem_resolved",
})
_PLAYEROK_FULFILLMENT_STATES = frozenset({
    "unknown", "awaiting_trade_url", "manual_review", "needs_review",
    "awaiting_payment", "sent", "confirmed", "rolled_back", "problem",
    "problem_resolved",
})
_FUNPAY_TO_CORE_STATE = {
    "awaiting_input": "paid",
    "input_received": "processing",
    "reserved": "reserved",
    "sending": "sending",
    "sent": "sending",
    "delivery_uncertain": "delivery_uncertain",
    "completed": "completed",
    "delivered": "delivered",
    "cancelled": "cancelled",
    "refunded": "refunded",
    "refunded_cancelled": "refunded",
    "refund_review": "manual_review",
    "review": "manual_review",
    "retry_required": "manual_review",
    "completion_review": "manual_review",
    "unknown": "manual_review",
}
_PLAYEROK_TO_CORE_STATE = {
    "awaiting_payment": "awaiting_payment",
    "awaiting_trade_url": "paid",
    "manual_review": "manual_review",
    "needs_review": "manual_review",
    "sent": "sending",
    "confirmed": "completed",
    "rolled_back": "refunded",
    "problem": "manual_review",
    "problem_resolved": "manual_review",
    "unknown": "manual_review",
}
_CORE_STATES = frozenset(item.value for item in СостояниеЗаказа)
_ПРИЧИНА_НЕ_СОХРАНЕНА = "Причина ручной проверки в журнале не сохранена"
_ПРИЧИНА_РАСХОЖДЕНИЯ_ЯДРА = "Состояния торгового ядра и журнала площадки расходятся"
_ПРИЧИНА_РАСХОЖДЕНИЯ_КОЛИЧЕСТВА_FUNPAY = "Количество в торговом ядре и журнале FunPay расходится"
_ПРИЧИНА_КОЛИЧЕСТВО_НЕ_ПОДТВЕРЖДЕНО = "Количество заказа FunPay не подтверждено"
_ПРИЧИНЫ_FUNPAY = {
    "wrong_recipient": "Получатель Steam не совпадает с ожидаемым",
    "recipient_unverified": "Получатель Steam не подтверждён",
    "asset_count_mismatch": "Количество переданных активов не совпало с резервом",
    "cache_reconcile_failed": "Не удалось согласовать склад после Steam-обмена",
    "offer_result_persistence_failed": "Не удалось сохранить результат Steam-обмена",
    "payment_terms_mismatch": "Условия повторного события FunPay расходятся с сохранённым заказом",
    "missing_order_number": "В событии FunPay отсутствует стабильный номер заказа",
    "unsupported_quantity": "Количество товара не поддерживается автоматической выдачей",
    "funpay_lot_unverified": "Лот FunPay не подтверждён",
}
_ПРИЧИНЫ_PLAYEROK = frozenset({
    "Конфликт ID товара или количества в заказе Playerok",
    "На площадке зарегистрирована проблема сделки",
    "Площадка сообщила об устранении проблемы; нужна ручная проверка",
    "Статус сделки Playerok не подтверждён",
    "Состояния площадки и выдачи конфликтуют",
    "Товар или количество заказа Playerok не сопоставлены",
})
_БЕЗОПАСНЫЕ_ПРИЧИНЫ = frozenset({
    _ПРИЧИНА_НЕ_СОХРАНЕНА, _ПРИЧИНА_РАСХОЖДЕНИЯ_ЯДРА,
    _ПРИЧИНА_РАСХОЖДЕНИЯ_КОЛИЧЕСТВА_FUNPAY,
    _ПРИЧИНА_КОЛИЧЕСТВО_НЕ_ПОДТВЕРЖДЕНО,
    *_ПРИЧИНЫ_FUNPAY.values(), *_ПРИЧИНЫ_PLAYEROK,
})
_FUNPAY_СОСТОЯНИЯ_ПРОВЕРКИ = frozenset({
    "delivery_uncertain", "refund_review", "review", "retry_required",
    "completion_review", "unknown",
})
_FUNPAY_АКТИВНЫЕ_СОСТОЯНИЯ_ПОЛУЧАТЕЛЯ = frozenset({
    "awaiting_input", "input_received", "reserved", "sending", "sent",
    "delivery_uncertain", "refund_review", "review", "retry_required",
    "completion_review", "unknown",
})
_ПРОВЕРКИ_ПОЛУЧАТЕЛЯ = frozenset({
    "operator_attested", "unverified", "mismatch_recorded",
})


@dataclass(frozen=True)
class ЗаписьСнимкаЗаказа:
    """Общая безопасная строка заказа без покупателя, чата или торговых ссылок."""

    площадка: str
    заказ_id: str
    товар_id: str | None
    количество: int | None
    состояние: str
    ревизия: int | None
    источник: str = "sqlite_core"
    состояние_площадки: str | None = None
    состояние_выдачи: str | None = None
    обновлено: int | None = None
    причина: str | None = None
    проверка_получателя: str | None = None

    def __post_init__(self) -> None:
        for value in (self.площадка, self.заказ_id):
            if not _safe_identifier(value):
                raise ValueError("Идентификаторы снимка заказа не подтверждены")
        if self.товар_id is not None and not _safe_identifier(self.товар_id):
            raise ValueError("Идентификатор товара снимка не подтверждён")
        if self.количество is not None and (
            isinstance(self.количество, bool)
            or not isinstance(self.количество, int)
            or self.количество < 1
        ):
            raise ValueError("Количество снимка заказа не подтверждено")
        if self.состояние not in _CORE_STATES:
            raise ValueError("Состояние снимка заказа не подтверждено")
        if self.ревизия is not None and (
            isinstance(self.ревизия, bool)
            or not isinstance(self.ревизия, int)
            or self.ревизия < 1
        ):
            raise ValueError("Ревизия снимка заказа не подтверждена")
        if self.источник not in {
            "sqlite_core", "funpay_ledger", "playerok_ledger",
            "sqlite_core+funpay_ledger", "sqlite_core+playerok_ledger",
        }:
            raise ValueError("Источник снимка заказа не подтверждён")
        if self.состояние_площадки is not None and not _safe_identifier(self.состояние_площадки):
            raise ValueError("Состояние площадки не подтверждено")
        if self.состояние_выдачи is not None and not _safe_identifier(self.состояние_выдачи):
            raise ValueError("Состояние выдачи не подтверждено")
        if self.обновлено is not None and (
            isinstance(self.обновлено, bool)
            or not isinstance(self.обновлено, int)
            or self.обновлено <= 0
        ):
            raise ValueError("Время изменения заказа не подтверждено")
        if self.причина is not None and (
            not isinstance(self.причина, str)
            or self.причина not in _БЕЗОПАСНЫЕ_ПРИЧИНЫ
        ):
            raise ValueError("Причина заказа не входит в безопасный список")
        if self.проверка_получателя is not None and (
            not isinstance(self.проверка_получателя, str)
            or self.проверка_получателя not in _ПРОВЕРКИ_ПОЛУЧАТЕЛЯ
            or self.площадка not in {"FunPay", "FunPay (демо)"}
        ):
            raise ValueError("Проверка получателя не входит в безопасный список")


def _safe_identifier(value: Any) -> bool:
    return (
        isinstance(value, str)
        and bool(value.strip())
        and len(value) <= 256
        and _CONTROL_CHARS.search(value) is None
        and _URL_OR_SECRET.search(value) is None
    )


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("В журнале повторяется ключ JSON")
        result[key] = value
    return result


def _read_ledger(path: str | Path, source: str) -> dict:
    target = Path(path).expanduser()
    try:
        if target.is_symlink():
            raise ValueError
        if not target.exists():
            return {"orders": {}}
        if not target.is_file() or target.stat().st_size > _MAX_LEDGER_BYTES:
            raise ValueError
        with target.open("rb") as handle:
            raw = handle.read(_MAX_LEDGER_BYTES + 1)
        if len(raw) > _MAX_LEDGER_BYTES:
            raise ValueError
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys)
        if source == "playerok_ledger":
            safe_data = normalize_orders_for_reading(data)
            if len(safe_data["orders"]) > _MAX_ORDERS_PER_LEDGER:
                raise ValueError
            return safe_data
        if not isinstance(data, dict) or not isinstance(data.get("orders"), dict):
            raise ValueError
        if len(data["orders"]) > _MAX_ORDERS_PER_LEDGER:
            raise ValueError
        return data
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError, TypeError, ValueError):
        marketplace = "Playerok" if source == "playerok_ledger" else "FunPay"
        raise ValueError(f"Локальный журнал {marketplace} недоступен или повреждён") from None


def _timestamp(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        numeric = float(value)
    except (OverflowError, TypeError, ValueError):
        return None
    if not math.isfinite(numeric) or numeric <= 0 or numeric > 9_999_999_999:
        return None
    return int(numeric)


def _funpay_recipient_status(status: str, record: dict[str, Any]) -> str | None:
    """Return a safe operator-attestation summary, never actual offer verification."""
    if status not in _FUNPAY_АКТИВНЫЕ_СОСТОЯНИЯ_ПОЛУЧАТЕЛЯ:
        return None

    reason = record.get("manual_review_reason")
    if reason == "wrong_recipient":
        return "mismatch_recorded"
    if reason == "recipient_unverified":
        return "unverified"

    evidence = record.get("expected_recipient_verification")
    if not isinstance(evidence, dict):
        return "unverified"
    verified_by = evidence.get("verified_by")
    verified_at = evidence.get("verified_at")
    expected = record.get("expected_steam_partner_id")
    attested = evidence.get("expected_partner_id")
    if (
        evidence.get("source") != "admin_independent_attestation"
        or isinstance(verified_by, bool) or not isinstance(verified_by, int) or verified_by <= 0
        or isinstance(verified_at, bool) or not isinstance(verified_at, int) or verified_at <= 0
        or not isinstance(expected, str) or not isinstance(attested, str)
    ):
        return "unverified"
    expected_id = normalize_steam_account_id(expected)
    attested_id = normalize_steam_account_id(attested)
    return "operator_attested" if expected_id and expected_id == attested_id else "unverified"


def _funpay_orders(path: str | Path) -> tuple[ЗаписьСнимкаЗаказа, ...]:
    ledger = _read_ledger(path, "funpay_ledger")
    rows = []
    for key, record in ledger["orders"].items():
        if not _safe_identifier(key) or not isinstance(record, dict):
            raise ValueError("Журнал FunPay содержит неподтверждённую запись")
        order_id = record.get("funpay_order_number") or key
        if not _safe_identifier(order_id):
            raise ValueError("Журнал FunPay содержит неподтверждённый ID заказа")
        order_id = order_id.strip().upper() if record.get("funpay_order_number") else order_id
        if record.get("key") is not None and record["key"] != key:
            raise ValueError("Журнал FunPay содержит несовпадающий ID заказа")
        order_number = record.get("funpay_order_number")
        if order_number is not None and (
            not isinstance(order_number, str)
            or not order_number.strip()
            or key != f"fp-order-{order_number.strip().upper()}"
        ):
            raise ValueError("Журнал FunPay содержит несовпадающий номер заказа")
        status = record.get("status", "unknown")
        if not isinstance(status, str) or status not in _FUNPAY_STATES:
            status = "unknown"
        quantity = record.get("quantity")
        quantity_cause = None
        if quantity is not None and (
            isinstance(quantity, bool)
            or not isinstance(quantity, int)
            or quantity < 1
            or quantity > 999_999_999
        ):
            quantity = None
            status = "review"
            quantity_cause = _ПРИЧИНА_КОЛИЧЕСТВО_НЕ_ПОДТВЕРЖДЕНО
        elif quantity is not None and quantity > 100:
            status = "review"
            quantity_cause = _ПРИЧИНЫ_FUNPAY["unsupported_quantity"]
        reason_code = record.get("manual_review_reason")
        cause = (
            _ПРИЧИНЫ_FUNPAY.get(reason_code)
            if status in _FUNPAY_СОСТОЯНИЯ_ПРОВЕРКИ and isinstance(reason_code, str)
            else None
        )
        if cause is None:
            cause = quantity_cause
        if cause is None and status in _FUNPAY_СОСТОЯНИЯ_ПРОВЕРКИ:
            cause = _ПРИЧИНА_НЕ_СОХРАНЕНА
        rows.append(ЗаписьСнимкаЗаказа(
            площадка="FunPay",
            заказ_id=order_id,
            товар_id=None,
            количество=quantity,
            состояние=_FUNPAY_TO_CORE_STATE[status],
            ревизия=None,
            источник="funpay_ledger",
            состояние_выдачи=status,
            обновлено=_timestamp(record.get("updated_at")),
            причина=cause,
            проверка_получателя=_funpay_recipient_status(status, record),
        ))
    return tuple(rows)


def _playerok_orders(path: str | Path) -> tuple[ЗаписьСнимкаЗаказа, ...]:
    ledger = _read_ledger(path, "playerok_ledger")
    rows = []
    for deal_id, record in ledger["orders"].items():
        platform_status = record["platform_status"]
        fulfillment_status = record["fulfillment_status"]
        if platform_status not in _PLAYEROK_PLATFORM_STATES:
            platform_status = "unknown"
        if fulfillment_status not in _PLAYEROK_FULFILLMENT_STATES:
            fulfillment_status = "unknown"
        compatible_fulfillment = {
            "unknown": _PLAYEROK_FULFILLMENT_STATES,
            "paid": frozenset({"awaiting_trade_url", "awaiting_payment", "manual_review", "needs_review"}),
            "pending": frozenset({"awaiting_trade_url", "awaiting_payment", "manual_review", "needs_review"}),
            "sent": frozenset({"sent", "manual_review", "needs_review"}),
            "confirmed": frozenset({"confirmed", "manual_review", "needs_review"}),
            "rolled_back": frozenset({"rolled_back", "manual_review", "needs_review"}),
            "problem": frozenset({"problem", "manual_review", "needs_review"}),
            "problem_resolved": frozenset({"manual_review", "needs_review"}),
        }
        conflicting_states = (
            platform_status == "unknown"
            or fulfillment_status not in compatible_fulfillment[platform_status]
        )
        normalized_state = _PLAYEROK_TO_CORE_STATE[fulfillment_status]
        if conflicting_states:
            normalized_state = СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА.value
        if conflicting_states:
            cause = (
                "Статус сделки Playerok не подтверждён"
                if platform_status == "unknown"
                else "Состояния площадки и выдачи конфликтуют"
            )
        elif record.get("mapping_conflict") is True:
            cause = "Конфликт ID товара или количества в заказе Playerok"
        elif platform_status == "problem" or fulfillment_status == "problem":
            cause = "На площадке зарегистрирована проблема сделки"
        elif platform_status == "problem_resolved" or fulfillment_status == "problem_resolved":
            cause = "Площадка сообщила об устранении проблемы; нужна ручная проверка"
        elif fulfillment_status == "needs_review":
            cause = "Товар или количество заказа Playerok не сопоставлены"
        elif fulfillment_status == "manual_review":
            cause = _ПРИЧИНА_НЕ_СОХРАНЕНА
        else:
            cause = None
        rows.append(ЗаписьСнимкаЗаказа(
            площадка="Playerok",
            заказ_id=deal_id,
            товар_id=None,
            количество=None,
            состояние=normalized_state,
            ревизия=None,
            источник="playerok_ledger",
            состояние_площадки=platform_status,
            состояние_выдачи=fulfillment_status,
            обновлено=_timestamp(record.get("updated_at")),
            причина=cause,
        ))
    return tuple(rows)


def _platform_identity(platform: str) -> str:
    return platform.strip().casefold()


def собрать_заказы_панели(
    снимки_ядра: tuple[ЗаписьСнимкаЗаказа, ...] | list[ЗаписьСнимкаЗаказа] | None,
    путь_funpay: str | Path,
    путь_playerok: str | Path,
    *,
    лимит: int = 50,
    площадка: str | None = None,
    состояние: str | None = None,
) -> tuple[ЗаписьСнимкаЗаказа, ...]:
    """Объединить точные локальные записи, не записывая или мигрируя источники."""
    return объединить_заказы_панели(
        снимки_ядра, прочитать_журналы_заказов(путь_funpay, путь_playerok),
        лимит=лимит, площадка=площадка, состояние=состояние,
    )


def прочитать_журналы_заказов(
    путь_funpay: str | Path, путь_playerok: str | Path,
) -> tuple[ЗаписьСнимкаЗаказа, ...]:
    return (*_funpay_orders(путь_funpay), *_playerok_orders(путь_playerok))


def объединить_заказы_панели(
    снимки_ядра: tuple[ЗаписьСнимкаЗаказа, ...] | list[ЗаписьСнимкаЗаказа] | None,
    записи_журналов: tuple[ЗаписьСнимкаЗаказа, ...],
    *,
    лимит: int,
    площадка: str | None,
    состояние: str | None,
) -> tuple[ЗаписьСнимкаЗаказа, ...]:
    if isinstance(лимит, bool) or not isinstance(лимит, int) or not 1 <= лимит <= _MAX_ORDERS:
        raise ValueError("Лимит списка заказов должен быть от 1 до 100")
    if снимки_ядра is None:
        core_rows: tuple[ЗаписьСнимкаЗаказа, ...] = ()
    elif isinstance(снимки_ядра, (tuple, list)) and all(
        isinstance(item, ЗаписьСнимкаЗаказа) for item in снимки_ядра
    ):
        core_rows = tuple(снимки_ядра)
    else:
        raise ValueError("Снимки торгового ядра не подтверждены")
    if площадка is not None and not _safe_identifier(площадка):
        raise ValueError("Фильтр площадки не подтверждён")
    if состояние is not None and состояние not in _CORE_STATES and состояние != ФИЛЬТР_ЗАКАЗОВ_В_РАБОТЕ:
        raise ValueError("Фильтр состояния не подтверждён")

    merged: dict[tuple[str, str], ЗаписьСнимкаЗаказа] = {}
    active_core = {(row.площадка, row.заказ_id) for row in core_rows
                   if row.состояние in СОСТОЯНИЯ_ЗАКАЗА_В_РАБОТЕ}
    uncertain = СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА.value
    uncertain_orders: set[tuple[str, str]] = set()
    for row in (*core_rows, *записи_журналов):
        identity = (row.площадка, row.заказ_id)
        if состояние == uncertain and row.состояние == uncertain:
            uncertain_orders.add(identity)
        previous = merged.get(identity)
        if previous is None:
            merged[identity] = row
            continue
        if previous.источник != "sqlite_core" or row.источник == "sqlite_core":
            raise ValueError("Источники заказов содержат повторный ID заказа")
        state_conflicts = previous.состояние != row.состояние
        quantity_conflicts = (
            row.источник == "funpay_ledger"
            and previous.количество is not None
            and row.количество is not None
            and previous.количество != row.количество
        )
        cause = row.причина or previous.причина
        if state_conflicts:
            cause = _ПРИЧИНА_РАСХОЖДЕНИЯ_ЯДРА
        if quantity_conflicts:
            cause = _ПРИЧИНА_РАСХОЖДЕНИЯ_КОЛИЧЕСТВА_FUNPAY
        merged[identity] = replace(
            previous,
            количество=None if quantity_conflicts else previous.количество,
            состояние=(
                previous.состояние
                if not (state_conflicts or quantity_conflicts)
                else СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА.value
            ),
            источник=f"sqlite_core+{row.источник}",
            состояние_площадки=row.состояние_площадки,
            состояние_выдачи=row.состояние_выдачи,
            обновлено=max(previous.обновлено or 0, row.обновлено or 0) or None,
            причина=cause,
            проверка_получателя=row.проверка_получателя or previous.проверка_получателя,
        )

    rows = [
        row for identity, row in merged.items()
        if (площадка is None or _platform_identity(row.площадка) == _platform_identity(площадка))
        and (состояние is None or row.состояние == состояние or identity in uncertain_orders
             or (состояние == ФИЛЬТР_ЗАКАЗОВ_В_РАБОТЕ and identity in active_core))
    ]
    rows.sort(key=lambda row: (
        row.обновлено is None,
        -(row.обновлено or 0),
        _platform_identity(row.площадка),
        row.заказ_id,
    ))
    return tuple(rows[:лимит])
