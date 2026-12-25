"""Безопасное локальное хранение содержимого поставок без внешних запросов."""
import base64
import getpass
import json
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import Заказ, СостояниеЗаказа
from services import supplier_delivery_vault as модуль_хранилища
from services.supplier_delivery_vault import (
    ЗашифрованноеХранилищеВыдачи,
    ОшибкаХранилищаВыдачи,
)
from supplier_purchase import ОтветЗакупки, СостояниеЗакупки


КЛЮЧ = b"K" * 32
СЕКРЕТЫ = ("FAKE-CODE-ALPHA-SECRET", "FAKE-CODE-BETA-SECRET")
СЫРОЙ_ОТВЕТ = '{"codes":["FAKE-CODE-ALPHA-SECRET","FAKE-CODE-BETA-SECRET"]}'
ПЕРЕМЕННАЯ_KEYRING = "STEAM_CART_SUPPLIER_VAULT_KEYRING"


def _конфигурация_keyring(current="vault-v2", keys=None):
    keys = keys or {
        "vault-v1": base64.b64encode(bytes(range(32))).decode("ascii"),
        "vault-v2": base64.b64encode(bytes(range(32, 64))).decode("ascii"),
    }
    return json.dumps({"current_key_id": current, "keys": keys})


def test_keyring_loads_current_and_previous_keys_without_exposing_values():
    конфигурация = _конфигурация_keyring()
    результат = модуль_хранилища.настройка_keyring_из_окружения(
        {ПЕРЕМЕННАЯ_KEYRING: конфигурация},
    )

    assert результат.текущий_ключ_id == "vault-v2"
    assert результат.ключи == {
        "vault-v1": bytes(range(32)),
        "vault-v2": bytes(range(32, 64)),
    }
    assert конфигурация not in repr(результат)
    assert all(
        base64.b64encode(key).decode("ascii") not in repr(результат)
        and repr(key) not in repr(результат)
        for key in результат.ключи.values()
    )
    with pytest.raises(TypeError):
        результат.ключи["vault-v3"] = b"N" * 32


def test_keyring_snapshot_copies_mutable_input_before_exposing_mapping():
    исходное = {"vault-v1": b"A" * 32}
    кольцо = модуль_хранилища.ВнешнееКольцоКлючей(исходное, "vault-v1")

    исходное["vault-v1"] = b"B" * 32
    assert кольцо.ключи["vault-v1"] == b"A" * 32
    with pytest.raises(TypeError):
        кольцо.ключи["vault-v2"] = b"C" * 32


def test_keyring_reads_process_environment_only_when_explicitly_called(monkeypatch):
    monkeypatch.setenv(ПЕРЕМЕННАЯ_KEYRING, _конфигурация_keyring())

    результат = модуль_хранилища.настройка_keyring_из_окружения()

    assert результат.текущий_ключ_id == "vault-v2"
    assert результат.ключи["vault-v2"] == bytes(range(32, 64))


def test_keyring_size_limit_accepts_exact_limit_and_rejects_next_character():
    configuration = _конфигурация_keyring()
    at_limit = configuration + " " * (65_536 - len(configuration))
    over_limit = configuration + " " * (65_537 - len(configuration))
    assert len(at_limit) == 65_536
    assert len(over_limit) == 65_537

    результат = модуль_хранилища.настройка_keyring_из_окружения(
        {ПЕРЕМЕННАЯ_KEYRING: at_limit},
    )
    assert результат.текущий_ключ_id == "vault-v2"
    with pytest.raises(ValueError):
        модуль_хранилища.настройка_keyring_из_окружения(
            {ПЕРЕМЕННАЯ_KEYRING: over_limit},
        )


def test_keyring_rejects_missing_active_malformed_and_oversized_config_safely():
    malformed_values = (
        {},
        {ПЕРЕМЕННАЯ_KEYRING: _конфигурация_keyring(current="missing-v3")},
        {ПЕРЕМЕННАЯ_KEYRING: _конфигурация_keyring(
            keys={"vault-v2": "PRIVATE-BASE64-SENTINEL"},
        )},
        {ПЕРЕМЕННАЯ_KEYRING: _конфигурация_keyring(
            keys={"vault-v2": base64.b64encode(b"short").decode("ascii")},
        )},
    )

    for environment in malformed_values:
        with pytest.raises(ValueError) as error:
            модуль_хранилища.настройка_keyring_из_окружения(environment)
        assert "PRIVATE-BASE64-SENTINEL" not in str(error.value)
        assert "PRIVATE-BASE64-SENTINEL" not in repr(error.value)


def test_keyring_rejects_duplicate_fields_and_invalid_key_ids():
    key_v1 = base64.b64encode(bytes(range(32))).decode("ascii")
    key_v2 = base64.b64encode(bytes(range(32, 64))).decode("ascii")
    configurations = (
        '{"current_key_id":"vault-v1","current_key_id":"vault-v2",'
        f'"keys":{{"vault-v1":"{key_v1}","vault-v2":"{key_v2}"}}}}',
        _конфигурация_keyring(
            current="vault/v2",
            keys={"vault/v2": base64.b64encode(bytes(32)).decode("ascii")},
        ),
    )

    for configuration in configurations:
        with pytest.raises(ValueError):
            модуль_хранилища.настройка_keyring_из_окружения(
                {ПЕРЕМЕННАЯ_KEYRING: configuration},
            )


def test_windows_credential_manager_keyring_loads_each_version_from_explicit_backend(monkeypatch):
    keys = {
        "vault-v1": base64.b64encode(bytes(range(32))).decode("ascii"),
        "vault-v2": base64.b64encode(bytes(range(32, 64))).decode("ascii"),
    }

    class Backend:
        priority = 5

        def __init__(self):
            self.calls = []

        def get_credential(self, service, username):
            self.calls.append((service, username))
            return SimpleNamespace(username=username, password=keys[username])

    backend = Backend()
    monkeypatch.setattr(
        модуль_хранилища, "_создать_windows_credential_backend", lambda: backend,
        raising=False,
    )
    environment = {
        "STEAM_CART_SUPPLIER_VAULT_CURRENT_KEY_ID": "vault-v2",
        "STEAM_CART_SUPPLIER_VAULT_KEY_IDS": json.dumps(["vault-v1", "vault-v2"]),
    }

    result = модуль_хранилища.настройка_keyring_из_windows_credential_manager(environment)

    assert result.текущий_ключ_id == "vault-v2"
    assert result.ключи == {"vault-v1": bytes(range(32)), "vault-v2": bytes(range(32, 64))}
    assert len(backend.calls) == 2
    assert backend.calls[0][0] != backend.calls[1][0]
    assert all(username == key_id for (_, username), key_id in zip(backend.calls, keys))
    assert all(value not in repr(result) for value in keys.values())


def test_windows_credential_manager_keyring_fails_closed_without_every_version(monkeypatch):
    secret = base64.b64encode(b"S" * 32).decode("ascii")

    class Backend:
        priority = 5

        def get_credential(self, service, username):
            if username == "vault-v2":
                return SimpleNamespace(username=username, password=secret)
            return None

    monkeypatch.setattr(
        модуль_хранилища, "_создать_windows_credential_backend", lambda: Backend(),
        raising=False,
    )
    environment = {
        "STEAM_CART_SUPPLIER_VAULT_CURRENT_KEY_ID": "vault-v2",
        "STEAM_CART_SUPPLIER_VAULT_KEY_IDS": json.dumps(["vault-v1", "vault-v2"]),
    }

    with pytest.raises(модуль_хранилища.ОшибкаКонфигурацииКлючей) as error:
        модуль_хранилища.настройка_keyring_из_windows_credential_manager(environment)

    assert secret not in str(error.value)
    assert secret not in repr(error.value)


@pytest.mark.parametrize("environment", [
    {"STEAM_CART_SUPPLIER_VAULT_KEY_IDS": '["vault-v1"]'},
    {
        "STEAM_CART_SUPPLIER_VAULT_CURRENT_KEY_ID": "vault-v1",
        "STEAM_CART_SUPPLIER_VAULT_KEY_IDS": "not-json",
    },
    {
        "STEAM_CART_SUPPLIER_VAULT_CURRENT_KEY_ID": "vault-v1",
        "STEAM_CART_SUPPLIER_VAULT_KEY_IDS": '["vault-v1","vault-v1"]',
    },
    {
        "STEAM_CART_SUPPLIER_VAULT_CURRENT_KEY_ID": "vault-v2",
        "STEAM_CART_SUPPLIER_VAULT_KEY_IDS": '["vault-v1"]',
    },
    {
        "STEAM_CART_SUPPLIER_VAULT_CURRENT_KEY_ID": "vault-v1",
        "STEAM_CART_SUPPLIER_VAULT_KEY_IDS": json.dumps([f"v{i}" for i in range(257)]),
    },
])
def test_windows_credential_manager_keyring_rejects_bad_metadata_before_backend(monkeypatch, environment):
    calls = []
    monkeypatch.setattr(
        модуль_хранилища, "_создать_windows_credential_backend",
        lambda: calls.append(True), raising=False,
    )

    with pytest.raises(модуль_хранилища.ОшибкаКонфигурацииКлючей):
        модуль_хранилища.настройка_keyring_из_windows_credential_manager(environment)
    assert not calls


def test_windows_credential_manager_backend_is_unavailable_outside_windows(monkeypatch):
    monkeypatch.setattr(модуль_хранилища.sys, "platform", "linux")

    with pytest.raises(модуль_хранилища.ОшибкаКонфигурацииКлючей, match="только в Windows"):
        модуль_хранилища._создать_windows_credential_backend()


def test_windows_keyring_provisioner_adds_a_new_version_and_verifies_it(monkeypatch):
    secret = base64.b64encode(b"P" * 32).decode("ascii")

    class Backend:
        def __init__(self):
            self.persist = None
            self.values = {}

        def get_credential(self, service, username):
            value = self.values.get(service)
            return SimpleNamespace(username=username, password=value) if value is not None else None

        def set_password(self, service, username, password):
            self.values[service] = password

    backend = Backend()
    monkeypatch.setattr(модуль_хранилища, "_создать_windows_credential_backend", lambda: backend)

    модуль_хранилища.добавить_новый_windows_ключ("vault-v3", secret)

    service = модуль_хранилища.windows_credential_service_for_key("vault-v3")
    assert backend.persist == "local machine"
    assert backend.values[service] == secret


def test_windows_keyring_provisioner_refuses_overwrite_and_invalid_material(monkeypatch):
    existing_secret = base64.b64encode(b"E" * 32).decode("ascii")

    class Backend:
        def __init__(self):
            self.set_calls = []

        def get_credential(self, service, username):
            return SimpleNamespace(username=username, password=existing_secret)

        def set_password(self, *args):
            self.set_calls.append(args)

    backend = Backend()
    monkeypatch.setattr(модуль_хранилища, "_создать_windows_credential_backend", lambda: backend)

    with pytest.raises(модуль_хранилища.ОшибкаКонфигурацииКлючей, match="перезапись запрещена"):
        модуль_хранилища.добавить_новый_windows_ключ("vault-v2", existing_secret)
    with pytest.raises(модуль_хранилища.ОшибкаКонфигурацииКлючей):
        модуль_хранилища.добавить_новый_windows_ключ("vault-v3", "NOT-A-KEY")

    assert not backend.set_calls
    assert existing_secret not in repr(backend.set_calls)


def test_windows_keyring_prompt_adds_only_a_valid_hidden_key(monkeypatch):
    secret = base64.b64encode(b"H" * 32).decode("ascii")
    received = []
    monkeypatch.setattr(getpass, "getpass", lambda *_: secret)
    monkeypatch.setattr(
        модуль_хранилища, "добавить_новый_windows_ключ",
        lambda key_id, value: received.append((key_id, value)),
    )

    модуль_хранилища.запросить_и_добавить_windows_ключ("vault-v4")

    assert received == [("vault-v4", secret)]


def test_windows_keyring_prompt_rejects_invalid_input_without_storage(monkeypatch):
    stored = []
    monkeypatch.setattr(getpass, "getpass", lambda *_: "invalid")
    monkeypatch.setattr(
        модуль_хранилища, "добавить_новый_windows_ключ",
        lambda *args: stored.append(args),
    )

    with pytest.raises(модуль_хранилища.ОшибкаКонфигурацииКлючей):
        модуль_хранилища.запросить_и_добавить_windows_ключ("vault-v4")
    assert not stored


def test_windows_keyring_prompt_fails_if_hidden_terminal_input_is_unavailable(monkeypatch):
    stored = []

    def no_hidden_input(*_):
        raise getpass.GetPassWarning("terminal cannot disable echo")

    monkeypatch.setattr(getpass, "getpass", no_hidden_input)
    monkeypatch.setattr(
        модуль_хранилища, "добавить_новый_windows_ключ",
        lambda *args: stored.append(args),
    )

    with pytest.raises(модуль_хранилища.ОшибкаКонфигурацииКлючей, match="скрытый ввод"):
        модуль_хранилища.запросить_и_добавить_windows_ключ("vault-v4")
    assert not stored




class JSONСписокДекодер:
    """Тестовый decoder с явной схемой: JSON object.codes — список строк."""

    поставщик_id = "LittleFox"
    товар_поставщика_id = 42
    схема_id = "fake-json-codes-v1"

    def декодировать(self, данные: object, количество: int) -> tuple[str, ...]:
        значение = json.loads(данные) if isinstance(данные, str) else данные
        if not isinstance(значение, dict) or not isinstance(значение.get("codes"), list):
            raise ValueError("Неподдерживаемая тестовая схема выдачи")
        коды = значение["codes"]
        if len(коды) != количество or any(not isinstance(item, str) for item in коды):
            raise ValueError("Число тестовых кодов не совпало с заказом")
        return tuple(коды)


def ответ(
    data: str = СЫРОЙ_ОТВЕТ, *, order_id: str = "LF-VAULT-0001",
    status: СостояниеЗакупки = СостояниеЗакупки.ВЫДАН,
    quantity: int = 2,
) -> ОтветЗакупки:
    delivery = data if status is СостояниеЗакупки.ВЫДАН else None
    return ОтветЗакупки(order_id, status, 42, quantity, 39800, delivery)


def vault(store, *, key=КЛЮЧ, authorize=None):
    return ЗашифрованноеХранилищеВыдачи(
        store,
        keyring={"test-v1": key} if key is not None else {},
        текущий_ключ_id="test-v1",
        проверить_доступ=authorize or (lambda actor, platform, order_id: True),
    )


def test_import_encrypts_supplier_material_and_reads_only_for_active_authorized_delivery(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store_vault = vault(store)
    decoder = JSONСписокДекодер()

    assert store_vault.импортировать_поставку(
        "LittleFox", ответ(), товар_поставщика_id=42, локальный_товар_id="digital-key",
        декодер=decoder,
    ) is True
    unit_ids = store.свободные_единицы("digital-key")
    assert len(unit_ids) == 2
    assert all(uuid.UUID(unit_id).hex == unit_id for unit_id in unit_ids)
    assert store_vault.импортировать_поставку(
        "LittleFox", ответ(), товар_поставщика_id=42, локальный_товар_id="digital-key",
        декодер=decoder,
    ) is False

    order = Заказ(
        "FakeMarket", "sale-1", "digital-key", 2, СостояниеЗаказа.ОПЛАЧЕН, "sale:key-1",
    )
    reserve = store.создать(order, 2)
    выдача, разрешено = store.начать_выдачу(order, reserve.идентификатор, "deliver:sale-1")
    assert разрешено is True

    # A new store object models recovery after process restart.
    store = SQLiteТорговоеХранилище(path)
    store_vault = vault(store)

    content = store_vault.получить_для_выдачи(
        reserve.идентификатор, actor="fake-delivery-adapter",
    )
    assert tuple(sorted(item.материал for item in content)) == tuple(sorted(СЕКРЕТЫ))
    assert all("SECRET" not in repr(item) for item in content)
    assert выдача.идентификатор
    assert store.проверить_целостность().здорово is True
    with pytest.raises(ОшибкаХранилищаВыдачи, match="Доступ запрещён"):
        store_vault.получить_для_выдачи(
            reserve.идентификатор, actor="fake-delivery-adapter",
        )

    database_bytes = path.read_bytes()
    for secret in СЕКРЕТЫ:
        assert secret.encode() not in database_bytes
    assert b"delivery_data" not in database_bytes
    assert b"supplier_delivery_access_allowed" in database_bytes


def test_composite_order_reads_all_encrypted_supplier_units_for_delivery(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store_vault = vault(store)
    imported = store_vault.импортировать_поставку(
        "LittleFox", ответ(), товар_поставщика_id=42, локальный_товар_id="digital-key",
        декодер=JSONСписокДекодер(),
    )
    assert imported is True
    unit_ids = store.свободные_единицы("digital-key")
    order = Заказ(
        "FakeMarket", "composite-vault-sale", "digital-key", 1,
        СостояниеЗаказа.ОПЛАЧЕН, "composite-vault-sale:key",
    )
    reserve = store.зарезервировать_точные_единицы(order, "reserve:composite-vault", unit_ids)
    store.начать_выдачу(order, reserve.идентификатор, "deliver:composite-vault-sale")

    content = store_vault.получить_для_выдачи(
        reserve.идентификатор, actor="fake-delivery-adapter",
    )

    assert tuple(sorted(item.материал for item in content)) == tuple(sorted(СЕКРЕТЫ))
    assert {item.единица_id for item in content} == set(unit_ids)
    assert store.проверить_целостность().здорово


def test_vault_rejects_unknown_format_and_wrong_quantity_without_partial_import(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store_vault = vault(store)

    class BrokenDecoder:
        поставщик_id = "LittleFox"
        товар_поставщика_id = 42
        схема_id = "fake-broken-v1"

        def декодировать(self, данные, количество):
            raise ValueError("unsupported format with secret FAKE-CODE-ALPHA-SECRET")

    with pytest.raises(ОшибкаХранилищаВыдачи, match="разобрать формат выдачи"):
        store_vault.импортировать_поставку(
            "LittleFox", ответ(), товар_поставщика_id=42, локальный_товар_id="digital-key",
            декодер=BrokenDecoder(),
        )

    assert store.свободные_единицы("digital-key") == ()
    assert b"FAKE-CODE-ALPHA-SECRET" not in path.read_bytes()

    with pytest.raises(ОшибкаХранилищаВыдачи, match="разобрать формат выдачи"):
        store_vault.импортировать_поставку(
            "LittleFox", ответ(quantity=3), товар_поставщика_id=42,
            локальный_товар_id="digital-key", декодер=JSONСписокДекодер(),
        )
    assert store.свободные_единицы("digital-key") == ()

    with pytest.raises(ОшибкаХранилищаВыдачи, match="только после подтверждённой выдачи"):
        store_vault.импортировать_поставку(
            "LittleFox", ответ(status=СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ),
            товар_поставщика_id=42, локальный_товар_id="digital-key",
            декодер=JSONСписокДекодер(),
        )
    assert store.свободные_единицы("digital-key") == ()


def test_vault_import_failure_never_exposes_supplier_material_in_errors_or_repr(tmp_path, caplog):
    secret = "SYNTHETIC-VAULT-SECRET-DO-NOT-LOG"
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store_vault = vault(store)

    class SecretRaisingDecoder:
        поставщик_id = "LittleFox"
        товар_поставщика_id = 42
        схема_id = "fake-secret-error-v1"

        def декодировать(self, данные, количество):
            raise RuntimeError(f"provider payload contains {secret}")

    with pytest.raises(ОшибкаХранилищаВыдачи) as error:
        store_vault.импортировать_поставку(
            "LittleFox", ответ(), товар_поставщика_id=42,
            локальный_товар_id="digital-key", декодер=SecretRaisingDecoder(),
        )

    assert secret not in str(error.value)
    assert secret not in repr(error.value)
    assert secret not in caplog.text
    assert secret.encode("ascii") not in (tmp_path / "trading.sqlite3").read_bytes()
    assert store.свободные_единицы("digital-key") == ()


def test_vault_rejects_decoder_not_bound_to_exact_supplier_product_or_schema(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store_vault = vault(store)

    class MisboundDecoder(JSONСписокДекодер):
        вызван = False

        def декодировать(self, данные, количество):
            self.вызван = True
            return super().декодировать(данные, количество)

    decoders = (
        MisboundDecoder(),
        MisboundDecoder(),
        MisboundDecoder(),
    )
    decoders[0].поставщик_id = "OtherSupplier"
    decoders[1].товар_поставщика_id = 43
    decoders[2].схема_id = ""

    for decoder in decoders:
        with pytest.raises(ОшибкаХранилищаВыдачи, match="не привязан"):
            store_vault.импортировать_поставку(
                "LittleFox", ответ(), товар_поставщика_id=42,
                локальный_товар_id="digital-key", декодер=decoder,
            )
        assert decoder.вызван is False
        assert store.свободные_единицы("digital-key") == ()


def test_changed_material_for_existing_provider_order_is_rejected_without_second_import(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store_vault = vault(store)
    store_vault.импортировать_поставку(
        "LittleFox", ответ(), товар_поставщика_id=42, локальный_товар_id="digital-key",
        декодер=JSONСписокДекодер(),
    )
    changed = '{"codes":["FAKE-CODE-CHANGED-SECRET","FAKE-CODE-BETA-SECRET"]}'

    with pytest.raises(ОшибкаХранилищаВыдачи):
        store_vault.импортировать_поставку(
            "LittleFox", ответ(changed), товар_поставщика_id=42,
            локальный_товар_id="digital-key", декодер=JSONСписокДекодер(),
        )

    assert len(store.свободные_единицы("digital-key")) == 2
    assert "FAKE-CODE-CHANGED-SECRET" not in repr(store_vault)


def test_concurrent_exact_import_creates_one_encrypted_batch(tmp_path):
    path = tmp_path / "trading.sqlite3"
    stores = [SQLiteТорговоеХранилище(path) for _ in range(2)]
    vaults = [vault(store) for store in stores]

    def run(vault_instance):
        return vault_instance.импортировать_поставку(
            "LittleFox", ответ(), товар_поставщика_id=42,
            локальный_товар_id="digital-key", декодер=JSONСписокДекодер(),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, vaults))

    assert sorted(results) == [False, True]
    assert stores[0].свободные_единицы("digital-key") == stores[1].свободные_единицы("digital-key")
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM supplier_inventory_imports").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM supplier_delivery_materials").fetchone()[0] == 2
    assert stores[0].проверить_целостность().здорово is True


def test_key_loss_or_corrupt_ciphertext_fails_closed_and_denied_access_is_audited(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store_vault = vault(store)
    store_vault.импортировать_поставку(
        "LittleFox", ответ(), товар_поставщика_id=42, локальный_товар_id="digital-key",
        декодер=JSONСписокДекодер(),
    )
    order = Заказ(
        "FakeMarket", "sale-2", "digital-key", 2, СостояниеЗаказа.ОПЛАЧЕН, "sale:key-2",
    )
    reserve = store.создать(order, 2)
    store.начать_выдачу(order, reserve.идентификатор, "deliver:sale-2")

    denied = vault(store, authorize=lambda *_args: False)
    with pytest.raises(ОшибкаХранилищаВыдачи, match="Доступ запрещён"):
        denied.получить_для_выдачи(reserve.идентификатор, actor="untrusted-plugin")

    no_key = ЗашифрованноеХранилищеВыдачи(
        store, keyring={"unrelated-v1": b"N" * 32}, текущий_ключ_id="unrelated-v1",
        проверить_доступ=lambda *_args: True,
    )
    with pytest.raises(ОшибкаХранилищаВыдачи):
        no_key.получить_для_выдачи(reserve.идентификатор, actor="fake-delivery-adapter")

    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE supplier_delivery_materials SET ciphertext = zeroblob(length(ciphertext))")
    with pytest.raises(ОшибкаХранилищаВыдачи):
        store_vault.получить_для_выдачи(reserve.идентификатор, actor="fake-delivery-adapter")

    audit = store.аудит_заказа("FakeMarket", "sale-2")
    assert "supplier_delivery_access_denied" in audit
    with sqlite3.connect(path) as connection:
        assert connection.execute(
            "SELECT material_released FROM delivery_attempts WHERE order_id = 'sale-2'"
        ).fetchone()[0] == 0
    assert b"FAKE-CODE-ALPHA-SECRET" not in path.read_bytes()


def test_v7_database_migrates_to_v8_without_changing_existing_stock_or_reservations(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("steam-set", ("steam-asset-1", "steam-asset-2"))
    store._импортировать_legacy_поставку(
        "FakeSupplier", "legacy-v7-delivery", "voucher", ("opaque-legacy-v7",),
    )
    order = Заказ(
        "FakeMarket", "migration-order", "steam-set", 1,
        СостояниеЗаказа.ОПЛАЧЕН, "migration:key",
    )
    reserve = store.создать(order, 1)
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE supplier_delivery_materials")
        connection.execute("ALTER TABLE delivery_attempts DROP COLUMN material_released")
        connection.execute("ALTER TABLE supplier_inventory_imports DROP COLUMN delivery_hmac")
        connection.execute("ALTER TABLE supplier_inventory_imports DROP COLUMN delivery_key_id")
        connection.execute("PRAGMA user_version = 7")

    migrated = SQLiteТорговоеХранилище(path)

    assert migrated.версия_схемы() == 11
    assert migrated.свободные_единицы("steam-set") == ("steam-asset-2",)
    assert migrated.свободные_единицы("voucher") == ("opaque-legacy-v7",)
    assert migrated.получить_резерв(reserve.идентификатор) == reserve
    assert migrated.проверить_целостность().здорово is True


def test_ciphertext_restores_from_sqlite_backup_when_external_key_is_retained(tmp_path):
    original_path = tmp_path / "trading.sqlite3"
    backup_path = tmp_path / "trading-backup.sqlite3"
    original = SQLiteТорговоеХранилище(original_path)
    original_vault = vault(original)
    original_vault.импортировать_поставку(
        "LittleFox", ответ(), товар_поставщика_id=42,
        локальный_товар_id="digital-key", декодер=JSONСписокДекодер(),
    )
    rotated_vault = ЗашифрованноеХранилищеВыдачи(
        original,
        keyring={"test-v1": КЛЮЧ, "test-v2": b"N" * 32},
        текущий_ключ_id="test-v2",
        проверить_доступ=lambda *_args: True,
    )
    assert rotated_vault.ротировать_ключ("LittleFox", "LF-VAULT-0001") is True
    order = Заказ(
        "FakeMarket", "backup-sale", "digital-key", 2,
        СостояниеЗаказа.ОПЛАЧЕН, "backup:key",
    )
    reserve = original.создать(order, 2)
    unit_ids = reserve.единицы
    original.начать_выдачу(order, reserve.идентификатор, "deliver:backup")
    with sqlite3.connect(original_path) as source, sqlite3.connect(backup_path) as destination:
        source.backup(destination)

    restored = SQLiteТорговоеХранилище(backup_path)
    restored_vault = ЗашифрованноеХранилищеВыдачи(
        restored,
        keyring={"test-v1": КЛЮЧ, "test-v2": b"N" * 32},
        текущий_ключ_id="test-v2",
        проверить_доступ=lambda *_args: True,
    )
    material = restored_vault.получить_для_выдачи(
        reserve.идентификатор, actor="fake-delivery-adapter",
    )

    assert tuple(sorted(item.материал for item in material)) == tuple(sorted(СЕКРЕТЫ))
    assert restored.получить_резерв(reserve.идентификатор).единицы == unit_ids
    assert b"FAKE-CODE-ALPHA-SECRET" not in backup_path.read_bytes()


def test_vault_recovery_check_verifies_material_without_releasing_or_auditing_it(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store_vault = vault(store)
    store_vault.импортировать_поставку(
        "LittleFox", ответ(), товар_поставщика_id=42,
        локальный_товар_id="digital-key", декодер=JSONСписокДекодер(),
    )
    order = Заказ(
        "FakeMarket", "recovery-check", "digital-key", 2,
        СостояниеЗаказа.ОПЛАЧЕН, "recovery-check:key",
    )
    reserve = store.создать(order, 2)
    store.начать_выдачу(order, reserve.идентификатор, "deliver:recovery-check")

    assert store_vault.проверить_криптографическую_целостность_поставки(
        "LittleFox", "LF-VAULT-0001",
    ) == 2
    with sqlite3.connect(path) as connection:
        released = connection.execute(
            "SELECT material_released FROM delivery_attempts WHERE order_id = ?",
            ("recovery-check",),
        ).fetchone()[0]
    assert released == 0
    assert "supplier_delivery_access_allowed" not in store.аудит_заказа(
        "FakeMarket", "recovery-check",
    )
    assert b"FAKE-CODE-ALPHA-SECRET" not in path.read_bytes()


def test_vault_recovery_check_fails_closed_for_corrupt_ciphertext(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store_vault = vault(store)
    store_vault.импортировать_поставку(
        "LittleFox", ответ(), товар_поставщика_id=42,
        локальный_товар_id="digital-key", декодер=JSONСписокДекодер(),
    )
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE supplier_delivery_materials SET ciphertext = zeroblob(length(ciphertext))",
        )

    with pytest.raises(ОшибкаХранилищаВыдачи, match="Целостность не подтверждена"):
        store_vault.проверить_криптографическую_целостность_поставки(
            "LittleFox", "LF-VAULT-0001",
        )
    assert "FAKE-CODE-ALPHA-SECRET" not in repr(store_vault)


def test_restored_backup_uses_environment_keyring_and_requires_retained_old_key(tmp_path):
    original_path = tmp_path / "trading.sqlite3"
    backup_path = tmp_path / "trading-backup.sqlite3"
    key_v1 = b"A" * 32
    key_v2 = b"B" * 32
    environment_v1 = {
        ПЕРЕМЕННАЯ_KEYRING: _конфигурация_keyring(
            current="vault-v1",
            keys={
                "vault-v1": base64.b64encode(key_v1).decode("ascii"),
                "vault-v2": base64.b64encode(key_v2).decode("ascii"),
            },
        ),
    }
    original = SQLiteТорговоеХранилище(original_path)
    keyring_v1 = модуль_хранилища.настройка_keyring_из_окружения(environment_v1)
    original_vault = ЗашифрованноеХранилищеВыдачи(
        original,
        keyring=keyring_v1.ключи,
        текущий_ключ_id=keyring_v1.текущий_ключ_id,
        проверить_доступ=lambda *_args: True,
    )
    original_vault.импортировать_поставку(
        "LittleFox", ответ(), товар_поставщика_id=42,
        локальный_товар_id="digital-key", декодер=JSONСписокДекодер(),
    )
    order = Заказ(
        "FakeMarket", "keyring-backup-sale", "digital-key", 2,
        СостояниеЗаказа.ОПЛАЧЕН, "keyring-backup:key",
    )
    reserve = original.создать(order, 2)
    original.начать_выдачу(order, reserve.идентификатор, "deliver:keyring-backup")
    with sqlite3.connect(original_path) as source, sqlite3.connect(backup_path) as destination:
        source.backup(destination)

    environment_v2 = {
        ПЕРЕМЕННАЯ_KEYRING: _конфигурация_keyring(
            current="vault-v2",
            keys={
                "vault-v1": base64.b64encode(key_v1).decode("ascii"),
                "vault-v2": base64.b64encode(key_v2).decode("ascii"),
            },
        ),
    }
    restored = SQLiteТорговоеХранилище(backup_path)
    keyring_v2 = модуль_хранилища.настройка_keyring_из_окружения(environment_v2)
    missing_old_keyring = модуль_хранилища.настройка_keyring_из_окружения({
        ПЕРЕМЕННАЯ_KEYRING: _конфигурация_keyring(
            current="vault-v2",
            keys={"vault-v2": base64.b64encode(key_v2).decode("ascii")},
        ),
    })
    incomplete_vault = ЗашифрованноеХранилищеВыдачи(
        restored,
        keyring=missing_old_keyring.ключи,
        текущий_ключ_id=missing_old_keyring.текущий_ключ_id,
        проверить_доступ=lambda *_args: True,
    )
    with pytest.raises(ОшибкаХранилищаВыдачи, match="Ключ версии недоступен"):
        incomplete_vault.получить_для_выдачи(
            reserve.идентификатор, actor="fake-delivery-adapter",
        )

    restored_vault = ЗашифрованноеХранилищеВыдачи(
        restored,
        keyring=keyring_v2.ключи,
        текущий_ключ_id=keyring_v2.текущий_ключ_id,
        проверить_доступ=lambda *_args: True,
    )
    material = restored_vault.получить_для_выдачи(
        reserve.идентификатор, actor="fake-delivery-adapter",
    )

    assert tuple(sorted(item.материал for item in material)) == tuple(sorted(СЕКРЕТЫ))
    assert b"FAKE-CODE-ALPHA-SECRET" not in backup_path.read_bytes()
    assert restored.проверить_целостность().здорово is True


def test_restore_key_preflight_reports_only_missing_key_versions_without_decrypting(tmp_path):
    original_path = tmp_path / "trading.sqlite3"
    backup_path = tmp_path / "trading-backup.sqlite3"
    store = SQLiteТорговоеХранилище(original_path)
    первая_версия = vault(store, key=b"A" * 32)
    первая_версия.импортировать_поставку(
        "LittleFox", ответ(), товар_поставщика_id=42,
        локальный_товар_id="digital-key", декодер=JSONСписокДекодер(),
    )
    rotated = ЗашифрованноеХранилищеВыдачи(
        store,
        keyring={"test-v1": b"A" * 32, "test-v2": b"B" * 32},
        текущий_ключ_id="test-v2",
        проверить_доступ=lambda *_args: True,
    )
    rotated.ротировать_ключ("LittleFox", "LF-VAULT-0001")
    with sqlite3.connect(original_path) as source, sqlite3.connect(backup_path) as destination:
        source.backup(destination)

    restored = SQLiteТорговоеХранилище(backup_path)
    incomplete = ЗашифрованноеХранилищеВыдачи(
        restored,
        keyring={"test-v1": b"A" * 32},
        текущий_ключ_id="test-v1",
        проверить_доступ=lambda *_args: True,
    )
    report = incomplete.проверить_ключи_для_восстановления()

    assert report.готово is False
    assert report.требуемые_версии == ("test-v2",)
    assert report.отсутствующие_версии == ("test-v2",)
    assert b"FAKE-CODE-ALPHA-SECRET" not in backup_path.read_bytes()
    assert "FAKE-CODE-ALPHA-SECRET" not in repr(report)

    complete = ЗашифрованноеХранилищеВыдачи(
        restored,
        keyring={"test-v1": b"A" * 32, "test-v2": b"B" * 32},
        текущий_ключ_id="test-v2",
        проверить_доступ=lambda *_args: True,
    )
    assert complete.проверить_ключи_для_восстановления().готово is True


def test_restore_key_preflight_is_ready_for_store_without_supplier_material(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "empty-trading.sqlite3")

    report = vault(store).проверить_ключи_для_восстановления()

    assert report.готово is True
    assert report.требуемые_версии == ()
    assert report.отсутствующие_версии == ()


def test_delivery_material_read_requires_a_live_delivery_intent(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store_vault = vault(store)
    store_vault.импортировать_поставку(
        "LittleFox", ответ(), товар_поставщика_id=42, локальный_товар_id="digital-key",
        декодер=JSONСписокДекодер(),
    )
    order = Заказ(
        "FakeMarket", "sale-without-intent", "digital-key", 2,
        СостояниеЗаказа.ОПЛАЧЕН, "sale:key-without-intent",
    )
    reserve = store.создать(order, 2)

    with pytest.raises(ОшибкаХранилищаВыдачи, match="активной попытки выдачи"):
        store_vault.получить_для_выдачи(reserve.идентификатор, actor="fake-delivery-adapter")

    assert "supplier_delivery_access_denied" in store.аудит_заказа(
        "FakeMarket", "sale-without-intent",
    )


def test_concurrent_delivery_material_reads_release_plaintext_to_exactly_one_caller(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    vaults = [vault(store), vault(store)]
    vaults[0].импортировать_поставку(
        "LittleFox", ответ(), товар_поставщика_id=42,
        локальный_товар_id="digital-key", декодер=JSONСписокДекодер(),
    )
    order = Заказ(
        "FakeMarket", "concurrent-release", "digital-key", 2,
        СостояниеЗаказа.ОПЛАЧЕН, "concurrent-release:key",
    )
    reserve = store.создать(order, 2)
    store.начать_выдачу(order, reserve.идентификатор, "deliver:concurrent-release")

    def read(vault_instance):
        try:
            return vault_instance.получить_для_выдачи(
                reserve.идентификатор, actor="fake-delivery-adapter",
            )
        except ОшибкаХранилищаВыдачи:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(read, vaults))

    successful = [result for result in results if result is not None]
    assert len(successful) == 1
    assert tuple(sorted(item.материал for item in successful[0])) == tuple(sorted(СЕКРЕТЫ))
    audit = store.аудит_заказа("FakeMarket", "concurrent-release")
    assert audit.count("supplier_delivery_access_allowed") == 1
    assert audit.count("supplier_delivery_access_denied") == 1


def test_key_rotation_keeps_unit_ids_and_changes_only_encrypted_material(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store_vault = vault(store)
    store_vault.импортировать_поставку(
        "LittleFox", ответ(), товар_поставщика_id=42, локальный_товар_id="digital-key",
        декодер=JSONСписокДекодер(),
    )
    original_ids = store.свободные_единицы("digital-key")
    rotated = ЗашифрованноеХранилищеВыдачи(
        store,
        keyring={"test-v1": КЛЮЧ, "test-v2": b"N" * 32},
        текущий_ключ_id="test-v2",
        проверить_доступ=lambda *_args: True,
    )

    assert rotated.ротировать_ключ("LittleFox", "LF-VAULT-0001") is True
    with sqlite3.connect(path) as connection:
        key_ids = {row[0] for row in connection.execute(
            "SELECT DISTINCT key_id FROM supplier_delivery_materials"
        )}
    assert key_ids == {"test-v2"}
    assert store.свободные_единицы("digital-key") == original_ids
    assert rotated.импортировать_поставку(
        "LittleFox", ответ(), товар_поставщика_id=42, локальный_товар_id="digital-key",
        декодер=JSONСписокДекодер(),
    ) is False

    order = Заказ(
        "FakeMarket", "rotation-sale", "digital-key", 2,
        СостояниеЗаказа.ОПЛАЧЕН, "rotation:key",
    )
    reserve = store.создать(order, 2)
    store.начать_выдачу(order, reserve.идентификатор, "deliver:rotation-sale")
    assert tuple(sorted(item.материал for item in rotated.получить_для_выдачи(
        reserve.идентификатор, actor="fake-delivery-adapter",
    ))) == tuple(sorted(СЕКРЕТЫ))


def test_bulk_key_rotation_rotates_all_batches_and_is_resumable(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    old_vault = ЗашифрованноеХранилищеВыдачи(
        store, keyring={"test-v1": КЛЮЧ}, текущий_ключ_id="test-v1",
        проверить_доступ=lambda *_args: True,
    )
    for order_id, product_id in (
        ("LF-ROTATE-1", "digital-key-one"),
        ("LF-ROTATE-2", "digital-key-two"),
    ):
        assert old_vault.импортировать_поставку(
            "LittleFox", ответ(json.dumps({"codes": [f"FAKE-{order_id}-A", f"FAKE-{order_id}-B"]}), order_id=order_id), товар_поставщика_id=42,
            локальный_товар_id=product_id, декодер=JSONСписокДекодер(),
        )
    unit_ids = {
        product_id: store.свободные_единицы(product_id)
        for product_id in ("digital-key-one", "digital-key-two")
    }
    rotated = ЗашифрованноеХранилищеВыдачи(
        store, keyring={"test-v1": КЛЮЧ, "test-v2": b"N" * 32},
        текущий_ключ_id="test-v2", проверить_доступ=lambda *_args: True,
    )

    result = rotated.ротировать_все_поставки()
    repeated = rotated.ротировать_все_поставки()

    assert (result.перешифровано, result.уже_актуально) == (2, 0)
    assert (repeated.перешифровано, repeated.уже_актуально) == (0, 2)
    assert store.свободные_единицы("digital-key-one") == unit_ids["digital-key-one"]
    assert store.свободные_единицы("digital-key-two") == unit_ids["digital-key-two"]
    assert rotated.проверить_криптографическую_целостность_поставки(
        "LittleFox", "LF-ROTATE-1",
    ) == 2
    assert rotated.проверить_криптографическую_целостность_поставки(
        "LittleFox", "LF-ROTATE-2",
    ) == 2


def test_bulk_rotation_preflights_every_batch_before_changing_any_key(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    old_vault = vault(store)
    for order_id, product_id in (
        ("LF-ROTATE-1", "digital-key-one"),
        ("LF-ROTATE-2", "digital-key-two"),
    ):
        old_vault.импортировать_поставку(
            "LittleFox", ответ(json.dumps({"codes": [f"FAKE-{order_id}-A", f"FAKE-{order_id}-B"]}), order_id=order_id), товар_поставщика_id=42,
            локальный_товар_id=product_id, декодер=JSONСписокДекодер(),
        )
    second_unit = store.свободные_единицы("digital-key-two")[0]
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE supplier_delivery_materials SET ciphertext = ? WHERE unit_id = ?",
            (b"tampered-ciphertext", second_unit),
        )
    rotated = ЗашифрованноеХранилищеВыдачи(
        store, keyring={"test-v1": КЛЮЧ, "test-v2": b"N" * 32},
        текущий_ключ_id="test-v2", проверить_доступ=lambda *_args: True,
    )

    with pytest.raises(ОшибкаХранилищаВыдачи, match="Целостность не подтверждена"):
        rotated.ротировать_все_поставки()

    assert store.версии_ключей_защищённых_поставок() == ("test-v1",)


def test_bulk_rotation_resumes_after_partial_storage_failure(tmp_path, monkeypatch):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    old_vault = vault(store)
    for order_id, product_id in (
        ("LF-ROTATE-1", "digital-key-one"),
        ("LF-ROTATE-2", "digital-key-two"),
    ):
        old_vault.импортировать_поставку(
            "LittleFox", ответ(json.dumps({"codes": [f"FAKE-{order_id}-A", f"FAKE-{order_id}-B"]}), order_id=order_id), товар_поставщика_id=42,
            локальный_товар_id=product_id, декодер=JSONСписокДекодер(),
        )
    rotated = ЗашифрованноеХранилищеВыдачи(
        store, keyring={"test-v1": КЛЮЧ, "test-v2": b"N" * 32},
        текущий_ключ_id="test-v2", проверить_доступ=lambda *_args: True,
    )
    original_rotate = store.ротировать_ключ_поставки
    calls = 0

    def fail_second_rotation(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("synthetic storage failure")
        return original_rotate(*args, **kwargs)

    monkeypatch.setattr(store, "ротировать_ключ_поставки", fail_second_rotation)
    with pytest.raises(ОшибкаХранилищаВыдачи, match="Ротация ключа не сохранена"):
        rotated.ротировать_все_поставки()
    assert store.версии_ключей_защищённых_поставок() == ("test-v1", "test-v2")

    monkeypatch.setattr(store, "ротировать_ключ_поставки", original_rotate)
    result = rotated.ротировать_все_поставки()

    assert (result.перешифровано, result.уже_актуально) == (1, 1)
    assert store.версии_ключей_защищённых_поставок() == ("test-v2",)


def test_bulk_rotation_stops_before_changes_when_legacy_receipt_exists(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    old_vault = vault(store)
    old_vault.импортировать_поставку(
        "LittleFox", ответ(order_id="LF-ROTATE-1"), товар_поставщика_id=42,
        локальный_товар_id="digital-key-one", декодер=JSONСписокДекодер(),
    )
    store._импортировать_legacy_поставку(
        "LegacySupplier", "legacy-order", "digital-key-two", ("legacy-unit",),
    )
    rotated = ЗашифрованноеХранилищеВыдачи(
        store, keyring={"test-v1": КЛЮЧ, "test-v2": b"N" * 32},
        текущий_ключ_id="test-v2", проверить_доступ=lambda *_args: True,
    )

    with pytest.raises(ОшибкаХранилищаВыдачи, match="без подтверждённого шифрования") as error:
        rotated.ротировать_все_поставки()

    assert "legacy-order" not in str(error.value)
    assert store.версии_ключей_защищённых_поставок() == ("test-v1",)
    assert store.свободные_единицы("digital-key-one")


def test_legacy_plaintext_import_cannot_be_replayed_as_encrypted_supply(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store._импортировать_legacy_поставку(
        "LittleFox", "LF-VAULT-0001", "digital-key", ("opaque-legacy-id-1", "opaque-legacy-id-2"),
    )
    store_vault = vault(store)

    with pytest.raises(ОшибкаХранилищаВыдачи, match="уже связан"):
        store_vault.импортировать_поставку(
            "LittleFox", ответ(), товар_поставщика_id=42,
            локальный_товар_id="digital-key", декодер=JSONСписокДекодер(),
        )

    assert store.свободные_единицы("digital-key") == (
        "opaque-legacy-id-1", "opaque-legacy-id-2",
    )


def test_supplier_delivery_import_rolls_back_every_row_on_opaque_id_collision(tmp_path, monkeypatch):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("other-product", ("fixed-unit-id",))
    store_vault = vault(store)
    original_uuid4 = uuid.uuid4
    generated_ids = iter(("fixed-unit-id", original_uuid4().hex))
    # Force the first generated ID to collide with an existing core inventory unit.
    monkeypatch.setattr(
        "services.supplier_delivery_vault.uuid.uuid4",
        lambda: type("GeneratedUUID", (), {"hex": next(generated_ids)})(),
    )

    with pytest.raises(ОшибкаХранилищаВыдачи):
        store_vault.импортировать_поставку(
            "LittleFox", ответ(), товар_поставщика_id=42,
            локальный_товар_id="digital-key", декодер=JSONСписокДекодер(),
        )

    assert store.свободные_единицы("digital-key") == ()
    assert store.свободные_единицы("other-product") == ("fixed-unit-id",)
    assert store.получить_метаданные_защищённой_поставки(
        "LittleFox", "LF-VAULT-0001",
    ) is None
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM supplier_delivery_materials").fetchone()[0] == 0


def test_repeated_aes_gcm_nonce_rolls_back_the_whole_supplier_batch(tmp_path, monkeypatch):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store_vault = vault(store)
    monkeypatch.setattr(
        "services.supplier_delivery_vault.os",
        SimpleNamespace(urandom=lambda _size: b"N" * 12),
    )

    with pytest.raises(ОшибкаХранилищаВыдачи):
        store_vault.импортировать_поставку(
            "LittleFox", ответ(), товар_поставщика_id=42,
            локальный_товар_id="digital-key", декодер=JSONСписокДекодер(),
        )

    assert store.свободные_единицы("digital-key") == ()
    assert store.получить_метаданные_защищённой_поставки(
        "LittleFox", "LF-VAULT-0001",
    ) is None


def test_integrity_check_detects_missing_encrypted_delivery_material(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    vault(store).импортировать_поставку(
        "LittleFox", ответ(), товар_поставщика_id=42,
        локальный_товар_id="digital-key", декодер=JSONСписокДекодер(),
    )
    with sqlite3.connect(path) as connection:
        connection.execute(
            "DELETE FROM supplier_delivery_materials WHERE unit_id = "
            "(SELECT unit_id FROM supplier_delivery_materials LIMIT 1)"
        )

    report = store.проверить_целостность()
    assert report.здорово is False
    assert "у защищённой единицы отсутствует зашифрованное содержимое" in report.ошибки
