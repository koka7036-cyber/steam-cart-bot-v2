"""Исполняемые сценарии магазина. Все площадки и выдача синтетические."""
from __future__ import annotations

from contextlib import closing
from sqlite3 import connect

from services.local_shop_sandbox import (
    ЛокальнаяВыдача, ЛокальныйМагазин, ЛокальныйПлатёжныйШлюз,
    ЛокальнаяПлощадка, СобытиеЗаказа,
)
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import Заказ, СостояниеЗаказа, СостояниеВыдачи, ТорговоеСобытие
from services.trading_recovery import МенеджерВосстановленияТорговогоЯдра


def _require(condition, message):
    if not condition:
        raise RuntimeError(message)


def _event(platform, identity, kind="paid", state=СостояниеЗаказа.ОПЛАЧЕН):
    order = Заказ(platform, identity, "demo-product", 1, state, f"order:{platform}:{identity}")
    event_id = f"{identity}:{kind}"
    return СобытиеЗаказа(ТорговоеСобытие(platform, event_id, kind, event_id, identity), order)


def выполнить_сценарии_магазина() -> tuple[str, ...]:
    """Запустить проверки на SQLite в памяти без доступа к данным магазина."""
    steps = []
    with SQLiteТорговоеХранилище(":memory:") as store:
        market, delivery = ЛокальнаяПлощадка(), ЛокальнаяВыдача()
        shop = ЛокальныйМагазин(store, market, delivery, namespace="FunPay")
        gateway = ЛокальныйПлатёжныйШлюз()
        pending = gateway.создать_платёж(
            Заказ(
                "FunPay", "fp-1", "demo-product", 1, СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ, "order:FunPay:fp-1"
            ), "payment-1", "10", "RUB",
        )
        store.добавить_единицы("demo-product", ["demo-unit-1"])
        market.добавить(pending)
        _require(shop.обработать_следующее() == "ожидает_оплаты" and delivery.вызовы == 0,
                 "Неоплаченный заказ дошёл до выдачи")
        paid = gateway.подтвердить_оплату("payment-1")
        market.добавить(paid)
        _require(shop.обработать_следующее() == "delivered", "Оплаченный заказ не обработан")
        market.повторить(paid)
        _require(shop.обработать_следующее() == "повтор_игнорирован" and delivery.вызовы == 1,
                 "Повтор события привёл к повторной выдаче")
        steps.append("FunPay · оплата и повтор события обработаны, выдача выполнена один раз.")

        other_market, other_delivery = ЛокальнаяПлощадка(), ЛокальнаяВыдача()
        other = ЛокальныйМагазин(store, other_market, other_delivery, namespace="Playerok")
        order = _event("Playerok", "po-1")
        other_market.добавить(order)
        _require(other.обработать_следующее() == "недостаточно_товара" and other_delivery.вызовы == 0,
                 "Один остаток зарезервирован дважды")
        store.добавить_единицы("demo-product", ["demo-unit-2"])
        _require(other.обработать_следующее() == "delivered", "Отложенный заказ не обработан")
        _require(other_delivery.вызовы == 1, "Повторная выдача Playerok")
        steps.append("Playerok · общий остаток защищён, после пополнения заказ обработан.")

        for kind, state in (("cancelled", СостояниеЗаказа.ОТМЕНЁН), ("refunded", СостояниеЗаказа.ВОЗВРАТ)):
            identity = f"po-{kind}"
            store.добавить_единицы("demo-product", [f"unit-{kind}"])
            order = _event("Playerok", identity)
            reserve = store.создать(order.заказ, 1)
            other_market.добавить(_event("Playerok", identity, kind, state))
            _require(other.обработать_следующее() == "резерв_освобождён", "Резерв не освобождён")
            _require(store.получить_резерв(reserve.идентификатор).состояние.value == "released",
                     "Состояние резерва не изменилось")
        steps.append("Отмена и возврат до выдачи освободили подтверждённые резервы.")
        other_market.сорвать_следующий_опрос()
        try:
            other.обработать_следующее()
        except TimeoutError:
            pass
        else:
            raise RuntimeError("Таймаут площадки не обнаружен")
        _require(store.проверить_целостность().здорово, "Нарушена целостность склада")
        steps.append("Таймаут площадки обработан без изменения склада.")

    now = [100.0]
    with closing(connect(":memory:")) as backup:
        with SQLiteТорговоеХранилище(":memory:", clock=lambda: now[0]) as store:
            store.добавить_единицы("demo-product", ["uncertain-unit"])
            market = ЛокальнаяПлощадка()
            delivery = ЛокальнаяВыдача([RuntimeError("Синтетический обрыв выдачи")])
            shop = ЛокальныйМагазин(store, market, delivery, namespace="FunPay")
            paid = _event("FunPay", "uncertain")
            market.добавить(paid)
            try:
                shop.обработать_следующее()
            except RuntimeError as exc:
                _require(str(exc) == "Синтетический обрыв выдачи", "Неожиданная ошибка выдачи")
            else:
                raise RuntimeError("Обрыв выдачи не воспроизведён")
            with closing(store._подключиться()) as source:
                source.backup(backup)
        now[0] = 161.0
        with SQLiteТорговоеХранилище(":memory:", clock=lambda: now[0]) as restored:
            with closing(restored._подключиться()) as target:
                backup.backup(target)
            report = МенеджерВосстановленияТорговогоЯдра(
                restored, пространства=("FunPay",),
            ).восстановить_перед_запуском(старый_процесс_остановлен=True)
            _require(report.незавершённых_выдач_переведено_в_unknown == 1, "Выдача не восстановлена")
            market, delivery = ЛокальнаяПлощадка(), ЛокальнаяВыдача()
            market.повторить(paid)
            shop = ЛокальныйМагазин(restored, market, delivery, namespace="FunPay")
            _require(shop.обработать_следующее() == "требуется_проверка" and delivery.вызовы == 0,
                     "Неопределённая выдача повторена")
            _require(restored.свободные_единицы("demo-product") == () and restored.проверить_целостность().здорово,
                     "Восстановленный резерв потерян")
    steps.append("Резервная копия в памяти восстановлена. Неопределённая выдача заблокирована до проверки.")
    return tuple(steps)


if __name__ == "__main__":
    for step in выполнить_сценарии_магазина():
        print(step)
