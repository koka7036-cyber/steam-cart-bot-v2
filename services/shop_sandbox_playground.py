"""Пошаговое воспроизведение тестового магазина в SQLite-памяти."""
from collections import deque
from contextlib import closing
from copy import deepcopy
import sqlite3

from services.local_shop_sandbox import (
    ЛокальнаяВыдача, ЛокальнаяПлощадка, ЛокальныйМагазин, ЛокальныйПлатёжныйШлюз, СобытиеЗаказа,
)
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import Заказ, СостояниеЗаказа, СостояниеВыдачи, ТорговоеСобытие
from services.trading_recovery import МенеджерВосстановленияТорговогоЯдра
from services.manual_delivery_reconciliation import АдминистративнаяСверкаВыдачи, КатегорияРучнойПроверки
from services.shop_sandbox_suppliers import ПОСТАВЩИКИ, сравнить_в_песочнице

_PLATFORMS = ("FunPay", "Playerok")
_ACTIONS = {"pay", "payment_fail", "repeat", "cancel", "refund", "process", "process_latest", "timeout", "api_error", "unknown", "crash", "restart",
            "reconcile_delivered", "reconcile_failed"}
_GLOBAL_ACTIONS = {"backup", "restore", "update_failure"}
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
    "оплата_не_прошла": "Оплата не прошла",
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
        if kind == "supplier_compare":
            if set(action) != {"type", "quantity"} or type(action["quantity"]) is not int or not 1 <= action["quantity"] <= 20:
                raise ValueError("Количество для сравнения должно быть от 1 до 20")
            continue
        if kind in {"supplier_timeout", "supplier_recover"}:
            if set(action) != {"type", "supplier"} or action["supplier"] not in ПОСТАВЩИКИ:
                raise ValueError("Неизвестный пробный поставщик")
            continue
        if kind in _GLOBAL_ACTIONS:
            if set(action) != {"type"}:
                raise ValueError("Лишние параметры действия песочницы")
            continue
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


def _payment_id(platform, identity, attempt):
    return f"demo-{platform}-{identity}-{attempt}"


def _snapshot_database(store):
    """Создать и проверить независимую копию SQLite только в памяти."""
    backup = sqlite3.connect(":memory:")
    try:
        with closing(store._подключиться()) as source:
            source.backup(backup)
        if backup.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or backup.execute("PRAGMA foreign_key_check").fetchall():
            raise RuntimeError("Копия SQLite не прошла проверку целостности")
        return backup
    except BaseException:
        backup.close()
        raise


def _store_from_snapshot(backup):
    restored = SQLiteТорговоеХранилище(":memory:")
    try:
        with closing(restored._подключиться()) as target:
            backup.backup(target)
        МенеджерВосстановленияТорговогоЯдра(restored, пространства=_PLATFORMS).восстановить_перед_запуском(
            старый_процесс_остановлен=True,
        )
        return restored
    except BaseException:
        restored.закрыть()
        raise


def _restore(store):
    """Перезапуск сохраняет исходную базу до успешного восстановления."""
    with closing(_snapshot_database(store)) as backup:
        restored = _store_from_snapshot(backup)
    store.закрыть()
    return restored


def _simulate_failed_update(store):
    """Проверить откат пробной миграции на копии настоящей схемы ядра."""
    with closing(_snapshot_database(store)) as backup:
        original = tuple(backup.iterdump())
        version = backup.execute("PRAGMA user_version").fetchone()[0]
        with closing(backup.cursor()) as cursor:
            cursor.execute("BEGIN IMMEDIATE")
            try:
                cursor.execute("CREATE TABLE sandbox_update_probe (version INTEGER NOT NULL)")
                cursor.execute("UPDATE inventory_units SET state='manual_review'")
                cursor.execute(f"PRAGMA user_version={version + 1}")
                raise _SimulatedUpdateFailure()
            except _SimulatedUpdateFailure:
                backup.rollback()
        if (tuple(backup.iterdump()) != original
                or backup.execute("PRAGMA user_version").fetchone()[0] != version
                or backup.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                or backup.execute("PRAGMA foreign_key_check").fetchall()):
            raise RuntimeError("Пробная миграция не восстановила схему и данные")


class _SimulatedUpdateFailure(Exception):
    pass


class _SimulatedProcessCrash(BaseException):
    """Пробная остановка после записи намерения выдачи."""


class _SimulatedMarketplaceError(RuntimeError):
    pass


def replay_playground(actions: list[dict]) -> dict:
    """Каждый вызов заново воспроизводит действия без доступа к рабочим данным.

    Заказы и события сначала помещаются в очередь площадки. process обрабатывает
    одно событие выбранной площадки или повторяет отложенную задачу. unknown
    задаёт неизвестный результат, crash — остановку после начала выдачи.
    """
    _validate(actions)
    store = SQLiteТорговоеХранилище(":memory:")
    markets = {p: ЛокальнаяПлощадка() for p in _PLATFORMS}
    pending = {p: deque() for p in _PLATFORMS}
    faults = {p: None for p in _PLATFORMS}
    latest = {}
    processed = {}
    gateway = ЛокальныйПлатёжныйШлюз()
    attempts = {}
    supplier_timeouts = set()
    supplier_report = []
    steps = []
    units = 0
    backup = backup_state = None
    effects = 0
    backup_effects = 0
    crashed = False
    try:
        for action in actions:
            kind = action["type"]
            if crashed and kind != "restart":
                steps.append("Пробный процесс остановлен. Сначала перезапустите ядро.")
                continue
            if kind in {"supplier_timeout", "supplier_recover"}:
                name = action["supplier"]
                if kind == "supplier_timeout":
                    supplier_timeouts.add(name)
                    steps.append(f"Поставщик {name} · включён пробный таймаут каталога.")
                else:
                    supplier_timeouts.discard(name)
                    steps.append(f"Поставщик {name} · пробный каталог снова доступен.")
                supplier_report = []
                continue
            if kind == "supplier_compare":
                supplier_report = сравнить_в_песочнице(action["quantity"], supplier_timeouts)
                steps.append(f"Пробные каталоги сравнены для {action['quantity']} шт. Закупка и изменение склада не выполнялись.")
                continue
            if kind == "backup":
                next_state = deepcopy((markets, pending, faults, latest, processed, units, gateway, attempts,
                                       supplier_timeouts, supplier_report))
                next_backup = _snapshot_database(store)
                if backup is not None:
                    backup.close()
                backup, backup_state = next_backup, next_state
                backup_effects = effects
                steps.append("Резервная копия SQLite и очередей создана и проверена в памяти.")
                continue
            if kind == "restore":
                if backup is None:
                    steps.append("Восстановление пропущено: нет резервной копии.")
                    continue
                if effects != backup_effects:
                    steps.append("Восстановление остановлено: после копии была попытка выдачи. Нужна ручная сверка.")
                    continue
                next_state = deepcopy(backup_state)
                restored = _store_from_snapshot(backup)
                store.закрыть()
                store = restored
                (markets, pending, faults, latest, processed, units, gateway, attempts,
                 supplier_timeouts, supplier_report) = next_state
                steps.append("SQLite и очереди восстановлены из резервной копии в памяти.")
                continue
            if kind == "update_failure":
                _simulate_failed_update(store)
                steps.append("Ошибка пробного обновления: миграция отменена, текущее состояние сохранено.")
                continue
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
                order = Заказ(platform, identity, _PRODUCT, action["quantity"],
                              СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ, f"order:{platform}:{identity}")
                attempts[key] = 1
                event = gateway.создать_платёж(order, _payment_id(platform, identity, 1),
                                              action["quantity"] * 100, "RUB")
                latest[key] = event
                pending[platform].append(event)
                steps.append(prefix + "создан, ожидает обработки события.")
            elif kind in {"pay", "payment_fail", "cancel", "refund"}:
                allowed = {
                    "pay": {"payment_pending", "payment_failed"},
                    "payment_fail": {"payment_pending"},
                    "cancel": {"payment_pending", "payment_failed", "paid"},
                    "refund": {"paid"},
                }[kind]
                if old is None or old.событие.тип not in allowed:
                    steps.append(prefix + "переход недоступен.")
                    continue
                if kind in {"pay", "payment_fail"}:
                    if old.событие.тип == "payment_failed":
                        attempts[key] += 1
                        gateway.создать_платёж(
                            old.заказ, _payment_id(platform, identity, attempts[key]),
                            old.заказ.количество * 100, "RUB",
                        )
                    payment_id = _payment_id(platform, identity, attempts[key])
                    event = (gateway.подтвердить_оплату(payment_id) if kind == "pay"
                             else gateway.отклонить_оплату(payment_id))
                    message = "оплата поставлена в очередь." if kind == "pay" else "отказ оплаты поставлен в очередь."
                else:
                    event_kind, state, message = {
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
            elif kind in {"unknown", "crash"}:
                faults[platform] = kind
                steps.append(f"{platform} · " + ("следующая выдача остановит пробный процесс."
                                                if kind == "crash" else "следующая выдача вернёт неизвестный результат."))
            elif kind in {"reconcile_delivered", "reconcile_failed"}:
                attempt = store.получить_выдачу_заказа(platform, identity)
                if (attempt is None or attempt.состояние is not СостояниеВыдачи.НЕИЗВЕСТНО
                        or attempt.внешний_провайдер != "sandbox" or not attempt.внешняя_ссылка):
                    steps.append(prefix + "нет подтверждённой пробной попытки для сверки.")
                    continue
                service = АдминистративнаяСверкаВыдачи(store, lambda actor: actor == 1)
                result = СостояниеВыдачи.ВЫПОЛНЕНА if kind == "reconcile_delivered" else СостояниеВыдачи.ОШИБКА
                service.сверить(operator_id=1, delivery_id=attempt.идентификатор,
                               provider=attempt.внешний_провайдер, reference=attempt.внешняя_ссылка,
                               result=result, evidence_source=КатегорияРучнойПроверки.OTHER_READ_ONLY)
                steps.append(prefix + ("пробная выдача подтверждена без повторной отправки."
                                       if kind == "reconcile_delivered" else
                                       "пробный отказ подтверждён, товар оставлен на ручной проверке."))
            elif kind == "restart":
                store = _restore(store)
                if crashed:
                    steps.append("После остановки незавершённая выдача переведена на ручную проверку. Очереди сохранены.")
                    crashed = False
                else:
                    steps.append("SQLite восстановлена из копии в памяти. Очереди площадок сохранены.")
            elif kind in {"process", "process_latest", "timeout", "api_error"}:
                class ПробнаяНеопределённаяВыдача(ЛокальнаяВыдача):
                    def выполнить(self, attempt):
                        store.привязать_внешнюю_ссылку(attempt.идентификатор, "sandbox", attempt.идентификатор)
                        return super().выполнить(attempt)

                class ПробнаяОстановка(ЛокальнаяВыдача):
                    def выполнить(self, attempt):
                        self.вызовы += 1
                        store.привязать_внешнюю_ссылку(attempt.идентификатор, "sandbox", attempt.идентификатор)
                        raise _SimulatedProcessCrash()

                delivery = (ПробнаяОстановка() if faults[platform] == "crash" else
                            ПробнаяНеопределённаяВыдача([СостояниеВыдачи.НЕИЗВЕСТНО])
                            if faults[platform] else ЛокальнаяВыдача())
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
                if kind == "api_error":
                    markets[platform].сорвать_следующий_опрос(_SimulatedMarketplaceError("Пробная ошибка API"))
                    try:
                        shop.обработать_следующее()
                    except _SimulatedMarketplaceError:
                        steps.append(f"{platform} · ошибка API площадки. Очередь и склад сохранены.")
                    else:
                        raise RuntimeError("Ошибка API не воспроизведена")
                    continue
                incoming = ((pending[platform].pop() if kind == "process_latest" else pending[platform].popleft())
                            if pending[platform] else None)
                if incoming is not None:
                    current = latest[(platform, incoming.заказ.идентификатор)].заказ
                    markets[platform].запомнить_заказ(current)
                    markets[platform].добавить(incoming, обновить_снимок=False)
                try:
                    result = shop.обработать_следующее()
                except _SimulatedProcessCrash:
                    effects += delivery.вызовы
                    faults[platform] = None
                    crashed = True
                    steps.append(f"{platform} · пробный процесс остановлен после начала выдачи. Перезапустите ядро.")
                    continue
                if incoming is not None and result in {"ожидает_оплаты", "оплата_не_прошла", "отмена_без_резерва", "недостаточно_товара"}:
                    processed[(platform, incoming.заказ.идентификатор)] = {
                        "ожидает_оплаты": "Ожидает оплаты",
                        "оплата_не_прошла": "Оплата не прошла",
                        "отмена_без_резерва": "Отменён" if incoming.событие.тип == "cancelled" else "Возврат",
                        "недостаточно_товара": "Недостаточно товара",
                    }[result]
                if delivery.вызовы:
                    effects += delivery.вызовы
                    faults[platform] = None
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
        return {"steps": steps, "stock": stock, "orders": orders, "suppliers": supplier_report}
    finally:
        store.закрыть()
        if backup is not None:
            backup.close()
