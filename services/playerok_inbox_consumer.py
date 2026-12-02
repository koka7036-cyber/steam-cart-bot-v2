"""Сверка Playerok inbox; operational writes gated and follow snapshot CAS."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol
from services.sqlite_trading_store import КонфликтРезервирования
from services.sqlite_task_queue import SQLiteОчередьЗадач

from product_model import Product
from services.marketplace_order_adapter import разрешить_и_проецировать_playerok_заказ
from services.playerok_event_adapter import нормализовать_playerok_событие
from services.trading_core import Заказ, ТорговоеСобытие, СостояниеЗаказа, ОчередьЗадач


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
    def сохранить_снимок_и_применить_playerok_событие(
        self, событие: ТорговоеСобытие, заказ: Заказ, *,
        ожидаемая_ревизия: int | None, принимать_оплаченные_заказы: bool,
    ) -> bool: ...


@dataclass(frozen=True)
class РезультатСверки:
    проверено: int
    завершено: int
    ручная_проверка: int
    отложено: int
    заказы: tuple[Заказ, ...]


class PlayerokInboxConsumer:
    """Сверяет inbox; gated intake may record orders/release safe refunds, never deliver."""

    def __init__(
        self,
        store: ХранилищеInbox,
        *,
        очередь: ОчередьЗадач | None = None,
        загрузить_ledger: Callable[[], Mapping[str, object]],
        загрузить_каталог: Callable[[], Sequence[Product]],
        принимать_оплаченные_заказы: bool = False,
    ) -> None:
        self._store = store
        self._очередь = (
            очередь if очередь is not None
            else SQLiteОчередьЗадач(store, namespace="Playerok")
        )
        if self._очередь.namespace != "Playerok":
            raise ValueError("Очередь consumer должна принадлежать Playerok")
        if not isinstance(принимать_оплаченные_заказы, bool):
            raise ValueError("Флаг приёма оплаченных заказов должен быть логическим")
        self._загрузить_ledger = загрузить_ledger
        self._загрузить_каталог = загрузить_каталог
        self._принимать_оплаченные_заказы = принимать_оплаченные_заказы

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
                ):
                    if self._очередь.отправить_на_проверку(event):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                projection = разрешить_и_проецировать_playerok_заказ(
                    record, self._загрузить_каталог(),
                )
                if projection.заказ is None:
                    if self._очередь.отправить_на_проверку(event):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                if not self._событие_совместимо_с_проекцией(event.тип, projection.заказ.состояние):
                    if self._очередь.отправить_на_проверку(event):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                требует_ручной_проверки = (
                    projection.заказ.состояние is СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА
                )
                разрешённая_ручная_сверка = (
                    self._принимать_оплаченные_заказы
                    and event.тип in {
                        "deal_has_problem:problem",
                        "deal_problem_resolved:problem_resolved",
                        "deal_status_changed:problem",
                        "deal_status_changed:problem_resolved",
                    }
                )
                if требует_ручной_проверки and not разрешённая_ручная_сверка:
                    if self._очередь.отправить_на_проверку(event):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                current = self._store.получить_снимок_заказа(
                    projection.заказ.площадка, projection.заказ.идентификатор,
                )
                if current is not None and not self._совместимое_состояние(
                    current.заказ.состояние, projection.заказ.состояние,
                ):
                    if self._очередь.отправить_на_проверку(event):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                if not self._store.сохранить_снимок_и_применить_playerok_событие(
                    event,
                    projection.заказ,
                    ожидаемая_ревизия=current.ревизия if current is not None else None,
                    принимать_оплаченные_заказы=self._принимать_оплаченные_заказы,
                ):
                    self._очередь.отложить(event)
                    deferred += 1
                    continue
                if требует_ручной_проверки:
                    if self._очередь.отправить_на_проверку(event):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                if not self._очередь.завершить(event):
                    deferred += 1
                    continue
                orders.append(projection.заказ)
                done += 1
            except КонфликтРезервирования:
                if self._очередь.отправить_на_проверку(event):
                    manual += 1
                else:
                    deferred += 1
            except (OSError, TypeError, ValueError, KeyError):
                self._очередь.отложить(event)
                deferred += 1
        return РезультатСверки(len(events), done, manual, deferred, tuple(orders))

    @staticmethod
    def _событие_совместимо_с_проекцией(
        event_type: str, state: СостояниеЗаказа,
    ) -> bool:
        """Не применять сохранённый статус, противоречащий типу receipt."""
        expected = {
            "item_paid:paid": {СостояниеЗаказа.ОПЛАЧЕН},
            "new_deal:paid": {СостояниеЗаказа.ОПЛАЧЕН},
            "deal_status_changed:paid": {СостояниеЗаказа.ОПЛАЧЕН},
            "item_sent:sent": {СостояниеЗаказа.ВЫДАН},
            "deal_status_changed:sent": {СостояниеЗаказа.ВЫДАН},
            "deal_confirmed:confirmed": {СостояниеЗаказа.ЗАВЕРШЁН},
            "deal_confirmed_automatically:confirmed": {СостояниеЗаказа.ЗАВЕРШЁН},
            "deal_status_changed:confirmed": {СостояниеЗаказа.ЗАВЕРШЁН},
            "deal_rolled_back:rolled_back": {
                СостояниеЗаказа.ОТМЕНЁН, СостояниеЗаказа.ВОЗВРАТ,
            },
            "deal_status_changed:rolled_back": {
                СостояниеЗаказа.ОТМЕНЁН, СостояниеЗаказа.ВОЗВРАТ,
            },
            "deal_has_problem:problem": {СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА},
            "deal_status_changed:problem": {СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА},
            "deal_problem_resolved:problem_resolved": {СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА},
            "deal_status_changed:problem_resolved": {СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА},
        }
        permitted = expected.get(event_type)
        return permitted is None or state in permitted

    @staticmethod
    def _совместимое_состояние(
        текущее: СостояниеЗаказа, новое: СостояниеЗаказа,
    ) -> bool:
        """Разрешить повтор и только допустимые продвижения статуса заказа."""
        if текущее is новое:
            return True
        переходы = {
            СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ: {
                СостояниеЗаказа.ОПЛАЧЕН,
                СостояниеЗаказа.ВЫДАН,
                СостояниеЗаказа.ЗАВЕРШЁН,
                СостояниеЗаказа.ОТМЕНЁН,
                СостояниеЗаказа.ВОЗВРАТ,
                СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
            },
            СостояниеЗаказа.ОПЛАЧЕН: {
                СостояниеЗаказа.ВЫДАН,
                СостояниеЗаказа.ЗАВЕРШЁН,
                СостояниеЗаказа.ОТМЕНЁН,
                СостояниеЗаказа.ВОЗВРАТ,
                СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
            },
            СостояниеЗаказа.ВЫДАН: {
                СостояниеЗаказа.ЗАВЕРШЁН,
                СостояниеЗаказа.ВОЗВРАТ,
                СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
            },
            СостояниеЗаказа.ЗАВЕРШЁН: {
                СостояниеЗаказа.ВОЗВРАТ,
                СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
            },
            СостояниеЗаказа.ОТМЕНЁН: {
                СостояниеЗаказа.ВОЗВРАТ,
                СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
            },
            СостояниеЗаказа.ВОЗВРАТ: {СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА},
            СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА: set(),
        }
        return новое in переходы.get(текущее, set())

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
        return normalized == event
