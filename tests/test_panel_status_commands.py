from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parent / ".runtime-test"))

import bot  # noqa: E402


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
    return outputs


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
    bot.plugins_cmd(_message("/plugins"))
    assert outputs and "только манифесты" in outputs[-1]


def test_watchdog_status_command_fails_closed(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "build_watchdog_status", lambda *args: (_ for _ in ()).throw(ValueError("bad")))
    bot.watchdog_status_cmd(_message("/watchdog_status"))
    assert outputs and "заблокирован" in outputs[-1]


def test_ai_command_renders_read_only_recommendations(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else {})
    monkeypatch.setattr(bot, "_steam_session_cookie_is_valid", lambda cookie: False)
    monkeypatch.setattr(bot, "проанализировать", lambda snapshot: SimpleNamespace(рекомендации=(SimpleNamespace(текст="Проверить состояние"),)))
    bot.ai_consultant_cmd(_message("/ai"))
    assert outputs and "Проверить состояние" in outputs[-1]
    assert "не выполнялись" in outputs[-1]


def test_status_command_renders_read_only_diagnostics(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else {})
    monkeypatch.setattr(bot, "_steam_session_cookie_is_valid", lambda cookie: False)
    monkeypatch.setattr(bot, "get_installed_revision", lambda: "abc1234567890")
    bot.status_cmd(_message("/status"))
    assert outputs and "Диагностика магазина" in outputs[-1]
    assert "Read-only" in outputs[-1]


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


def test_stock_status_uses_html_for_steam_cache_summary(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else {"total_cards": 3})
    monkeypatch.setattr(bot, "load_catalog", lambda path: ())
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda path: {"products": {}})
    monkeypatch.setattr(bot, "count_available_sets", lambda cache: (1, (("Game <One>", 3, 1),)))
    bot.stock_status_cmd(_message("/stock_status"))
    assert outputs
    assert "Game &lt;One&gt;" in outputs[-1]
    assert "<b>Сводка склада и пулов кодов</b>" in outputs[-1]
    assert "**" not in outputs[-1]


def test_stock_status_fails_closed_on_corrupt_steam_cache(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_json", lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else {"games": []})
    monkeypatch.setattr(bot, "load_catalog", lambda path: ())
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda path: {"products": {}})
    bot.stock_status_cmd(_message("/stock_status"))
    assert outputs
    assert "Кэш Steam заблокирован" in outputs[-1]
    assert "Изменения склада" in outputs[-1]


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
