from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parent / ".runtime-test"))

import bot  # noqa: E402


def test_funpay_core_worker_is_disabled_without_reviewed_mode(monkeypatch):
    monkeypatch.delenv("FUNPAY_CORE_RECONCILIATION", raising=False)
    monkeypatch.setattr(bot, "_funpay_core_runtime", None)
    monkeypatch.setattr(bot, "_get_playerok_core_store", lambda: pytest.fail("База не должна открываться"))
    assert bot.start_funpay_core_inbox_worker() is False
    assert bot._funpay_core_runtime is None
    bot._stop_funpay_core_inbox_worker()


@pytest.mark.parametrize(("mode", "worker_state", "expected"), [
    ("", None, "ок"),
    ("reviewed-offer-id", None, "ошибка"),
    ("reviewed-offer-id", "running", "ок"),
    ("reviewed-offer-id", "stopping", "предупреждение"),
    ("reviewed-offer-id", "stopped", "ошибка"),
])
def test_funpay_reconciliation_status_never_starts_worker(monkeypatch, mode, worker_state, expected):
    monkeypatch.setenv("FUNPAY_CORE_RECONCILIATION", mode)
    worker = SimpleNamespace(state=lambda: worker_state) if worker_state else None
    monkeypatch.setattr(bot, "_funpay_core_runtime", worker)
    monkeypatch.setattr(bot, "_get_playerok_core_store", lambda: pytest.fail("База не должна открываться"))
    assert bot._funpay_reconciliation_component().состояние.value == expected


def _message(command: str, admin_id: int = 42):
    return SimpleNamespace(
        chat=SimpleNamespace(id=admin_id, type="private"),
        from_user=SimpleNamespace(id=admin_id),
        text=command,
        message_id=1,
    )


def _prepare(monkeypatch):
    outputs = []
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default,
    )
    monkeypatch.setattr(bot.bot, "send_message", lambda chat_id, text, *args, **kwargs: outputs.append(str(text)))
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: {"orders": {}, "consumed_asset_ids": []})
    return outputs


def _capture_store_status(monkeypatch):
    captured = []
    build_snapshot = bot.собрать_снимок_магазина

    def capture(**kwargs):
        snapshot = build_snapshot(**kwargs)
        captured.append(snapshot.компоненты)
        return snapshot

    monkeypatch.setattr(bot, "собрать_снимок_магазина", capture)
    return captured


def test_supplier_compare_command_renders_read_only_result(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_supplier_candidates", lambda path: ("candidate",))
    monkeypatch.setattr(bot, "build_supplier_comparison", lambda candidates: "📦 Pareto-сравнение; read-only")
    bot.supplier_compare_cmd(_message("/supplier_compare"))
    assert outputs and "Pareto-сравнение" in outputs[-1]


def test_supplier_compare_command_fails_closed_on_corrupt_file(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_supplier_candidates", lambda path: (_ for _ in ()).throw(ValueError("bad")))
    bot.supplier_compare_cmd(_message("/supplier_compare"))
    assert outputs and "заблокировано" in outputs[-1]


def test_plugins_command_renders_status_without_importing_modules(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_plugin_manifests", lambda path: ("manifest",))
    monkeypatch.setattr(bot, "build_plugin_preview", lambda manifests: "🧩 Модули; только манифесты")
    monkeypatch.setattr(bot, "прочитать_состояние_модулей", lambda path: {
        "доступность": "доступна",
        "модули": ({"название": "catalog", "версия": "1.0", "включён": True,
                    "код_исполняется": False, "целостность": "проверена"},),
        "скрыто": 0,
    })
    bot.plugins_cmd(_message("/plugins"))
    assert len(outputs) == 2
    assert "только манифесты" in outputs[0]
    assert "catalog" in outputs[1]
    assert "код не запускается" in outputs[1]


def test_plugin_plan_commands_require_private_admin_and_confirmation(monkeypatch):
    outputs = _prepare(monkeypatch)
    calls = []
    class Staging:
        def snapshot(self):
            calls.append("read")
            return {"доступность": "доступна", "модули": ({"название": "catalog", "версия": "1.0.0",
                    "включён": False},), "скрыто": 0}

        def change_state(self, name, version, enabled, *, actor_id):
            calls.append((name, version, enabled, actor_id))

        def recover(self, name, version, action, *, actor_id):
            calls.append((name, version, action, actor_id))

        def audit(self):
            return [{"name": "catalog", "version": "1.0.0", "action": "откат", "actor_id": 42}]

        def preview(self, name, version):
            calls.append((name, version, "preview"))
            return {}

    monkeypatch.setattr(bot, "_plugin_plan_storage", lambda: Staging())
    bot.plugin_plan_cmd(_message("/plugin_plan", admin_id=99))
    group = _message("/plugin_plan_set catalog 1.0.0 on CONFIRM")
    group.chat.type = "group"
    bot.plugin_plan_set_cmd(group)
    assert not calls and not outputs
    bot.plugin_plan_set_cmd(_message("/plugin_plan_set catalog 1.0.0 on"))
    assert not calls and "Формат" in outputs[-1]
    bot.plugin_plan_cmd(_message("/plugin_plan"))
    assert calls == ["read"] and "catalog" in outputs[-1]
    bot.plugin_plan_set_cmd(_message("/plugin_plan_set catalog 1.0.0 on CONFIRM"))
    assert calls[-1] == ("catalog", "1.0.0", True, 42)
    assert "сохранён" in outputs[-1]
    bot.plugin_plan_action_cmd(_message("/plugin_plan_action catalog 1.0.0 remove"))
    assert len(calls) == 2
    bot.plugin_plan_action_cmd(_message("/plugin_plan_action catalog 1.0.0 rollback CONFIRM"))
    assert calls[-1] == ("catalog", "1.0.0", "rollback", 42)
    bot.plugin_plan_audit_cmd(_message("/plugin_plan_audit"))
    assert "Журнал" in outputs[-1] and "catalog" in outputs[-1]
    bot.plugin_plan_preview_cmd(_message("/plugin_plan_preview catalog 1.0.0 CONFIRM", admin_id=99))
    bot.plugin_plan_preview_cmd(_message("/plugin_plan_preview catalog 1.0.0"))
    assert len(calls) == 3 and "Формат" in outputs[-1]
    bot.plugin_plan_preview_cmd(_message("/plugin_plan_preview catalog 1.0.0 CONFIRM"))
    assert calls[-1] == ("catalog", "1.0.0", "preview") and "завершена" in outputs[-1]


def test_plugins_command_caps_large_manifest_preview_and_is_read_only(monkeypatch):
    outputs = _prepare(monkeypatch)
    manifests = tuple(
        {
            "название": f"Module {index} <invalid> " + "n" * 200,
            "версия": "1.0",
            "автор_источник": "test",
            "контрольная_сумма": "a" * 64,
            "совместимая_версия_проекта": ">=2.0",
            "права": [f"permission-{index}-" + "p" * 400 for index in range(8)],
        }
        for index in range(40)
    )
    monkeypatch.setattr(bot, "load_plugin_manifests", lambda path: manifests)

    bot.plugins_cmd(_message("/plugins"))

    assert len(outputs) == 2
    assert len(outputs[0]) <= 3500
    assert "остальные записи скрыты" in outputs[0]
    assert "<invalid>" not in outputs[0]
    assert "не импортировался и не выполнялся" in outputs[0]
    assert len(outputs[1]) <= 1800


def test_watchdog_status_command_fails_closed(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "build_watchdog_status", lambda *args: (_ for _ in ()).throw(ValueError("bad")))
    bot.watchdog_status_cmd(_message("/watchdog_status"))
    assert outputs and "заблокирован" in outputs[-1]


def test_watchdog_status_command_checks_updater_recovery_marker(monkeypatch):
    outputs = _prepare(monkeypatch)
    received = {}

    def render(heartbeat_path, history_path, **kwargs):
        received.update(kwargs)
        return "watchdog status"

    monkeypatch.setattr(bot, "build_watchdog_status", render)
    bot.watchdog_status_cmd(_message("/watchdog_status"))

    assert outputs == ["watchdog status"]
    assert received["recovery_marker_path"] == bot.UPDATE_RECOVERY_MARKER


def test_ai_command_renders_read_only_recommendations(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else {})
    monkeypatch.setattr(bot, "_steam_session_cookie_is_valid", lambda cookie: False)
    monkeypatch.setattr(bot, "проанализировать", lambda snapshot: SimpleNamespace(рекомендации=(SimpleNamespace(текст="Проверить состояние"),)))
    bot.ai_consultant_cmd(_message("/ai"))
    assert outputs and "Проверить состояние" in outputs[-1]
    assert "не выполнялись" in outputs[-1]


def test_ai_command_does_not_mark_unverified_orders_or_external_apis_healthy(monkeypatch):
    _prepare(monkeypatch)
    monkeypatch.setattr(bot, "_get_playerok_monitor_status", lambda: {"state": "not_configured"})
    loaded_files = []

    def load_json(filename, default):
        loaded_files.append(filename)
        return {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default

    monkeypatch.setattr(bot, "load_json", load_json)
    monkeypatch.setattr(
        bot,
        "_steam_session_cookie_is_valid",
        lambda _cookie: (_ for _ in ()).throw(AssertionError("/ai must not contact Steam")),
    )
    monkeypatch.setattr(
        bot.os.path,
        "exists",
        lambda _path: (_ for _ in ()).throw(AssertionError("cache presence must not imply healthy stock")),
    )
    captured = []
    monkeypatch.setattr(
        bot,
        "проанализировать",
        lambda snapshot: captured.append(snapshot) or SimpleNamespace(рекомендации=()),
    )

    bot.ai_consultant_cmd(_message("/ai"))

    components = {component.имя: component.состояние for component in captured[0].компоненты}
    assert bot.SESSION_FILE not in loaded_files
    assert components["Steam"] == bot.Состояние.НЕИЗВЕСТНО
    assert components["Playerok"] == bot.Состояние.НЕИЗВЕСТНО
    assert components["склад"] == bot.Состояние.НЕИЗВЕСТНО
    assert components["заказы"] == bot.Состояние.НЕИЗВЕСТНО
    assert components["внешние API"] == bot.Состояние.НЕИЗВЕСТНО


def test_json_loader_registers_funpay_and_steam_credentials_for_redaction(tmp_path, monkeypatch):
    from log_redaction import redact_text

    golden_key = "synthetic-funpay-key-from-config"
    steam_cookie = "76561198000000000%7C%7Csynthetic-cookie-from-session"
    fp_config = tmp_path / "funpay.json"
    steam_session = tmp_path / "session.json"
    fp_config.write_text('{"golden_key": "' + golden_key + '"}', encoding="utf-8")
    steam_session.write_text('{"steamLoginSecure": "' + steam_cookie + '"}', encoding="utf-8")
    monkeypatch.setattr(bot, "FP_CONFIG_FILE", str(fp_config))
    monkeypatch.setattr(bot, "SESSION_FILE", str(steam_session))

    assert bot.load_json(str(fp_config), {})["golden_key"] == golden_key
    assert bot.load_json(str(steam_session), {})["steamLoginSecure"] == steam_cookie
    redacted = redact_text(f"{golden_key} {steam_cookie}")
    assert golden_key not in redacted
    assert steam_cookie not in redacted
    assert redacted.count("[REDACTED]") == 2


def test_json_saver_registers_new_credentials_before_first_use(tmp_path, monkeypatch):
    from log_redaction import redact_text

    golden_key = "synthetic-new-funpay-key"
    steam_cookie = "76561198000000000%7C%7Csynthetic-new-steam-cookie"
    fp_config = tmp_path / "funpay.json"
    steam_session = tmp_path / "session.json"
    monkeypatch.setattr(bot, "FP_CONFIG_FILE", str(fp_config))
    monkeypatch.setattr(bot, "SESSION_FILE", str(steam_session))

    bot.save_json(str(fp_config), {"golden_key": golden_key})
    bot.save_json(str(steam_session), {"steamLoginSecure": steam_cookie})

    redacted = redact_text(f"{golden_key} {steam_cookie}")
    assert golden_key not in redacted
    assert steam_cookie not in redacted
    assert redacted.count("[REDACTED]") == 2


def test_status_command_renders_read_only_diagnostics(monkeypatch, tmp_path):
    outputs = _prepare(monkeypatch)
    monkeypatch.delenv("CARDBOT_BACKUP_DIR", raising=False)
    monkeypatch.setattr(bot, "UPDATE_RECOVERY_MARKER", str(tmp_path / "missing-marker"))
    monkeypatch.setattr(bot.os.path, "isfile", lambda _path: False)
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else {})
    monkeypatch.setattr(bot, "_steam_session_cookie_is_valid", lambda cookie: False)
    monkeypatch.setattr(bot, "get_installed_revision", lambda: "abc1234567890")
    bot.status_cmd(_message("/status"))
    assert outputs and "Диагностика магазина" in outputs[-1]
    assert "Read-only" in outputs[-1]
    assert "Доступные полные Steam-сеты: не подтверждено" in outputs[-1]
    assert "Записи в журнале заказов FunPay: не подтверждено" in outputs[-1]
    assert "Резервная копия: <code>неизвестно</code>" in outputs[-1]
    assert "Восстановление обновления: <code>ок</code>" in outputs[-1]


def test_status_command_shows_last_supplier_api_observation_without_network(monkeypatch, tmp_path):
    import time

    from supplier_health import отпечаток_конфигурации_поставщика, записать_результат_каталога

    outputs = _prepare(monkeypatch)
    monkeypatch.setenv("SUPPLIER_NAME", "status-provider")
    monkeypatch.setenv("SUPPLIER_CATALOG_URL", "https://status-provider.example.test/catalog")
    health_path = tmp_path / "supplier_health.json"
    записать_результат_каталога(
        health_path, успех=True, длительность_мс=42,
        provider_fingerprint=отпечаток_конфигурации_поставщика(
            SimpleNamespace(имя="status-provider", url_каталога="https://status-provider.example.test/catalog")
        ),
        время=int(time.time()),
    )
    monkeypatch.setattr(bot, "SUPPLIER_HEALTH_FILE", str(health_path))
    monkeypatch.setattr(bot, "UPDATE_RECOVERY_MARKER", str(tmp_path / "missing-marker"))
    monkeypatch.setattr(bot.os.path, "isfile", lambda _path: False)
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else {})
    monkeypatch.setattr(bot, "_steam_session_cookie_is_valid", lambda _cookie: False)
    monkeypatch.setattr(bot, "_funpay_connection_is_fresh", lambda: False)
    monkeypatch.setattr(bot, "_get_playerok_monitor_status", lambda: {"state": "stopped"})
    monkeypatch.setattr(bot, "get_installed_revision", lambda: None)
    monkeypatch.setattr(bot, "_collect_verified_dashboard_counts", lambda: (None, None))
    monkeypatch.setattr(
        bot,
        "HTTPПоставщикТолькоЧтение",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("status must not contact supplier")),
    )

    bot.status_cmd(_message("/status"))

    assert outputs and "API поставщиков: <code>ок</code>" in outputs[-1]
    assert "последнее наблюдение" in outputs[-1]
    assert "панель не выполняет запросы" in outputs[-1]


def test_status_snapshot_shows_independent_health_for_multiple_suppliers(monkeypatch, tmp_path):
    import json

    from supplier_health import записать_результат_поставщика
    from supplier_http import HTTPНастройкиПоставщика

    outputs = _prepare(monkeypatch)
    providers = (
        HTTPНастройкиПоставщика("one", "https://one.example.test/catalog"),
        HTTPНастройкиПоставщика("two", "https://two.example.test/catalog"),
    )
    health_dir = tmp_path / "supplier_health"
    записать_результат_поставщика(health_dir, providers[0], успех=True, длительность_мс=11)
    monkeypatch.setenv(
        "SUPPLIER_PROVIDERS_JSON",
        json.dumps([
            {"name": item.имя, "catalog_url": item.url_каталога}
            for item in providers
        ]),
    )
    monkeypatch.setattr(bot, "SUPPLIER_HEALTH_DIR", str(health_dir))
    monkeypatch.setattr(bot, "UPDATE_RECOVERY_MARKER", str(tmp_path / "missing-marker"))
    monkeypatch.setattr(bot.os.path, "isfile", lambda _path: False)
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else {})
    monkeypatch.setattr(bot, "_steam_session_cookie_is_valid", lambda _cookie: False)
    monkeypatch.setattr(bot, "_funpay_connection_is_fresh", lambda: False)
    monkeypatch.setattr(bot, "_get_playerok_monitor_status", lambda: {"state": "stopped"})
    monkeypatch.setattr(bot, "get_installed_revision", lambda: None)
    monkeypatch.setattr(bot, "_collect_verified_dashboard_counts", lambda: (None, None))
    monkeypatch.setattr(
        bot,
        "HTTPПоставщикТолькоЧтение",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("status must not contact supplier")),
    )

    bot.status_cmd(_message("/status"))

    assert outputs and "API поставщика 1: <code>ок</code>" in outputs[-1]
    assert "API поставщика 2: <code>неизвестно</code>" in outputs[-1]


def test_store_status_does_not_reuse_health_after_supplier_configuration_changes(monkeypatch, tmp_path):
    import time

    from supplier_health import отпечаток_конфигурации_поставщика, записать_результат_каталога

    monkeypatch.setenv("SUPPLIER_NAME", "old-provider")
    monkeypatch.setenv("SUPPLIER_CATALOG_URL", "https://old-provider.example.test/catalog")
    health_path = tmp_path / "supplier_health.json"
    записать_результат_каталога(
        health_path, успех=True, длительность_мс=42,
        provider_fingerprint=отпечаток_конфигурации_поставщика(
            SimpleNamespace(имя="old-provider", url_каталога="https://old-provider.example.test/catalog")
        ),
        время=int(time.time()),
    )
    monkeypatch.setattr(bot, "SUPPLIER_HEALTH_FILE", str(health_path))
    monkeypatch.setenv("SUPPLIER_NAME", "new-provider")
    monkeypatch.setenv("SUPPLIER_CATALOG_URL", "https://new-provider.example.test/catalog")
    monkeypatch.setattr(bot, "_funpay_connection_is_fresh", lambda: False)
    monkeypatch.setattr(bot, "_collect_verified_dashboard_counts", lambda: (None, None))
    monkeypatch.setattr(bot, "прочитать_сводку_склада", lambda _path: None)
    monkeypatch.setattr(
        bot,
        "компоненты_локальной_инфраструктуры",
        lambda **_kwargs: (
            bot.КомпонентСостояния("Резервная копия", bot.Состояние.НЕИЗВЕСТНО),
            bot.КомпонентСостояния("Восстановление обновления", bot.Состояние.НЕИЗВЕСТНО),
        ),
    )

    snapshot = bot._collect_store_status_snapshot(
        steam_session_valid=False,
        playerok_state={"state": "stopped"},
    )

    component = next(item for item in snapshot.компоненты if item.имя == "API поставщиков")
    assert component.состояние is bot.Состояние.НЕИЗВЕСТНО
    assert "другой конфигурации" in component.подробности


def test_status_command_reports_latest_backup_and_manual_update_recovery(monkeypatch, tmp_path):
    outputs = _prepare(monkeypatch)
    backup_dir = tmp_path / "private-backups"
    backup_dir.mkdir()
    (backup_dir / "private-backup.scbkp").write_bytes(b"not opened")
    marker = tmp_path / "recovery-required"
    marker.write_text("private path", encoding="utf-8")
    monkeypatch.setenv("CARDBOT_BACKUP_DIR", str(backup_dir))
    monkeypatch.setattr(bot, "UPDATE_RECOVERY_MARKER", str(marker))
    monkeypatch.setattr(bot.os.path, "isfile", lambda _path: False)
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else {})
    monkeypatch.setattr(bot, "_steam_session_cookie_is_valid", lambda _cookie: False)
    monkeypatch.setattr(bot, "get_installed_revision", lambda: None)

    bot.status_cmd(_message("/status"))

    assert "Резервная копия: <code>предупреждение</code>" in outputs[-1]
    assert "содержимое не проверено" in outputs[-1]
    assert "Восстановление обновления: <code>ошибка</code>" in outputs[-1]
    assert "требуется ручная проверка восстановленной версии" in outputs[-1]
    assert "private path" not in outputs[-1]
    assert "private-backup" not in outputs[-1]


def test_verified_dashboard_aggregates_require_fresh_valid_sources(monkeypatch):
    monkeypatch.setattr(bot.os.path, "isfile", lambda _path: True)
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: {"orders": {"a": {}, "b": {}}, "consumed_asset_ids": []})
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"games": {"fresh": {"card": ["1"]}}})
    monkeypatch.setattr(bot, "load_json_for_update", lambda filename, default: {"vouchers": {}})
    monkeypatch.setattr(bot, "inventory_cache_freshness_error", lambda _cache: None)
    monkeypatch.setattr(bot, "apply_reserved_assets_to_cache", lambda cache, **_kwargs: cache)
    monkeypatch.setattr(bot, "count_available_sets", lambda _cache: (3, ()))

    assert bot._collect_verified_dashboard_counts() == (3, 2)


def test_dashboard_aggregates_fail_closed_for_stale_inventory_but_keep_ledger_count(monkeypatch):
    monkeypatch.setattr(bot.os.path, "isfile", lambda _path: True)
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: {"orders": {"a": {}}, "consumed_asset_ids": []})
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"games": {}, "updated_at": 1})
    monkeypatch.setattr(bot, "inventory_cache_freshness_error", lambda _cache: "устарел")

    assert bot._collect_verified_dashboard_counts() == (None, 1)


def test_status_command_does_not_mark_stock_healthy_from_cache_file_presence(monkeypatch):
    import time

    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else {})
    monkeypatch.setattr(bot, "_steam_session_cookie_is_valid", lambda _cookie: False)
    monkeypatch.setattr(bot, "get_installed_revision", lambda: "abc1234567890")
    monkeypatch.setattr(bot.os.path, "exists", lambda _path: True)
    monkeypatch.setattr(bot.os.path, "getmtime", lambda _path: time.time())
    captured = _capture_store_status(monkeypatch)
    bot.status_cmd(_message("/status"))

    states = {component.имя: component.состояние for component in captured[-1]}
    assert states["склад"] == bot.Состояние.НЕИЗВЕСТНО
    assert states["заказы"] == bot.Состояние.НЕИЗВЕСТНО
    assert outputs and "Кэш склада: обновлён" in outputs[-1]


def test_status_command_reports_existing_playerok_queue_without_opening_store(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42} if filename == bot.DB_FILE else {})
    monkeypatch.setattr(bot, "_steam_session_cookie_is_valid", lambda _cookie: False)
    monkeypatch.setattr(bot, "get_installed_revision", lambda: None)
    monkeypatch.setattr(bot, "_playerok_core_store", None)
    bot.status_cmd(_message("/status"))
    assert "Очередь ядра Playerok: не подключена" in outputs[-1]

    class Store:
        def сводка_очереди(self, source, *, включить_аренды=False):
            assert source == "Playerok"
            assert включить_аренды
            return {"готово": 1, "отложено": 2, "обрабатывается": 0, "ручная_проверка": 3, "завершено": 5}
        принять_событие = забрать_события = продлить_аренду = завершить_событие = lambda *a, **k: None
        отложить_событие = отправить_событие_на_проверку = восстановить_прерванные_события = lambda *a, **k: None

    monkeypatch.setattr(bot, "_playerok_core_store", Store())
    bot.status_cmd(_message("/status"))
    assert "готово 1, отложено 2, обрабатывается 0, ручная проверка 3, завершено 5" in outputs[-1]
    assert "event" not in outputs[-1]


def test_status_command_reports_playerok_listener_state_without_raw_error(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "_get_playerok_monitor_status", lambda: {
        "state": "error",
        "last_error": "synthetic private token detail",
    })

    bot.status_cmd(_message("/status"))

    assert "ошибка слушателя" in outputs[-1]
    assert "synthetic private token detail" not in outputs[-1]


def test_shared_status_snapshot_includes_queue_counts_only_from_existing_core_store(monkeypatch):
    counts = {"готово": 2, "отложено": 1, "обрабатывается": 3, "ручная_проверка": 4, "завершено": 5}
    store = SimpleNamespace(сводка_очереди=lambda source, **kwargs: counts)
    for method in (
        "принять_событие", "забрать_события", "продлить_аренду", "завершить_событие",
        "отложить_событие", "отправить_событие_на_проверку", "восстановить_прерванные_события",
    ):
        setattr(store, method, lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "_playerok_core_store", store)
    monkeypatch.setattr(bot, "_funpay_connection_is_fresh", lambda: False)

    snapshot = bot._collect_store_status_snapshot(steam_session_valid=False)

    assert snapshot.очередь == 10
    assert snapshot.ошибки == 0
    assert snapshot.сводка_очереди == bot.СводкаОчереди(**counts)
    assert snapshot.сводка_очереди_funpay == bot.СводкаОчереди(**counts)


def test_shared_status_snapshot_includes_playerok_monitor_health_without_network(monkeypatch):
    monkeypatch.setattr(bot, "_playerok_core_store", None)
    monkeypatch.setattr(bot, "_get_playerok_monitor_status", lambda: {"state": "listening"})
    monkeypatch.setattr(bot, "_funpay_connection_is_fresh", lambda: False)
    monkeypatch.setattr(bot, "_collect_verified_dashboard_counts", lambda: (None, None))

    snapshot = bot._collect_store_status_snapshot(steam_session_valid=False)

    playerok = next(item for item in snapshot.компоненты if item.имя == "Playerok")
    assert playerok.состояние is bot.Состояние.ОК


def test_shared_status_snapshot_reports_queue_read_failure_without_opening_database(monkeypatch):
    store = SimpleNamespace(сводка_очереди=lambda _source: (_ for _ in ()).throw(OSError("db details")))
    for method in (
        "принять_событие", "забрать_события", "продлить_аренду", "завершить_событие",
        "отложить_событие", "отправить_событие_на_проверку", "восстановить_прерванные_события",
    ):
        setattr(store, method, lambda *args, **kwargs: None)
    monkeypatch.setattr(bot, "_playerok_core_store", store)
    monkeypatch.setattr(bot, "_funpay_connection_is_fresh", lambda: False)

    snapshot = bot._collect_store_status_snapshot(steam_session_valid=False)

    assert snapshot.очередь is None
    assert snapshot.сводка_очереди is None
    assert snapshot.сводка_очереди_funpay is None
    assert snapshot.ошибки == 1
    assert snapshot.состояние is bot.Состояние.НЕИЗВЕСТНО


def test_shared_status_snapshot_reads_core_warehouse_without_constructing_store(monkeypatch, tmp_path):
    from services.sqlite_trading_store import SQLiteТорговоеХранилище
    from services.trading_core import Заказ, СостояниеЗаказа

    path = tmp_path / "trading-core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("steam-set", ["unit-secret-1", "unit-secret-2"])
    order = Заказ("Playerok", "deal-1", "steam-set", 1, СостояниеЗаказа.ОПЛАЧЕН, "paid:deal-1")
    store.зарезервировать(order, "reserve-1", 1)
    database_bytes = path.read_bytes()
    sidecars_before = {suffix for suffix in ("-journal", "-wal", "-shm") if (tmp_path / f"trading-core.sqlite3{suffix}").exists()}
    monkeypatch.setattr(
        SQLiteТорговоеХранилище,
        "_применить_миграции",
        lambda _self: pytest.fail("status must not construct or migrate the trading store"),
    )
    monkeypatch.setattr(bot, "TRADING_CORE_DB_FILE", str(path))
    monkeypatch.setattr(bot, "_playerok_core_store", None)
    monkeypatch.setattr(bot, "_collect_verified_dashboard_counts", lambda: (None, None))
    monkeypatch.setattr(bot, "_funpay_connection_is_fresh", lambda: False)

    snapshot = bot._collect_store_status_snapshot(
        steam_session_valid=False,
        playerok_state={"state": "stopped"},
    )

    summary = getattr(snapshot, "сводка_склада_ядра", None)
    assert summary is not None
    assert (summary.доступно, summary.зарезервировано) == (1, 1)
    assert "unit-secret" not in repr(summary)
    assert path.read_bytes() == database_bytes
    sidecars_after = {suffix for suffix in ("-journal", "-wal", "-shm") if (tmp_path / f"trading-core.sqlite3{suffix}").exists()}
    assert sidecars_after == sidecars_before


def test_shared_status_snapshot_marks_missing_core_database_unknown_without_creating_it(monkeypatch, tmp_path):
    path = tmp_path / "not-created.sqlite3"
    monkeypatch.setattr(bot, "TRADING_CORE_DB_FILE", str(path))
    monkeypatch.setattr(bot, "_playerok_core_store", None)
    monkeypatch.setattr(bot, "_collect_verified_dashboard_counts", lambda: (None, None))
    monkeypatch.setattr(bot, "_funpay_connection_is_fresh", lambda: False)

    snapshot = bot._collect_store_status_snapshot(
        steam_session_valid=False,
        playerok_state={"state": "stopped"},
    )

    component = next((item for item in snapshot.компоненты if item.имя == "Общее торговое ядро"), None)
    assert component is not None
    assert component.состояние is bot.Состояние.НЕИЗВЕСТНО
    assert not path.exists()


def test_shared_status_snapshot_hides_core_database_read_errors(monkeypatch, tmp_path):
    path = tmp_path / "damaged.sqlite3"
    path.write_text("synthetic-not-sqlite", encoding="utf-8")
    monkeypatch.setattr(bot, "TRADING_CORE_DB_FILE", str(path))
    monkeypatch.setattr(bot, "_playerok_core_store", None)
    monkeypatch.setattr(bot, "_collect_verified_dashboard_counts", lambda: (None, None))
    monkeypatch.setattr(bot, "_funpay_connection_is_fresh", lambda: False)

    snapshot = bot._collect_store_status_snapshot(
        steam_session_valid=False,
        playerok_state={"state": "stopped"},
    )

    component = next(item for item in snapshot.компоненты if item.имя == "Общее торговое ядро")
    assert component.состояние is bot.Состояние.ОШИБКА
    assert component.ошибка == "Локальная база торгового ядра недоступна или повреждена."
    assert str(path) not in component.ошибка
    assert getattr(snapshot, "сводка_склада_ядра", None) is None


def test_general_status_button_does_not_mark_stock_healthy_from_cache_file_presence(monkeypatch):
    import time

    _prepare(monkeypatch)
    monkeypatch.setattr(bot, "_steam_session_cookie_is_valid", lambda _cookie: False)
    monkeypatch.setattr(bot, "get_installed_revision", lambda: "abc1234567890")
    monkeypatch.setattr(bot, "is_autostart_enabled", lambda: False)
    monkeypatch.setattr(bot.os.path, "exists", lambda _path: True)
    monkeypatch.setattr(bot.os.path, "getmtime", lambda _path: time.time())
    captured = _capture_store_status(monkeypatch)
    bot.handle_all_messages(_message("🔄 Проверить состояние бота"))

    states = {component.имя: component.состояние for component in captured[-1]}
    assert states["склад"] == bot.Состояние.НЕИЗВЕСТНО
    assert states["заказы"] == bot.Состояние.НЕИЗВЕСТНО


@pytest.mark.parametrize("entrypoint", ("command", "button"))
def test_external_api_token_presence_does_not_claim_service_is_healthy(monkeypatch, entrypoint):
    outputs = _prepare(monkeypatch)
    monkeypatch.setenv("PLAYEROK_TOKEN", "synthetic-playerok-token")
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default,
    )
    monkeypatch.setattr(bot, "_steam_session_cookie_is_valid", lambda _cookie: False)
    monkeypatch.setattr(bot, "get_installed_revision", lambda: None)
    monkeypatch.setattr(bot, "is_autostart_enabled", lambda: False)
    captured = _capture_store_status(monkeypatch)
    if entrypoint == "command":
        bot.status_cmd(_message("/status"))
    else:
        bot.handle_all_messages(_message("🔄 Проверить состояние бота"))

    states = {component.имя: component.состояние for component in captured[-1]}
    assert states["внешние API"] == bot.Состояние.НЕИЗВЕСТНО
    assert "synthetic-playerok-token" not in outputs[-1]


def test_cached_funpay_online_status_expires_after_two_ping_intervals(monkeypatch):
    now = [1_000.0]
    monkeypatch.setattr(bot.time, "monotonic", lambda: now[0])
    monkeypatch.setitem(bot.fp_state, "online", True)

    cases = (
        (1_000.0, True),
        (640.0, True),
        (639.999, False),
        (1_000.001, False),
        (float("nan"), False),
        (True, False),
        (None, False),
    )
    for checked_at, expected in cases:
        monkeypatch.setitem(bot.fp_state, "last_ping_monotonic", checked_at)
        assert bot._funpay_connection_is_fresh() is expected

    monkeypatch.setitem(bot.fp_state, "online", False)
    monkeypatch.setitem(bot.fp_state, "last_ping_monotonic", 1_000.0)
    assert bot._funpay_connection_is_fresh() is False


@pytest.mark.parametrize(
    ("handler", "command"),
    (("ai_consultant_cmd", "/ai"), ("status_cmd", "/status")),
)
def test_read_only_status_commands_fail_closed_on_non_object_database(monkeypatch, handler, command):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: [] if filename == bot.DB_FILE else default,
    )

    getattr(bot, handler)(_message(command))

    assert outputs == []


def test_general_message_router_fails_closed_on_non_object_database(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: [] if filename == bot.DB_FILE else default,
    )

    bot.handle_all_messages(_message("🔄 Проверить состояние бота"))

    assert outputs == []


def test_status_command_redacts_credentials(monkeypatch):
    outputs = _prepare(monkeypatch)
    secrets = ("golden-key-secret", "steam-cookie-secret", "playerok-token-secret")

    def load(filename, default):
        if filename == bot.DB_FILE:
            return {"admin_id": 42, "vouchers": {}}
        if filename == bot.FP_CONFIG_FILE:
            return {"golden_key": secrets[0]}
        if filename == bot.SESSION_FILE:
            return {"steamLoginSecure": secrets[1]}
        return default

    monkeypatch.setattr(bot, "load_json", load)
    monkeypatch.setattr(bot, "_steam_session_cookie_is_valid", lambda cookie: False)
    monkeypatch.setenv("PLAYEROK_TOKEN", secrets[2])
    bot.status_cmd(_message("/status"))
    assert outputs
    assert all(secret not in outputs[-1] for secret in secrets)


def test_stock_status_command_uses_read_only_stock_summary(monkeypatch):
    calls = []
    monkeypatch.setattr(bot, "handle_show_cache", lambda message: calls.append(message.text))
    bot.stock_status_cmd(_message("/stock_status"))
    assert calls == ["/stock_status"]


def test_automation_status_rejects_corrupt_raw_cache_before_filter(monkeypatch):
    outputs = _prepare(monkeypatch)
    corrupt_cache = {"games": {"Game": {"Card 1": ["1"], "Card 2": ["1"]}}}
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}}
        if filename == bot.DB_FILE else corrupt_cache,
    )
    filter_calls = []
    monkeypatch.setattr(
        bot,
        "apply_reserved_assets_to_cache",
        lambda cache: filter_calls.append(cache) or {"games": {}},
    )

    bot.automation_status_cmd(_message("/automation_status"))

    assert outputs and "критическая_ошибка" in outputs[-1]
    assert filter_calls == []


def test_stock_status_command_is_admin_only(monkeypatch):
    outputs = _prepare(monkeypatch)
    bot.stock_status_cmd(_message("/stock_status", admin_id=99))
    assert outputs == []


def test_stock_status_includes_universal_catalog_quantity_and_thresholds(monkeypatch):
    outputs = _prepare(monkeypatch)
    product = SimpleNamespace(product_id="p-1", name="Card <One>", quantity=7)
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else {"total_cards": 0})
    monkeypatch.setattr(bot, "load_catalog", lambda path: (product,))
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda path: {"products": {"p-1": {"minimum_quantity": 2, "target_quantity": 5, "maximum_quantity": 9}}})
    monkeypatch.setattr(bot, "stock_thresholds_from_config", lambda config, product_id: SimpleNamespace(minimum_quantity=2, target_quantity=5, maximum_quantity=9))
    monkeypatch.setattr(bot, "count_available_sets", lambda cache: (0, ()))
    bot.stock_status_cmd(_message("/stock_status"))
    assert outputs
    assert "Card &lt;One&gt;" in outputs[-1]
    assert "локальное количество 7" in outputs[-1]
    assert "внешний склад" not in outputs[-1]
    assert "2/5/9" in outputs[-1]
    assert "ДОСТИГНУТ МИНИМАЛЬНЫЙ ПОРОГ ИЛИ НИЖЕ" not in outputs[-1]


def test_stock_status_warns_when_local_quantity_is_at_minimum(monkeypatch):
    outputs = _prepare(monkeypatch)
    product = SimpleNamespace(product_id="p-1", name="Card", quantity=2)
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else {"total_cards": 0})
    monkeypatch.setattr(bot, "load_catalog", lambda path: (product,))
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda path: {"products": {"p-1": {"minimum_quantity": 2, "target_quantity": 5, "maximum_quantity": 9}}})
    monkeypatch.setattr(bot, "stock_thresholds_from_config", lambda config, product_id: SimpleNamespace(minimum_quantity=2, target_quantity=5, maximum_quantity=9))
    monkeypatch.setattr(bot, "count_available_sets", lambda cache: (0, ()))

    bot.stock_status_cmd(_message("/stock_status"))

    assert outputs and "локальное количество 2" in outputs[-1]
    assert "ДОСТИГНУТ МИНИМАЛЬНЫЙ ПОРОГ ИЛИ НИЖЕ" in outputs[-1]
    assert "пополнение не выполнялось" in outputs[-1].lower()


def test_stock_status_reports_available_reserved_and_completed_funpay_sets(monkeypatch):
    outputs = _prepare(monkeypatch)
    ledger = {
        "orders": {
            "reserved": {"status": "delivery_uncertain", "sets_total": 2, "reservation": {"asset_ids": ["1"]}},
            "completed": {"status": "completed", "sets_total": 5, "reservation": None},
        },
        "consumed_asset_ids": [],
    }
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: ledger)
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else {"total_cards": 0, "games": {}})
    monkeypatch.setattr(bot, "load_catalog", lambda _path: ())
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda _path: {"products": {}})
    monkeypatch.setattr(bot, "apply_reserved_assets_to_cache", lambda cache, **_kwargs: cache)
    monkeypatch.setattr(bot, "count_available_sets", lambda _cache: (7, ()))

    bot.stock_status_cmd(_message("/stock_status"))

    assert "Доступно полных сетов Steam: <b>7 шт.</b>" in outputs[-1]
    assert "Зарезервировано для FunPay: <b>2 сетов</b>" in outputs[-1]
    assert "Завершено заказов FunPay: <b>5 сетов</b> (исторически)" in outputs[-1]


def test_stock_thresholds_command_caps_large_read_only_list(monkeypatch):
    outputs = _prepare(monkeypatch)
    config = {
        "products": {
            f"product-{index}": {
                "minimum_quantity": 1,
                "target_quantity": 2,
                "maximum_quantity": 3,
            }
            for index in range(500)
        }
    }
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda _path: config)

    bot.stock_thresholds_cmd(_message("/stock_thresholds"))

    assert len(outputs[-1]) <= 3500
    assert "слишком велик" in outputs[-1]


def test_stock_thresholds_command_marks_orphaned_product_settings(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: ())
    monkeypatch.setattr(
        bot,
        "load_stock_threshold_config",
        lambda _path: {"products": {"removed-product": {"minimum_quantity": 1, "target_quantity": 2, "maximum_quantity": 3}}},
    )

    bot.stock_thresholds_cmd(_message("/stock_thresholds"))

    assert "removed-product" in outputs[-1]
    assert "товар отсутствует в каталоге; пороги не применяются" in outputs[-1]
    assert "min=1, target=2, max=3" not in outputs[-1]


def test_stock_threshold_commands_redact_product_ids_from_telegram(monkeypatch):
    from log_redaction import register_secret

    outputs = _prepare(monkeypatch)
    secret = "synthetic-threshold-product-secret"
    config = {
        "products": {
            secret: {"minimum_quantity": 1, "target_quantity": 2, "maximum_quantity": 3}
        }
    }
    register_secret("test_stock_threshold_product_id", secret)
    try:
        monkeypatch.setattr(bot, "load_stock_threshold_config", lambda _path: config)
        monkeypatch.setattr(bot, "save_stock_threshold_config", lambda *_args: None)
        monkeypatch.setattr(bot, "load_catalog", lambda _path: ())

        bot.stock_thresholds_cmd(_message("/stock_thresholds"))
        assert secret not in outputs[-1]
        assert "[REDACTED]" in outputs[-1]

        bot.stock_threshold_remove_cmd(_message(f"/stock_threshold_remove {secret}"))
        assert secret not in outputs[-1]
        assert "[REDACTED]" in outputs[-1]

        monkeypatch.setattr(bot, "load_stock_threshold_config", lambda _path: {"products": {}})
        bot.stock_threshold_set_cmd(_message(f"/stock_threshold_set {secret}|1|2|3"))
        assert secret not in outputs[-1]
        assert "[REDACTED]" in outputs[-1]
    finally:
        register_secret("test_stock_threshold_product_id", "")


def test_stock_status_uses_html_for_steam_cache_summary(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else {"total_cards": 3, "games": {"Game": {}}})
    monkeypatch.setattr(bot, "load_catalog", lambda path: ())
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda path: {"products": {}})
    monkeypatch.setattr(bot, "count_available_sets", lambda cache: (1, (("Game <One>", 3, 1),)))
    bot.stock_status_cmd(_message("/stock_status"))
    assert outputs
    assert "Game &lt;One&gt;" in outputs[-1]
    assert "<b>Сводка склада и пулов кодов</b>" in outputs[-1]
    assert "**" not in outputs[-1]


def test_stock_status_redacts_registered_secret_in_game_name(monkeypatch):
    from log_redaction import register_secret

    outputs = _prepare(monkeypatch)
    secret = "Synthetic-Game-Name-Secret"
    register_secret("test_stock_game_name_secret", secret)
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else {"total_cards": 3, "games": {"Game": {}}})
    monkeypatch.setattr(bot, "load_catalog", lambda _path: ())
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda _path: {"products": {}})
    monkeypatch.setattr(bot, "count_available_sets", lambda _cache: (1, ((secret, 3, 1),)))
    try:
        bot.stock_status_cmd(_message("/stock_status"))
    finally:
        register_secret("test_stock_game_name_secret", "")

    assert outputs
    assert secret not in outputs[-1]
    assert "[REDACTED]" in outputs[-1]


def test_stock_status_warns_when_steam_cache_is_stale(monkeypatch):
    outputs = _prepare(monkeypatch)
    stale_cache = {
        "updated_at": bot.time.time() - 7 * 60 * 60,
        "games": {"Game": {f"Card {index}": [str(index)] for index in range(5)}},
    }
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}}
        if filename == bot.DB_FILE else stale_cache,
    )
    monkeypatch.setattr(bot, "load_catalog", lambda path: ())
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda path: {"products": {}})
    monkeypatch.setattr(bot, "apply_reserved_assets_to_cache", lambda cache, **_kwargs: cache)

    bot.stock_status_cmd(_message("/stock_status"))

    assert outputs
    assert "Доступно полных сетов Steam:" in outputs[-1]
    assert "Свежесть Steam-кэша не подтверждена" in outputs[-1]
    assert "Кэш склада устарел" in outputs[-1]


def test_stock_status_reports_funpay_counts_when_steam_cache_is_missing(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda path: ())
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda path: {"products": {}})
    monkeypatch.setattr(
        bot,
        "load_funpay_orders",
        lambda: {
            "orders": {
                "reserved": {"status": "reserved", "sets_total": 2, "reservation": {"asset_ids": ["1"]}},
                "completed": {"status": "completed", "sets_total": 5},
            },
            "consumed_asset_ids": [],
        },
    )

    bot.stock_status_cmd(_message("/stock_status"))

    assert outputs
    assert "Кэш Steam еще не создан" in outputs[-1]
    assert "Зарезервировано для FunPay: <b>2 сетов</b>" in outputs[-1]
    assert "Завершено заказов FunPay: <b>5 сетов</b>" in outputs[-1]


def test_stock_status_excludes_wrapped_ledger_reservations_from_available_cache(monkeypatch):
    outputs = _prepare(monkeypatch)
    cache = {
        "updated_at": bot.time.time(),
        "games": {"Game": {f"Card {index}": [str(index)] for index in range(1, 6)}},
    }
    ledger = {
        "orders": {
            "reserved": {
                "status": "reserved",
                "sets_total": 1,
                "reservation": {"asset_ids": ["1", "2", "3", "4", "5"]},
            }
        },
        "refunds": {},
    }
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}}
        if filename == bot.DB_FILE else cache,
    )
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: ledger)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: ())
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda _path: {"products": {}})

    bot.stock_status_cmd(_message("/stock_status"))

    assert outputs
    assert "Зарезервировано для FunPay: <b>1 сетов</b>" in outputs[-1]
    assert "Доступно полных сетов Steam: <b>0 шт.</b>" in outputs[-1]


def test_stock_status_blocks_malformed_funpay_reservation_when_steam_cache_is_missing(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda path: ())
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda path: {"products": {}})
    monkeypatch.setattr(
        bot,
        "load_funpay_orders",
        lambda: {"orders": {"reserved": {"status": "reserved", "reservation": {"asset_ids": ["1"]}}}},
    )

    bot.stock_status_cmd(_message("/stock_status"))

    assert outputs
    assert "Сводка учёта FunPay заблокирована" in outputs[-1]
    assert "Зарезервировано для FunPay: <b>0 сетов</b>" not in outputs[-1]


def test_stock_status_blocks_malformed_completed_quantity_when_steam_cache_is_missing(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda path: ())
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda path: {"products": {}})
    monkeypatch.setattr(
        bot,
        "load_funpay_orders",
        lambda: {"orders": {"completed": {"status": "completed"}}},
    )

    bot.stock_status_cmd(_message("/stock_status"))

    assert outputs
    assert "Сводка учёта FunPay заблокирована" in outputs[-1]
    assert "Завершено заказов FunPay: <b>0 сетов</b>" not in outputs[-1]


def test_stock_status_blocks_oversized_game_detail_message(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}}
        if filename == bot.DB_FILE
        else {"total_cards": 3, "games": {"Game": {}}},
    )
    monkeypatch.setattr(bot, "load_catalog", lambda path: ())
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda path: {"products": {}})
    monkeypatch.setattr(
        bot,
        "count_available_sets",
        lambda cache: (1, tuple((f"Game {index} " + "x" * 200, 3, 1) for index in range(30))),
    )

    bot.stock_status_cmd(_message("/stock_status"))

    assert outputs
    assert len(outputs[-1]) <= bot.MAX_STOCK_STATUS_CHARS
    assert "превышает безопасный размер" in outputs[-1]
    assert "не изменялись" in outputs[-1]


def test_stock_status_fails_closed_on_corrupt_steam_cache(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else {"games": []})
    monkeypatch.setattr(bot, "load_catalog", lambda path: ())
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda path: {"products": {}})
    bot.stock_status_cmd(_message("/stock_status"))
    assert outputs
    assert "Кэш Steam заблокирован" in outputs[-1]
    assert "Изменения склада" in outputs[-1]


def test_stock_status_does_not_report_corrupt_duplicate_assets_as_zero(monkeypatch):
    outputs = _prepare(monkeypatch)
    corrupt_cache = {
        "games": {
            "Game": {
                "Card 1": ["1001"],
                "Card 2": ["1001"],
                "Card 3": ["1003"],
                "Card 4": ["1004"],
                "Card 5": ["1005"],
            }
        }
    }
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}}
        if filename == bot.DB_FILE else corrupt_cache,
    )
    monkeypatch.setattr(bot, "load_catalog", lambda path: ())
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda path: {"products": {}})

    bot.stock_status_cmd(_message("/stock_status"))

    assert outputs
    assert "Кэш Steam заблокирован" in outputs[-1]
    assert "Доступно полных сетов Steam: <b>0 шт.</b>" not in outputs[-1]


def test_stock_status_blocks_duplicate_reservation_assets_with_cached_inventory(monkeypatch):
    outputs = _prepare(monkeypatch)
    cache = {
        "updated_at": bot.time.time(),
        "games": {"Game": {f"Card {index}": [str(index)] for index in range(1, 6)}},
    }
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}}
        if filename == bot.DB_FILE else cache,
    )
    monkeypatch.setattr(
        bot,
        "load_funpay_orders",
        lambda: {"orders": {
            "one": {"status": "reserved", "sets_total": 1, "reservation": {"asset_ids": ["1"]}},
            "two": {"status": "reserved", "sets_total": 1, "reservation": {"asset_ids": ["1"]}},
        }},
    )
    monkeypatch.setattr(bot, "load_catalog", lambda path: ())
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda path: {"products": {}})

    bot.stock_status_cmd(_message("/stock_status"))

    assert outputs
    assert "Кэш Steam заблокирован" in outputs[-1]
    assert "Доступно полных сетов Steam:" not in outputs[-1]


def test_stock_status_fails_closed_on_corrupt_code_ledger(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {"bad": "not-an-object"}} if filename == bot.DB_FILE else {"games": {"Game": {}}})
    monkeypatch.setattr(bot, "load_catalog", lambda path: ())
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda path: {"products": {}})
    monkeypatch.setattr(bot, "count_available_sets", lambda cache: (0, ()))
    bot.stock_status_cmd(_message("/stock_status"))
    assert outputs
    assert "Журнал кодов заблокирован" in outputs[-1]
    assert "Свободные коды не рассчитаны" in outputs[-1]


def test_corrupt_code_ledger_status_still_bounds_catalog_output(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: (
            {"admin_id": 42, "vouchers": {"bad": "not-an-object"}}
            if filename == bot.DB_FILE else {"games": {"Game": {"Card": ["1"]}}}
        ),
    )
    monkeypatch.setattr(
        bot,
        "load_catalog",
        lambda path: tuple(
            SimpleNamespace(product_id=str(i), name="<x>" * 200, quantity=1)
            for i in range(20)
        ),
    )
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda path: {"products": {}})
    monkeypatch.setattr(bot, "stock_thresholds_from_config", lambda config, product_id: None)
    monkeypatch.setattr(bot, "count_available_sets", lambda cache: (0, ()))

    bot.stock_status_cmd(_message("/stock_status"))

    assert outputs
    assert len(outputs[-1]) <= bot.MAX_STOCK_STATUS_CHARS
    assert "превышает безопасный размер" in outputs[-1]


def test_funpay_reply_confirmation_does_not_echo_operator_message(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "send_funpay_chat_message", lambda node_id, text: (True, "Сообщение доставлено!"))
    bot.active_reply_target[42] = "12345"
    secret_text = "synthetic-password=do-not-echo"
    message = _message(secret_text)
    message.reply_to_message = None
    try:
        bot.handle_all_messages(message)
    finally:
        bot.active_reply_target.pop(42, None)

    assert outputs == ["⏳ Отправляю ответ в чат FunPay #node12345...", "✅ Ответ отправлен на FunPay в чат #node12345."]
    assert all(secret_text not in output for output in outputs)


def test_funpay_reply_failure_redacts_and_bounds_operator_visible_error(monkeypatch):
    from log_redaction import register_secret

    outputs = _prepare(monkeypatch)
    secret = "synthetic-funpay-error-secret"
    register_secret("test_funpay_reply_error", secret)
    monkeypatch.setattr(bot, "send_funpay_chat_message", lambda _node, _text: (False, secret + "x" * 2000))
    bot.active_reply_target[42] = "12345"
    try:
        message = _message("Support reply")
        message.reply_to_message = None
        bot.handle_all_messages(message)
    finally:
        bot.active_reply_target.pop(42, None)
        register_secret("test_funpay_reply_error", "")

    assert len(outputs) == 2
    assert secret not in "\n".join(outputs)
    assert "[REDACTED]" in outputs[1]
    assert len(outputs[1]) < 800


def test_stock_status_marks_corrupt_catalog_without_faking_quantity(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else {"games": {"Game": {}}})
    monkeypatch.setattr(bot, "load_catalog", lambda path: (_ for _ in ()).throw(ValueError("bad catalog")))
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda path: {"products": {}})
    monkeypatch.setattr(bot, "count_available_sets", lambda cache: (0, ()))
    bot.stock_status_cmd(_message("/stock_status"))
    assert outputs
    assert "Универсальный каталог заблокирован" in outputs[-1]
    assert "локальное количество" not in outputs[-1]


def test_panel_commands_are_admin_only(monkeypatch):
    outputs = _prepare(monkeypatch)
    for command, handler in (
        ("/supplier_compare", bot.supplier_compare_cmd),
        ("/plugins", bot.plugins_cmd),
        ("/watchdog_status", bot.watchdog_status_cmd),
        ("/status", bot.status_cmd),
        ("/ai", bot.ai_consultant_cmd),
    ):
        handler(_message(command, admin_id=99))
    assert outputs == []


def test_funpay_recent_orders_panel_bounds_untrusted_ledger_fields(monkeypatch):
    _prepare(monkeypatch)
    ledger = {
        "orders": {
            str(index): {
                "funpay_order_number": "<" * 1000,
                "status": "&" * 1000,
                "input_kind": "<b>" * 1000,
                "sets_total": 10 ** 100,
                "updated_at": 100 - index,
            }
            for index in range(10)
        }
    }
    outputs = []
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: ledger)
    monkeypatch.setattr(bot.bot, "edit_message_text", lambda text, *args, **kwargs: outputs.append(str(text)))
    monkeypatch.setattr(bot.bot, "answer_callback_query", lambda *_args, **_kwargs: None)
    callback = SimpleNamespace(
        id="callback",
        data="fpdash_orders",
        from_user=SimpleNamespace(id=42),
        message=SimpleNamespace(
            chat=SimpleNamespace(id=42, type="private"),
            message_id=1,
        ),
    )

    bot.funpay_dashboard_callback(callback)

    assert len(outputs) == 1
    assert len(outputs[0]) <= 3500
    assert "&lt;" in outputs[0]
    assert "&amp;" in outputs[0]
    assert "10000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000" not in outputs[0]


def test_fporders_command_escapes_and_bounds_untrusted_fields_and_callback_data(monkeypatch):
    sent = []
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default,
    )
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: {
        "orders": {
            str(index): {
                "key": "🔥" * 20 if index == 0 else f"order-{index}",
                "funpay_order_number": "<b>&" * 1000,
                "sets_total": 10 ** 100,
                "status": "<script>" * 1000,
                "input_kind": "<b>" * 1000,
                "updated_at": 100 - index,
            }
            for index in range(10)
        }
    })
    monkeypatch.setattr(bot.bot, "send_message", lambda *args, **kwargs: sent.append((args, kwargs)))

    bot.funpay_orders_cmd(_message("/fporders"))

    assert len(sent) == 1
    text = sent[0][0][1]
    assert len(text) <= 3500
    assert sent[0][1]["parse_mode"] == "HTML"
    assert "&lt;b&gt;&amp;" in text
    assert "<script>" not in text
    assert "10000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000" not in text
    buttons = sent[0][1]["reply_markup"].keyboard
    callbacks = [button.callback_data for row in buttons for button in row]
    assert all(len(value.encode("utf-8")) <= 64 for value in callbacks)
    assert not any(value == "fporder:" + ("🔥" * 20) for value in callbacks)


def test_funpay_order_views_redact_registered_secrets_and_suppress_sensitive_callbacks(monkeypatch):
    from log_redaction import register_secret

    _prepare(monkeypatch)
    secret = "Synthetic-FunPay-Order-Private-Value"
    key = f"fp-order-{secret}"
    ledger = {
        "orders": {
            key: {
                "key": key,
                "funpay_order_number": secret,
                "status": secret,
                "input_kind": secret,
                "sets_total": 1,
                "updated_at": 1,
            }
        }
    }
    register_secret("test_funpay_order_view_secret", secret)
    sent = []
    edited = []
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: ledger)
    monkeypatch.setattr(bot.bot, "send_message", lambda *args, **kwargs: sent.append((args, kwargs)))
    monkeypatch.setattr(bot.bot, "edit_message_text", lambda text, *args, **kwargs: edited.append(str(text)))
    monkeypatch.setattr(bot.bot, "answer_callback_query", lambda *_args, **_kwargs: None)
    callback = SimpleNamespace(
        id="callback",
        data="fpdash_orders",
        from_user=SimpleNamespace(id=42),
        message=SimpleNamespace(
            chat=SimpleNamespace(id=42, type="private"),
            message_id=1,
        ),
    )
    try:
        bot.funpay_orders_cmd(_message("/fporders"))
        bot.funpay_dashboard_callback(callback)
    finally:
        register_secret("test_funpay_order_view_secret", "")

    outputs = [sent[0][0][1], *edited]
    assert all(secret not in text and secret.upper() not in text for text in outputs)
    buttons = sent[0][1]["reply_markup"].keyboard
    callbacks = [button.callback_data for row in buttons for button in row]
    assert not any(secret in value or secret.upper() in value for value in callbacks)


def test_funpay_order_list_and_card_commands_are_private_owner_only(monkeypatch):
    outputs = _prepare(monkeypatch)
    ledger_reads = []
    monkeypatch.setattr(bot, "load_funpay_orders", lambda: ledger_reads.append(True) or {"orders": {}})
    for command, handler in (
        ("/fporders", bot.funpay_orders_cmd),
        ("/fporder order-1", bot.funpay_order_card_cmd),
    ):
        message = _message(command, admin_id=99)
        message.from_user.id = 99
        handler(message)

    assert outputs == []
    assert ledger_reads == []


def test_funpay_order_card_buttons_respect_telegram_callback_byte_limit():
    for key in ("order-1", "🔥" * 30, "🔥" * 100):
        markup = bot._funpay_order_card_markup(key)
        callbacks = [
            button.callback_data
            for row in markup.keyboard
            for button in row
        ] if markup else []
        assert all(len(value.encode("utf-8")) <= 64 for value in callbacks)
        if key == "order-1":
            assert len(callbacks) == 2
        if key == "🔥" * 100:
            assert markup is None


def test_funpay_reply_button_omitted_if_chat_id_exceeds_callback_byte_limit():
    valid_markup = bot._funpay_reply_markup("1" * 56)
    invalid_markup = bot._funpay_reply_markup("1" * 57)

    assert valid_markup is not None
    valid_callbacks = [button.callback_data for row in valid_markup.keyboard for button in row]
    assert valid_callbacks == ["fpreply_" + ("1" * 56)]
    assert all(len(value.encode("utf-8")) <= 64 for value in valid_callbacks)
    assert invalid_markup is None


def test_bounded_telegram_lines_caps_long_diagnostics_without_echoing_tail():
    import ast

    marker = "… диагностика сокращена"
    text = bot._bound_telegram_lines(
        ["Заголовок", "<sensitive-like-ledger-field>" * 1000, "tail"],
        limit=3500,
        marker=marker,
    )

    assert len(text) <= 3500
    assert text.startswith("Заголовок\n")
    assert marker in text
    assert "tail" not in text

    near_limit = bot._bound_telegram_lines(
        ["header", "a" * 3000, "b" * 1000], limit=3500, marker=marker
    )
    assert len(near_limit) <= 3500
    assert marker in near_limit

    tree = ast.parse((Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8"))
    diagnostic = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "funpay_chat_diagnostic_cmd"
    )
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_bound_telegram_lines"
        for node in ast.walk(diagnostic)
    )


def test_refresh_cache_summary_escapes_and_bounds_game_names(monkeypatch):
    from log_redaction import register_secret

    sent = []
    secret = "Synthetic-Refresh-Game-Secret"
    register_secret("test_refresh_game_name_secret", secret)
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default,
    )
    monkeypatch.setattr(bot, "update_inventory_cache", lambda: ({"total_cards": 500}, None))
    monkeypatch.setattr(
        bot,
        "count_available_sets",
        lambda _cache: (100, [(secret, 5, 1)] + [("<game>&" * 1000, 5, 1) for _ in range(99)]),
    )
    monkeypatch.setattr(bot.bot, "send_message", lambda *args, **kwargs: sent.append((args, kwargs)))

    try:
        bot.handle_refresh_cache(_message("🔄 Обновить кэш склада"))
    finally:
        register_secret("test_refresh_game_name_secret", "")

    summary = sent[-1][0][1]
    assert len(summary) <= 3500
    assert sent[-1][1]["parse_mode"] == "HTML"
    assert "&lt;game&gt;&amp;" in summary
    assert "<game>" not in summary
    assert secret not in summary
    assert "[REDACTED]" in summary
    assert "Список игр сокращён" in summary


def test_refresh_cache_error_redacts_and_bounds_operator_message(monkeypatch):
    from log_redaction import register_secret

    outputs = _prepare(monkeypatch)
    secret = "Synthetic-Refresh-Error-Secret"
    register_secret("test_refresh_error_secret", secret)
    monkeypatch.setattr(bot, "update_inventory_cache", lambda: (None, secret + "x" * 2000))
    try:
        bot.handle_refresh_cache(_message("🔄 Обновить кэш склада"))
    finally:
        register_secret("test_refresh_error_secret", "")

    assert outputs
    assert secret not in outputs[-1]
    assert "[REDACTED]" in outputs[-1]
    assert len(outputs[-1]) <= 1003
