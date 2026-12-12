"""Metadata writers must wait while a store snapshot is paused."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from types import SimpleNamespace
import os
import time

import pytest

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parent / ".runtime-test"))

import bot  # noqa: E402
from runtime.store_operation_gate import StoreOperationGate  # noqa: E402


def _waits_for_resume(gate, write):
    written = Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with gate.pause(timeout=1):
            future = pool.submit(write, written)
            assert not written.wait(0.05)
        future.result(timeout=2)
    assert written.is_set()


def test_supplier_health_write_waits_for_store_snapshot(monkeypatch):
    gate = StoreOperationGate()
    monkeypatch.setattr(bot, "_store_operation_gate", gate)
    monkeypatch.delenv("SUPPLIER_PROVIDERS_JSON", raising=False)

    def write(written):
        monkeypatch.setattr(bot, "записать_результат_каталога", lambda *_args, **_kwargs: written.set())
        bot._persist_supplier_health_observation(True, time.monotonic(), "synthetic")

    _waits_for_resume(gate, write)


@pytest.mark.parametrize("command", ["set", "remove"])
def test_stock_threshold_write_waits_for_store_snapshot(monkeypatch, command):
    gate = StoreOperationGate()
    monkeypatch.setattr(bot, "_store_operation_gate", gate)
    monkeypatch.setattr(bot, "load_json", lambda *_args: {"admin_id": 42})
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda *_args: {
        "products": {"p1": {"minimum_quantity": 1, "target_quantity": 2, "maximum_quantity": 3}},
    })
    monkeypatch.setattr(bot.bot, "send_message", lambda *_args, **_kwargs: None)
    message = SimpleNamespace(
        chat=SimpleNamespace(id=42, type="private"),
        from_user=SimpleNamespace(id=42),
        text=f"/stock_threshold_{command} " + ("p1|1|2|3" if command == "set" else "p1"),
    )

    def write(written):
        monkeypatch.setattr(bot, "save_stock_threshold_config", lambda *_args: written.set())
        if command == "set":
            bot.stock_threshold_set_cmd(message)
        else:
            bot.stock_threshold_remove_cmd(message)

    _waits_for_resume(gate, write)


def test_low_stock_marker_waits_for_store_snapshot(monkeypatch):
    gate = StoreOperationGate()
    monkeypatch.setattr(bot, "_store_operation_gate", gate)
    monkeypatch.setattr(bot, "load_json", lambda *_args: {"admin_id": 42})
    monkeypatch.setattr(bot, "load_catalog", lambda *_args: ())
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda *_args: {"products": {}})
    monkeypatch.setattr(bot, "load_low_stock_alert_state", lambda *_args: {"version": 1, "active": {"p1": 1}})
    monkeypatch.setattr(bot.bot, "send_message", lambda *_args, **_kwargs: None)

    def write(written):
        monkeypatch.setattr(bot, "save_json", lambda *_args: written.set())
        bot._check_low_stock_and_notify()

    _waits_for_resume(gate, write)


def test_inventory_cooldown_write_waits_for_store_snapshot(monkeypatch):
    gate = StoreOperationGate()
    monkeypatch.setattr(bot, "_store_operation_gate", gate)

    def write(written):
        monkeypatch.setattr(bot, "save_json", lambda *_args: written.set())
        bot._set_inventory_cooldown(30)

    _waits_for_resume(gate, write)


def test_generic_json_write_waits_for_store_snapshot(monkeypatch, tmp_path):
    gate = StoreOperationGate()
    monkeypatch.setattr(bot, "_store_operation_gate", gate)
    path = tmp_path / "runtime-state.json"

    def write(written):
        bot.save_json(path, {"state": "synthetic"})
        written.set()

    _waits_for_resume(gate, write)
    assert '"state": "synthetic"' in path.read_text(encoding="utf-8")


def test_asf_profile_selection_waits_for_store_snapshot(monkeypatch):
    gate = StoreOperationGate()
    monkeypatch.setattr(bot, "_store_operation_gate", gate)
    monkeypatch.setattr(bot, "load_json", lambda *_args: {"admin_id": 42})
    monkeypatch.setattr(bot, "загрузить_аккаунты", lambda *_args: {"accounts": {"main": {"steam_id": "76561198000000001"}}})
    monkeypatch.setattr(bot, "выбрать_аккаунт", lambda *_args: {"steam_id": "76561198000000001", "display_name": "Основной"})
    monkeypatch.setattr(bot.bot, "answer_callback_query", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(bot.bot, "send_message", lambda *_args, **_kwargs: None)
    callback = SimpleNamespace(
        id="test-callback",
        data="steamaccount:main",
        message=SimpleNamespace(chat=SimpleNamespace(id=42, type="private")),
        from_user=SimpleNamespace(id=42),
    )

    def write(written):
        monkeypatch.setattr(bot, "save_json", lambda *_args: written.set())
        bot.steam_account_callback(callback)

    _waits_for_resume(gate, write)
