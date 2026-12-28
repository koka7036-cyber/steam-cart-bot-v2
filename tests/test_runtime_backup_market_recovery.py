"""Сквозное восстановление двух площадок из зашифрованной копии магазина."""
from contextlib import nullcontext
import json

import pytest

import runtime_backup as backup
from plugin_manager import МенеджерМодулей
from services.local_shop_sandbox import ЛокальнаяВыдача, ЛокальнаяПлощадка, ЛокальныйМагазин, СобытиеЗаказа
from services.manual_delivery_reconciliation import АдминистративнаяСверкаВыдачи, КатегорияРучнойПроверки
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import Заказ, СостояниеВыдачи, СостояниеЗаказа, ТорговоеСобытие
from services.trading_recovery import МенеджерВосстановленияТорговогоЯдра


PASSPHRASE = "synthetic-market-recovery-01234567890123456789"


def _paid(platform):
    order = Заказ(platform, "same-id", "demo-product", 1, СостояниеЗаказа.ОПЛАЧЕН, f"order:{platform}:same-id")
    event = ТорговоеСобытие(platform, "same-event", "paid", f"event:{platform}:same-id", order.идентификатор)
    return СобытиеЗаказа(event, order)


def test_coordinated_encrypted_restore_keeps_unknown_and_pending_orders_separate(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (source / name).write_text(json.dumps({"orders": {}}), encoding="utf-8")
    МенеджерМодулей(source / "plugin_manager.sqlite3", authorize=lambda *_: False, verify_source=lambda *_: False)
    now = [100.0]
    funpay, playerok = _paid("FunPay"), _paid("Playerok")
    sent = []
    with SQLiteТорговоеХранилище(source / "trading_core.sqlite3", clock=lambda: now[0]) as store:
        store.добавить_единицы("demo-product", ["unit-1", "unit-2"])

        class ПрерваннаяВыдача(ЛокальнаяВыдача):
            def выполнить(self, attempt):
                sent.append(attempt.идентификатор)
                store.привязать_внешнюю_ссылку(attempt.идентификатор, "fake-provider", "fake-ref")
                raise SystemExit("synthetic interruption")

        market = ЛокальнаяПлощадка()
        market.добавить(funpay)
        fp_shop = ЛокальныйМагазин(store, market, ПрерваннаяВыдача(), namespace="FunPay")
        with pytest.raises(SystemExit, match="synthetic interruption"):
            fp_shop.обработать_следующее()
        po_shop = ЛокальныйМагазин(store, ЛокальнаяПлощадка(), ЛокальнаяВыдача(), namespace="Playerok")
        assert po_shop.очередь.поставить(playerok.событие)
        (old_claim,) = po_shop.очередь.забрать(1)
        archive = tmp_path / "store.scbkp"
        backup.create_coordinated_store_backup(source, archive, PASSPHRASE, nullcontext, verify_before_publish=True)

    restored = tmp_path / "restored"
    backup.restore_backup(archive, restored, PASSPHRASE, required_files=backup._STORE_DATA_FILES)
    backup.verify_restored_backup(archive, restored, PASSPHRASE, required_files=backup._STORE_DATA_FILES)
    now[0] = 161.0
    with SQLiteТорговоеХранилище(restored / "trading_core.sqlite3", clock=lambda: now[0]) as store:
        report = МенеджерВосстановленияТорговогоЯдра(store, пространства=("FunPay", "Playerok")).восстановить_перед_запуском(
            старый_процесс_остановлен=True,
        )
        assert report.незавершённых_выдач_переведено_в_unknown == 1
        assert report.истёкших_событий == (("FunPay", 1), ("Playerok", 1))
        fp_market, po_market = ЛокальнаяПлощадка(), ЛокальнаяПлощадка()
        fp_market.запомнить_заказ(funpay.заказ)
        po_market.запомнить_заказ(playerok.заказ)
        fp_delivery, po_delivery = ЛокальнаяВыдача(), ЛокальнаяВыдача()
        fp_shop = ЛокальныйМагазин(store, fp_market, fp_delivery, namespace="FunPay")
        po_shop = ЛокальныйМагазин(store, po_market, po_delivery, namespace="Playerok")
        assert not po_shop.очередь.завершить(old_claim)
        assert fp_shop.обработать_следующее() == "требуется_проверка"
        assert fp_delivery.вызовы == 0
        attempt = store.получить_выдачу_заказа("FunPay", "same-id")
        assert attempt.состояние is СостояниеВыдачи.НЕИЗВЕСТНО
        assert store.получить_резерв_заказа("FunPay", "same-id").состояние.value == "manual_review"
        assert po_shop.обработать_следующее() == "delivered"
        assert po_delivery.вызовы == 1
        assert store.свободные_единицы("demo-product") == ()
        service = АдминистративнаяСверкаВыдачи(store, lambda actor: actor == 42)
        arguments = dict(operator_id=42, delivery_id=attempt.идентификатор, provider="fake-provider",
                         reference="fake-ref", result=СостояниеВыдачи.ВЫПОЛНЕНА,
                         evidence_source=КатегорияРучнойПроверки.OTHER_READ_ONLY)
        assert service.сверить(**arguments)
        assert not service.сверить(**arguments)
        fp_market.повторить(funpay)
        po_market.повторить(playerok)
        assert fp_shop.обработать_следующее() == "повтор_игнорирован"
        assert po_shop.обработать_следующее() == "повтор_игнорирован"
        assert len(sent) + fp_delivery.вызовы + po_delivery.вызовы == 2
        assert store.проверить_целостность().здорово
