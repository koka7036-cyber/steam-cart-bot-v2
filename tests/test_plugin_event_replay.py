from hashlib import sha256
import json
import sqlite3

import pytest
import wasmtime
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from plugin_registry import МанифестМодуля
from services.plugin_staging import PluginStaging, plugin_manifest_message


def setup(tmp_path, *, permission=True, enabled=True, read_permissions=(), events=()):
    (tmp_path / 'plugin_manager.py').touch()
    history = tmp_path / 'history.sqlite3'
    with sqlite3.connect(history) as db:
        db.execute('CREATE TABLE audit_log(audit_id INTEGER PRIMARY KEY,action TEXT,created_at TEXT,order_id TEXT,details_json TEXT)')
        db.executemany('INSERT INTO audit_log VALUES (?,?,?,?,?)', [
            (i, 'marketplace_snapshot_created', f'2026-01-0{i}', 'private-order', '{"token":"private-secret"}')
            for i in range(1, 5)])
    staging = PluginStaging(tmp_path, trading_db=history)
    package = bytes(wasmtime.wat2wasm('''(module (memory (export "memory") 1)
        (func (export "alloc") (param i32) (result i32) i32.const 1024)
        (func (export "handle") (param i32 i32) (result i64)
          local.get 0 i64.extend_i32_u i64.const 32 i64.shl local.get 1 i64.extend_i32_u i64.or))'''))
    manifest = МанифестМодуля('example', '1.0.0', 'test', sha256(package).hexdigest(),
                              права=(('events.subscribe',) if permission else ()) + tuple(read_permissions), лицензия='MIT',
                              совместимая_версия_проекта='3.0.0', события=events)
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    staging.trust_publisher(public, label="Тестовый издатель", source_evidence="синтетический ключ теста",
                            confirm=True)
    staging.import_signed(manifest, package, key.sign(plugin_manifest_message(manifest)), public)
    if enabled:
        staging.change_state('example', '1.0.0', True)
    return staging, history


def test_replay_is_bounded_deduplicated_and_redacted(tmp_path):
    staging, history = setup(tmp_path)
    assert staging.snapshot()['модули'][0]['подписка_доступна']
    assert not PluginStaging(tmp_path).snapshot()['модули'][0]['подписка_доступна']
    original = history.read_bytes()
    first = staging.replay_events('example', '1.0.0')
    assert first['обработано'] == 3 and first['состояние'] == 'пакет завершён'
    event = first['результат']
    assert event['type'] == 'order.created' and len(event['payload']['event_id']) == 64
    assert 'private' not in json.dumps(event)
    restarted = PluginStaging(tmp_path, trading_db=history)
    assert restarted.replay_events('example', '1.0.0')['обработано'] == 1
    assert restarted.replay_events('example', '1.0.0')['обработано'] == 0
    assert history.read_bytes() == original
    with sqlite3.connect(tmp_path / 'var/plugin-staging/plugin-events.sqlite3') as db:
        assert db.execute("SELECT count(*) FROM receipts WHERE state='done'").fetchone()[0] == 4


def test_signed_event_scope_filters_history_and_survives_restart(tmp_path):
    staging, history = setup(tmp_path, events=("order.updated", "inventory.reserved"))
    with sqlite3.connect(history) as db:
        db.executemany("INSERT INTO audit_log VALUES (?,?,?,?,?)", [
            (5, "marketplace_snapshot_updated", "2026-01-05", "private-order", "{}"),
            (6, "reservation_created", "2026-01-06", "private-order", "{}"),
            (7, "delivery_confirmed", "2026-01-07", "private-order", "{}"),
        ])
    assert staging.snapshot()["модули"][0]["события"] == ["order.updated", "inventory.reserved"]
    first = staging.replay_events("example", "1.0.0", limit=1)
    assert first["результат"]["type"] == "order.updated"
    restarted = PluginStaging(tmp_path, trading_db=history)
    second = restarted.replay_events("example", "1.0.0")
    assert second["обработано"] == 1
    assert second["результат"]["type"] == "inventory.reserved"
    assert restarted.replay_events("example", "1.0.0")["обработано"] == 0
    with sqlite3.connect(tmp_path / "var/plugin-staging/plugin-events.sqlite3") as db:
        assert [row[0] for row in db.execute("SELECT audit_id FROM receipts ORDER BY audit_id")] == [5, 6]


def test_preview_accepts_scoped_manifest_without_settings():
    from plugin_preview import _manifest

    raw = {"название": "example", "версия": "1.0.0", "автор_источник": "test",
           "контрольная_сумма": "a" * 64, "права": ["events.subscribe"],
           "события": ["order.updated"], "совместимая_версия_проекта": "3.0.0", "лицензия": "MIT"}
    assert _manifest(raw).события == ("order.updated",)


def test_supported_event_types_match_replay_mapping():
    from plugin_registry import ПОДДЕРЖИВАЕМЫЕ_СОБЫТИЯ
    from services.plugin_event_replay import _ACTIONS

    assert set(_ACTIONS.values()) == ПОДДЕРЖИВАЕМЫЕ_СОБЫТИЯ


def test_reinstalled_scope_has_independent_cursor_and_backup(tmp_path, monkeypatch):
    from dataclasses import replace
    from services import listing_backup, plugin_event_replay
    from plugin_manager import МенеджерМодулей

    project = tmp_path / "project"
    project.mkdir()
    (project / "listing_snapshots.py").touch()
    staging, history = setup(project, events=("order.updated",))
    with sqlite3.connect(history) as db:
        db.execute("UPDATE audit_log SET action='marketplace_snapshot_updated' WHERE audit_id=4")
    assert staging.replay_events("example", "1.0.0")["обработано"] == 1
    with sqlite3.connect(project / "var/plugin-staging/plugins.sqlite3") as db:
        raw, package = db.execute("SELECT manifest_json,package FROM plugin_versions").fetchone()
    original = МенеджерМодулей._manifest_from_json(raw)
    staging.recover("example", "1.0.0", "remove")
    # Имитируем восстановление более старой копии отдельного хранилища подписей.
    with sqlite3.connect(project / "var/plugin-staging/trusted-publishers.sqlite3") as db:
        db.execute("DELETE FROM plugin_signatures WHERE plugin_name='example' AND plugin_version='1.0.0'")
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    staging.trust_publisher(public, label="Новый тестовый ключ", source_evidence="тест", confirm=True)
    changed = replace(original, события=("order.created", "order.updated"))
    staging.import_signed(changed, package, key.sign(plugin_manifest_message(changed)), public)
    staging.change_state("example", "1.0.0", True)
    execute = plugin_event_replay.run_plugin_preview
    monkeypatch.setattr(plugin_event_replay, "run_plugin_preview", lambda *a, **k: (_ for _ in ()).throw(ValueError()))
    review = staging.replay_events("example", "1.0.0")
    assert review["состояние"] == "требуется проверка"
    staging.skip_event("example", "1.0.0", review["событие"])
    monkeypatch.setattr(plugin_event_replay, "run_plugin_preview", execute)
    assert staging.replay_events("example", "1.0.0")["обработано"] == 3
    with sqlite3.connect(project / "var/plugin-staging/plugin-events.sqlite3") as db:
        assert db.execute("SELECT COUNT(DISTINCT plugin) FROM receipts").fetchone()[0] == 2
    archive = tmp_path / "scoped.scbkp"
    phrase = "test-only-passphrase-32-characters"
    listing_backup.create(project, archive, phrase)
    listing_backup.restore(archive, tmp_path / "restored", phrase)
    assert (tmp_path / "restored/var/plugin-staging/plugin-events.sqlite3").is_file()


@pytest.mark.parametrize('permission,enabled', [(False, True), (True, False)])
def test_replay_requires_enabled_subscription(tmp_path, permission, enabled):
    staging, _ = setup(tmp_path, permission=permission, enabled=enabled)
    assert not staging.snapshot()['модули'][0]['подписка_доступна']
    with pytest.raises(ValueError):
        staging.replay_events('example', '1.0.0')
    assert not (tmp_path / 'var/plugin-staging/plugin-events.sqlite3').exists()


def test_failed_event_requires_explicit_skip(tmp_path, monkeypatch):
    from services import plugin_event_replay

    staging, _ = setup(tmp_path)
    original = plugin_event_replay.run_plugin_preview
    monkeypatch.setattr(plugin_event_replay, 'run_plugin_preview', lambda *args, **kwargs: (_ for _ in ()).throw(ValueError()))
    result = staging.replay_events('example', '1.0.0')
    assert result['состояние'] == 'требуется проверка'
    assert staging.replay_events('example', '1.0.0')['событие'] == result['событие']
    with pytest.raises(ValueError):
        staging.skip_event('example', '1.0.0', '0' * 64)
    staging.skip_event('example', '1.0.0', result['событие'])
    monkeypatch.setattr(plugin_event_replay, 'run_plugin_preview', original)
    assert staging.replay_events('example', '1.0.0')['обработано'] == 3


@pytest.mark.parametrize('fails', [False, True])
def test_late_worker_cannot_overwrite_operator_skip(tmp_path, monkeypatch, fails):
    from types import SimpleNamespace
    from services import plugin_event_replay

    staging, _ = setup(tmp_path)
    receipts = tmp_path / 'var/plugin-staging/plugin-events.sqlite3'
    clock = SimpleNamespace(time=lambda: 1000)
    monkeypatch.setattr(plugin_event_replay, 'time', clock)

    def finish_after_skip(*args, **kwargs):
        key = json.loads(kwargs['event'])['payload']['event_id']
        clock.time = lambda: 1121
        staging.skip_event('example', '1.0.0', key)
        if fails:
            raise ValueError('synthetic failure')
        return {'late': True}

    monkeypatch.setattr(plugin_event_replay, 'run_plugin_preview', finish_after_skip)
    with pytest.raises(ValueError, match='Отметка события изменилась'):
        staging.replay_events('example', '1.0.0')
    with sqlite3.connect(receipts) as db:
        assert db.execute('SELECT state,result_json FROM receipts').fetchall() == [('skipped', None)]


def test_background_review_skip_persists_and_resumes(tmp_path, monkeypatch):
    import time
    from services import plugin_event_replay
    from services.plugin_subscriptions import PluginSubscriptions

    staging, history = setup(tmp_path)
    original = plugin_event_replay.run_plugin_preview
    monkeypatch.setattr(plugin_event_replay, 'run_plugin_preview',
                        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError()))
    service = PluginSubscriptions(lambda: staging)
    try:
        service.start('example', '1.0.0')
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and service.status()[0]['state'] != 'требуется проверка':
            time.sleep(.02)
        key = service.status()[0]['review_key']
        service.skip_review('example', '1.0.0', key)
        monkeypatch.setattr(plugin_event_replay, 'run_plugin_preview', original)
        reopened = PluginStaging(tmp_path, trading_db=history)
        assert reopened.replay_events('example', '1.0.0')['обработано'] == 3
        with sqlite3.connect(tmp_path / 'var/plugin-staging/plugin-events.sqlite3') as db:
            assert db.execute("SELECT state FROM receipts WHERE event_key=?", (key,)).fetchone() == ('skipped',)
    finally:
        service.close()


def test_changed_history_and_running_receipt_are_not_replayed(tmp_path):
    staging, history = setup(tmp_path)
    staging.replay_events('example', '1.0.0')
    with sqlite3.connect(tmp_path / 'var/plugin-staging/plugin-events.sqlite3') as db:
        db.execute("UPDATE receipts SET state='running' WHERE audit_id=3")
    result = staging.replay_events('example', '1.0.0')
    assert result['состояние'] == 'требуется проверка'
    with pytest.raises(ValueError):
        staging.skip_event('example', '1.0.0', result['событие'])
    with sqlite3.connect(history) as db:
        db.execute("UPDATE audit_log SET created_at='changed' WHERE audit_id=3")
    with pytest.raises(ValueError, match='История'):
        staging.replay_events('example', '1.0.0')


def test_watch_waits_for_new_events_and_stops_on_review():
    from scripts.run_plugin_events import run

    class Staging:
        results = iter([{'обработано': 0, 'состояние': 'актуально'},
                        {'обработано': 2, 'состояние': 'пакет завершён'},
                        {'обработано': 0, 'состояние': 'требуется проверка'}])

        def replay_events(self, name, version):
            assert (name, version) == ('example', '1.0.0')
            return next(self.results)

    waits, reports = [], []
    assert run(Staging(), 'example', '1.0.0', watch=True, interval=5, wait=waits.append, report=reports.append) == 2
    assert waits == [5] and len(reports) == 3
    with pytest.raises(ValueError):
        run(Staging(), 'example', '1.0.0', interval=0)


def test_replay_reads_real_core_audit_without_changing_it(tmp_path):
    from services.sqlite_trading_store import SQLiteТорговоеХранилище
    from services.trading_core import Заказ, СостояниеЗаказа

    staging, _ = setup(tmp_path)
    history = tmp_path / 'trading_core.sqlite3'
    core = SQLiteТорговоеХранилище(history)
    order = Заказ('test', 'private-order', 'private-product', 1, СостояниеЗаказа.ОПЛАЧЕН, 'private-key')
    core.добавить_единицы('private-product', ['private-unit'])
    assert core.сохранить_снимок_заказа(order, ожидаемая_ревизия=None)
    core.зарезервировать(order, 'private-reservation', 1)
    before = history.read_bytes()
    staging = PluginStaging(tmp_path, trading_db=history)
    result = staging.replay_events('example', '1.0.0')
    assert result['обработано'] == 2
    assert result['результат']['type'] == 'inventory.reserved'
    assert 'private' not in json.dumps(result)
    assert history.read_bytes() == before


def test_background_subscription_processes_and_resumes(tmp_path, monkeypatch):
    import time
    from threading import Event
    from services.plugin_subscriptions import PluginSubscriptions

    staging, history = setup(tmp_path)
    service = PluginSubscriptions(lambda: staging, interval=1)
    try:
        assert service.status() == []
        service.start('example', '1.0.0')
        # Each receipt invokes the WebAssembly runtime; allow slower CI hosts
        # to finish the four-event replay without treating a timeout as a bug.
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and service.status()[0]['processed'] < 4:
            time.sleep(.02)
        assert service.status()[0]['processed'] == 4
    finally:
        service.close()
    reopened = PluginStaging(tmp_path, trading_db=history)
    polled = Event()
    replay = reopened.replay_events
    def observe(*args, **kwargs):
        result = replay(*args, **kwargs)
        polled.set()
        return result
    monkeypatch.setattr(reopened, 'replay_events', observe)
    restarted = PluginSubscriptions(lambda: reopened, interval=1)
    try:
        restarted.start('example', '1.0.0')
        assert polled.wait(3)
        assert restarted.status()[0]['processed'] == 0
    finally:
        restarted.close()
    with sqlite3.connect(tmp_path / 'var/plugin-staging/plugin-events.sqlite3') as db:
        assert db.execute('SELECT count(*) FROM receipts').fetchone()[0] == 4

@pytest.mark.parametrize("rights, expected", [
    (("orders.read",), {"order": {"platform": "FunPay", "state": "paid", "quantity": 1}}),
    (("inventory.read", "catalog.read"), {"inventory": {"available": 1}, "catalog": {"product_id": "product-1"}}),
])
def test_signed_permissions_control_real_core_event(tmp_path, rights, expected):
    from services.sqlite_trading_store import SQLiteТорговоеХранилище
    from services.trading_core import Заказ, СостояниеЗаказа

    setup(tmp_path, read_permissions=rights)
    history = tmp_path / 'real-core.sqlite3'
    core = SQLiteТорговоеХранилище(history)
    core.добавить_единицы('product-1', ['private-unit'])
    order = Заказ('FunPay', 'private-order', 'product-1', 1, СостояниеЗаказа.ОПЛАЧЕН, 'private-key')
    assert core.сохранить_снимок_заказа(order, ожидаемая_ревизия=None)
    staging = PluginStaging(tmp_path, trading_db=history)
    result = staging.replay_events('example', '1.0.0')
    assert result['обработано'] == 1
    payload = result['результат']['payload']
    assert payload['snapshot'] == 'current'
    assert {k: v for k, v in payload.items() if k not in ('snapshot', 'event_id')} == expected
    assert 'private' not in json.dumps(payload)
