"""Сверка событий Playerok и безопасное резервирование оплаченных заказов."""
from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from hashlib import sha256
from typing import Protocol
from services.sqlite_trading_store import КонфликтРезервирования, НедостаточноЕдиниц
from services.sqlite_task_queue import SQLiteОчередьЗадач, отправить_после_сбоя

from product_model import Product
from services.digital_marketplace_binding import проецировать_цифровую_покупку
from services.marketplace_order_adapter import РезультатПроекции, разрешить_и_проецировать_playerok_заказ
from services.playerok_verified_digital import (
    ПодтверждённоеКоличествоPlayerok, проверить_цифровой_заказ_playerok,
)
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
        требуемый_claim: ТорговоеСобытие, точные_единицы: tuple[str, ...] | None = None,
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
        загрузить_количество: Callable[[str], ПодтверждённоеКоличествоPlayerok | None] | None = None,
        проверить_возврат: Callable[[str, Mapping[str, object]], bool] | None = None,
        проверить_оплату: Callable[[str, Mapping[str, object]], bool] | None = None,
        планировать_steam: Callable | None = None,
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
        if загрузить_количество is not None and not callable(загрузить_количество):
            raise TypeError("Источник числа продаж должен быть вызываемым")
        if проверить_возврат is not None and not callable(проверить_возврат):
            raise TypeError("Источник проверки возврата должен быть вызываемым")
        # Источник должен независимо подтвердить число продаж конкретной сделки и лота.
        self._загрузить_количество = загрузить_количество
        self._проверить_возврат = проверить_возврат
        if проверить_оплату is not None and not callable(проверить_оплату):
            raise TypeError("Источник проверки оплаты должен быть вызываемым")
        self._проверить_оплату = проверить_оплату
        if планировать_steam is not None and not callable(планировать_steam):
            raise TypeError("Источник плана Steam должен быть вызываемым")
        self._планировать_steam = планировать_steam

    def обработать(self, limit: int = 10) -> РезультатСверки:
        self._очередь.восстановить_истёкшие()
        events = self._очередь.забрать(limit)
        done = manual = deferred = 0
        orders: list[Заказ] = []
        for event in events:
            try:
                if not self._валидное_событие(event):
                    if self._очередь.отправить_на_проверку(event, причина="invalid_event"):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                if event.тип.endswith(":unknown"):
                    if self._очередь.отправить_на_проверку(event, причина="invalid_event"):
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
                    if self._очередь.отправить_на_проверку(event, причина="identity_mismatch"):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                current = self._store.получить_снимок_заказа("Playerok", event.заказ_id)
                catalog = self._загрузить_каталог()
                steam_plan = None
                if event.тип == "item_paid:paid":
                    if self._проверить_оплату is not None and self._проверить_оплату(event.заказ_id, record) is not True:
                        raise RuntimeError("Оплата Playerok не подтверждена повторным чтением")
                    quantity = (
                        self._загрузить_количество(event.заказ_id)
                        if self._загрузить_количество is not None else None
                    )
                    verified = проверить_цифровой_заказ_playerok(record, event, количество=quantity)
                    try:
                        steam_product = (verified.покупка is not None and any(
                            p.playerok_item_id == verified.покупка.лот_id and p.delivery_method == "steam_trade"
                            for p in catalog
                        ))
                        if steam_product and self._планировать_steam is not None:
                            steam_plan = self._планировать_steam(record, event, quantity, catalog)
                            if steam_plan is None:
                                raise ValueError("План Steam не подтверждён")
                            order = steam_plan.заказ
                            if order.площадка != "Playerok" or order.идентификатор != event.заказ_id:
                                raise ValueError("План Steam относится к другой сделке")
                        else:
                            order = проецировать_цифровую_покупку(verified.покупка, catalog)
                    except ValueError:
                        projection = РезультатПроекции(None, verified.причина or "product_mapping_invalid")
                    else:
                        projection = РезультатПроекции(order)
                else:
                    steam_mapping = any(
                        p.playerok_item_id == record.get("item_id") and p.delivery_method == "steam_trade"
                        for p in catalog
                    )
                    if steam_mapping:
                        projection = (self._проецировать_из_снимка(record, catalog, current.заказ)
                                      if current is not None else РезультатПроекции(None, "order_unconfirmed"))
                    else:
                        projection = разрешить_и_проецировать_playerok_заказ(record, catalog)
                    if projection.заказ is None and current is not None:
                        # Универсальный товар: количество берём только из ранее сохранённого
                        # снимка. Неподтверждённое число наборов из ledger не используем.
                        projection = self._проецировать_из_снимка(record, catalog, current.заказ)
                if (
                    projection.заказ is None
                    or projection.заказ.состояние is СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА
                ):
                    reason = "payment_unconfirmed" if event.тип == "item_paid:paid" else "order_unconfirmed"
                    if self._очередь.отправить_на_проверку(event, причина=reason):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                if projection.заказ.состояние is СостояниеЗаказа.ВОЗВРАТ and (
                    self._проверить_возврат is None
                    or self._проверить_возврат(event.заказ_id, record) is not True
                ):
                    if self._очередь.отправить_на_проверку(event, причина="refund_unconfirmed"):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                if event.тип == "item_paid:paid":
                    reservation_id = self._paid_reservation_id(projection.заказ)
                    reserved = self._store.создать_оплаченный_снимок_и_резервировать(
                        projection.заказ,
                        reservation_id,
                        ожидаемая_ревизия=current.ревизия if current is not None else None,
                        требуемый_claim=event,
                        **({"точные_единицы": steam_plan.единицы} if steam_plan is not None else {}),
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
                            if self._очередь.отправить_на_проверку(event, причина="reservation_conflict"):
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
            except (КонфликтРезервирования, НедостаточноЕдиниц) as exc:
                reason = "stock_insufficient" if isinstance(exc, НедостаточноЕдиниц) else "reservation_conflict"
                if self._очередь.отправить_на_проверку(event, причина=reason):
                    manual += 1
                else:
                    deferred += 1
            except Exception as exc:
                # Сбой чтения или проекции не должен оставлять остальные
                # уже захваченные события в ожидании истечения lease.
                if отправить_после_сбоя(self._очередь, event):
                    manual += 1
                else:
                    deferred += 1
                logging.getLogger(__name__).warning(
                    "Сбой сверки события очереди Playerok (%s)", type(exc).__name__,
                )
        return РезультатСверки(len(events), done, manual, deferred, tuple(orders))

    @staticmethod
    def _проецировать_из_снимка(
        record: Mapping[str, object], catalog: Sequence[Product], order: Заказ,
    ) -> РезультатПроекции:
        """Обновить статус универсального заказа, сохранив подтверждённое количество."""
        states = {
            "sent": СостояниеЗаказа.ВЫДАН,
            "confirmed": СостояниеЗаказа.ЗАВЕРШЁН,
            "rolled_back": СостояниеЗаказа.ВОЗВРАТ,
        }
        status = record.get("platform_status")
        if (not isinstance(status, str) or status not in states or record.get("fulfillment_status") != status
                or order.площадка != "Playerok" or order.идентификатор != record.get("deal_id")):
            return РезультатПроекции(None, "status_requires_review")
        matches = [p for p in catalog if isinstance(p, Product)
                   and p.playerok_item_id == record.get("item_id")]
        if (len(matches) != 1 or matches[0].product_id != order.товар_id
                or (matches[0].playerok_units_per_item is None and not (
                    matches[0].delivery_method == "steam_trade"
                    and matches[0].catalog_active is True and matches[0].playerok_sets_per_item in (1, 5)
                ))
                or sum(isinstance(p, Product) and p.product_id == order.товар_id for p in catalog) != 1):
            return РезультатПроекции(None, "product_mapping_conflict")
        return РезультатПроекции(replace(order, состояние=states[status]))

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
