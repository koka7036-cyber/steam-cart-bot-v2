"""Read-only reconciliation consumer for normalized Playerok inbox events."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol
from services.sqlite_trading_store import КонфликтРезервирования

from product_model import Product
from services.marketplace_order_adapter import разрешить_и_проецировать_playerok_заказ
from services.playerok_event_adapter import нормализовать_playerok_событие
from services.trading_core import Заказ, ТорговоеСобытие, СостояниеЗаказа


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


@dataclass(frozen=True)
class РезультатСверки:
    проверено: int
    завершено: int
    ручная_проверка: int
    отложено: int
    заказы: tuple[Заказ, ...]


class PlayerokInboxConsumer:
    """Сверяет inbox со старыми источниками и не резервирует склад/выдачу."""

    def __init__(
        self,
        store: ХранилищеInbox,
        *,
        загрузить_ledger: Callable[[], Mapping[str, object]],
        загрузить_каталог: Callable[[], Sequence[Product]],
    ) -> None:
        self._store = store
        self._загрузить_ledger = загрузить_ledger
        self._загрузить_каталог = загрузить_каталог

    def обработать(self, limit: int = 10) -> РезультатСверки:
        self._store.восстановить_прерванные_события(источник="Playerok")
        events = self._store.забрать_события(limit, источник="Playerok")
        done = manual = deferred = 0
        orders: list[Заказ] = []
        for event in events:
            try:
                if not self._валидное_событие(event):
                    if self._store.отправить_событие_на_проверку(
                        event.источник, event.идентификатор, claim_token=event.claim_token,
                    ):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                if event.тип.endswith(":unknown"):
                    if self._store.отправить_событие_на_проверку(
                        event.источник, event.идентификатор, claim_token=event.claim_token,
                    ):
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
                    if self._store.отправить_событие_на_проверку(
                        event.источник, event.идентификатор, claim_token=event.claim_token,
                    ):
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
                    if self._store.отправить_событие_на_проверку(
                        event.источник, event.идентификатор, claim_token=event.claim_token,
                    ):
                        manual += 1
                    else:
                        deferred += 1
                    continue
                current = self._store.получить_снимок_заказа(
                    projection.заказ.площадка, projection.заказ.идентификатор,
                )
                if not self._store.сохранить_снимок_заказа(
                    projection.заказ,
                    ожидаемая_ревизия=current.ревизия if current is not None else None,
                ):
                    self._store.отложить_событие(
                        event.источник, event.идентификатор, claim_token=event.claim_token,
                    )
                    deferred += 1
                    continue
                if not self._store.завершить_событие(
                    event.источник, event.идентификатор, claim_token=event.claim_token,
                ):
                    deferred += 1
                    continue
                orders.append(projection.заказ)
                done += 1
            except КонфликтРезервирования:
                if self._store.отправить_событие_на_проверку(
                    event.источник, event.идентификатор, claim_token=event.claim_token,
                ):
                    manual += 1
                else:
                    deferred += 1
            except (OSError, TypeError, ValueError, KeyError):
                self._store.отложить_событие(
                    event.источник, event.идентификатор, claim_token=event.claim_token,
                )
                deferred += 1
        return РезультатСверки(len(events), done, manual, deferred, tuple(orders))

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
