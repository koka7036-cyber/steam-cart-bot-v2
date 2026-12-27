"""Передача локальных уведомлений FunPay в inbox без подтверждения оплаты."""
from __future__ import annotations

import re
from collections.abc import Callable

from services.funpay_inbox_consumer import событие_оплаты_funpay, событие_возврата_funpay

_NUMBER = re.compile(r"[A-Z0-9]{4,24}\Z", re.ASCII)
_TYPES = {"order_paid": событие_оплаты_funpay, "order_refunded": событие_возврата_funpay}
_FIELD = "core_event_outbox"


def _проверить_очередь(ledger: dict) -> dict:
    pending = ledger.get(_FIELD, {})
    if not isinstance(pending, dict) or len(pending) > 10000:
        raise ValueError("Повреждена очередь передачи FunPay")
    for key, value in pending.items():
        if type(key) is not str or value is not True:
            raise ValueError("Повреждена очередь передачи FunPay")
        kind, separator, number = key.partition(":")
        if not separator or kind not in _TYPES or not _NUMBER.fullmatch(number):
            raise ValueError("Повреждена очередь передачи FunPay")
    return pending


def пометить_событие_funpay(ledger: dict, number: str, kind: str) -> bool:
    """Записать подсказку вместе с журналом. Подтверждение делает обработчик ядра."""
    if type(number) is not str or not _NUMBER.fullmatch(number) or kind not in _TYPES:
        return False
    pending = _проверить_очередь(ledger)
    key = f"{kind}:{number}"
    if key not in pending and len(pending) >= 10000:
        raise ValueError("Очередь передачи FunPay заполнена")
    pending[key] = True
    ledger[_FIELD] = pending
    return True


def передать_события_funpay(ledger: dict, publish: Callable, *, limit: int = 100) -> int:
    """Удалить отметки из копии журнала после долговечной публикации.

    Вызывающая сторона сохраняет журнал под своей блокировкой. При сбое сохранения
    повторная публикация безопасна благодаря идентификатору события ядра.
    """
    if type(limit) is not int or not 1 <= limit <= 1000 or not callable(publish):
        raise ValueError("Некорректные параметры передачи FunPay")
    pending = _проверить_очередь(ledger)
    count = 0
    for key in list(pending)[:limit]:
        kind, number = key.split(":", 1)
        publish(_TYPES[kind](number))
        del pending[key]
        count += 1
    if not pending:
        ledger.pop(_FIELD, None)
    return count
