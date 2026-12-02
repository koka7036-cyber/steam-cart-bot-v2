"""Проверки фонового drain Playerok inbox без SDK и торговых side effects."""
import threading
from types import SimpleNamespace
from services.playerok_inbox_worker import PlayerokInboxWorker
from services.playerok_event_adapter import нормализовать_playerok_событие
from services.playerok_inbox_consumer import PlayerokInboxConsumer
from services.sqlite_task_queue import SQLiteОчередьЗадач
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import СостояниеЗаказа
from product_model import Product
import importlib
import ast
from pathlib import Path
import pytest

def test_worker_rechecks_durable_inbox_after_processing_a_batch():
    calls = []
    processed = threading.Event()

    def process_batch(limit):
        calls.append(limit)
        if len(calls) == 1:
            return SimpleNamespace(проверено=1, отложено=0)
        processed.set()
        return SimpleNamespace(проверено=0, отложено=0)

    worker = PlayerokInboxWorker(
        process_batch,
        batch_size=25,
        idle_interval_seconds=30,
    )

    worker.start()
    assert processed.wait(timeout=2)
    assert worker.stop(timeout=2)

    assert calls == [25, 25]

def test_worker_recovers_after_a_processing_exception_without_logging_details(caplog):
    calls = []
    recovered = threading.Event()

    def process_batch(limit):
        calls.append(limit)
        if len(calls) == 1:
            raise OSError("private file path")
        recovered.set()
        return SimpleNamespace(проверено=0, отложено=0)

    worker = PlayerokInboxWorker(
        process_batch,
        idle_interval_seconds=0.01,
    )

    assert worker.start() is True
    assert worker.start() is False
    assert recovered.wait(timeout=2)
    assert worker.stop(timeout=2)

    assert calls[:2] == [25, 25]
    assert "OSError" in caplog.text
    assert "private file path" not in caplog.text

def test_worker_retries_a_durable_receipt_after_legacy_ledger_recovers(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    event = нормализовать_playerok_событие({
        "deal_id": "deal-1", "event_type": "ITEM_PAID", "status": "paid",
    })
    assert event is not None
    store.принять_событие(event)
    attempts = []
    reconciled = threading.Event()
    product = Product(
        "cards-1", "cards", "Набор", "local", "src", 1, 2, "RUB", 0,
        "manual", "low", playerok_item_id="listing-1", playerok_sets_per_item=1,
    )

    def load_ledger():
        attempts.append("read")
        if len(attempts) == 1:
            raise OSError("temporary ledger lock")
        return {"orders": {"deal-1": {
            "deal_id": "deal-1", "item_id": "listing-1", "sets": 1,
            "platform_status": "paid", "fulfillment_status": "awaiting_trade_url",
        }}}

    def load_catalog():
        reconciled.set()
        return (product,)

    consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=load_ledger,
        загрузить_каталог=load_catalog,
    )
    worker = PlayerokInboxWorker(
        consumer.обработать,
        idle_interval_seconds=0.01,
    )

    worker.start()
    try:
        assert reconciled.wait(timeout=2)
    finally:
        assert worker.stop(timeout=2)

    snapshot = store.получить_снимок_заказа("Playerok", "deal-1")
    assert len(attempts) >= 2
    assert snapshot is not None
    assert snapshot.заказ.состояние is СостояниеЗаказа.ОПЛАЧЕН
    assert store.забрать_события(1, источник="Playerok") == ()
    assert store.получить_заказ("Playerok", "deal-1") is None
    assert store.получить_резерв_заказа("Playerok", "deal-1") is None

def _worker_class():
    try:
        module = importlib.import_module("services.playerok_inbox_worker")
    except ModuleNotFoundError:
        return None
    return getattr(module, "PlayerokInboxWorker", None)

def _bot_worker_starter(monkeypatch, *, token, database_exists):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(
        (node for node in tree.body
         if isinstance(node, ast.FunctionDef) and node.name == "start_playerok_core_inbox_worker"),
        None,
    )
    if function is None:
        return None, None

    made_threads = []
    made_workers = []

    class FakeThread:
        def __init__(self, *, target, args, name, daemon):
            self.target = target
            self.args = args
            self.name = name
            self.daemon = daemon
            self.started = False
            made_threads.append(self)

        def start(self):
            self.started = True

        def is_alive(self):
            return self.started

    class FakeWorker:
        def __init__(self, process, **kwargs):
            self.process = process
            self.kwargs = kwargs
            made_workers.append(self)

        def run(self, _stop):
            raise AssertionError("Тест не запускает worker-поток")

    stop_event = SimpleNamespace(
        cleared=False,
        stopped=False,
        clear=lambda: setattr(stop_event, "cleared", True),
        set=lambda: setattr(stop_event, "stopped", True),
    )
    namespace = {
        "_playerok_core_worker_thread": None,
        "_playerok_core_worker_stop": stop_event,
        "TRADING_CORE_DB_FILE": "synthetic-trading.sqlite3",
        "os": SimpleNamespace(
            getenv=lambda name, default="": token if name == "PLAYEROK_TOKEN" else default,
            path=SimpleNamespace(isfile=lambda _path: database_exists),
        ),
        "threading": SimpleNamespace(Thread=FakeThread),
        "logging": SimpleNamespace(
            getLogger=lambda _name: "synthetic-logger",
            error=lambda message, *args: __import__("logging").error(message, *args),
            warning=lambda message, *args: __import__("logging").warning(message, *args),
        ),
        "PlayerokInboxWorker": FakeWorker,
        "_process_playerok_core_inbox": lambda _limit: None,
    }
    isolated = ast.Module(body=[function], type_ignores=[])
    exec(compile(isolated, "bot.py", "exec"), namespace)
    return SimpleNamespace(
        start=namespace["start_playerok_core_inbox_worker"],
        threads=made_threads,
        workers=made_workers,
        stop=stop_event,
        namespace=namespace,
    ), function

def test_worker_continues_after_transient_consumer_error_until_stopped(caplog):
    worker_type = _worker_class()
    assert worker_type is not None, "Нужен управляемый фоновый worker Playerok inbox"

    class StopAfterTwoWaits:
        def __init__(self):
            self.stopped = False
            self.waits = []

        def is_set(self):
            return self.stopped

        def wait(self, timeout):
            self.waits.append(timeout)
            self.stopped = len(self.waits) == 2
            return self.stopped

    calls = []

    def process_batch(limit):
        calls.append(limit)
        if len(calls) == 1:
            raise OSError("temporary synthetic failure")
        return object()

    stop_event = StopAfterTwoWaits()
    worker = worker_type(process_batch, batch_size=7, interval_seconds=0.25)

    worker.run(stop_event)

    assert calls == [7, 7]
    assert stop_event.waits == [0.25, 0.25]
    assert "Ошибка фоновой сверки очереди Playerok" in caplog.text
    assert "temporary synthetic failure" not in caplog.text

def test_worker_does_not_process_after_shutdown_is_requested():
    worker_type = _worker_class()
    assert worker_type is not None, "Нужен управляемый фоновый worker Playerok inbox"

    class AlreadyStopped:
        def is_set(self):
            return True

        def wait(self, _timeout):
            return True

    calls = []
    worker = worker_type(lambda _limit: calls.append("processed"))

    worker.run(AlreadyStopped())

    assert calls == []

@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"batch_size": 0}, "Размер пакета"),
        ({"batch_size": True}, "Размер пакета"),
        ({"interval_seconds": 0}, "Интервал worker"),
        ({"interval_seconds": float("inf")}, "Интервал worker"),
    ],
)
def test_worker_rejects_unsafe_loop_controls(kwargs, message):
    worker_type = _worker_class()
    assert worker_type is not None, "Нужен управляемый фоновый worker Playerok inbox"

    with pytest.raises(ValueError, match=message):
        worker_type(lambda _limit: None, **kwargs)

def test_bot_does_not_start_playerok_worker_without_configuration_or_core_database(monkeypatch):
    runtime, _function = _bot_worker_starter(
        monkeypatch, token="", database_exists=False,
    )
    assert runtime is not None, "Запуск read-only inbox worker должен быть подключён в bot.py"

    assert runtime.start() is False
    assert runtime.threads == []
    assert runtime.workers == []

@pytest.mark.parametrize(("token", "database_exists"), [("synthetic-token", False), ("", True)])
def test_bot_starts_one_managed_playerok_worker_when_enabled(token, database_exists, monkeypatch):
    runtime, _function = _bot_worker_starter(
        monkeypatch, token=token, database_exists=database_exists,
    )
    assert runtime is not None, "Запуск read-only inbox worker должен быть подключён в bot.py"

    assert runtime.start() is True
    assert runtime.start() is True
    assert len(runtime.threads) == 1
    assert runtime.threads[0].name == "playerok-core-inbox"
    assert runtime.threads[0].daemon is True
    assert runtime.threads[0].started is True
    assert runtime.stop.cleared is True
    assert runtime.workers[0].kwargs == {
        "batch_size": 10,
        "interval_seconds": 15,
        "logger": "synthetic-logger",
    }

def test_bot_worker_start_failure_is_reported_without_hiding_exception(monkeypatch, caplog):
    runtime, function = _bot_worker_starter(
        monkeypatch, token="synthetic-token", database_exists=False,
    )
    assert runtime is not None, "Запуск read-only inbox worker должен быть подключён в bot.py"

    class BrokenThread:
        def __init__(self, **_kwargs):
            pass

        def start(self):
            raise OSError("synthetic thread failure")

    runtime.namespace["threading"] = SimpleNamespace(Thread=BrokenThread)
    runtime.namespace["_playerok_core_worker_thread"] = None
    error = runtime.start()

    assert error is False
    assert runtime.stop.stopped is True
    assert "Не удалось запустить фоновую сверку очереди Playerok" in caplog.text
    assert "synthetic thread failure" not in caplog.text
    assert "synthetic thread failure" not in repr(function)

def test_bot_shutdown_signals_and_joins_playerok_worker(monkeypatch):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(
        (node for node in tree.body
         if isinstance(node, ast.FunctionDef) and node.name == "_stop_playerok_core_inbox_worker"),
        None,
    )
    assert function is not None, "Lifecycle shutdown Playerok worker должен быть выделен и проверяем"
    calls = []

    class Stop:
        def set(self):
            calls.append("stop")

    class Thread:
        def join(self, *, timeout):
            calls.append(("join", timeout))

    namespace = {
        "_playerok_core_worker_stop": Stop(),
        "_playerok_core_worker_thread": Thread(),
    }
    isolated = ast.Module(body=[function], type_ignores=[])
    exec(compile(isolated, "bot.py", "exec"), namespace)

    namespace["_stop_playerok_core_inbox_worker"]()

    assert calls == ["stop", ("join", 3)]
