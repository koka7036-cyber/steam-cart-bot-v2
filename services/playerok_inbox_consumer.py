"""Сверка событий Playerok и безопасное резервирование оплаченных заказов."""
from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from typing import Protocol
from services.sqlite_trading_store import КонфликтРезервирования, НедостаточноЕдиниц
from services.sqlite_task_queue import SQLiteОчередьЗадач

from product_model import Product
from services.marketplace_order_adapter import разрешить_и_проецировать_playerok_заказ
from services.playerok_event_adapter import нормализовать_playerok_событие
from services.trading_core import (
    Заказ, ТорговоеСобытие, СостояниеЗаказа, СостояниеРезерва, ОчередьЗадач,
)


class ХранилищеInbox(Protocol):
    def восстановить_прерванные_события(self, *, источник: str | None = None) -> int: ...
    def забрать_события(
        self, limit: int = 10, *, источник: str | None = None,
    ) -> tuple[ТорговоеСобытие, ...]: ...
    def завершить_событие(self, источник: str, event_id: str, *, claim_token: str) -> bool: ...
    def отправить_событие_на_проверку(
        self, источник: str, event_id: str, *, claim_token: str,
    ) -> bool: ...
    def отложить_событие(self, источник: str, event_id: str, *, claim_token: str) -> bool: ...
    def получить_снимок_заказа(self, площадка: str, заказ_id: str): ...
    def сохранить_снимок_заказа(
        self, заказ: Заказ, *, ожидаемая_ревизия: int | None,
        требуемый_claim: ТорговоеСобытие | None = None,
    ) -> bool: ...
    def получить_резерв_заказа(self, площадка: str, заказ_id: str): ...
    def создать_оплаченный_снимок_и_резервировать(
        self, заказ: Заказ, резерв_id: str, *, ожидаемая_ревизия: int | None,
        требуемый_claim: ТорговоеСобытие,
    ): ...
    def сохранить_возврат_и_освободить_резерв(
        self, заказ: Заказ, *, ожидаемая_ревизия: int | None,
        требуемый_claim: ТорговоеСобытие,
    ) -> bool: ...


@dataclass(frozen=True)
class РезультатСверки:
    проверено: int
    завершено: int
    ручная_проверка: int
    отложено: int
    заказы: tuple[Заказ, ...]


class PlayerokInboxConsumer:
    """Проецирует inbox; только явная оплата резервирует общий склад, без выдачи."""

    def __init__(
        self,
        store: ХранилищеInbox,
        *,
        очередь: ОчередьЗадач | None = None,
        загрузить_ledger: Callable[[], Mapping[str, object]],
        загрузить_каталог: Callable[[], Sequence[Product]],
    ) -> None:
        self._store = store
        self._очередь = (
            очередь if очередь is not None
            else SQLiteОчередьЗадач(store, namespace="Playerok")
        )
        if self._очередь.namespace != "Playerok":
            raise ValueError("Очередь consumer должна принадлежать Playerok")
        self._загрузить_ledger = загрузить_ledger
        self._загрузить_каталог = загрузить_каталог

    def обработать(self, limit: int = 10) -> РезультатСверки:
        self._очередь.восстановить_истёкшие()
        events = self._очередь.забрать(limit)
        done = manual = deferred = 0
        orders: list[Заказ] = []
        for event in events:
            try:
                if not self._валидное_событие(event):
                    if self._очередь.отправить_на_проверку(event):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                if event.тип.endswith(":unknown"):
                    if self._очередь.отправить_на_проверку(event):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                ledger = self._загрузить_ledger()
                raw_orders = ledger.get("orders") if isinstance(ledger, Mapping) else None
                record = raw_orders.get(event.заказ_id) if isinstance(raw_orders, Mapping) else None
                if (
                    not isinstance(record, Mapping)
                    or record.get("deal_id") != event.заказ_id
                    or record.get("mapping_conflict") is True
                    or not self._идентичность_события_совпадает_с_записью(event, record)
                ):
                    if self._очередь.отправить_на_проверку(event):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                projection = разрешить_и_проецировать_playerok_заказ(
                    record, self._загрузить_каталог(),
                )
                if (
                    projection.заказ is None
                    or projection.заказ.состояние is СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА
                ):
                    if self._очередь.отправить_на_проверку(event):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                current = self._store.получить_снимок_заказа(
                    projection.заказ.площадка, projection.заказ.идентификатор,
                )
                if event.тип == "item_paid:paid":
                    reservation_id = self._paid_reservation_id(projection.заказ)
                    reserved = self._store.создать_оплаченный_снимок_и_резервировать(
                        projection.заказ,
                        reservation_id,
                        ожидаемая_ревизия=current.ревизия if current is not None else None,
                        требуемый_claim=event,
                    )
                    if reserved is None:
                        self._очередь.отложить(event)
                        deferred += 1
                        continue
                elif projection.заказ.состояние is СостояниеЗаказа.ВОЗВРАТ:
                    if event.тип == "deal_rolled_back:rolled_back":
                        if not self._store.сохранить_возврат_и_освободить_резерв(
                            projection.заказ,
                            ожидаемая_ревизия=current.ревизия if current is not None else None,
                            требуемый_claim=event,
                        ):
                            self._очередь.отложить(event)
                            deferred += 1
                            continue
                    else:
                        reservation = self._store.получить_резерв_заказа(
                            projection.заказ.площадка, projection.заказ.идентификатор,
                        )
                        if reservation is not None and reservation.состояние is not СостояниеРезерва.ОСВОБОЖДЁН:
                            if self._очередь.отправить_на_проверку(event):
                                manual += 1
                            else:
                                deferred += 1
                            continue
                        if not self._store.сохранить_снимок_заказа(
                            projection.заказ,
                            ожидаемая_ревизия=current.ревизия if current is not None else None,
                            требуемый_claim=event,
                        ):
                            self._очередь.отложить(event)
                            deferred += 1
                            continue
                elif not self._store.сохранить_снимок_заказа(
                    projection.заказ,
                    ожидаемая_ревизия=current.ревизия if current is not None else None,
                    требуемый_claim=event,
                ):
                    self._очередь.отложить(event)
                    deferred += 1
                    continue
                if not self._очередь.завершить(event):
                    deferred += 1
                    continue
                orders.append(projection.заказ)
                done += 1
            except (КонфликтРезервирования, НедостаточноЕдиниц):
                if self._очередь.отправить_на_проверку(event):
                    manual += 1
                else:
                    deferred += 1
            except Exception as exc:
                # Сбой чтения или проекции не должен оставлять остальные
                # уже захваченные события в ожидании истечения lease.
                self._очередь.отложить(event)
                logging.getLogger(__name__).warning(
                    "Сбой сверки события очереди Playerok (%s)", type(exc).__name__,
                )
                deferred += 1
        return РезультатСверки(len(events), done, manual, deferred, tuple(orders))

    @staticmethod
    def _paid_reservation_id(order: Заказ) -> str:
        digest = sha256(f"{order.площадка}\0{order.идентификатор}".encode("utf-8")).hexdigest()
        return f"playerok-{digest}"

    @staticmethod
    def _идентичность_события_совпадает_с_записью(
        event: ТорговоеСобытие, record: Mapping[str, object],
    ) -> bool:
        """Сверить redacted event digest с доступной идентичностью ledger."""
        event_type, status = event.тип.split(":", 1)
        item_id = record.get("item_id")
        sets = record.get("sets")
        item_candidates = (None,) if item_id is None else (None, item_id)
        set_candidates = (None,) if sets is None else (None, sets)
        for candidate_item in item_candidates:
            for candidate_sets in set_candidates:
                normalized = нормализовать_playerok_событие({
                    "deal_id": event.заказ_id,
                    "event_type": event_type.upper(),
                    "status": status,
                    "item_id": candidate_item,
                    "sets": candidate_sets,
                })
                if (
                    normalized is not None
                    and normalized.идентификатор == event.идентификатор
                ):
                    return True
        return False

    @staticmethod
    def _валидное_событие(event: ТорговоеСобытие) -> bool:
        if event.источник != "Playerok" or not event.заказ_id or ":" not in event.тип:
            return False
        event_type, status = event.тип.split(":", 1)
        normalized = нормализовать_playerok_событие({
            "deal_id": event.заказ_id,
            "event_type": event_type.upper(),
            "status": status,
        })
        # Listing ID and quantity contribute to the digest but are deliberately
        # not persisted in the minimal inbox event. Their digest is reconciled
        # against the corresponding ledger record after lookup.
        return bool(
            normalized is not None
            and normalized.тип == event.тип
            and re.fullmatch(r"[0-9a-f]{64}", event.идентификатор)
            and event.ключ_идемпотентности == f"Playerok:{event.идентификатор}"
        )
