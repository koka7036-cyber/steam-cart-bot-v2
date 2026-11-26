"""Fail-closed helpers for administrative reconciliation of Steam deliveries."""
from __future__ import annotations

import copy
import hashlib
import json
import re
import time
import uuid
from collections.abc import Callable, Mapping
from typing import Any

from steam_accounts import is_valid_account_id, mask_steam_id, normalize_steam_id


_AUDIT_VERSION = 1
_AUDIT_GENESIS = "0" * 64
_AUDIT_FIELDS = {
    "operation_id",
    "order_id",
    "old_state",
    "new_state",
    "admin_telegram_id",
    "verified_buyer_id",
    "verified_steam_recipient_id",
    "timestamp",
    "offer_id",
    "reason",
    "sequence",
    "previous_hash",
    "entry_hash",
}
RECONCILIATION_REQUIRED_STATUSES = {
    "sending",
    "delivery_uncertain",
    "uncertain",
    "offer_sent",
    "offer_pending_confirmation",
    "created_unconfirmed",
    "refund_review",
    "identity_review",
    "review",
    "delivery_failed_review",
}
_RECONCILABLE_STATUSES = {
    "sending",
    "delivery_uncertain",
    "uncertain",
    "offer_sent",
    "offer_pending_confirmation",
    "created_unconfirmed",
}


class DeliveryReconciliationError(RuntimeError):
    """Raised when an administrative reconciliation cannot be proven safe."""


def _entry_digest(entry: dict[str, Any]) -> str:
    payload = {key: value for key, value in entry.items() if key != "entry_hash"}
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def validate_admin_audit_log(ledger: object) -> None:
    """Reject missing, reordered, modified, or malformed reconciliation history."""
    if not isinstance(ledger, dict):
        raise DeliveryReconciliationError("Журнал заказов имеет неверную структуру.")

    fields_present = {
        "delivery_admin_audit",
        "delivery_admin_audit_head",
        "delivery_admin_audit_version",
    } & ledger.keys()
    if not fields_present:
        orders = ledger.get("orders", {})
        if isinstance(orders, dict) and any(
            isinstance(record, dict)
            and record.get("delivery_admin_audit_operation_id")
            for record in orders.values()
        ):
            raise DeliveryReconciliationError("Связь заказа с журналом аудита потеряна.")
        return
    if fields_present != {
        "delivery_admin_audit",
        "delivery_admin_audit_head",
        "delivery_admin_audit_version",
    }:
        raise DeliveryReconciliationError("Метаданные журнала аудита неполны.")
    if ledger["delivery_admin_audit_version"] != _AUDIT_VERSION:
        raise DeliveryReconciliationError("Версия журнала аудита не поддерживается.")

    entries = ledger["delivery_admin_audit"]
    head = ledger["delivery_admin_audit_head"]
    if not isinstance(entries, list) or not isinstance(head, str):
        raise DeliveryReconciliationError("Журнал аудита имеет неверную структуру.")

    previous_hash = _AUDIT_GENESIS
    operation_ids: set[str] = set()
    for sequence, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict) or set(entry) != _AUDIT_FIELDS:
            raise DeliveryReconciliationError("Запись журнала аудита повреждена.")
        operation_id = entry.get("operation_id")
        if (
            not isinstance(operation_id, str)
            or not re.fullmatch(r"[0-9a-f]{32}", operation_id)
            or operation_id in operation_ids
        ):
            raise DeliveryReconciliationError("ID операции в журнале аудита некорректен.")
        if (
            not isinstance(entry.get("order_id"), str)
            or not entry["order_id"]
            or not isinstance(entry.get("old_state"), str)
            or not isinstance(entry.get("new_state"), str)
            or not isinstance(entry.get("reason"), str)
            or not entry["reason"].strip()
            or not isinstance(entry.get("admin_telegram_id"), int)
            or isinstance(entry.get("admin_telegram_id"), bool)
            or entry["admin_telegram_id"] <= 0
            or not isinstance(entry.get("verified_buyer_id"), str)
            or not entry["verified_buyer_id"].isdigit()
            or not isinstance(entry.get("verified_steam_recipient_id"), str)
            or not entry["verified_steam_recipient_id"].isdigit()
            or not isinstance(entry.get("timestamp"), int)
            or isinstance(entry.get("timestamp"), bool)
            or entry["timestamp"] < 0
            or entry.get("sequence") != sequence
            or entry.get("previous_hash") != previous_hash
        ):
            raise DeliveryReconciliationError("Поля записи журнала аудита некорректны.")
        offer_id = entry.get("offer_id")
        if offer_id is not None and (
            not isinstance(offer_id, str) or not offer_id.isdigit() or int(offer_id) <= 0
        ):
            raise DeliveryReconciliationError("Offer ID в журнале аудита некорректен.")
        digest = entry.get("entry_hash")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise DeliveryReconciliationError("Контрольная сумма аудита некорректна.")
        if _entry_digest(entry) != digest:
            raise DeliveryReconciliationError("Нарушена целостность журнала аудита.")
        operation_ids.add(operation_id)
        previous_hash = digest

    if head != previous_hash:
        raise DeliveryReconciliationError("Последняя запись журнала аудита не совпадает с контрольной суммой.")
    latest_by_order = {}
    for entry in entries:
        latest_by_order[entry["order_id"]] = entry
    orders = ledger.get("orders", {})
    if not isinstance(orders, dict):
        raise DeliveryReconciliationError("Журнал заказов имеет неверную структуру.")
    for order_id, entry in latest_by_order.items():
        record = orders.get(order_id)
        if (
            not isinstance(record, dict)
            or record.get("delivery_admin_audit_operation_id") != entry["operation_id"]
        ):
            raise DeliveryReconciliationError("Связь записи заказа с аудитом повреждена.")
    for key, record in orders.items():
        if (
            isinstance(record, dict)
            and record.get("delivery_admin_audit_operation_id") is not None
            and str(key) not in latest_by_order
        ):
            raise DeliveryReconciliationError("У заказа отсутствует запись аудита.")


def requires_order_reconciliation(record: dict) -> bool:
    status = record.get("status")
    if not isinstance(status, str):
        return False
    return status in RECONCILIATION_REQUIRED_STATUSES or (
        bool(record.get("buyer_identity_conflict"))
        and status in {"awaiting_input", "input_received", "reserved", "retry_required"}
    )


def _reconciliation_timestamp(value: object) -> int | None:
    # Limit to a range supported by the Windows time conversion routines.
    return value if type(value) is int and 0 < value < 4_102_444_800 else None


def list_unresolved_deliveries(ledger: object) -> list[dict[str, Any]]:
    """Return read-only, minimal reconciliation summaries for pending deliveries."""
    if not isinstance(ledger, dict) or not isinstance(ledger.get("orders"), dict):
        raise DeliveryReconciliationError("Журнал заказов имеет неверную структуру.")
    validate_admin_audit_log(ledger)

    summaries = []
    for key, record in ledger["orders"].items():
        if not isinstance(record, dict):
            raise DeliveryReconciliationError("В журнале есть некорректная запись заказа.")
        if not requires_order_reconciliation(record):
            continue
        reservation = record.get("reservation")
        asset_ids = reservation.get("asset_ids", []) if isinstance(reservation, dict) else []
        if not isinstance(asset_ids, list) or any(
            not isinstance(asset_id, (str, int)) or isinstance(asset_id, bool)
            or not str(asset_id).isdigit() for asset_id in asset_ids
        ):
            raise DeliveryReconciliationError("У заказа некорректен список зарезервированных активов.")
        outcome = record.get("delivery_outcome")
        if not isinstance(outcome, str) or outcome not in {"sent", "created_unconfirmed", "failed", "unknown"}:
            outcome = "не зафиксирован"
        offer_id = record.get("steam_trade_offer_id")
        if offer_id is not None and not str(offer_id).isdigit():
            raise DeliveryReconciliationError("Offer ID заказа повреждён.")
        account_id = reservation.get("account_id") if isinstance(reservation, dict) else None
        sender_id = normalize_steam_id(reservation.get("steam_id")) if isinstance(reservation, dict) else ""
        sender_account = (
            f"{account_id} (SteamID {mask_steam_id(sender_id)})"
            if is_valid_account_id(account_id) and sender_id else None
        )
        summaries.append({
            "order_key": str(key),
            "order_id": str(record.get("funpay_order_number") or key),
            "buyer": str(record.get("buyer") or "не указан"),
            "buyer_id": str(record.get("buyer_id") or "не указан"),
            "steam_recipient_id": str(record.get("steam_partner_id") or "не указан"),
            "sender_account": sender_account,
            "buyer_identity_conflict": bool(record.get("buyer_identity_conflict")),
            "created_at": _reconciliation_timestamp(record.get("created_at")),
            "updated_at": _reconciliation_timestamp(record.get("updated_at")),
            "attempt_started_at": _reconciliation_timestamp(record.get("delivery_attempt_started_at")),
            "status": str(record.get("status") or "не указан"),
            "asset_ids": [str(asset_id) for asset_id in asset_ids],
            "offer_id": str(offer_id) if offer_id is not None else None,
            "delivery_outcome": outcome,
        })
    summaries.sort(
        key=lambda item: item["attempt_started_at"] or item["updated_at"] or item["created_at"] or 0,
        reverse=True,
    )
    return copy.deepcopy(summaries)


def is_reconciliation_admin(
    admin_id: object,
    user_id: object,
    chat_id: object,
    chat_type: object,
) -> bool:
    """Require the configured owner to act from their private Telegram chat."""
    return (
        isinstance(admin_id, int)
        and not isinstance(admin_id, bool)
        and admin_id > 0
        and user_id == admin_id
        and chat_id == admin_id
        and chat_type == "private"
    )


def _normalized_name(value: object) -> str:
    return " ".join(str(value or "").casefold().split())


def _validate_reservation(
    record: dict[str, Any],
    order_key: str,
    asset_owners: Mapping[str, str],
    cached_asset_ids: set[str],
) -> list[str]:
    reservation = record.get("reservation")
    if not isinstance(reservation, dict):
        raise DeliveryReconciliationError("У заказа нет проверяемого резерва активов.")
    asset_ids = reservation.get("asset_ids")
    locations = reservation.get("asset_locations")
    if not isinstance(asset_ids, list) or not asset_ids:
        raise DeliveryReconciliationError("Список зарезервированных активов пуст или повреждён.")
    normalized_ids = [str(asset_id) for asset_id in asset_ids]
    if (
        any(not asset_id.isdigit() for asset_id in normalized_ids)
        or len(normalized_ids) != len(set(normalized_ids))
        or not isinstance(locations, list)
        or not locations
    ):
        raise DeliveryReconciliationError("Резерв активов неполон или содержит дубликаты.")

    location_ids = []
    for location in locations:
        if not isinstance(location, dict):
            raise DeliveryReconciliationError("Позиции резерва повреждены.")
        asset_id = str(location.get("asset_id", ""))
        if (
            not asset_id.isdigit()
            or not isinstance(location.get("game"), str)
            or not location["game"].strip()
            or not isinstance(location.get("card"), str)
            or not location["card"].strip()
        ):
            raise DeliveryReconciliationError("Позиция резерва не прошла проверку.")
        location_ids.append(asset_id)
    if len(location_ids) != len(set(location_ids)) or set(location_ids) != set(normalized_ids):
        raise DeliveryReconciliationError("ID активов и позиции резерва не совпадают.")

    expected_owner = f"FunPay {order_key}"
    if any(asset_owners.get(asset_id) != expected_owner for asset_id in normalized_ids):
        raise DeliveryReconciliationError("Обнаружен отсутствующий или конфликтующий резерв.")
    if set(normalized_ids) & cached_asset_ids:
        raise DeliveryReconciliationError(
            "Зарезервированный актив одновременно присутствует в доступном кэше."
        )
    return normalized_ids


def _cached_asset_ids(cache: object) -> set[str]:
    if not isinstance(cache, dict) or not isinstance(cache.get("games"), dict):
        raise DeliveryReconciliationError("Кэш склада нельзя проверить безопасно.")
    result: set[str] = set()
    for cards in cache["games"].values():
        if not isinstance(cards, dict):
            raise DeliveryReconciliationError("Структура кэша склада повреждена.")
        for assets in cards.values():
            if not isinstance(assets, list):
                raise DeliveryReconciliationError("Список активов в кэше повреждён.")
            for asset in assets:
                asset_id = str(asset)
                if not asset_id.isdigit():
                    raise DeliveryReconciliationError("В кэше найден некорректный ID актива.")
                result.add(asset_id)
    return result


def reconcile_delivery(
    ledger: dict,
    *,
    persist: Callable[[dict], None],
    order_key: str,
    outcome: str,
    admin_id: int,
    verified_buyer_id: str,
    verified_steam_recipient_id: str,
    offer_id: str | None,
    reason: str,
    confirmed: bool,
    accepted: bool = False,
    asset_owners: Mapping[str, str],
    inventory_cache: object,
    operation_id: str | None = None,
    timestamp: int | None = None,
) -> dict[str, Any]:
    """Atomically persist an audited decision and its matching order transition."""
    if not isinstance(ledger, dict) or not callable(persist):
        raise DeliveryReconciliationError("Нельзя безопасно открыть транзакцию сверки.")
    if outcome not in {"success", "failed", "confirm_sent", "confirm_failed_before_send", "keep_uncertain"} or confirmed is not True:
        raise DeliveryReconciliationError("Требуется явное подтверждение результата в Steam.")
    if outcome in {"success", "confirm_sent"} and accepted is not True:
        raise DeliveryReconciliationError("Требуется явное подтверждение принятия предложения в Steam.")
    if not isinstance(admin_id, int) or isinstance(admin_id, bool) or admin_id <= 0:
        raise DeliveryReconciliationError("Telegram ID администратора некорректен.")
    if not isinstance(reason, str) or not reason.strip():
        raise DeliveryReconciliationError("Для решения обязательна текстовая причина.")
    if outcome in {"success", "confirm_sent"} and (
        not isinstance(offer_id, str)
        or not offer_id.isdigit()
        or int(offer_id) <= 0
    ):
        raise DeliveryReconciliationError("Для успеха требуется проверенный offer ID.")
    if offer_id is not None and (
        not isinstance(offer_id, str)
        or not offer_id.isdigit()
        or int(offer_id) <= 0
    ):
        raise DeliveryReconciliationError("Offer ID должен быть положительным числом.")

    staged = copy.deepcopy(ledger)
    validate_admin_audit_log(staged)
    orders = staged.get("orders")
    if not isinstance(orders, dict):
        raise DeliveryReconciliationError("Журнал заказов имеет неверную структуру.")
    record = orders.get(order_key)
    if not isinstance(record, dict):
        raise DeliveryReconciliationError("Заказ не найден.")
    completed_reconfirmation = False
    if outcome in {"success", "confirm_sent"} and record.get("status") == "completed":
        if (
            str(record.get("admin_verified_offer_id") or "") != offer_id
            or str(record.get("buyer_id") or "") != verified_buyer_id
            or str(record.get("steam_partner_id") or "") != verified_steam_recipient_id
        ):
            raise DeliveryReconciliationError("Подтверждённая выдача не совпадает с запросом.")
        for entry in staged.get("delivery_admin_audit", []):
            if (
                entry["operation_id"] == record.get("delivery_admin_audit_operation_id")
                and entry["order_id"] == order_key
                and entry["new_state"] == "completed"
                and entry["offer_id"] == offer_id
            ):
                if record.get("reservation") is None:
                    return copy.deepcopy(entry)
                completed_reconfirmation = True
                break
        if not completed_reconfirmation:
            raise DeliveryReconciliationError("Подтверждённая выдача не имеет записи аудита.")
    if record.get("status") not in _RECONCILABLE_STATUSES and not completed_reconfirmation:
        raise DeliveryReconciliationError("Этот заказ уже разрешён или не требует сверки.")
    if outcome in {"success", "confirm_sent"} and record.get("status") == "sending":
        raise DeliveryReconciliationError("Отправка ещё выполняется; дождитесь её завершения.")
    if outcome == "confirm_sent" and not completed_reconfirmation and record.get("status") not in {
        "delivery_uncertain", "uncertain", "created_unconfirmed", "offer_pending_confirmation",
    }:
        raise DeliveryReconciliationError("Этот статус нельзя подтвердить как неопределённую доставку.")
    if record.get("funpay_refunded") or record.get("buyer_identity_conflict"):
        raise DeliveryReconciliationError(
            "Возврат или конфликт личности блокирует административное разрешение."
        )
    if record.get("key") is not None and str(record["key"]) != order_key:
        raise DeliveryReconciliationError("Ключ записи не совпадает с выбранным заказом.")

    expected_buyer_id = str(record.get("buyer_id") or "")
    expected_recipient_id = str(record.get("steam_partner_id") or "")
    if (
        not expected_buyer_id.isdigit()
        or verified_buyer_id != expected_buyer_id
        or not expected_recipient_id.isdigit()
        or verified_steam_recipient_id != expected_recipient_id
    ):
        raise DeliveryReconciliationError(
            "Проверенные покупатель или Steam-получатель не совпадают с заказом."
        )
    buyer_name = _normalized_name(record.get("buyer"))
    delivery_buyer_name = _normalized_name(record.get("delivery_buyer_name"))
    if not buyer_name or buyer_name != delivery_buyer_name:
        raise DeliveryReconciliationError(
            "Имя покупателя заказа не совпадает с отправителем trade-ссылки."
        )

    current_offer_id = record.get("steam_trade_offer_id")
    if current_offer_id is not None:
        current_offer_id = str(current_offer_id)
        if not current_offer_id.isdigit() or int(current_offer_id) <= 0:
            raise DeliveryReconciliationError("Сохранённый offer ID повреждён.")
        if offer_id is not None and current_offer_id != offer_id:
            raise DeliveryReconciliationError(
                "Указанный offer ID не совпадает с записью попытки отправки."
            )
    legacy_offer_id = record.get("trade_offer_id")
    if legacy_offer_id is not None and (
        not str(legacy_offer_id).isdigit()
        or int(str(legacy_offer_id)) <= 0
        or (offer_id is not None and str(legacy_offer_id) != offer_id)
    ):
        raise DeliveryReconciliationError("Сохранённый offer ID повреждён или не совпадает.")

    if outcome in {"confirm_failed_before_send", "keep_uncertain"}:
        allowed_states = {"delivery_uncertain", "uncertain"}
        if outcome == "keep_uncertain":
            allowed_states |= {"created_unconfirmed", "offer_pending_confirmation"}
        if record.get("status") not in allowed_states:
            raise DeliveryReconciliationError("Действие доступно только для неопределённой доставки.")
        if outcome == "confirm_failed_before_send" and (
            current_offer_id is not None
            or record.get("trade_offer_id") is not None
            or record.get("admin_verified_offer_id") is not None
            or offer_id is not None
            or record.get("delivery_outcome") != "failed"
            or not record.get("delivery_attempt_id")
            or record.get("delivery_pre_send_failure_attempt_id") != record.get("delivery_attempt_id")
            or not record.get("delivery_attempt_finished_at")
        ):
            raise DeliveryReconciliationError("Нет подтверждения отказа до отправки; требуется ручная проверка.")

    if offer_id is not None:
        for other_key, other in orders.items():
            if other_key == order_key or not isinstance(other, dict):
                continue
            linked = {
                str(other.get("steam_trade_offer_id") or ""),
                str(other.get("admin_verified_offer_id") or ""),
            }
            if offer_id in linked:
                raise DeliveryReconciliationError(
                    "Этот offer ID уже связан с другим заказом."
                )

    cache_asset_ids = _cached_asset_ids(inventory_cache)
    reserved_ids = _validate_reservation(record, order_key, asset_owners, cache_asset_ids)
    if outcome == "keep_uncertain":
        return {"operation_id": None, "new_state": record["status"]}

    old_state = record["status"]
    if outcome in {"success", "confirm_sent"}:
        new_state = "completed"
    elif outcome == "confirm_failed_before_send":
        new_state = "retry_required"
    else:
        new_state = "delivery_failed_review"
    event_time = int(time.time()) if timestamp is None else timestamp
    if not isinstance(event_time, int) or isinstance(event_time, bool) or event_time < 0:
        raise DeliveryReconciliationError("Временная метка решения некорректна.")

    audit = staged.get("delivery_admin_audit", [])
    if not isinstance(audit, list):
        raise DeliveryReconciliationError("Журнал аудита имеет неверную структуру.")
    operation = operation_id or uuid.uuid4().hex
    if (
        not isinstance(operation, str)
        or not re.fullmatch(r"[0-9a-f]{32}", operation)
        or any(entry.get("operation_id") == operation for entry in audit if isinstance(entry, dict))
    ):
        raise DeliveryReconciliationError("ID операции пуст или уже использован.")
    previous_hash = staged.get("delivery_admin_audit_head", _AUDIT_GENESIS)
    event = {
        "operation_id": operation,
        "order_id": order_key,
        "old_state": old_state,
        "new_state": new_state,
        "admin_telegram_id": admin_id,
        "verified_buyer_id": verified_buyer_id,
        "verified_steam_recipient_id": verified_steam_recipient_id,
        "timestamp": event_time,
        "offer_id": offer_id,
        "reason": reason.strip()[:500],
        "sequence": len(audit) + 1,
        "previous_hash": previous_hash,
    }
    event["entry_hash"] = _entry_digest(event)
    audit.append(event)
    staged["delivery_admin_audit"] = audit
    staged["delivery_admin_audit_head"] = event["entry_hash"]
    staged["delivery_admin_audit_version"] = _AUDIT_VERSION

    record["status"] = new_state
    record["resolved_at"] = event_time
    record["updated_at"] = event_time
    if outcome in {"success", "confirm_sent"}:
        if "delivered_asset_ids" in record:
            raise DeliveryReconciliationError("История переданных активов уже существует; требуется ручная проверка.")
        record["delivered_asset_ids"] = reserved_ids
        record["reservation"] = None
    if offer_id is not None:
        record["admin_verified_offer_id"] = offer_id
    record["delivery_admin_audit_operation_id"] = operation

    persist(staged)
    ledger.clear()
    ledger.update(staged)
    return copy.deepcopy(event)


def record_refund_verification(ledger, persist, *, order_key, admin_id,
                               verified_buyer_id, verified_recipient_id,
                               evidence, inventory_asset_ids, active_offer_asset_ids,
                               confirmed=False, timestamp=None):
    """Audit a manual refund/no-send review without releasing or retrying assets.

    Caller must obtain complete authenticated Steam/FunPay evidence and hold
    the shared storage lock. Hashes identify those sources, not their truth.
    """
    now = int(time.time()) if timestamp is None else timestamp
    if (confirmed is not True or type(admin_id) is not int or admin_id <= 0
            or type(now) is not int or not callable(persist)):
        raise DeliveryReconciliationError("Требуется подтверждённая сверка администратора.")
    staged = copy.deepcopy(ledger)
    validate_admin_audit_log(staged)
    record = staged.get("orders", {}).get(order_key)
    if (not isinstance(record, dict) or record.get("status") != "refund_review"
            or record.get("funpay_refunded") is not True
            or record.get("buyer_identity_conflict")
            or record.get("key") != order_key):
        raise DeliveryReconciliationError("Заказ не подходит для сверки возврата.")
    attempt_fields = ("delivery_attempt_id", "delivery_attempts", "delivery_attempt_started_at",
                      "delivery_outcome", "steam_trade_offer_id", "trade_offer_id",
                      "admin_verified_offer_id", "delivered_asset_ids")
    if any(record.get(field) is not None for field in attempt_fields):
        raise DeliveryReconciliationError("Есть признаки попытки выдачи; требуется сверка предложения.")
    if (not isinstance(verified_buyer_id, str)
            or not re.fullmatch(r"[1-9][0-9]*", verified_buyer_id)
            or verified_buyer_id != str(record.get("buyer_id"))
            or not isinstance(verified_recipient_id, str)
            or not re.fullmatch(r"[1-9][0-9]*", verified_recipient_id)
            or verified_recipient_id != str(record.get("steam_partner_id"))):
        raise DeliveryReconciliationError("Не подтверждён покупатель или получатель.")
    if (not isinstance(evidence, dict)
            or set(evidence) != {"checked_at", "payment_sha256", "refund_sha256", "inventory_sha256", "offers_sha256"}
            or type(evidence.get("checked_at")) is not int
            or not 0 <= now - evidence["checked_at"] <= 300
            or any(not isinstance(evidence[k], str) or not re.fullmatch(r"[0-9a-f]{64}", evidence[k])
                   for k in evidence if k != "checked_at")):
        raise DeliveryReconciliationError("Доказательства неполны или устарели.")
    def checked_ids(values):
        if not isinstance(values, (list, set, tuple)) or any(
            not isinstance(v, str) or not re.fullmatch(r"[1-9][0-9]*", v) for v in values
        ) or len(set(values)) != len(values):
            raise DeliveryReconciliationError("Некорректный список активов доказательства.")
        return set(values)
    inventory = checked_ids(inventory_asset_ids)
    active = checked_ids(active_offer_asset_ids)
    reservation = record.get("reservation")
    if not isinstance(reservation, dict):
        raise DeliveryReconciliationError("Резерв отсутствует.")
    reserved = checked_ids(reservation.get("asset_ids"))
    if not reserved or not reserved <= inventory or reserved & active:
        raise DeliveryReconciliationError("Карточки отсутствуют или участвуют в активном предложении.")
    digest = hashlib.sha256(json.dumps(evidence, sort_keys=True).encode()).hexdigest()
    audit = staged.setdefault("delivery_admin_audit", [])
    event = {"operation_id": uuid.uuid4().hex, "order_id": order_key,
             "old_state": "refund_review", "new_state": "refund_review",
             "admin_telegram_id": admin_id, "verified_buyer_id": verified_buyer_id,
             "verified_steam_recipient_id": verified_recipient_id,
             "timestamp": now, "offer_id": None,
             "reason": "Refund evidence verified; reservation retained. Evidence SHA256: " + digest,
             "sequence": len(audit) + 1,
             "previous_hash": staged.get("delivery_admin_audit_head", _AUDIT_GENESIS)}
    event["entry_hash"] = _entry_digest(event)
    audit.append(event)
    staged["delivery_admin_audit_head"] = event["entry_hash"]
    staged["delivery_admin_audit_version"] = _AUDIT_VERSION
    record["delivery_admin_audit_operation_id"] = event["operation_id"]
    validate_admin_audit_log(staged)
    persist(staged)
    ledger.clear()
    ledger.update(staged)
    return copy.deepcopy(event)
