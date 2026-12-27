import ast
from pathlib import Path
from types import SimpleNamespace

from services.sqlite_task_queue import SQLiteОчередьЗадач
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import ТорговоеСобытие
from services.trading_recovery import МенеджерВосстановленияТорговогоЯдра


def _helper_function():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    return next(
        (node for node in module.body
         if isinstance(node, ast.FunctionDef)
         and node.name == "_recover_trading_core_before_workers"),
        None,
    )


def _load_helper(*, database_exists, store_factory):
    messages = []
    namespace = {
        "TRADING_CORE_DB_FILE": "synthetic-trading.sqlite3",
        "os": SimpleNamespace(path=SimpleNamespace(isfile=lambda _path: database_exists)),
        "_get_playerok_core_store": store_factory,
        "МенеджерВосстановленияТорговогоЯдра": МенеджерВосстановленияТорговогоЯдра,
        "logging": SimpleNamespace(
            info=lambda message, *args: messages.append((message, args)),
            error=lambda message, *args: messages.append((message, args)),
        ),
    }
    function = _helper_function()
    assert function is not None, "Добавь guarded startup recovery в bot.py"
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    return namespace["_recover_trading_core_before_workers"], messages


def test_startup_recovery_skips_when_core_database_does_not_exist():
    helper, messages = _load_helper(
        database_exists=False,
        store_factory=lambda: (_ for _ in ()).throw(AssertionError("store must stay unopened")),
    )

    assert helper() is None
    assert messages == []


def test_startup_recovery_uses_existing_store_and_logs_only_safe_counts(tmp_path):
    now = [100.0]
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite", clock=lambda: now[0])
    queue = SQLiteОчередьЗадач(store, namespace="Playerok")
    event = ТорговоеСобытие("Playerok", "event-1", "sync", "key-1", "order-1")
    queue.поставить(event)
    queue.забрать(lease_seconds=10)
    funpay = SQLiteОчередьЗадач(store, namespace="FunPay")
    funpay.поставить(ТорговоеСобытие("FunPay", "event-2", "sync", "key-2", "order-2"))
    funpay.забрать(lease_seconds=10)
    funpay.поставить(ТорговоеСобытие("FunPay", "event-3", "sync", "key-3", "order-3"))
    funpay.забрать(lease_seconds=60)
    now[0] += 11
    store_calls = []
    helper, messages = _load_helper(
        database_exists=True,
        store_factory=lambda: store_calls.append("opened") or store,
    )

    report = helper()

    assert store_calls == ["opened"]
    assert report.незавершённых_выдач_переведено_в_unknown == 0
    assert report.истёкших_событий == (("FunPay", 1), ("Playerok", 1))
    assert queue.сводка()["готово"] == 1
    assert funpay.сводка()["готово"] == 1
    assert funpay.сводка()["обрабатывается"] == 1
    assert messages == [("Восстановлено торговое ядро: незавершённых выдач=%s, истёкших событий=%s", (0, 2))]


def test_startup_recovery_fails_closed_with_safe_russian_log(tmp_path):
    helper, messages = _load_helper(
        database_exists=True,
        store_factory=lambda: (_ for _ in ()).throw(RuntimeError("private database details")),
    )

    try:
        helper()
    except SystemExit as exc:
        assert exc.code == 26
    else:
        raise AssertionError("ошибка восстановления должна блокировать запуск workers")

    assert messages[-1] == (
        "Восстановление торгового ядра не удалось; запуск заблокирован (%s)",
        ("RuntimeError",),
    )
    assert "private database details" not in repr(messages)


def test_runtime_dashboard_reads_warehouse_balances_and_history(tmp_path):
    from services.sqlite_trading_read_model import (
        прочитать_историю_операций_склада,
        прочитать_остатки_склада,
    )

    database = tmp_path / "synthetic-trading.sqlite3"
    SQLiteТорговоеХранилище(database).добавить_единицы("synthetic-set", ["synthetic-unit"])
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    call = next(
        node for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id == "запустить_если_включена"
    )
    providers = {keyword.arg: keyword.value for keyword in call.keywords}
    namespace = {
        "TRADING_CORE_DB_FILE": database,
        "прочитать_остатки_склада": прочитать_остатки_склада,
        "прочитать_историю_операций_склада": прочитать_историю_операций_склада,
    }
    for name in ("поставщик_остатков_склада", "поставщик_истории_склада"):
        provider = eval(compile(ast.Expression(providers[name]), "bot.py", "eval"), namespace)
        (row,) = provider(1)
        assert row.товар_id == "synthetic-set"


def test_runtime_invokes_recovery_after_both_startup_guards_before_workers():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    start = source.index("def run_bot():")
    end = source.index('\n\nif __name__ == "__main__":', start)
    run_bot = source[start:end]
    first_marker = run_bot.index("_update_recovery_marker_blocks_startup()")
    instance_guard = run_bot.index("acquire_python_instance_mutex()")
    deployment_guard = run_bot.index("acquire_deployment_guard()")
    second_marker = run_bot.index("_update_recovery_marker_blocks_startup()", first_marker + 1)
    validate = run_bot.index("validate_required_handlers(bot.message_handlers)")
    recovery = run_bot.index("_recover_trading_core_before_workers()")
    heartbeat = run_bot.index("HeartbeatService(")
    funpay_worker = run_bot.index("threading.Thread(target=funpay_background_worker")
    funpay_core_worker = run_bot.index("start_funpay_core_inbox_worker()")
    playerok_worker = run_bot.index("start_playerok_core_inbox_worker()")

    assert first_marker < instance_guard < deployment_guard < second_marker
    assert second_marker < validate < recovery < heartbeat < funpay_worker < funpay_core_worker < playerok_worker
