"""Focused read-only Telegram tests for the external supplier catalog command."""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parent / ".runtime-test"))

import bot  # noqa: E402
from product_catalog import save_catalog as write_product_catalog  # noqa: E402
from product_model import Product  # noqa: E402
from supplier_model import СостояниеКаталога, ТоварПоставщика  # noqa: E402


def _message(admin_id=42):
    return SimpleNamespace(
        chat=SimpleNamespace(id=admin_id, type="private"),
        from_user=SimpleNamespace(id=admin_id),
        text="/supplier_catalog",
        message_id=1,
    )


def _prepare(monkeypatch, *, health_path=None):
    outputs = []
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default,
    )
    monkeypatch.setattr(bot.bot, "send_message", lambda chat_id, text, *args, **kwargs: outputs.append(str(text)))
    if health_path is None:
        monkeypatch.setattr(bot, "_persist_supplier_health_observation", lambda *_args: None)
    else:
        monkeypatch.setattr(bot, "SUPPLIER_HEALTH_FILE", str(health_path))
    return outputs


def test_supplier_catalog_unconfigured_is_explicit_and_network_free(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "настройки_из_окружения", lambda: None)
    bot.supplier_catalog_cmd(_message())
    assert outputs and "не настроен" in outputs[-1]


def test_supplier_catalog_can_explicitly_select_registry_entry(monkeypatch, tmp_path):
    outputs = _prepare(monkeypatch, health_path=tmp_path / "supplier_health.json")
    providers = (
        SimpleNamespace(имя="first", url_каталога="https://first.example.test/catalog"),
        SimpleNamespace(имя="second", url_каталога="https://second.example.test/catalog"),
    )
    selected = []
    health_dir = tmp_path / "supplier_health"
    monkeypatch.setattr(bot, "SUPPLIER_HEALTH_DIR", str(health_dir))
    monkeypatch.setattr(bot, "список_настроек_из_окружения", lambda: providers)
    monkeypatch.setattr(
        bot,
        "HTTPПоставщикТолькоЧтение",
        lambda settings: selected.append(settings) or SimpleNamespace(
            каталог_результат=lambda: SimpleNamespace(
                состояние=СостояниеКаталога.УСПЕХ,
                товары=(ТоварПоставщика("second", "p2", "Card", "10", "RUB", 1),),
                ошибка="",
            )
        ),
    )

    message = _message()
    message.text = "/supplier_catalog 2"
    bot.supplier_catalog_cmd(message)

    assert selected == [providers[1]]
    assert outputs and "Card" in outputs[-1]
    observations = list(health_dir.glob("*.json"))
    assert len(observations) == 1
    stored = observations[0].read_text(encoding="utf-8")
    assert "second" not in stored
    assert "https://second.example.test" not in stored


def test_supplier_catalog_rejects_bad_registry_index_without_network(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(
        bot,
        "список_настроек_из_окружения",
        lambda: (SimpleNamespace(имя="first", url_каталога="https://first.example.test/catalog"),),
    )
    monkeypatch.setattr(
        bot,
        "HTTPПоставщикТолькоЧтение",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("invalid index must not request")),
    )

    message = _message()
    message.text = "/supplier_catalog 2"
    bot.supplier_catalog_cmd(message)

    assert outputs and "нет в списке" in outputs[-1]


def test_supplier_catalog_reports_supplier_error_without_import(monkeypatch):
    outputs = _prepare(monkeypatch)
    settings = SimpleNamespace(имя="api")
    monkeypatch.setattr(bot, "настройки_из_окружения", lambda: settings)
    monkeypatch.setattr(
        bot,
        "HTTPПоставщикТолькоЧтение",
        lambda received: SimpleNamespace(
            каталог_результат=lambda: SimpleNamespace(состояние=СостояниеКаталога.ОШИБКА, товары=(), ошибка="RuntimeError")
        ),
    )
    bot.supplier_catalog_cmd(_message())
    assert outputs and "недоступен" in outputs[-1]
    assert "закупки и импорт не выполнялись" in outputs[-1]


def test_supplier_catalog_records_only_safe_latest_health_result(monkeypatch, tmp_path):
    outputs = _prepare(monkeypatch, health_path=tmp_path / "supplier_health.json")
    health_path = tmp_path / "supplier_health.json"
    settings = SimpleNamespace(
        имя="api",
        url_каталога="https://supplier.example.test/catalog?token=PRIVATE_SUPPLIER_TOKEN",
        токен="PRIVATE_SUPPLIER_TOKEN",
    )
    item = ТоварПоставщика("api", "p1", "Card", "10", "RUB", 2)
    monkeypatch.setattr(bot, "настройки_из_окружения", lambda: settings)
    monkeypatch.setattr(
        bot,
        "HTTPПоставщикТолькоЧтение",
        lambda _settings: SimpleNamespace(
            каталог_результат=lambda: SimpleNamespace(
                состояние=СостояниеКаталога.УСПЕХ,
                товары=(item,),
                ошибка="",
            )
        ),
    )

    bot.supplier_catalog_cmd(_message())

    assert health_path.exists(), "supplier catalog observation must be persisted"
    state = json.loads(health_path.read_text(encoding="utf-8"))
    assert set(state) == {"version", "checked_at", "success", "duration_ms", "provider_fingerprint"}
    assert state["version"] == 2
    assert len(state["provider_fingerprint"]) == 64
    assert state["success"] is True
    assert isinstance(state["checked_at"], int)
    assert isinstance(state["duration_ms"], int)
    assert "PRIVATE_SUPPLIER_TOKEN" not in health_path.read_text(encoding="utf-8")
    assert outputs and "Card" in outputs[-1]


def test_supplier_catalog_records_failure_without_exception_details(monkeypatch, tmp_path):
    outputs = _prepare(monkeypatch, health_path=tmp_path / "supplier_health.json")
    health_path = tmp_path / "supplier_health.json"
    monkeypatch.setattr(bot, "настройки_из_окружения", lambda: SimpleNamespace(
        имя="api", url_каталога="https://supplier.example.test/catalog",
    ))
    monkeypatch.setattr(
        bot,
        "HTTPПоставщикТолькоЧтение",
        lambda _settings: SimpleNamespace(
            каталог_результат=lambda: SimpleNamespace(
                состояние=СостояниеКаталога.ОШИБКА,
                товары=(),
                ошибка="RuntimeError with PRIVATE_PROVIDER_TOKEN",
            )
        ),
    )

    bot.supplier_catalog_cmd(_message())

    state_text = health_path.read_text(encoding="utf-8")
    assert json.loads(state_text)["success"] is False
    assert "PRIVATE_PROVIDER_TOKEN" not in state_text
    assert outputs and "недоступен" in outputs[-1]


def test_supplier_catalog_renders_success_without_mutating_catalog_or_stock(monkeypatch, tmp_path):
    outputs = _prepare(monkeypatch)
    settings = SimpleNamespace(имя="api")
    item = ТоварПоставщика("api", "p1", "Card", "10", "rub", 2)
    catalog_path = tmp_path / "products.json"
    write_product_catalog(catalog_path, [Product(
        product_id="existing", category="digital", name="Existing",
        source="local", source_product_id="existing-source",
        purchase_price="1", sale_price="2", currency="RUB", quantity=3,
        delivery_method="manual", risk_level="low",
    )])
    state_paths = {
        "PRODUCTS_FILE": catalog_path,
        "CACHE_FILE": tmp_path / "inventory_cache.json",
        "STOCK_THRESHOLDS_FILE": tmp_path / "stock_thresholds.json",
        "STOCK_ALERT_STATE_FILE": tmp_path / "stock_alert_state.json",
        "CATALOG_AUDIT_FILE": tmp_path / "catalog_audit.jsonl",
    }
    for name, path in state_paths.items():
        if name != "PRODUCTS_FILE":
            path.write_bytes(f"sentinel:{name}".encode())
        monkeypatch.setattr(bot, name, str(path))
    before = {name: path.read_bytes() for name, path in state_paths.items()}
    monkeypatch.setattr(bot, "настройки_из_окружения", lambda: settings)
    monkeypatch.setattr(
        bot,
        "HTTPПоставщикТолькоЧтение",
        lambda received: SimpleNamespace(
            каталог_результат=lambda: SimpleNamespace(состояние=СостояниеКаталога.УСПЕХ, товары=(item,), ошибка="")
        ),
    )
    monkeypatch.setattr(
        bot,
        "save_catalog",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("supplier catalog must not import")
        ),
    )
    monkeypatch.setattr(
        bot, "save_json",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("catalog view must not save state")),
    )
    monkeypatch.setattr(
        bot, "save_stock_threshold_config",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("catalog view must not change stock settings")),
    )
    monkeypatch.setattr(
        bot, "append_catalog_event",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("catalog view must not write audit")),
    )
    bot.supplier_catalog_cmd(_message())
    assert outputs and "Card" in outputs[-1] and "p1" in outputs[-1]
    assert "Данные не импортированы" in outputs[-1]
    assert {name: path.read_bytes() for name, path in state_paths.items()} == before


def test_supplier_catalog_is_admin_only(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "настройки_из_окружения", lambda: (_ for _ in ()).throw(AssertionError("must not be called")))
    bot.supplier_catalog_cmd(_message(admin_id=99))
    assert outputs == []


def test_supplier_import_preview_is_read_only_and_requires_explicit_mapping(monkeypatch, tmp_path):
    outputs = _prepare(monkeypatch)
    item = ТоварПоставщика("api", "ext-1", "Card set", "5", "RUB", 9)
    settings = SimpleNamespace(имя="api")
    catalog_path = tmp_path / "products.json"
    write_product_catalog(catalog_path, [Product(
        product_id="existing", category="digital", name="Existing",
        source="local", source_product_id="existing-source",
        purchase_price="1", sale_price="2", currency="RUB", quantity=3,
        delivery_method="manual", risk_level="low",
    )])
    state_paths = {
        "PRODUCTS_FILE": catalog_path,
        "CACHE_FILE": tmp_path / "inventory_cache.json",
        "STOCK_THRESHOLDS_FILE": tmp_path / "stock_thresholds.json",
        "STOCK_ALERT_STATE_FILE": tmp_path / "stock_alert_state.json",
        "CATALOG_AUDIT_FILE": tmp_path / "catalog_audit.jsonl",
    }
    for name, path in state_paths.items():
        if name != "PRODUCTS_FILE":
            path.write_bytes(f"sentinel:{name}".encode())
        monkeypatch.setattr(bot, name, str(path))
    before = {name: path.read_bytes() for name, path in state_paths.items()}
    monkeypatch.setattr(bot, "настройки_из_окружения", lambda: settings)
    monkeypatch.setattr(
        bot,
        "HTTPПоставщикТолькоЧтение",
        lambda _settings: SimpleNamespace(
            каталог_результат=lambda: SimpleNamespace(
                состояние=СостояниеКаталога.УСПЕХ,
                товары=(item,),
                ошибка="",
            )
        ),
    )
    monkeypatch.setattr(
        bot,
        "save_catalog",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("preview must not save")),
    )
    monkeypatch.setattr(
        bot, "save_json",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("preview must not save state")),
    )
    monkeypatch.setattr(
        bot, "save_stock_threshold_config",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("preview must not change stock settings")),
    )
    monkeypatch.setattr(
        bot, "append_catalog_event",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("preview must not write audit")),
    )
    message = _message()
    message.text = "/supplier_import_preview ext-1|local-1|digital|12|RUB|manual|low"

    bot.supplier_import_preview_cmd(message)

    assert outputs and "закупочная цена: 5 rub" in outputs[-1].lower()
    assert "цена продажи: 12 rub" in outputs[-1].lower()
    assert "Доступно у поставщика: 9; локальный остаток: 0" in outputs[-1]
    assert "каталог, склад, цены и лоты не изменены" in outputs[-1]
    assert {name: path.read_bytes() for name, path in state_paths.items()} == before


def test_supplier_import_preview_rejects_existing_local_id_before_supplier_request(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: (SimpleNamespace(product_id="local-1"),))
    monkeypatch.setattr(bot, "настройки_из_окружения", lambda: (_ for _ in ()).throw(AssertionError("must not call supplier")))
    message = _message()
    message.text = "/supplier_import_preview ext-1|local-1|digital|12|USD|manual|low"

    bot.supplier_import_preview_cmd(message)

    assert outputs and "не построен" in outputs[-1]


def test_supplier_import_preview_rejects_currency_mismatch(monkeypatch):
    outputs = _prepare(monkeypatch)
    item = ТоварПоставщика("api", "ext-1", "Card set", "5", "RUB", 9)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: ())
    monkeypatch.setattr(bot, "настройки_из_окружения", lambda: SimpleNamespace(имя="api"))
    monkeypatch.setattr(
        bot,
        "HTTPПоставщикТолькоЧтение",
        lambda _settings: SimpleNamespace(
            каталог_результат=lambda: SimpleNamespace(
                состояние=СостояниеКаталога.УСПЕХ, товары=(item,), ошибка=""
            )
        ),
    )
    message = _message()
    message.text = "/supplier_import_preview ext-1|local-1|digital|12|USD|manual|low"

    bot.supplier_import_preview_cmd(message)

    assert outputs and "не построен" in outputs[-1]


def test_supplier_import_preview_is_private_admin_only(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(
        bot,
        "настройки_из_окружения",
        lambda: (_ for _ in ()).throw(AssertionError("supplier settings must not be read")),
    )
    message = _message(admin_id=99)
    message.text = "/supplier_import_preview ext-1|local-1|digital|12|RUB|manual|low"

    bot.supplier_import_preview_cmd(message)

    assert outputs == []


def test_supplier_import_preview_rejects_incomplete_mapping_before_network(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(
        bot,
        "настройки_из_окружения",
        lambda: (_ for _ in ()).throw(AssertionError("supplier settings must not be read")),
    )
    message = _message()
    message.text = "/supplier_import_preview ext-1|local-1"

    bot.supplier_import_preview_cmd(message)

    assert outputs and "Использование:" in outputs[-1]


def test_supplier_import_preview_hides_unexpected_supplier_exception(monkeypatch):
    outputs = _prepare(monkeypatch)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: ())
    monkeypatch.setattr(bot, "настройки_из_окружения", lambda: SimpleNamespace(имя="api"))

    class BrokenSupplier:
        def __init__(self, _settings):
            pass

        def каталог_результат(self):
            raise RuntimeError("synthetic secret=PRIVATE_SUPPLIER_TOKEN")

    monkeypatch.setattr(bot, "HTTPПоставщикТолькоЧтение", BrokenSupplier)
    monkeypatch.setattr(bot, "save_catalog", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("preview wrote catalog")))
    message = _message()
    message.text = "/supplier_import_preview ext-1|local-1|digital|12|RUB|manual|low"

    bot.supplier_import_preview_cmd(message)

    assert len(outputs) == 1
    assert "Предпросмотр не построен" in outputs[0]
    assert "PRIVATE_SUPPLIER_TOKEN" not in outputs[0]


def test_supplier_import_preview_rejects_duplicate_external_id_matches(monkeypatch):
    outputs = _prepare(monkeypatch)
    matches = (
        ТоварПоставщика("api", "ext-1", "Card one", "5", "RUB", 9),
        ТоварПоставщика("api", "ext-1", "Card two", "6", "RUB", 4),
    )
    monkeypatch.setattr(bot, "load_catalog", lambda _path: ())
    monkeypatch.setattr(bot, "настройки_из_окружения", lambda: SimpleNamespace(имя="api"))
    monkeypatch.setattr(
        bot,
        "HTTPПоставщикТолькоЧтение",
        lambda _settings: SimpleNamespace(
            каталог_результат=lambda: SimpleNamespace(
                состояние=СостояниеКаталога.УСПЕХ, товары=matches, ошибка=""
            )
        ),
    )
    message = _message()
    message.text = "/supplier_import_preview ext-1|local-1|digital|12|RUB|manual|low"

    bot.supplier_import_preview_cmd(message)

    assert len(outputs) == 1
    assert "Предпросмотр не построен" in outputs[0]
    assert "Card one" not in outputs[0]
    assert "Card two" not in outputs[0]
