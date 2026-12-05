"""Проверка резервной копии зашифрованных поставок без раскрытия материала."""
import base64
import json
import sqlite3

from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services import supplier_delivery_vault as keyring_module
from services.supplier_delivery_vault import (
    ВнешнееКольцоКлючей,
    ЗашифрованноеХранилищеВыдачи,
)
from services.supplier_keyring_backup import зашифровать_keyring, расшифровать_keyring
from supplier_purchase import ОтветЗакупки, СостояниеЗакупки
from scripts.verify_supplier_vault_backup import main


КЛЮЧ = b"K" * 32
КОД = "FAKE-BACKUP-CODE-SENTINEL"
КОД2 = "FAKE-BACKUP-CODE-SECOND-SENTINEL"
ЗАКАЗ = "PRIVATE-ORDER-ID-SENTINEL"
ЗАКАЗ2 = "PRIVATE-ORDER-ID-SECOND-SENTINEL"
ПОСТАВЩИК = "PRIVATE-SUPPLIER-ID-SENTINEL"
ПЕРЕМЕННАЯ_KEYRING = "STEAM_CART_SUPPLIER_VAULT_KEYRING"


class _ТестовыйДекодер:
    поставщик_id = ПОСТАВЩИК
    товар_поставщика_id = 42
    схема_id = "fake-backup-schema-v1"

    def декодировать(self, данные: object, количество: int) -> tuple[str, ...]:
        value = json.loads(данные) if isinstance(данные, str) else данные
        codes = value.get("codes") if isinstance(value, dict) else None
        if not isinstance(codes, list) or len(codes) != количество:
            raise ValueError("Неверная фиктивная схема")
        if any(not isinstance(item, str) for item in codes):
            raise ValueError("Неверные фиктивные данные")
        return tuple(codes)


def _keyring(key_id: str = "test-v1", key: bytes = КЛЮЧ) -> str:
    return json.dumps({
        "current_key_id": key_id,
        "keys": {key_id: base64.b64encode(key).decode("ascii")},
    })


def _create_backup(tmp_path):
    source_path = tmp_path / "source.sqlite3"
    backup_path = tmp_path / "backup.sqlite3"
    store = SQLiteТорговоеХранилище(source_path)
    vault = ЗашифрованноеХранилищеВыдачи(
        store,
        keyring={"test-v1": КЛЮЧ},
        текущий_ключ_id="test-v1",
        проверить_доступ=lambda *_args: True,
    )
    answer = ОтветЗакупки(
        ЗАКАЗ, СостояниеЗакупки.ВЫДАН, 42, 1, 100, json.dumps({"codes": [КОД]}),
    )
    assert vault.импортировать_поставку(
        ПОСТАВЩИК, answer, товар_поставщика_id=42,
        локальный_товар_id="fake-product", декодер=_ТестовыйДекодер(),
    ) is True
    second_answer = ОтветЗакупки(
        ЗАКАЗ2, СостояниеЗакупки.ВЫДАН, 42, 1, 200, json.dumps({"codes": [КОД2]}),
    )
    assert vault.импортировать_поставку(
        ПОСТАВЩИК, second_answer, товар_поставщика_id=42,
        локальный_товар_id="fake-product", декодер=_ТестовыйДекодер(),
    ) is True
    with sqlite3.connect(source_path) as source, sqlite3.connect(backup_path) as target:
        source.backup(target)
    return backup_path


def test_verifier_checks_backup_crypto_without_changing_or_disclosing_it(tmp_path, monkeypatch, capsys):
    backup = _create_backup(tmp_path)
    original = backup.read_bytes()
    monkeypatch.setenv(ПЕРЕМЕННАЯ_KEYRING, _keyring())

    result = main(["--sqlite-snapshot", str(backup)])

    output = capsys.readouterr().out
    report = json.loads(output)
    assert result == 0
    assert report["проверено"] is True
    assert report["зашифрованных_поставок"] == 2
    assert report["проверено_поставок"] == 2
    assert report["ошибок"] == 0
    assert backup.read_bytes() == original
    assert all(value not in output for value in (
        КОД, КОД2, ЗАКАЗ, ЗАКАЗ2, ПОСТАВЩИК, base64.b64encode(КЛЮЧ).decode("ascii"),
    ))


def test_restored_external_keyring_recovers_multiversion_vault_snapshot(
    tmp_path, monkeypatch,
):
    old_key = КЛЮЧ
    current_key = b"N" * 32
    keys = {"test-v1": old_key, "test-v2": current_key}
    source_path = tmp_path / "multi-version-source.sqlite3"
    snapshot_path = tmp_path / "multi-version-snapshot.sqlite3"

    store = SQLiteТорговоеХранилище(source_path)
    old_vault = ЗашифрованноеХранилищеВыдачи(
        store,
        keyring={"test-v1": old_key},
        текущий_ключ_id="test-v1",
        проверить_доступ=lambda *_args: True,
    )
    first = ОтветЗакупки(
        ЗАКАЗ, СостояниеЗакупки.ВЫДАН, 42, 1, 100, json.dumps({"codes": [КОД]}),
    )
    assert old_vault.импортировать_поставку(
        ПОСТАВЩИК, first, товар_поставщика_id=42,
        локальный_товар_id="fake-product", декодер=_ТестовыйДекодер(),
    ) is True

    current_vault = ЗашифрованноеХранилищеВыдачи(
        store,
        keyring=keys,
        текущий_ключ_id="test-v2",
        проверить_доступ=lambda *_args: True,
    )
    second = ОтветЗакупки(
        ЗАКАЗ2, СостояниеЗакупки.ВЫДАН, 42, 1, 200, json.dumps({"codes": [КОД2]}),
    )
    assert current_vault.импортировать_поставку(
        ПОСТАВЩИК, second, товар_поставщика_id=42,
        локальный_товар_id="fake-product", декодер=_ТестовыйДекодер(),
    ) is True

    with sqlite3.connect(source_path) as source, sqlite3.connect(snapshot_path) as target:
        source.backup(target)

    phrase = "fake recovery phrase 2026"
    archive = зашифровать_keyring(
        ВнешнееКольцоКлючей(keys, "test-v2"), phrase,
    )
    recovered_keyring = расшифровать_keyring(archive, phrase)

    class FakeCredentialBackend:
        def __init__(self):
            self.values = {}
            self.persist = None

        def get_credential(self, service, username):
            stored = self.values.get((service, username))
            if stored is None:
                return None
            return type("Credential", (), {
                "username": username,
                "password": stored,
            })()

        def set_password(self, service, username, password):
            self.values[(service, username)] = password

    backend = FakeCredentialBackend()
    restored = keyring_module.восстановить_windows_keyring(
        recovered_keyring, backend=backend,
    )
    assert restored.добавлено == 2
    assert restored.уже_существовало == 0

    required_versions = {
        "STEAM_CART_SUPPLIER_VAULT_CURRENT_KEY_ID": "test-v2",
        "STEAM_CART_SUPPLIER_VAULT_KEY_IDS": '["test-v1", "test-v2"]',
    }
    monkeypatch.setattr(
        keyring_module,
        "_создать_windows_credential_backend",
        lambda: backend,
    )
    loaded_keyring = keyring_module.настройка_keyring_из_windows_credential_manager(
        required_versions,
    )

    restored_snapshot = tmp_path / "isolated-restored.sqlite3"
    restored_snapshot.write_bytes(snapshot_path.read_bytes())
    restored_store = SQLiteТорговоеХранилище(restored_snapshot)
    restored_vault = ЗашифрованноеХранилищеВыдачи(
        restored_store,
        keyring=loaded_keyring.ключи,
        текущий_ключ_id=loaded_keyring.текущий_ключ_id,
        проверить_доступ=lambda *_args: False,
    )

    assert restored_vault.проверить_ключи_для_восстановления().готово
    assert restored_vault.проверить_целостность_всех_поставок() == 2
    assert restored_store.проверить_целостность().здорово


def test_verifier_rejects_missing_historical_key_without_disclosure(tmp_path, monkeypatch, capsys):
    backup = _create_backup(tmp_path)
    original = backup.read_bytes()
    monkeypatch.setenv(ПЕРЕМЕННАЯ_KEYRING, _keyring("test-v2", b"N" * 32))

    result = main(["--sqlite-snapshot", str(backup)])

    output = capsys.readouterr().out
    report = json.loads(output)
    assert result == 2
    assert report["проверено"] is False
    assert report["ошибка"] == "Не все необходимые версии ключей доступны."
    assert backup.read_bytes() == original
    assert all(value not in output for value in (КОД, КОД2, ЗАКАЗ, ЗАКАЗ2, ПОСТАВЩИК, "test-v1"))


def test_verifier_rejects_wrong_key_value_even_when_key_id_matches(tmp_path, monkeypatch, capsys):
    backup = _create_backup(tmp_path)
    monkeypatch.setenv(ПЕРЕМЕННАЯ_KEYRING, _keyring("test-v1", b"N" * 32))

    result = main(["--sqlite-snapshot", str(backup)])

    output = capsys.readouterr().out
    report = json.loads(output)
    assert result == 2
    assert report["проверено"] is False
    assert report["ошибка"] == "Криптографическая целостность не подтверждена."
    assert all(value not in output for value in (КОД, КОД2, ЗАКАЗ, ЗАКАЗ2, ПОСТАВЩИК))


def test_verifier_rejects_tampered_ciphertext_without_disclosure(tmp_path, monkeypatch, capsys):
    backup = _create_backup(tmp_path)
    with sqlite3.connect(backup) as connection:
        connection.execute(
            "UPDATE supplier_delivery_materials SET ciphertext = zeroblob(length(ciphertext))"
        )
    original = backup.read_bytes()
    monkeypatch.setenv(ПЕРЕМЕННАЯ_KEYRING, _keyring())

    result = main(["--sqlite-snapshot", str(backup)])

    output = capsys.readouterr().out
    report = json.loads(output)
    assert result == 2
    assert report["проверено"] is False
    assert report["ошибка"] == "Криптографическая целостность не подтверждена."
    assert backup.read_bytes() == original
    assert all(value not in output for value in (КОД, КОД2, ЗАКАЗ, ЗАКАЗ2, ПОСТАВЩИК))


def test_verifier_rejects_legacy_unencrypted_supplier_receipts(tmp_path, monkeypatch, capsys):
    backup = _create_backup(tmp_path)
    with sqlite3.connect(backup) as connection:
        connection.execute("DELETE FROM supplier_delivery_materials")
        connection.execute(
            "UPDATE supplier_inventory_imports SET delivery_key_id = NULL, delivery_hmac = NULL"
        )
    monkeypatch.setenv(ПЕРЕМЕННАЯ_KEYRING, _keyring())

    result = main(["--sqlite-snapshot", str(backup)])

    output = capsys.readouterr().out
    report = json.loads(output)
    assert result == 2
    assert report["проверено"] is False
    assert report["ошибка"] == "Криптографическая целостность не подтверждена."
    assert all(value not in output for value in (КОД, КОД2, ЗАКАЗ, ЗАКАЗ2, ПОСТАВЩИК))


def test_verifier_requires_closed_snapshot_and_current_schema(tmp_path, monkeypatch, capsys):
    backup = _create_backup(tmp_path)
    monkeypatch.setenv(ПЕРЕМЕННАЯ_KEYRING, _keyring())
    sidecar = tmp_path / "backup.sqlite3-wal"
    sidecar.touch()

    result = main(["--sqlite-snapshot", str(backup)])

    report = json.loads(capsys.readouterr().out)
    assert result == 2
    assert report["ошибка"] == "Снимок должен быть закрытым и без WAL/SHM/journal."
    sidecar.unlink()
    with sqlite3.connect(backup) as connection:
        connection.execute("PRAGMA user_version = 10")

    result = main(["--sqlite-snapshot", str(backup)])

    report = json.loads(capsys.readouterr().out)
    assert result == 2
    assert report["ошибка"] == "Поддерживается только текущая версия схемы SQLite."
