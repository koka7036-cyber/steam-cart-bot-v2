"""Защищённая цифровая выдача на временном SQLite и fake-транспорте."""
from dataclasses import replace
from decimal import Decimal
import json

import pytest

from product_model import Product
from services.checked_delivery import ШлюзПровереннойВыдачи
from services.delivery_material_adapter import (
    АдаптерЗащищённойЦифровойВыдачи,
    КвитанцияЦифровойВыдачи,
    ПодтверждённыйПолучательМатериала,
)
from services.delivery_plan import СпособВыдачи
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.supplier_delivery_vault import ЗашифрованноеХранилищеВыдачи
from services.trading_core import Заказ, СостояниеЗаказа, СостояниеВыдачи
from supplier_purchase import ОтветЗакупки, СостояниеЗакупки


class ТестовыйДекодер:
    поставщик_id = "FakeSupplier"
    товар_поставщика_id = 42
    схема_id = "fake-codes-v1"

    def декодировать(self, данные, количество):
        values = json.loads(данные)
        assert len(values) == количество
        return values


def подготовить(tmp_path, method=СпособВыдачи.KEY):
    store = SQLiteТорговоеХранилище(tmp_path / "store.sqlite3")
    vault = ЗашифрованноеХранилищеВыдачи(
        store, keyring={"test-v1": b"T" * 32}, текущий_ключ_id="test-v1",
        проверить_доступ=lambda actor, platform, order_id: (
            actor == "fake-adapter" and platform == "FakeMarket" and order_id == "sale-1"
        ),
    )
    purchase = ОтветЗакупки(
        "fake-purchase", СостояниеЗакупки.ВЫДАН, 42, 2, 100,
        json.dumps(["FAKE-CODE-ONE-SECRET", "FAKE-CODE-TWO-SECRET"]),
    )
    vault.импортировать_поставку(
        "FakeSupplier", purchase, товар_поставщика_id=42,
        локальный_товар_id="digital", декодер=ТестовыйДекодер(),
    )
    order = Заказ("FakeMarket", "sale-1", "digital", 2, СостояниеЗаказа.ОПЛАЧЕН, "order-key")
    assert store.сохранить_снимок_заказа(order, ожидаемая_ревизия=None)
    store.создать(order, 2)
    product = Product(
        "digital", "Цифровой товар", "Тест", "fake", "42",
        Decimal("1"), Decimal("2"), "RUB", 2, method.value, "low", catalog_active=True,
    )
    return store, vault, order, product


def получатель(order, snapshot):
    return ПодтверждённыйПолучательМатериала(
        order.площадка, order.идентификатор, snapshot.ревизия, "fake-chat-1",
    )


def квитанция(recipient, materials, attempt):
    assert len(materials) == 2
    return КвитанцияЦифровойВыдачи(
        attempt.идентификатор, recipient, attempt.ключ_идемпотентности,
        "FakeMarket", "message-123",
    )


def шлюз(store, vault, product, recipient, send, *, enabled=True, method=СпособВыдачи.KEY):
    adapter = АдаптерЗащищённойЦифровойВыдачи(
        store, vault, lambda _: product, recipient, send, способ=method,
        actor="fake-adapter", разрешить_передачу=enabled,
    )
    return ШлюзПровереннойВыдачи(
        store, lambda _: product, адаптеры={method: adapter}, разрешить_исполнение=True,
    )


@pytest.mark.parametrize("method", [
    СпособВыдачи.KEY, СпособВыдачи.DIGITAL_MATERIAL, СпособВыдачи.INSTRUCTIONS,
])
def test_подтверждение_потребляет_точные_единицы_один_раз(tmp_path, method):
    store, vault, _, product = подготовить(tmp_path, method)
    sent = []

    def send(recipient, materials, attempt):
        sent.append((recipient, materials, attempt))
        assert {item.материал for item in materials} == {
            "FAKE-CODE-ONE-SECRET", "FAKE-CODE-TWO-SECRET",
        }
        assert "SECRET" not in repr(materials)
        assert recipient.адресат_id not in repr(recipient)
        return квитанция(recipient, materials, attempt)

    gateway = шлюз(store, vault, product, получатель, send, method=method)
    plan = gateway.составить("FakeMarket", "sale-1")
    result, first = gateway.выполнить(plan)
    assert first and result.состояние is СостояниеВыдачи.ВЫПОЛНЕНА
    assert result.внешний_провайдер == "FakeMarket" and result.внешняя_ссылка == "message-123"
    assert store.получить_резерв(result.резерв_id).состояние.value == "consumed"
    with pytest.raises(ValueError):
        gateway.выполнить(plan)
    assert len(sent) == 1
    assert store.проверить_целостность().здорово
    store.закрыть()
    data = (tmp_path / "store.sqlite3").read_bytes()
    assert b"FAKE-CODE-ONE-SECRET" not in data and b"FAKE-CODE-TWO-SECRET" not in data


@pytest.mark.parametrize("scenario", [
    "disabled", "missing", "foreign", "revision", "cancel", "wrong_method",
])
def test_до_раскрытия_нужны_разрешение_адресат_и_оплата(tmp_path, monkeypatch, scenario):
    store, vault, order, product = подготовить(tmp_path)
    disclosures = []
    sends = []
    monkeypatch.setattr(vault, "получить_для_выдачи", lambda *a, **k: disclosures.append(a))

    def verify(current, snapshot):
        recipient = получатель(current, snapshot)
        if scenario == "missing":
            return None
        if scenario == "foreign":
            return replace(recipient, заказ_id="other")
        if scenario == "revision":
            return replace(recipient, ревизия_оплаты=99)
        if scenario == "cancel":
            assert store.сохранить_снимок_заказа(
                replace(order, состояние=СостояниеЗаказа.ОТМЕНЁН), ожидаемая_ревизия=1,
            )
        return recipient

    method = СпособВыдачи.DIGITAL_MATERIAL if scenario == "wrong_method" else СпособВыдачи.KEY
    gateway = шлюз(
        store, vault, product, verify, lambda *args: sends.append(args),
        enabled=scenario != "disabled", method=method,
    )
    if scenario == "wrong_method":
        # Шлюз выберет маршрут DIGITAL_MATERIAL только при совпадении каталога.
        adapter = АдаптерЗащищённойЦифровойВыдачи(
            store, vault, lambda _: product, verify, lambda *args: sends.append(args),
            способ=method, actor="fake-adapter", разрешить_передачу=True,
        )
        gateway = ШлюзПровереннойВыдачи(
            store, lambda _: product, адаптеры={СпособВыдачи.KEY: adapter},
            разрешить_исполнение=True,
        )
    result, first = gateway.выполнить(gateway.составить("FakeMarket", "sale-1"))
    assert first and result.состояние is СостояниеВыдачи.НЕИЗВЕСТНО
    assert not disclosures and not sends
    assert store.получить_резерв(result.резерв_id).состояние.value == "manual_review"


@pytest.mark.parametrize("response", ["timeout", "none", "foreign", "wrong_key", "wrong_provider", "wrong_attempt"])
def test_неподтверждённая_передача_не_повторяется(tmp_path, response):
    store, vault, _, product = подготовить(tmp_path)
    calls = []

    def send(recipient, materials, attempt):
        calls.append(attempt)
        if response == "timeout":
            raise TimeoutError("FAKE-CODE-ONE-SECRET")
        if response == "none":
            return None
        receipt = квитанция(recipient, materials, attempt)
        if response == "foreign":
            return replace(receipt, получатель=replace(recipient, адресат_id="foreign"))
        if response == "wrong_provider":
            return replace(receipt, провайдер="OtherMarket")
        if response == "wrong_attempt":
            return replace(receipt, попытка_id="other")
        return replace(receipt, ключ_идемпотентности="other")

    gateway = шлюз(store, vault, product, получатель, send)
    plan = gateway.составить("FakeMarket", "sale-1")
    result, first = gateway.выполнить(plan)
    assert first and result.состояние is СостояниеВыдачи.НЕИЗВЕСТНО
    assert not result.внешняя_ссылка
    with pytest.raises(ValueError):
        gateway.выполнить(plan)
    assert len(calls) == 1
    assert store.получить_резерв(result.резерв_id).состояние.value == "manual_review"
    assert store.проверить_целостность().здорово


def test_нельзя_зарегистрировать_ручной_или_steam_способ(tmp_path):
    store, vault, _, product = подготовить(tmp_path)
    for method in (СпособВыдачи.MANUAL, СпособВыдачи.STEAM_TRADE, "key"):
        with pytest.raises(ValueError):
            АдаптерЗащищённойЦифровойВыдачи(
                store, vault, lambda _: product, получатель, квитанция,
                способ=method, actor="fake-adapter",
            )

def test_изменение_оплаты_после_раскрытия_не_запускает_транспорт(tmp_path, monkeypatch):
    store, vault, order, product = подготовить(tmp_path)
    reveal = vault.получить_для_выдачи
    sends = []

    def cancel_after_reveal(*args, **kwargs):
        materials = reveal(*args, **kwargs)
        assert store.сохранить_снимок_заказа(
            replace(order, состояние=СостояниеЗаказа.ОТМЕНЁН), ожидаемая_ревизия=1,
        )
        return materials

    monkeypatch.setattr(vault, "получить_для_выдачи", cancel_after_reveal)
    gateway = шлюз(store, vault, product, получатель, lambda *args: sends.append(args))
    result, first = gateway.выполнить(gateway.составить("FakeMarket", "sale-1"))
    assert first and result.состояние is СостояниеВыдачи.НЕИЗВЕСТНО
    assert not sends
    assert store.получить_резерв(result.резерв_id).состояние.value == "manual_review"

def test_смена_получателя_перед_отправкой_блокирует_транспорт(tmp_path):
    store, vault, _, product = подготовить(tmp_path)
    checks, sends = [], []

    def verify(order, snapshot):
        checks.append(1)
        result = получатель(order, snapshot)
        return result if len(checks) == 1 else replace(result, адресат_id="other-chat")

    gateway = шлюз(store, vault, product, verify, lambda *args: sends.append(args))
    result, first = gateway.выполнить(gateway.составить("FakeMarket", "sale-1"))
    assert first and result.состояние is СостояниеВыдачи.НЕИЗВЕСТНО
    assert len(checks) == 2 and not sends
    assert store.получить_резерв(result.резерв_id).состояние.value == "manual_review"
def test_отметка_активности_потеряна_после_раскрытия(tmp_path, monkeypatch):
    store, vault, _, product = подготовить(tmp_path)
    current, sends = [product], []
    reveal = vault.получить_для_выдачи

    def change_after_reveal(*args, **kwargs):
        materials = reveal(*args, **kwargs)
        current[0] = replace(product, catalog_active=None)
        return materials

    monkeypatch.setattr(vault, "получить_для_выдачи", change_after_reveal)
    adapter = АдаптерЗащищённойЦифровойВыдачи(
        store, vault, lambda _: current[0], получатель, lambda *args: sends.append(args),
        способ=СпособВыдачи.KEY, actor="fake-adapter", разрешить_передачу=True,
    )
    gateway = ШлюзПровереннойВыдачи(
        store, lambda _: current[0], адаптеры={СпособВыдачи.KEY: adapter}, разрешить_исполнение=True,
    )
    result, first = gateway.выполнить(gateway.составить("FakeMarket", "sale-1"))
    assert first and result.состояние is СостояниеВыдачи.НЕИЗВЕСТНО
    assert not sends
    assert store.получить_резерв(result.резерв_id).состояние.value == "manual_review"
