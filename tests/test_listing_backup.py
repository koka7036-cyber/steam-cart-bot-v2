from contextlib import closing
import json
import sqlite3
from contextlib import nullcontext

import pytest

import runtime_backup
from services import listing_backup
from buyer_consultant import BuyerKnowledge
from services.buyer_faq_staging import BuyerFaqStaging
from services.listing_rules import ListingRuleStore
from services.supplier_listing_drafts import SupplierListingDraftJournal, draft_revision
from services.sqlite_trading_store import SQLiteТорговоеХранилище


PHRASE = "test-only-passphrase-32-characters-long"


def test_asf_history_is_restored_from_live_wal_in_store_backup(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "listing_snapshots.py").touch()
    history = project / "var/desktop-runtime/local/asf-command-history.sqlite3"
    history.parent.mkdir(parents=True)
    runtime = store_runtime(tmp_path)
    with closing(sqlite3.connect(history)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE asf_command_history (id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, "
                   "command TEXT NOT NULL, profile TEXT NOT NULL, outcome TEXT NOT NULL, summary TEXT NOT NULL)")
        db.execute("INSERT INTO asf_command_history VALUES (1,?,?,?,?,?)",
                   ("2026-12-26T12:00:00+00:00", "status", "demo", "готово", "Тест"))
        db.commit()
        archive = tmp_path / "store.scbkp"
        runtime_backup.create_coordinated_store_backup(runtime, archive, PHRASE, nullcontext,
                                                        project_dir=project)
    restored = tmp_path / "restored"
    runtime_backup.restore_backup(archive, restored, PHRASE)
    with closing(sqlite3.connect(restored / "var/desktop-runtime/local/asf-command-history.sqlite3")) as db:
        assert db.execute("SELECT command,summary FROM asf_command_history").fetchall() == [("status", "Тест")]


@pytest.mark.parametrize("damage", ["trigger", "schema", "orphan"])
def test_asf_history_rejects_unsafe_backup(tmp_path, damage):
    project = tmp_path / "project"
    project.mkdir()
    (project / "listing_snapshots.py").touch()
    history = project / "var/desktop-runtime/local/asf-command-history.sqlite3"
    history.parent.mkdir(parents=True)
    if damage == "orphan":
        history.with_name(history.name + "-wal").write_bytes(b"synthetic")
    else:
        with closing(sqlite3.connect(history)) as db:
            db.execute("CREATE TABLE asf_command_history (id INTEGER PRIMARY KEY)")
            if damage == "trigger":
                db.execute("CREATE TRIGGER unexpected AFTER INSERT ON asf_command_history BEGIN SELECT 1; END")
            db.commit()
    with pytest.raises(runtime_backup.RuntimeBackupError):
        listing_backup.create(project, tmp_path / "bad.scbkp", PHRASE)


def store_runtime(tmp_path):
    root = tmp_path / "runtime"
    root.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (root / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    SQLiteТорговоеХранилище(root / "trading_core.sqlite3")
    return root


def test_combined_store_backup_restores_full_runtime_and_project_state(tmp_path):
    from hashlib import sha256

    from funpay_orders import register_payment
    from playerok_orders import load_orders, save_orders, upsert_deal
    from plugin_manager import МенеджерМодулей
    from plugin_registry import МанифестМодуля
    from services.trading_core import Заказ, СостояниеЗаказа

    project = project_with_data(tmp_path)
    receipt = add_plugin_event_receipt(project)
    add_staged_plugin(project)
    runtime = store_runtime(tmp_path)

    voucher_code = "SYNTHETIC-VOUCHER-NOT-FOR-USE"
    (runtime / "vouchers.json").write_text(json.dumps({
        "admin_id": None,
        "vouchers": {voucher_code: {"sets": 1, "used": False}},
    }), encoding="utf-8")

    playerok_orders = {}
    upsert_deal(
        playerok_orders,
        deal_id="synthetic-playerok-deal",
        status="PAID",
        item_id="synthetic-playerok-item",
        chat_id="synthetic-playerok-chat",
        sets=1,
        event_type="ITEM_PAID",
    )
    save_orders({"orders": playerok_orders}, runtime / "playerok_orders.json")

    payment = {
        "node_id": "123",
        "buyer": "Synthetic Buyer",
        "text": "Заказ #123456 оплачен",
        "sets_per_item": 5,
        "quantity": 2,
    }
    funpay_orders = {}
    _, created = register_payment(funpay_orders, **payment)
    assert created
    (runtime / "funpay_orders.json").write_text(
        json.dumps({"orders": funpay_orders}), encoding="utf-8",
    )

    core = SQLiteТорговоеХранилище(runtime / "trading_core.sqlite3")
    core.добавить_единицы("synthetic-steam-set", ["synthetic-unit-1", "synthetic-unit-2"])
    order = Заказ(
        "Playerok", "synthetic-playerok-deal", "synthetic-steam-set", 1,
        СостояниеЗаказа.ОПЛАЧЕН, "playerok:synthetic-playerok-deal",
    )
    reservation = core.создать(order, 1)

    runtime_package = b"synthetic runtime plugin package"
    runtime_manager = МенеджерМодулей(
        runtime / "plugin_manager.sqlite3",
        authorize=lambda _actor, _action, _name: True,
        verify_source=lambda _item, _content: True,
    )
    runtime_manager.установить(МанифестМодуля(
        название="runtime-catalog",
        версия="1.0.0",
        автор_источник="synthetic-runtime-source",
        контрольная_сумма=sha256(runtime_package).hexdigest(),
        совместимая_версия_проекта=">=3.0",
        лицензия="MIT",
    ), runtime_package, actor_id=7)

    archive = tmp_path / "combined.scbkp"
    result = runtime_backup.create_coordinated_store_backup(
        runtime, archive, PHRASE, nullcontext, project_dir=project,
    )
    assert result["files"] == runtime_backup.verify_backup(archive, PHRASE)["files"] == 10
    ciphertext = archive.read_bytes()
    assert voucher_code.encode() not in ciphertext
    assert b"synthetic-playerok-deal" not in ciphertext
    assert b"runtime-catalog" not in ciphertext

    restored = tmp_path / "restored"
    runtime_backup.restore_backup(archive, restored, PHRASE)
    (restored / "listing_snapshots.py").touch()

    restored_vouchers = json.loads((restored / "vouchers.json").read_text(encoding="utf-8"))
    assert restored_vouchers["vouchers"][voucher_code]["used"] is False
    assert load_orders(restored / "playerok_orders.json")["orders"][
        "synthetic-playerok-deal"
    ]["platform_status"] == "paid"
    recovered_funpay = json.loads(
        (restored / "funpay_orders.json").read_text(encoding="utf-8"),
    )["orders"]
    recovered_payment, created = register_payment(recovered_funpay, **payment)
    assert not created
    assert recovered_payment["sets_total"] == 10
    assert len(recovered_funpay) == 1

    restored_core = SQLiteТорговоеХранилище(restored / "trading_core.sqlite3")
    assert restored_core.получить(reservation.идентификатор) == reservation
    assert restored_core.проверить_целостность().здорово is True

    restored_manager = МенеджерМодулей(
        restored / "plugin_manager.sqlite3",
        authorize=lambda _actor, _action, _name: False,
        verify_source=lambda _item, _content: False,
    )
    assert restored_manager.список()[0]["версия"] == "1.0.0"
    assert restored_manager._get_package("runtime-catalog", "1.0.0") == runtime_package

    assert ListingRuleStore(restored).list() == ListingRuleStore(project).list()
    assert SupplierListingDraftJournal(restored).list("p") == SupplierListingDraftJournal(project).list("p")
    with closing(sqlite3.connect(restored / "var" / "plugin-staging" / "plugin-events.sqlite3")) as db:
        assert db.execute(
            "SELECT plugin,version,source,audit_id,event_key,state,started,result_json FROM receipts"
        ).fetchone() == receipt
    (restored / "plugin_manager.py").touch()
    from services.plugin_staging import PluginStaging
    assert PluginStaging(restored).snapshot()["модули"][0]["целостность"] == "проверена"
    assert b"test-only-passphrase" not in ciphertext


def test_combined_backup_rejects_project_change_during_runtime_capture(tmp_path, monkeypatch):
    project = project_with_data(tmp_path)
    add_plugin_event_receipt(project)
    runtime = store_runtime(tmp_path)
    original = runtime_backup._read_stable_file
    changed = False

    def read_and_change(path):
        nonlocal changed
        data = original(path)
        if not changed and path.parent == runtime:
            changed = True
            with closing(sqlite3.connect(
                project / "var" / "plugin-staging" / "plugin-events.sqlite3"
            )) as db, db:
                db.execute("UPDATE receipts SET result_json='{}'")
        return data

    monkeypatch.setattr(runtime_backup, "_read_stable_file", read_and_change)
    archive = tmp_path / "combined.scbkp"
    with pytest.raises(runtime_backup.RuntimeBackupError, match="изменились"):
        runtime_backup.create_coordinated_store_backup(runtime, archive, PHRASE, nullcontext, project_dir=project)
    assert changed and not archive.exists()


def test_combined_restore_rejects_invalid_project_database(tmp_path):
    project = project_with_data(tmp_path)
    database = project / "var" / "listing-rules.sqlite3"
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("UPDATE rules SET revision='invalid'")
    archive = tmp_path / "invalid.scbkp"
    runtime_backup._publish_archive(archive, PHRASE, runtime_backup._archive_contents([
        ("var/listing-rules.sqlite3", database.read_bytes()),
    ]))
    with pytest.raises(runtime_backup.RuntimeBackupError, match="содержимое"):
        runtime_backup.restore_backup(archive, tmp_path / "restored", PHRASE)
    assert not (tmp_path / "restored").exists()


def test_scheduled_cli_reports_failed_post_creation_verification(tmp_path, monkeypatch):
    runtime = store_runtime(tmp_path)
    archive = tmp_path / "store.scbkp"
    monkeypatch.setattr(runtime_backup, "_prompt_passphrase", lambda confirm: PHRASE)

    def fail_verification(*args, **kwargs):
        assert kwargs["record_verification"] is True
        raise runtime_backup.RuntimeBackupError("проверка не прошла")

    monkeypatch.setattr(runtime_backup, "verify_backup", fail_verification)
    assert runtime_backup.main(["create-store", "--data-dir", str(runtime), "--output", str(archive),
                                "--offline-confirmed", "--verify-after-create"]) == 1
    assert archive.exists()  # Зашифрованный архив остаётся для диагностики без отметки успеха.
    from backup_verification import read_verification_time
    assert read_verification_time(archive, archive.stat()) is None


def project_with_data(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "listing_snapshots.py").touch()
    rule = {"source_category": "Подписки", "platform": "FunPay", "category": "Подписки",
            "templates": {"ru": {"title": "{name}", "description": "{delivery}"},
                          "en": {"title": "{name}", "description": "{delivery}"}}}
    ListingRuleStore(project).change(rule, None)
    snapshot = {"product_id": "p", "product_revision": "a" * 64, "options": {}, "dry_run": True,
                "notice": "Тест", "rows": [{"product_id": "p", "ready": False, "binding": None}]}
    SupplierListingDraftJournal(project).save(snapshot, draft_revision(snapshot))
    return project


def add_plugin_event_receipt(project, *, state="done", result_json='{"status":"готово"}'):
    (project / "plugin_manager.py").touch(exist_ok=True)
    from services.plugin_event_replay import _open_receipts

    staging = project / "var" / "plugin-staging"
    staging.mkdir(parents=True, exist_ok=True)
    receipt = (
        "demo-plugin:" + "a" * 64, "1.2.3", "b" * 64, 17, "c" * 64,
        state, 123.5, result_json,
    )
    with closing(_open_receipts(staging)) as db:
        db.execute(
            "INSERT INTO receipts(plugin,version,source,audit_id,event_key,state,started,result_json) "
            "VALUES (?,?,?,?,?,?,?,?)",
            receipt,
        )
    return receipt


def add_staged_plugin(project):
    from hashlib import sha256
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from plugin_registry import МанифестМодуля
    from services.plugin_staging import PluginStaging, plugin_manifest_message

    (project / "plugin_manager.py").touch(exist_ok=True)
    package = b"synthetic signed plugin package"
    manifest = МанифестМодуля(
        "demo-plugin", "1.2.3", "synthetic test publisher", sha256(package).hexdigest(),
        лицензия="MIT", совместимая_версия_проекта="3.0.0",
    )
    key = Ed25519PrivateKey.generate()
    public_key = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    signature = key.sign(plugin_manifest_message(manifest))
    staging = PluginStaging(project)
    staging.trust_publisher(public_key, label="Тестовый издатель", source_evidence="синтетический ключ теста",
                            confirm=True)
    staging.import_signed(manifest, package, signature, public_key)
    return manifest, package


def test_listing_backup_restore_roundtrip_and_no_overwrite(tmp_path):
    project = project_with_data(tmp_path)
    archive = tmp_path / "backup.scb"
    result = listing_backup.create(project, archive, PHRASE)
    assert result["files"] == listing_backup.verify(archive, PHRASE)["files"] == 2
    destination = tmp_path / "restored"
    assert listing_backup.restore(archive, destination, PHRASE)["files"] == 2
    (destination / "listing_snapshots.py").touch()
    assert ListingRuleStore(destination).list() == ListingRuleStore(project).list()
    assert SupplierListingDraftJournal(destination).list("p") == SupplierListingDraftJournal(project).list("p")
    with pytest.raises(runtime_backup.RuntimeBackupError):
        listing_backup.restore(archive, destination, PHRASE)
    with pytest.raises(runtime_backup.RuntimeBackupError):
        listing_backup.create(project, archive, PHRASE)
    with pytest.raises(runtime_backup.RuntimeBackupError):
        listing_backup.verify(archive, "different-passphrase-32-characters-long")


def test_listing_backup_restores_plugin_event_replay_ledger(tmp_path):
    project = project_with_data(tmp_path)
    receipt = add_plugin_event_receipt(project)

    archive = tmp_path / "project-with-plugin-receipts.scbkp"
    result = listing_backup.create(project, archive, PHRASE)
    members, _manifest = runtime_backup._archive_members(runtime_backup._decrypt_backup(archive, PHRASE))
    assert result["files"] == 3
    assert "var/plugin-staging/plugin-events.sqlite3" in {name for name, _data in members}
    assert "готово".encode("utf-8") not in archive.read_bytes()

    restored = tmp_path / "restored-plugin-ledger"
    listing_backup.restore(archive, restored, PHRASE)
    recovered = restored / "var" / "plugin-staging" / "plugin-events.sqlite3"
    with closing(sqlite3.connect(recovered)) as db:
        assert db.execute(
            "SELECT plugin,version,source,audit_id,event_key,state,started,result_json FROM receipts"
        ).fetchone() == receipt


def test_listing_backup_preserves_signed_plugin_registry(tmp_path):
    project = project_with_data(tmp_path)
    _manifest, package = add_staged_plugin(project)
    archive = tmp_path / "staged-plugins.scbkp"

    result = listing_backup.create(project, archive, PHRASE)
    members, _manifest = runtime_backup._archive_members(runtime_backup._decrypt_backup(archive, PHRASE))
    assert result["files"] == 4
    assert "var/plugin-staging/plugins.sqlite3" in {name for name, _data in members}
    assert "var/plugin-staging/trusted-publishers.sqlite3" in {name for name, _data in members}
    assert package not in archive.read_bytes()

    restored = tmp_path / "restored-staged-plugins"
    listing_backup.restore(archive, restored, PHRASE)
    (restored / "plugin_manager.py").touch()
    from services.plugin_staging import PluginStaging
    restored_state = PluginStaging(restored).snapshot()
    assert restored_state["модули"][0]["целостность"] == "проверена"
    assert restored_state["модули"][0]["подпись_издателя"] == "подтверждена"


def test_listing_backup_rejects_staged_plugin_package_hash_mismatch(tmp_path):
    project = project_with_data(tmp_path)
    add_staged_plugin(project)
    registry = project / "var" / "plugin-staging" / "plugins.sqlite3"
    with closing(sqlite3.connect(registry)) as db, db:
        db.execute("UPDATE plugin_versions SET package=?", (b"modified plugin bytes",))

    archive = tmp_path / "invalid-staged-plugin.scbkp"
    with pytest.raises(runtime_backup.RuntimeBackupError, match="подготовленных плагинов"):
        listing_backup.create(project, archive, PHRASE)
    assert not archive.exists()


def test_listing_backup_rejects_custom_plugin_registry_triggers(tmp_path):
    project = project_with_data(tmp_path)
    add_staged_plugin(project)
    registry = project / "var" / "plugin-staging" / "plugins.sqlite3"
    with closing(sqlite3.connect(registry)) as db, db:
        db.execute(
            "CREATE TRIGGER unexpected_plugin_trigger AFTER INSERT ON plugin_current "
            "BEGIN SELECT 1; END"
        )

    archive = tmp_path / "unexpected-plugin-trigger.scbkp"
    with pytest.raises(runtime_backup.RuntimeBackupError, match="подготовленных плагинов"):
        listing_backup.create(project, archive, PHRASE)
    assert not archive.exists()


@pytest.mark.parametrize(
    "state,result_json",
    [("unknown", None), ("done", "not-json")],
)
def test_listing_backup_rejects_invalid_plugin_event_receipts(tmp_path, state, result_json):
    project = project_with_data(tmp_path)
    add_plugin_event_receipt(project, state=state, result_json=result_json)

    archive = tmp_path / "invalid-plugin-receipts.scbkp"
    with pytest.raises(runtime_backup.RuntimeBackupError, match="событий плагинов"):
        listing_backup.create(project, archive, PHRASE)
    assert not archive.exists()


def test_store_backup_restores_faq_draft_and_original_revision(tmp_path):
    project = project_with_data(tmp_path)
    original = {"version": 1, "entries": [{"id": "delivery", "product_id": "p", "approved": True,
                "questions": {"ru": ["Как получить?"]}, "answers": {"ru": "Ответ"}}]}
    baseline = BuyerKnowledge(original, ["p"])
    store = BuyerFaqStaging(project)
    initial = store.operate({"action": "status"}, ["p"], baseline)
    saved = store.operate({"action": "delete", "id": "delivery", "revision": initial["revision"]}, ["p"], baseline)
    runtime = store_runtime(tmp_path)
    archive = tmp_path / "store-faq.scbkp"
    runtime_backup.create_coordinated_store_backup(runtime, archive, PHRASE, nullcontext, project_dir=project)
    restored = tmp_path / "restored-faq"
    runtime_backup.restore_backup(archive, restored, PHRASE)
    (restored / "listing_snapshots.py").touch()
    assert BuyerFaqStaging(restored).operate({"action": "status"}, ["p"], baseline) == saved
    assert saved["document"]["entries"] == []
    assert "Ответ".encode("utf-8") not in archive.read_bytes()


@pytest.mark.parametrize("table", ["draft", "base"])
def test_faq_backup_rejects_invalid_draft_content(tmp_path, table):
    project = project_with_data(tmp_path)
    store = BuyerFaqStaging(project)
    status = store.operate({"action": "status"}, ["p"])
    store.operate({"action": "upsert", "revision": status["revision"], "entry": {
        "id": "a", "product_id": "p", "approved": True,
        "questions": {"ru": ["Вопрос?"]}, "answers": {"ru": "Ответ"}}}, ["p"])
    path = project / "var" / "buyer-faq-staging.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(f"UPDATE {table} SET document='{{}}'")
    with pytest.raises(runtime_backup.RuntimeBackupError, match="содержимое"):
        listing_backup.create(project, tmp_path / "bad.scb", PHRASE)
    assert not (tmp_path / "bad.scb").exists()


def test_failed_initial_faq_edit_leaves_a_backup_compatible_store(tmp_path):
    project = project_with_data(tmp_path)
    store = BuyerFaqStaging(project)
    with pytest.raises(ValueError):
        store.operate({"action": "delete", "id": "missing", "revision": "stale"}, ["p"])
    archive = tmp_path / "empty-draft.scb"
    assert listing_backup.create(project, archive, PHRASE)["files"] == 3


def test_listing_backup_rejects_changed_or_corrupt_database(tmp_path, monkeypatch):
    project = project_with_data(tmp_path)
    original = runtime_backup._copy_sqlite_bytes
    changed = False

    def copy_and_change(path, deadline):
        nonlocal changed
        data = original(path, deadline)
        if not changed:
            changed = True
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("UPDATE rules SET revision='changed'")
        return data

    monkeypatch.setattr(runtime_backup, "_copy_sqlite_bytes", copy_and_change)
    with pytest.raises(runtime_backup.RuntimeBackupError, match="изменились"):
        listing_backup.create(project, tmp_path / "backup.scb", PHRASE)
    assert not (tmp_path / "backup.scb").exists()


def test_listing_backup_rejects_concurrent_publisher_trust_change(tmp_path, monkeypatch):
    project = project_with_data(tmp_path)
    add_staged_plugin(project)
    trust_db = project / "var" / "plugin-staging" / "trusted-publishers.sqlite3"
    original = runtime_backup._copy_sqlite_bytes
    changed = False

    def copy_and_change(path, deadline):
        nonlocal changed
        data = original(path, deadline)
        if path == trust_db and not changed:
            changed = True
            with closing(sqlite3.connect(trust_db)) as db, db:
                db.execute("UPDATE trusted_publishers SET label='Изменено во время снимка'")
        return data

    monkeypatch.setattr(runtime_backup, "_copy_sqlite_bytes", copy_and_change)
    archive = tmp_path / "publisher-trust-changed.scb"
    with pytest.raises(runtime_backup.RuntimeBackupError, match="изменились"):
        listing_backup.create(project, archive, PHRASE)
    assert changed and not archive.exists()


def test_listing_backup_rejects_foreign_members(tmp_path):
    archive = tmp_path / "foreign.scb"
    runtime_backup._publish_archive(archive, PHRASE, runtime_backup._archive_contents([("other.txt", b"test")]))
    with pytest.raises(runtime_backup.RuntimeBackupError, match="посторонние"):
        listing_backup.restore(archive, tmp_path / "restored", PHRASE)
    assert not (tmp_path / "restored").exists()


def test_listing_backup_includes_committed_wal_and_rejects_invalid_rule(tmp_path):
    project = project_with_data(tmp_path)
    path = project / "var" / "listing-rules.sqlite3"
    with closing(sqlite3.connect(path)) as writer:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        writer.execute("UPDATE rules SET revision=revision")
        writer.commit()
        archive = tmp_path / "wal.scb"
        assert listing_backup.create(project, archive, PHRASE)["files"] == 2
        assert listing_backup.verify(archive, PHRASE)["files"] == 2
        writer.execute("UPDATE rules SET revision='invalid'")
        writer.commit()
        with pytest.raises(runtime_backup.RuntimeBackupError, match="содержимое"):
            listing_backup.create(project, tmp_path / "bad.scb", PHRASE)
        assert not (tmp_path / "bad.scb").exists()


def add_plugin_settings(project, *, raw='{"enabled":true,"limit":3,"mode":"short"}'):
    (project / "plugin_manager.py").touch(exist_ok=True)
    folder = project / "var" / "plugin-staging"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "plugin-settings.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE settings(name TEXT NOT NULL,version TEXT NOT NULL,checksum TEXT NOT NULL,
                revision INTEGER NOT NULL,values_json TEXT NOT NULL,updated_at REAL NOT NULL,
                PRIMARY KEY(name,version,checksum));
            CREATE TABLE audit(id INTEGER PRIMARY KEY,name TEXT NOT NULL,version TEXT NOT NULL,
                checksum TEXT NOT NULL,revision INTEGER NOT NULL,created_at REAL NOT NULL);
            PRAGMA user_version=1;
        """)
        db.execute("INSERT INTO settings VALUES(?,?,?,?,?,?)", ("demo", "1.2.3", "a" * 64, 1, raw, 123.5))
        db.execute("INSERT INTO audit(name,version,checksum,revision,created_at) VALUES(?,?,?,?,?)",
                   ("demo", "1.2.3", "a" * 64, 1, 123.5))
        db.commit()
    return path


def test_listing_backup_restores_plugin_settings_and_audit(tmp_path):
    project = project_with_data(tmp_path)
    path = add_plugin_settings(project)
    archive = tmp_path / "plugin-settings.scbkp"
    listing_backup.create(project, archive, PHRASE)
    members, _ = runtime_backup._archive_members(runtime_backup._decrypt_backup(archive, PHRASE))
    assert "var/plugin-staging/plugin-settings.sqlite3" in {name for name, _ in members}
    restored = tmp_path / "restored-settings"
    listing_backup.restore(archive, restored, PHRASE)
    for candidate in (path, restored / "var" / "plugin-staging" / path.name):
        with closing(sqlite3.connect(candidate)) as db:
            assert db.execute("SELECT name,version,checksum,revision,values_json FROM settings").fetchone() == (
                "demo", "1.2.3", "a" * 64, 1, '{"enabled":true,"limit":3,"mode":"short"}'
            )
            assert db.execute("SELECT count(*) FROM audit").fetchone()[0] == 1


@pytest.mark.parametrize("raw", [
    '{"enabled":true,"enabled":false}', '{"token":"secret"}', '{"limit":1000000001}',
    '{"limit":1.5}', '{"mode":[]}', '{"mode":"bad\\nvalue"}', '[]',
    '{"mode":"' + "x" * 8193 + '"}',
])
def test_plugin_settings_backup_rejects_invalid_values(tmp_path, raw):
    project = project_with_data(tmp_path)
    path = add_plugin_settings(project, raw=raw)
    with pytest.raises(runtime_backup.RuntimeBackupError):
        listing_backup._validate_plugin_settings(path.read_bytes())


@pytest.mark.parametrize("damage", ["version", "columns", "checksum", "audit", "trigger"])
def test_plugin_settings_backup_rejects_corruption(tmp_path, damage):
    project = project_with_data(tmp_path)
    path = add_plugin_settings(project)
    with closing(sqlite3.connect(path)) as db:
        if damage == "version":
            db.execute("PRAGMA user_version=2")
        elif damage == "columns":
            db.execute("ALTER TABLE settings ADD COLUMN extra TEXT")
        elif damage == "checksum":
            db.execute("UPDATE settings SET checksum='invalid'")
        elif damage == "audit":
            db.execute("UPDATE audit SET revision=2")
        else:
            db.execute("CREATE TRIGGER unexpected AFTER INSERT ON settings BEGIN SELECT 1; END")
        db.commit()
    with pytest.raises(runtime_backup.RuntimeBackupError):
        listing_backup._validate_plugin_settings(path.read_bytes())


def test_plugin_settings_backup_rejects_orphan_sidecar_and_output_collisions(tmp_path):
    project = project_with_data(tmp_path)
    path = add_plugin_settings(project)
    for suffix in ("", "-wal", "-shm", "-journal"):
        with pytest.raises(runtime_backup.RuntimeBackupError):
            listing_backup.create(project, tmp_path / (path.name + suffix), PHRASE)
    path.unlink()
    path.with_name(path.name + "-wal").write_bytes(b"synthetic orphan")
    with pytest.raises(runtime_backup.RuntimeBackupError):
        listing_backup.create(project, tmp_path / "orphan.scbkp", PHRASE)

def test_local_ai_settings_backup_restores_model_and_revision(tmp_path):
    from services.local_ai_settings import LocalAISettings

    project = project_with_data(tmp_path)
    (project / "bot.py").touch()
    (project / "listing_snapshots.py").unlink()
    settings = LocalAISettings(project)
    saved = settings.save("qwen3:8b", settings.read()["revision"])
    archive = tmp_path / "ai.scbkp"
    listing_backup.create(project, archive, PHRASE)
    members, _ = runtime_backup._archive_members(runtime_backup._decrypt_backup(archive, PHRASE))
    assert "var/local-ai-settings.sqlite3" in {name for name, _ in members}
    restored = tmp_path / "restored-ai"
    listing_backup.restore(archive, restored, PHRASE)
    (restored / "bot.py").touch()
    assert LocalAISettings(restored).read() == saved


@pytest.mark.parametrize("damage", ["version", "columns", "model", "revision", "trigger"])
def test_local_ai_settings_backup_rejects_corruption(tmp_path, damage):
    from services.local_ai_settings import LocalAISettings

    project = project_with_data(tmp_path)
    (project / "bot.py").touch()
    settings = LocalAISettings(project)
    settings.save("qwen3:8b", settings.read()["revision"])
    path = project / "var" / "local-ai-settings.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        if damage == "version":
            db.execute("PRAGMA user_version=2")
        elif damage == "columns":
            db.execute("ALTER TABLE settings ADD COLUMN extra TEXT")
        elif damage == "model":
            db.execute("UPDATE settings SET model='model:cloud'")
        elif damage == "revision":
            db.execute("UPDATE settings SET revision='invalid'")
        else:
            db.execute("CREATE TRIGGER unexpected AFTER INSERT ON settings BEGIN SELECT 1; END")
    with pytest.raises(runtime_backup.RuntimeBackupError, match="локального AI"):
        listing_backup.create(project, tmp_path / "bad.scbkp", PHRASE)


def test_local_ai_settings_backup_rejects_sidecars_and_output_collision(tmp_path):
    from services.local_ai_settings import LocalAISettings

    project = project_with_data(tmp_path)
    (project / "bot.py").touch()
    settings = LocalAISettings(project)
    settings.save(None, settings.read()["revision"])
    path = project / "var" / "local-ai-settings.sqlite3"
    for suffix in ("", "-wal", "-shm", "-journal"):
        with pytest.raises(runtime_backup.RuntimeBackupError):
            listing_backup.create(project, tmp_path / (path.name + suffix), PHRASE)
    path.unlink()
    path.with_name(path.name + "-wal").write_bytes(b"synthetic orphan")
    with pytest.raises(runtime_backup.RuntimeBackupError, match="без базы"):
        listing_backup.create(project, tmp_path / "orphan.scbkp", PHRASE)


def test_listing_storage_accepts_installed_project_marker_only(tmp_path):
    from services.listing_storage import listing_storage_path

    with pytest.raises(ValueError):
        listing_storage_path(tmp_path, "pricing-rules.sqlite3", create=True)
    (tmp_path / "bot.py").touch()
    assert listing_storage_path(tmp_path, "pricing-rules.sqlite3", create=True).parent == tmp_path / "var"
    with pytest.raises(ValueError):
        listing_storage_path(tmp_path, "other.sqlite3", create=True)
