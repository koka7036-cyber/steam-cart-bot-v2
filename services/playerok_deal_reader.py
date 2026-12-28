"""Явная сверка сделки Playerok через закреплённый SDK без торговых действий."""
from __future__ import annotations

import os
from pathlib import Path
import re
from threading import Lock

from services.digital_order_review import _read_record
from services.playerok_chat_reader import PlayerokChatReader, создать_sdk_клиент_playerok

_ID = re.compile(r"[A-Za-z0-9._-]{1,128}\Z", re.ASCII)


def _identity(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _локальный_возврат_подтверждён(deal_id, record):
    return (_identity(deal_id) and isinstance(record, dict) and record.get("deal_id") == deal_id
            and _identity(record.get("item_id")) and record.get("mapping_conflict", False) is False
            and record.get("platform_status") == "rolled_back"
            and record.get("fulfillment_status") == "rolled_back")


class PlayerokDealReader(PlayerokChatReader):
    def сверить(self, deal_id, record, *, deal_type, paid_status, out_direction):
        """Сверить владельца, статус и объявление. Количество SDK не подтверждает."""
        if not _identity(deal_id) or not isinstance(deal_type, type):
            raise ValueError("Некорректный запрос сделки")
        if (not isinstance(record, dict) or record.get("deal_id") != deal_id
                or not _identity(record.get("item_id")) or record.get("mapping_conflict", False) is not False):
            return {"статус": "Локальная привязка сделки не подтверждена.", "подтверждено": False}

        async def read(client):
            account = await client.get_me(force_reload=True)
            deal = await client.get_deal(deal_id)
            if type(deal) is not deal_type or getattr(deal, "id", None) != deal_id:
                raise ValueError("SDK не подтвердил сделку")
            if getattr(deal, "direction", None) is not out_direction:
                raise ValueError("Сделка не принадлежит исходящим продажам")
            item = getattr(deal, "item", None)
            owner = getattr(getattr(item, "user", None), "id", None)
            account_id = getattr(account, "id", None)
            if not _identity(account_id) or owner != account_id:
                raise ValueError("Владелец объявления не подтверждён")
            if getattr(item, "id", None) != record["item_id"]:
                return {"статус": "Объявление площадки не совпадает с локальной записью.", "подтверждено": False}
            if getattr(deal, "status", None) is not paid_status or getattr(deal, "has_problem", None) is not False:
                return {"статус": "Оплата сделки без спора не подтверждена площадкой.", "подтверждено": False}
            if record.get("platform_status") != "paid":
                return {"статус": "Статус площадки расходится с локальным журналом.", "подтверждено": False}
            return {"статус": "Оплата и объявление подтверждены площадкой. Число продаж требует отдельной проверки.",
                    "подтверждено": True}

        return self._выполнить(read)

    def сверить_возврат(self, deal_id, record, *, deal_type, refund_status, out_direction):
        """Подтвердить возврат точной сделки через read-only SDK до освобождения резерва."""
        if not isinstance(deal_type, type) or refund_status is None or out_direction is None:
            raise ValueError("Некорректный контракт проверки возврата")
        if not _локальный_возврат_подтверждён(deal_id, record):
            return False

        async def read(client):
            account = await client.get_me(force_reload=True)
            deal = await client.get_deal(deal_id)
            if type(deal) is not deal_type or getattr(deal, "id", None) != deal_id:
                raise ValueError("SDK не подтвердил сделку")
            if getattr(deal, "direction", None) is not out_direction:
                raise ValueError("Сделка не принадлежит исходящим продажам")
            item = getattr(deal, "item", None)
            owner = getattr(getattr(item, "user", None), "id", None)
            account_id = getattr(account, "id", None)
            if not _identity(account_id) or owner != account_id:
                raise ValueError("Владелец объявления не подтверждён")
            return (getattr(item, "id", None) == record["item_id"]
                    and getattr(deal, "status", None) is refund_status
                    and getattr(deal, "has_problem", None) is False)

        return self._выполнить(read)


def _сверить_оплаченную_сделку_playerok(deal_id, record, project_root):
    """Проверить точную сделку авторизованным SDK без изменения данных."""
    token = os.environ.get("PLAYEROK_TOKEN", "").strip()
    if not token:
        raise ValueError("PLAYEROK_TOKEN не настроен")
    from PyPlayerokAPI.models.item import ItemDeal
    from PyPlayerokAPI.types.enums import ItemDealStatuses, ItemDealDirections

    reader = PlayerokDealReader(
        lambda value: создать_sdk_клиент_playerok(value, project_root=project_root), token=token,
    )
    return reader.сверить(deal_id, record, deal_type=ItemDeal, paid_status=ItemDealStatuses.PAID,
                         out_direction=ItemDealDirections.OUT)


def поставщик_сверки_сделки_playerok(data_root: Path, project_root: Path):
    """Создать функцию без чтения токена и сетевых запросов до вызова."""
    lock = Lock()
    def review(deal_id):
        if not _identity(deal_id):
            raise ValueError("Некорректный ID сделки")
        record = _read_record(data_root, "Playerok", deal_id)
        if record is None:
            return {"статус": "Заказ не найден в локальном журнале.", "подтверждено": False}
        if not lock.acquire(blocking=False):
            raise RuntimeError("Сверка Playerok уже выполняется")
        try:
            return _сверить_оплаченную_сделку_playerok(deal_id, record, project_root)
        finally:
            lock.release()
    return review


def поставщик_сверки_возврата_playerok(project_root: Path):
    """Создать проверку возврата без чтения токена и обращения к SDK до вызова."""
    lock = Lock()

    def review(deal_id, record):
        if not _локальный_возврат_подтверждён(deal_id, record):
            return False
        if not lock.acquire(blocking=False):
            raise RuntimeError("Сверка возврата Playerok уже выполняется")
        try:
            token = os.environ.get("PLAYEROK_TOKEN", "").strip()
            if not token:
                raise ValueError("PLAYEROK_TOKEN не настроен")
            from PyPlayerokAPI.models.item import ItemDeal
            from PyPlayerokAPI.types.enums import ItemDealStatuses, ItemDealDirections

            reader = PlayerokDealReader(
                lambda value: создать_sdk_клиент_playerok(value, project_root=project_root), token=token,
            )
            return reader.сверить_возврат(deal_id, record, deal_type=ItemDeal,
                                         refund_status=ItemDealStatuses.ROLLED_BACK,
                                         out_direction=ItemDealDirections.OUT)
        finally:
            lock.release()

    return review


def поставщик_подтверждённого_количества_playerok(data_root: Path, project_root: Path, *, источник_количества):
    """Связать независимый источник количества с проверкой оплаченной сделки SDK.

    Источник получает ID сделки и лота и возвращает ПодтверждённоеКоличествоPlayerok.
    Размер набора, цена и текст объявления не заменяют подтверждение количества.
    Функция не запускается автоматически и не совершает торговых действий.
    """
    from services.playerok_verified_digital import ПодтверждённоеКоличествоPlayerok

    if not callable(источник_количества):
        raise TypeError("Нужен доверенный источник числа продаж Playerok")
    lock = Lock()

    def read(deal_id):
        if not _identity(deal_id):
            raise ValueError("Некорректный ID сделки")
        if not lock.acquire(blocking=False):
            raise RuntimeError("Сверка количества Playerok уже выполняется")
        try:
            record = _read_record(data_root, "Playerok", deal_id)
            if (not isinstance(record, dict) or record.get("deal_id") != deal_id
                    or not _identity(record.get("item_id")) or record.get("platform_status") != "paid"
                    or record.get("mapping_conflict", False) is not False):
                return None
            proof = источник_количества(deal_id, record["item_id"])
            if (type(proof) is not ПодтверждённоеКоличествоPlayerok or proof.заказ_id != deal_id
                    or proof.лот_id != record["item_id"] or type(proof.продаж) is not int
                    or not 1 <= proof.продаж <= 10_000):
                return None
            result = _сверить_оплаченную_сделку_playerok(deal_id, record, project_root)
            return proof if isinstance(result, dict) and result.get("подтверждено") is True else None
        finally:
            lock.release()
    return read
