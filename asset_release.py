"""Fail-closed planning and audit validation for administrative asset release."""
from __future__ import annotations

import copy
import hashlib
import json
import re
import time
import uuid
from collections.abc import Callable, Mapping
from typing import Any

from delivery_reconciliation import (
    DeliveryReconciliationError,
    is_reconciliation_admin,
    validate_admin_audit_log,
)


_RELEASE_AUDIT_VERSION = 1
_GENESIS = "0" * 64
_RELEASE_AUDIT_FIELDS = {
    "transaction_id",
    "order_id",
    "funpay_order_number",
    "asset_ids",
    "old_state",
    "new_state",
    "admin_telegram_id",
    "timestamp",
    "reason",
    "reservation_check",
    "confirmed_inventory_asset_ids",
    "sequence",
    "previous_hash",
    "entry_hash",
}


class AssetReleaseError(RuntimeError):
    """Raised when an asset reservation cannot be safely released."""


def _digest(entry: dict[str, Any]) -> str:
    payload = {key: value for key, value in entry.items() if key != "entry_hash"}
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def validate_asset_release_audit(ledger: object) -> None:
    if not isinstance(ledger, dict):
        raise AssetReleaseError("Журнал заказов имеет неверную структуру.")
    present = {
        "delivery_asset_release_audit",
        "delivery_asset_release_audit_head",
        "delivery_asset_release_audit_version",
    } & ledger.keys()
    if not present:
        orders = ledger.get("orders", {})
        if isinstance(orders, dict) and any(
            isinstance(record, dict)
            and (
                record.get("delivery_asset_release_operation_id")
                or record.get("status") in {"delivery_failed_assets_released", "refund_assets_released"}
                or record.get("delivery_assets_released") is not None
            )
            for record in orders.values()
        ):
            raise AssetReleaseError("Связь освобождённого резерва с аудитом потеряна.")
        return
    expected_fields = {
        "delivery_asset_release_audit",
        "delivery_asset_release_audit_head",
        "delivery_asset_release_audit_version",
    }
    if present != expected_fields or ledger.get("delivery_asset_release_audit_version") != _RELEASE_AUDIT_VERSION:
        raise AssetReleaseError("Метаданные аудита освобождения повреждены.")

    entries = ledger.get("delivery_asset_release_audit")
    head = ledger.get("delivery_asset_release_audit_head")
    if not isinstance(entries, list) or not isinstance(head, str):
        raise AssetReleaseError("Журнал освобождения имеет неверную структуру.")

    previous_hash = _GENESIS
    transaction_ids = set()
    latest_by_order = {}
    for sequence, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict) or set(entry) != _RELEASE_AUDIT_FIELDS:
            raise AssetReleaseError("Запись аудита освобождения повреждена.")
        transaction_id = entry.get("transaction_id")
        order_id = entry.get("order_id")
        assets = entry.get("asset_ids")
        confirmed_assets = entry.get("confirmed_inventory_asset_ids")
        if (
            not isinstance(transaction_id, str)
            or not re.fullmatch(r"[0-9a-f]{32}", transaction_id)
            or transaction_id in transaction_ids
            or not isinstance(order_id, str)
            or not order_id
            or not isinstance(entry.get("funpay_order_number"), str)
            or not entry["funpay_order_number"]
            or not isinstance(assets, list)
            or not assets
            or any(not isinstance(asset, str) or not asset.isdigit() for asset in assets)
            or len(assets) != len(set(assets))
            or assets != confirmed_assets
            or (entry.get("old_state"), entry.get("new_state")) not in {
                ("delivery_failed_review", "delivery_failed_assets_released"),
                ("refund_review", "refund_assets_released"),
            }
            or not isinstance(entry.get("admin_telegram_id"), int)
            or isinstance(entry.get("admin_telegram_id"), bool)
            or entry["admin_telegram_id"] <= 0
            or not isinstance(entry.get("timestamp"), int)
            or isinstance(entry.get("timestamp"), bool)
            or entry["timestamp"] < 0
            or not isinstance(entry.get("reason"), str)
            or not entry["reason"].strip()
            or entry.get("reservation_check") != "passed_exact_asset_set_and_unique_owner"
            or entry.get("sequence") != sequence
            or entry.get("previous_hash") != previous_hash
        ):
            raise AssetReleaseError("Поля аудита освобождения некорректны.")
        entry_hash = entry.get("entry_hash")
        if (
            not isinstance(entry_hash, str)
            or not re.fullmatch(r"[0-9a-f]{64}", entry_hash)
            or _digest(entry) != entry_hash
        ):
            raise AssetReleaseError("Контрольная сумма аудита освобождения неверна.")
        transaction_ids.add(transaction_id)
        previous_hash = entry_hash
        latest_by_order[order_id] = entry

    if previous_hash != head:
        raise AssetReleaseError("Голова аудита освобождения не совпадает с журналом.")
    orders = ledger.get("orders")
    if not isinstance(orders, dict):
        raise AssetReleaseError("Журнал заказов имеет неверную структуру.")
    for order_id, entry in latest_by_order.items():
        record = orders.get(order_id)
        if (
            not isinstance(record, dict)
            or record.get("delivery_asset_release_operation_id") != entry["transaction_id"]
            or record.get("status")
            not in {entry["new_state"], "refund_review"}
            or record.get("reservation") is not None
            or record.get("delivery_assets_released") != entry["asset_ids"]
            or record.get("delivery_assets_released_at") != entry["timestamp"]
            or str(record.get("funpay_order_number") or "")
            != entry["funpay_order_number"]
        ):
            raise AssetReleaseError("Связь заказа с аудитом освобождения повреждена.")
    for key, record in orders.items():
        if (
            isinstance(record, dict)
            and (
                record.get("delivery_asset_release_operation_id") is not None
                or record.get("status") in {"delivery_failed_assets_released", "refund_assets_released"}
                or record.get("delivery_assets_released") is not None
            )
            and (
                str(key) not in latest_by_order
                or record.get("delivery_asset_release_operation_id")
                != latest_by_order[str(key)]["transaction_id"]
            )
        ):
            raise AssetReleaseError("У освобождённого заказа отсутствует запись аудита.")


def _cached_asset_ids(cache: object) -> set[str]:
    if not isinstance(cache, dict) or not isinstance(cache.get("games"), dict):
        raise AssetReleaseError("Кэш склада нельзя проверить безопасно.")
    found = set()
    for cards in cache["games"].values():
        if not isinstance(cards, dict):
            raise AssetReleaseError("Структура кэша склада повреждена.")
        for asset_list in cards.values():
            if not isinstance(asset_list, list):
                raise AssetReleaseError("Список активов в кэше повреждён.")
            for asset in asset_list:
                asset_id = str(asset)
                if not asset_id.isdigit():
                    raise AssetReleaseError("В кэше найден некорректный ID актива.")
                found.add(asset_id)
    return found


def _validate_order_and_reservation(
    ledger: dict,
    *,
    order_key: str,
    vouchers: dict,
    asset_owners: Mapping[str, str],
    confirmed_inventory_asset_ids: list[str],
    inventory_cache: object,
    explicit_release: bool,
    release_mode: str,
) -> tuple[dict, list[str]]:
    if explicit_release is not True:
        raise AssetReleaseError("Требуется явный выбор освобождения.")
    if not isinstance(ledger, dict) or not isinstance(ledger.get("orders"), dict):
        raise AssetReleaseError("Журнал заказов имеет неверную структуру.")
    if not isinstance(vouchers, dict) or not isinstance(asset_owners, Mapping):
        raise AssetReleaseError("Не удалось проверить журнал резервов.")
    try:
        validate_admin_audit_log(ledger)
        validate_asset_release_audit(ledger)
    except (DeliveryReconciliationError, AssetReleaseError) as exc:
        raise AssetReleaseError("Журнал или аудит повреждён; активы не освобождены.") from exc

    record = ledger["orders"].get(order_key)
    if not isinstance(record, dict):
        raise AssetReleaseError("Указанный ID заказа не найден.")
    if str(record.get("key") or "") != order_key:
        raise AssetReleaseError("Ключ записи не соответствует исходному заказу.")
    if release_mode == "delivery_failed":
        if record.get("status") != "delivery_failed_review":
            raise AssetReleaseError("Освобождать можно только заказ delivery_failed_review.")
        if record.get("funpay_refunded") or record.get("buyer_identity_conflict"):
            raise AssetReleaseError("Возврат или конфликт личности блокирует освобождение.")
    elif release_mode == "refund_review":
        if (record.get("status") != "refund_review"
                or record.get("funpay_refunded") is not True
                or record.get("buyer_identity_conflict")):
            raise AssetReleaseError("Освобождать можно только подтверждённый refund_review.")
        if any(record.get(field) is not None for field in (
            "delivery_attempt_id", "delivery_attempts", "delivery_attempt_started_at",
            "delivery_outcome", "steam_trade_offer_id", "trade_offer_id",
            "admin_verified_offer_id", "delivered_asset_ids",
        )):
            raise AssetReleaseError("Есть признаки попытки выдачи; активы не освобождены.")
    else:
        raise AssetReleaseError("Режим освобождения не поддерживается.")
    order_number = str(record.get("funpay_order_number") or "").strip()
    if not order_number or order_key != f"fp-order-{order_number.upper()}":
        raise AssetReleaseError("В записи отсутствует исходный ID заказа FunPay.")
    if release_mode == "delivery_failed" and (
        not str(record.get("delivery_attempt_id") or "").strip()
        or not isinstance(record.get("delivery_attempts"), int)
        or isinstance(record.get("delivery_attempts"), bool)
        or record["delivery_attempts"] < 1
        or not isinstance(record.get("delivery_attempt_started_at"), int)
        or isinstance(record.get("delivery_attempt_started_at"), bool)
        or record["delivery_attempt_started_at"] < 0
    ):
        raise AssetReleaseError("Исходная попытка выдачи не подтверждена.")

    audit = ledger.get("delivery_admin_audit", [])
    prior_resolution = [
        item for item in audit
        if isinstance(item, dict) and item.get("order_id") == order_key
    ]
    if release_mode == "delivery_failed":
        if (
            not prior_resolution
            or prior_resolution[-1].get("new_state") != "delivery_failed_review"
            or prior_resolution[-1].get("verified_buyer_id") != str(record.get("buyer_id") or "")
            or prior_resolution[-1].get("verified_steam_recipient_id")
            != str(record.get("steam_partner_id") or "")
        ):
            raise AssetReleaseError("Нет проверенного административного решения о неуспехе.")
    elif (
        not prior_resolution
        or prior_resolution[-1].get("old_state") != "refund_review"
        or prior_resolution[-1].get("new_state") != "refund_review"
        or prior_resolution[-1].get("offer_id") is not None
        or prior_resolution[-1].get("verified_buyer_id") != str(record.get("buyer_id") or "")
        or prior_resolution[-1].get("verified_steam_recipient_id") != str(record.get("steam_partner_id") or "")
        or not prior_resolution[-1].get("reason", "").startswith(
            "Refund evidence verified; reservation retained. Evidence SHA256: "
        )
    ):
        raise AssetReleaseError("Нет аудированной сверки возврата без отправки.")

    reservation = record.get("reservation")
    if not isinstance(reservation, dict):
        raise AssetReleaseError("У заказа отсутствует активный резерв.")
    raw_ids = reservation.get("asset_ids")
    locations = reservation.get("asset_locations")
    if (
        not isinstance(raw_ids, list)
        or not raw_ids
        or any(
            not isinstance(asset_id, (str, int))
            or isinstance(asset_id, bool)
            or not str(asset_id).isdigit()
            for asset_id in raw_ids
        )
    ):
        raise AssetReleaseError("Список резервированных активов повреждён.")
    asset_ids = [str(asset_id) for asset_id in raw_ids]
    if len(asset_ids) != len(set(asset_ids)):
        raise AssetReleaseError("Резерв содержит повторяющиеся активы.")
    if not isinstance(locations, list) or len(locations) != len(asset_ids):
        raise AssetReleaseError("Позиции исходного резерва неполны.")

    location_ids = []
    for location in locations:
        if (
            not isinstance(location, dict)
            or not isinstance(location.get("game"), str)
            or not location["game"].strip()
            or not isinstance(location.get("card"), str)
            or not location["card"].strip()
            or not str(location.get("asset_id", "")).isdigit()
        ):
            raise AssetReleaseError("Позиция исходного резерва повреждена.")
        location_ids.append(str(location["asset_id"]))
    if len(location_ids) != len(set(location_ids)) or set(location_ids) != set(asset_ids):
        raise AssetReleaseError("Состав резервированных активов и их позиции не совпадают.")

    confirmed = confirmed_inventory_asset_ids
    if (
        not isinstance(confirmed, list)
        or any(not isinstance(asset_id, str) or not asset_id.isdigit() for asset_id in confirmed)
        or len(confirmed) != len(set(confirmed))
        or set(confirmed) != set(asset_ids)
    ):
        raise AssetReleaseError(
            "Подтверждённый Steam-инвентарь должен содержать каждый актив резерва ровно один раз."
        )

    expected_owner = f"FunPay {order_key}"
    if any(asset_owners.get(asset_id) != expected_owner for asset_id in asset_ids):
        raise AssetReleaseError("Обнаружен конфликтующий или чужой резерв актива.")
    if _cached_asset_ids(inventory_cache) & set(asset_ids):
        raise AssetReleaseError(
            "Резервированный актив уже присутствует в локальном кэше; нужна ручная проверка."
        )
    for other_order_key, other_record in ledger["orders"].items():
        if other_order_key == order_key or not isinstance(other_record, dict):
            continue
        other_reservation = other_record.get("reservation")
        if other_reservation is None:
            continue
        if not isinstance(other_reservation, dict):
            raise AssetReleaseError("Резерв другого заказа повреждён.")
        other_ids = other_reservation.get("asset_ids", [])
        if (
            not isinstance(other_ids, list)
            or any(not str(asset_id).isdigit() for asset_id in other_ids)
        ):
            raise AssetReleaseError("Список активов другого резерва повреждён.")
        if set(map(str, other_ids)) & set(asset_ids):
            raise AssetReleaseError("Актив также числится в резерве другого заказа.")
    for voucher_key, voucher in vouchers.items():
        if not isinstance(voucher, dict):
            raise AssetReleaseError(f"Запись резерва кода {voucher_key} повреждена.")
        voucher_ids = voucher.get("reserved_asset_ids") or []
        if (
            not isinstance(voucher_ids, list)
            or any(not str(asset_id).isdigit() for asset_id in voucher_ids)
        ):
            raise AssetReleaseError(f"Резерв кода {voucher_key} повреждён.")
        if set(map(str, voucher_ids)) & set(asset_ids):
            raise AssetReleaseError("Актив также числится в резерве voucher-кода.")

    return record, asset_ids


def preview_asset_release(
    ledger: dict,
    *,
    order_key: str,
    admin_id: int,
    configured_admin_id: object,
    chat_id: object,
    chat_type: object,
    vouchers: dict,
    asset_owners: Mapping[str, str],
    confirmed_inventory_asset_ids: list[str],
    inventory_cache: object,
    release_mode: str = "delivery_failed",
) -> dict[str, Any]:
    if not is_reconciliation_admin(
        configured_admin_id, admin_id, chat_id, chat_type
    ):
        raise AssetReleaseError("Освобождение доступно только администратору в личном чате.")
    record, asset_ids = _validate_order_and_reservation(
        ledger,
        order_key=order_key,
        vouchers=vouchers,
        asset_owners=asset_owners,
        confirmed_inventory_asset_ids=confirmed_inventory_asset_ids,
        inventory_cache=inventory_cache,
        explicit_release=True,
        release_mode=release_mode,
    )
    return {
        "order_key": order_key,
        "funpay_order_number": str(record["funpay_order_number"]),
        "asset_ids": list(asset_ids),
        "status": record["status"],
    }


def build_asset_release_updates(
    ledger: dict,
    inventory_cache: dict,
    *,
    order_key: str,
    vouchers: dict,
    asset_owners: Mapping[str, str],
    confirmed_inventory_asset_ids: list[str],
    admin_id: int,
    configured_admin_id: object,
    chat_id: object,
    chat_type: object,
    reason: str,
    explicit_release: bool,
    restore_assets: Callable[[dict, dict], dict | None],
    transaction_id: str | None = None,
    timestamp: int | None = None,
    release_mode: str = "delivery_failed",
) -> tuple[dict, dict, dict]:
    if not is_reconciliation_admin(
        configured_admin_id, admin_id, chat_id, chat_type
    ):
        raise AssetReleaseError("Освобождение доступно только администратору в личном чате.")
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 500:
        raise AssetReleaseError("Для освобождения обязательно текстовое основание.")
    record, asset_ids = _validate_order_and_reservation(
        ledger,
        order_key=order_key,
        vouchers=vouchers,
        asset_owners=asset_owners,
        confirmed_inventory_asset_ids=confirmed_inventory_asset_ids,
        inventory_cache=inventory_cache,
        explicit_release=explicit_release,
        release_mode=release_mode,
    )

    staged_ledger = copy.deepcopy(ledger)
    staged_cache = copy.deepcopy(inventory_cache)
    staged_record = staged_ledger["orders"][order_key]
    reservation = copy.deepcopy(staged_record["reservation"])
    restored_cache = restore_assets(staged_cache, reservation)
    if restored_cache is None:
        raise AssetReleaseError("Не удалось безопасно восстановить полный резерв в кэш.")

    txid = transaction_id or uuid.uuid4().hex
    if not re.fullmatch(r"[0-9a-f]{32}", txid):
        raise AssetReleaseError("Transaction ID некорректен.")
    event_time = int(time.time()) if timestamp is None else timestamp
    if not isinstance(event_time, int) or isinstance(event_time, bool) or event_time < 0:
        raise AssetReleaseError("Временная метка операции некорректна.")

    audit = staged_ledger.get("delivery_asset_release_audit", [])
    if not isinstance(audit, list):
        raise AssetReleaseError("Журнал освобождения имеет неверную структуру.")
    head = staged_ledger.get("delivery_asset_release_audit_head", _GENESIS)
    if not isinstance(head, str):
        raise AssetReleaseError("Голова журнала освобождения повреждена.")
    event = {
        "transaction_id": txid,
        "order_id": order_key,
        "funpay_order_number": str(record["funpay_order_number"]),
        "asset_ids": list(asset_ids),
        "old_state": record["status"],
        "new_state": "refund_assets_released" if release_mode == "refund_review" else "delivery_failed_assets_released",
        "admin_telegram_id": admin_id,
        "timestamp": event_time,
        "reason": reason.strip(),
        "reservation_check": "passed_exact_asset_set_and_unique_owner",
        "confirmed_inventory_asset_ids": list(asset_ids),
        "sequence": len(audit) + 1,
        "previous_hash": head,
    }
    event["entry_hash"] = _digest(event)
    audit.append(event)
    staged_ledger["delivery_asset_release_audit"] = audit
    staged_ledger["delivery_asset_release_audit_head"] = event["entry_hash"]
    staged_ledger["delivery_asset_release_audit_version"] = _RELEASE_AUDIT_VERSION
    staged_record["reservation"] = None
    staged_record["status"] = event["new_state"]
    staged_record["delivery_assets_released_at"] = event_time
    staged_record["delivery_asset_release_operation_id"] = txid
    staged_record["delivery_assets_released"] = list(asset_ids)
    staged_record["updated_at"] = event_time
    validate_asset_release_audit(staged_ledger)
    return staged_ledger, restored_cache, copy.deepcopy(event)
