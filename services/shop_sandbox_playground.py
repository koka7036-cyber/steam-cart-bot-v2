"""Пошаговое воспроизведение тестового магазина в SQLite-памяти."""
from collections import deque
from contextlib import closing
import sqlite3

from services.local_shop_sandbox import (
    ЛокальнаяВыдача, ЛокальнаяПлощадка, ЛокальныйМагазин, СобытиеЗаказа,
)
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import Заказ, СостояниеЗаказа, СостояниеВыдачи, ТорговоеСобытие
from services.trading_recovery import МенеджерВосстановленияТорговогоЯдра

_PLATFORMS = ("FunPay", "Playerok")
_ACTIONS = {"pay", "repeat", "cancel", "refund", "process", "timeout", "unknown", "restart"}
_PRODUCT = "demo-product"
_STATUS = {
    "new": "Новый", "awaiting_payment": "Ожидает оплаты", "paid": "Оплачен",
    "processing": "В обработке", "reserved": "В резерве", "sending": "Выдаётся",
    "delivered": "Выдан", "completed": "Завершён", "cancelled": "Отменён",
    "refunded": "Возврат", "manual_review": "Ручная проверка",
    "delivery_uncertain": "Выдача не подтверждена",
}
_RESULTS = {
    "ожидает_оплаты": "Ожидает оплаты", "delivered": "Выдан",
    "повтор_игнорирован": "Повтор проигнорирован", "недостаточно_товара": "Недостаточно товара",
    "резерв_освобождён": "Резерв освобождён", "отмена_без_резерва": "Отмена без резерва",
    "требуется_проверка": "Требуется ручная проверка", "unknown": "Выдача не подтверждена",
    "failed": "Выдача не удалась", "manual_review": "Ручная проверка",
    "очередь_пуста": "Очередь пуста", "событие_пропущено": "Событие пропущено",
    "аренда_события_утеряна": "Аренда события утрачена",
}


def _validate(actions):
    if type(actions) is not list or len(actions) > 100:
        raise ValueError("Нужно не более 100 действий")
    for action in actions:
        if type(action) is not dict or type(action.get("type")) is not str:
            raise ValueError("Некорректное действие")
        kind = action["type"]
        if kind == "stock":
            if set(action) != {"type", "quantity"} or type(action["quantity"]) is not int or not 1 <= action["quantity"] <= 20:
                raise ValueError("Пополнение должно содержать от 1 до 20 единиц")
            continue
        if kind != "order" and kind not in _ACTIONS:
            raise ValueError("Неизвестное действие")
        fields = {"type", "platform", "id"} | ({"quantity"} if kind == "order" else set())
        if set(action) != fields or action["platform"] not in _PLATFORMS:
            raise ValueError("Некорректная площадка или параметры")
        if type(action["id"]) is not str or action["id"] not in {str(n) for n in range(1, 21)}:
            raise ValueError("Номер заказа должен быть от 1 до 20")
        if kind == "order" and (type(action["quantity"]) is not int or not 1 <= action["quantity"] <= 5):
            raise ValueError("Количество заказа должно быть от 1 до 5")


def _event(platform, identity, quantity, kind, state):
    order = Заказ(platform, identity, _PRODUCT, quantity, state, f"order:{platform}:{identity}")
    event_id = f"{identity}:{kind}"
    return СобытиеЗаказа(ТорговоеСобытие(platform, event_id, kind, f"{platform}:{event_id}", identity), order)


def _restore(store):
    """Копировать только между двумя независимыми базами в памяти."""
    with closing(sqlite3.connect(":memory:")) as backup:
        with closing(store._подключиться()) as source:
            source.backup(backup)
        restored = SQLiteТорговоеХранилище(":memory:")
        try:
            with closing(restored._подключиться()) as target:
                backup.backup(target)
            МенеджерВосстановленияТорговогоЯдра(restored, пространства=_PLATFORMS).восстановить_перед_запуском(
                старый_процесс_остановлен=True,
            )
        except BaseException:
            restored.закрыть()
            raise
    store.закрыть()
    return restored


def replay_playground(actions: list[dict]) -> dict:
    """Каждый вызов заново воспроизводит действия без доступа к рабочим данным.

    Заказы и события сначала помещаются в очередь площадки. process обрабатывает
    одно событие выбранной площадки или повторяет отложенную задачу. unknown
    задаёт результат следующей фактической выдачи этой площадки.
    """
    _validate(actions)
    store = SQLiteТорговоеХранилище(":memory:")
    markets = {p: ЛокальнаяПлощадка() for p in _PLATFORMS}
    pending = {p: deque() for p in _PLATFORMS}
    unknown = {p: False for p in _PLATFORMS}
    latest = {}
    processed = {}
    steps = []
    units = 0
    try:
        for action in actions:
            kind = action["type"]
            if kind == "stock":
                count = action["quantity"]
                store.добавить_единицы(_PRODUCT, [f"demo-unit-{n:04d}" for n in range(units + 1, units + count + 1)])
                units += count
                steps.append(f"Склад · добавлено единиц: {count}.")
                continue
            platform, identity = action["platform"], action["id"]
            key = platform, identity
            prefix = f"{platform} · заказ {identity} · "
            old = latest.get(key)
            if kind == "order":
                if old is not None:
                    steps.append(prefix + "номер уже занят.")
                    continue
                event = _event(platform, identity, action["quantity"], "payment_pending", СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ)
                latest[key] = event
                pending[platform].append(event)
                steps.append(prefix + "создан, ожидает обработки события.")
            elif kind in {"pay", "cancel", "refund"}:
                allowed = {
                    "pay": {"payment_pending"},
                    "cancel": {"payment_pending", "paid"},
                    "refund": {"paid"},
                }[kind]
                if old is None or old.событие.тип not in allowed:
                    steps.append(prefix + "переход недоступен.")
                    continue
                event_kind, state, message = {
                    "pay": ("paid", СостояниеЗаказа.ОПЛАЧЕН, "оплата поставлена в очередь."),
                    "cancel": ("cancelled", СостояниеЗаказа.ОТМЕНЁН, "отмена поставлена в очередь."),
                    "refund": ("refunded", СостояниеЗаказа.ВОЗВРАТ, "возврат поставлен в очередь."),
                }[kind]
                event = _event(platform, identity, old.заказ.количество, event_kind, state)
                latest[key] = event
                pending[platform].append(event)
                steps.append(prefix + message)
            elif kind == "repeat":
                if old is None:
                    steps.append(prefix + "заказ не найден.")
                else:
                    pending[platform].append(old)
                    steps.append(prefix + "повтор события поставлен в очередь.")
            elif kind == "unknown":
                unknown[platform] = True
                steps.append(f"{platform} · следующая выдача вернёт неизвестный результат.")
            elif kind == "restart":
                store = _restore(store)
                steps.append("SQLite восстановлена из копии в памяти. Очереди площадок сохранены.")
            elif kind in {"process", "timeout"}:
                delivery = ЛокальнаяВыдача([СостояниеВыдачи.НЕИЗВЕСТНО] if unknown[platform] else None)
                shop = ЛокальныйМагазин(store, markets[platform], delivery, namespace=platform)
                if kind == "timeout":
                    markets[platform].сорвать_следующий_опрос()
                    try:
                        shop.обработать_следующее()
                    except TimeoutError:
                        steps.append(f"{platform} · таймаут опроса. Очередь и склад сохранены.")
                    else:
                        raise RuntimeError("Таймаут не воспроизведён")
                    continue
                incoming = pending[platform].popleft() if pending[platform] else None
                if incoming is not None:
                    markets[platform].добавить(incoming)
                result = shop.обработать_следующее()
                if incoming is not None and result in {"ожидает_оплаты", "отмена_без_резерва", "недостаточно_товара"}:
                    processed[(platform, incoming.заказ.идентификатор)] = {
                        "ожидает_оплаты": "Ожидает оплаты",
                        "отмена_без_резерва": "Отменён" if incoming.событие.тип == "cancelled" else "Возврат",
                        "недостаточно_товара": "Недостаточно товара",
                    }[result]
                if delivery.вызовы:
                    unknown[platform] = False
                steps.append(f"{platform} · {_RESULTS.get(result, 'Событие обработано')}.")
        with closing(store._подключиться()) as db:
            rows = db.execute("SELECT state, COUNT(*) AS n FROM inventory_units WHERE product_id=? GROUP BY state", (_PRODUCT,)).fetchall()
        counts = {row["state"]: row["n"] for row in rows}
        stock = {name: counts.get(name, 0) for name in ("available", "reserved", "consumed", "manual_review")}
        orders = []
        for (platform, identity), event in sorted(latest.items(), key=lambda pair: (pair[0][0], int(pair[0][1]))):
            order = store.получить_заказ(platform, identity)
            status = (_STATUS.get(order.состояние.value, "Ручная проверка") if order
                      else processed.get((platform, identity), "В очереди"))
            orders.append({"platform": platform, "id": identity, "quantity": event.заказ.количество, "status": status})
        return {"steps": steps, "stock": stock, "orders": orders}
    finally:
        store.закрыть()
