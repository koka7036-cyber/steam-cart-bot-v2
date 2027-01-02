"""Совместное восстановление профиля продавца и незавершённой выдачи на синтетике."""
from contextlib import nullcontext
from decimal import Decimal
import errno
import json
import sqlite3

import pytest

import runtime_backup
from services.listing_rules import ListingRuleStore
from services.seller_operations import ObservationStore
from services.seller_studio import SellerStudio
from services.seller_workspace import SellerWorkspace, initialize_workspace
from services.seller_state_backup import _TABLE_SQL, SELLER_FILES, validate_seller_state
from services.seller_supplier_catalogs import SupplierCatalogStore
from services.seller_financial_ledger import _open as open_financial_ledger, _validate as validate_financial
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.supplier_delivery_vault import ЗашифрованноеХранилищеВыдачи
from services.supplier_littlefox_decoder import ДекодерПоставкиLittleFox
from services.trading_core import Заказ, СостояниеЗаказа
from supplier_model import ТоварПоставщика
from supplier_purchase import собрать_план_закупки
from supplier_purchase_journal import SQLiteЖурналЗакупок
from tests.fakes.supplier import ЛокальнаяЗакупка, ЛокальныйПоставщик
from tests.fakes.supplier_shop import ЛокальнаяИнтеграцияПоставщика


def test_seller_backup_replay_preserves_mapping_and_never_reissues(tmp_path, monkeypatch):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    (project / "bot.py").write_text("# synthetic", encoding="utf-8")
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (runtime / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    SQLiteТорговоеХранилище(runtime / "trading_core.sqlite3")
    workspace = SellerWorkspace(root, isolated=True)
    workspace.save_settings("Тестовый магазин", "RUB", 123)
    workspace.plugins().set_enabled("playerok", False, True)
    catalogs = SupplierCatalogStore(root)
    catalogs.replace("littlefox", {"count": 1, "currency": "RUB", "offers": [
        {"id": "42", "name": "Тест", "price": "199", "stock": 2}]})
    catalogs.mark_failed("littlefox")
    # Синтетическая запись проверяет только сохранение формата журнала.
    financial = validate_financial(dict(platform="FunPay", order_id="order-1", product="Тест", revenue="300",
                                        cost="199", commission="10", currency="RUB", refunds="0",
                                        expenses="0", evidence="synthetic-proof"))
    with open_financial_ledger(root, write=True) as db:
        db.execute("INSERT INTO sales VALUES(?,?,?)", ("FunPay", "order-1", json.dumps(financial)))
        db.execute("INSERT INTO history(platform,order_id,payload) VALUES(?,?,?)",
                   ("FunPay", "order-1", json.dumps(financial)))
    with workspace.accounts()._db(True) as db:
        db.execute("INSERT INTO accounts(id,platform,label,owner) VALUES(?,?,?,?)",
                   ("a" * 32, "Playerok", "Тест", "owner-original"))
        db.execute("INSERT INTO account_polling VALUES(?)", ("a" * 32,))
    workspace.operations().sandbox_queue("seed")
    studio = SellerStudio(workspace)
    draft = dict(source="local", offer="sandbox-queue-product", lot="sandbox-queue-product:FunPay",
                 name="Тест", description="Описание", price="3", fee="0", margin="10", quantity=1)
    proposal = studio.save(draft, True)[0]
    rules = ListingRuleStore(root)
    rules.change({"source_category": "Тест", "platform": "FunPay", "category": "Тест",
                  "templates": {"ru": {"title": "{name}", "description": "{delivery}"},
                                "en": {"title": "{name}", "description": "{delivery}"}}}, None)
    observations = ObservationStore(root)
    observations.bind_playerok_account("primary", "owner-original")

    provider = ЛокальныйПоставщик([ТоварПоставщика("Тест", "42", "Карта", Decimal("199"), "RUB", 2)])
    posts = []
    original = provider.создать_заказ

    def create_once(plan):
        posts.append(plan.ключ_идемпотентности)
        return original(plan)

    monkeypatch.setattr(provider, "создать_заказ", create_once)
    now = [100.0]
    purchase = ЛокальнаяЗакупка(provider, SQLiteЖурналЗакупок(tmp_path / "fake-purchase.sqlite3", clock=lambda: now[0]))
    plan = собрать_план_закупки(ключ_идемпотентности="fake-purchase-1", товар_id=42, количество=1,
                             цена_единицы_коп=19900, доступно=2, максимум_итого_коп=19900,
                             client_order_id="paid-order-1")
    purchase.создать(plan)
    now[0] += 5
    core = SQLiteТорговоеХранилище(root / "trading_core.sqlite3")

    def vault(store):
        return ЗашифрованноеХранилищеВыдачи(store, keyring={"test-v1": b"K" * 32},
                                           текущий_ключ_id="test-v1", проверить_доступ=lambda *_: True)

    def replenish(store):
        return ЛокальнаяИнтеграцияПоставщика(purchase, vault(store), "steam-set", товар_поставщика_id=42,
                                             декодер=ДекодерПоставкиLittleFox(товар_поставщика_id=42)
                                             ).восстановить_и_пополнить(plan.ключ_идемпотентности)

    replenish(core)
    order = Заказ("FakeMarket", "paid-order-1", "steam-set", 1, СостояниеЗаказа.ОПЛАЧЕН, "paid-event-1")
    reservation = core.создать(order, 1)
    attempt, first = core.начать_выдачу(order, reservation.идентификатор, "delivery-1")
    assert first
    before_rules = rules.list()
    before_products = (root / "products.json").read_bytes()
    archive = tmp_path / "backup.scbkp"
    phrase = "synthetic-backup-passphrase-32-characters"
    runtime_backup.create_coordinated_store_backup(runtime, archive, phrase, nullcontext,
                                                   project_dir=project, workspace_dir=root)
    restored_root = tmp_path / "restored"
    runtime_backup.restore_backup(archive, restored_root, phrase, seller_sandbox=True)
    restored = restored_root / "seller-workspace"

    assert (restored / "products.json").read_bytes() == before_products
    assert (restored / ".steam-cart-workspace").read_text(encoding="utf-8") == "steam-cart-workspace-sandbox-v1"
    assert initialize_workspace(restored, isolated=True) == restored
    with pytest.raises(ValueError):
        initialize_workspace(restored, isolated=False)
    with sqlite3.connect(restored / "var" / "seller-accounts.sqlite3") as db:
        assert db.execute("SELECT count(*) FROM account_polling").fetchone()[0] == 0
    with sqlite3.connect(root / "var" / "seller-accounts.sqlite3") as db:
        assert db.execute("SELECT count(*) FROM account_polling").fetchone()[0] == 1
    assert ListingRuleStore(restored).list() == before_rules
    restored_workspace = SellerWorkspace(restored, isolated=True)
    assert restored_workspace.settings() == workspace.settings()
    assert not restored_workspace.plugins().host.is_enabled("playerok")
    assert SupplierCatalogStore(restored).load("littlefox") == catalogs.load("littlefox")
    with sqlite3.connect(restored / "var" / "seller-financial-ledger.sqlite3") as db:
        assert json.loads(db.execute("SELECT payload FROM sales").fetchone()[0]) == financial
        assert db.execute("SELECT count(*) FROM history").fetchone()[0] == 1
    assert SellerStudio(restored_workspace).list() == [proposal]
    lots = SellerStudio(restored_workspace).sources()["lots"]
    assert any(lot["id"] == "sandbox-queue-product:FunPay" and lot["listing"] == "900004"
               and lot["product_id"] == "sandbox-queue-product" for lot in lots)
    reopened = SQLiteТорговоеХранилище(restored / "trading_core.sqlite3")
    assert reopened.получить_резерв_заказа("FakeMarket", "paid-order-1") == reservation
    assert reopened.получить_выдачу_заказа("FakeMarket", "paid-order-1") == attempt

    def units():
        with sqlite3.connect(restored / "trading_core.sqlite3") as db:
            return db.execute("SELECT unit_id,product_id,state FROM inventory_units WHERE product_id='steam-set' ORDER BY unit_id").fetchall()

    imported_units = units()
    assert len(imported_units) == 1 and imported_units[0][1] == "steam-set"
    assert imported_units[0][0] in reservation.единицы
    restored_observations = ObservationStore(restored)
    with pytest.raises(ValueError) as error:
        restored_observations.bind_playerok_account("primary", "owner-changed")
    assert "owner-original" not in str(error.value) and "owner-changed" not in str(error.value)
    restored_observations.bind_playerok_account("primary", "owner-original")

    # Повторное получение уже выданной поставщиком записи не добавляет единицы.
    now[0] += 5
    replenish(reopened)
    assert units() == imported_units
    assert reopened.получить_резерв_заказа("FakeMarket", "paid-order-1") == reservation
    replay, allowed = reopened.начать_выдачу(order, reservation.идентификатор, "delivery-1")
    assert replay == attempt and not allowed
    assert provider.количество_заказов == len(posts) == 1
    assert reopened.проверить_целостность().здорово
    assert b"FAKE-DELIVERY-000001" not in (restored / "trading_core.sqlite3").read_bytes()
    restored_workspace.close()
    workspace.close()


@pytest.mark.parametrize("filename", [
    "vault-settings.json", "telegram-state.json",
])
def test_unsupported_seller_state_fails_closed(tmp_path, filename):
    workspace = initialize_workspace(tmp_path / "profile", isolated=True)
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (runtime / name).write_text('{"orders":{}}' if name == "playerok_orders.json" else "{}", encoding="utf-8")
    SQLiteТорговоеХранилище(runtime / "trading_core.sqlite3")
    path = workspace / filename
    path.write_bytes(b"not read or included")
    archive = tmp_path / "backup.scbkp"
    with pytest.raises(runtime_backup.RuntimeBackupError, match="неподдерживаемые"):
        runtime_backup.create_coordinated_store_backup(runtime, archive, "synthetic-backup-passphrase-32-characters",
                                                       nullcontext, workspace_dir=workspace)
    assert not archive.exists() and path.read_bytes() == b"not read or included"


def test_seller_workspace_cannot_be_runtime_root(tmp_path):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    archive = tmp_path / "backup.scbkp"
    with pytest.raises(runtime_backup.RuntimeBackupError, match="должны быть разделены"):
        runtime_backup.create_coordinated_store_backup(root, archive, "synthetic-backup-passphrase-32-characters",
                                                       nullcontext, workspace_dir=root)
    assert not archive.exists()


@pytest.mark.parametrize("before,after", [
    ("PRIMARY KEY(source,order_id)", ""),
    ("status TEXT NOT NULL", "status TEXT"),
    ("PRIMARY KEY(source,order_id)", "PRIMARY KEY(source,order_id) ON CONFLICT REPLACE"),
])
def test_forged_seller_schema_rejected(before, after):
    name = "seller-observations.sqlite3"
    with sqlite3.connect(":memory:") as db:
        for table in sorted(SELLER_FILES[name]):
            definition = _TABLE_SQL[table]
            if table == "observations":
                definition = definition.replace(", " + before, "") if not after else definition.replace(before, after)
                if before == "status TEXT NOT NULL":
                    definition = _TABLE_SQL[table].replace(before, after)
            db.execute(f"CREATE TABLE {table} ({definition})")
        data = db.serialize()
    with pytest.raises(runtime_backup.RuntimeBackupError, match="Хранилище продавца"):
        validate_seller_state(name, data)


def test_extra_index_on_seller_state_rejected():
    name = "seller-accounts.sqlite3"
    with sqlite3.connect(":memory:") as db:
        for table in sorted(SELLER_FILES[name]):
            db.execute(f"CREATE TABLE {table} ({_TABLE_SQL[table]})")
        db.execute("CREATE INDEX unexpected ON accounts(label)")
        data = db.serialize()
    with pytest.raises(runtime_backup.RuntimeBackupError, match="Хранилище продавца"):
        validate_seller_state(name, data)


@pytest.mark.parametrize("name,table,values", [
    ("seller-builtin-plugins.sqlite3", "builtin_plugin_state", ("playerok", "1.0.0", 0, '{"token":"secret"}')),
    ("seller-supplier-catalog.sqlite3", "catalogs", ("littlefox", '{"token":"secret"}', "2026-01-01T00:00:00+00:00", 1)),
    ("seller-financial-ledger.sqlite3", "sales", ("FunPay", "order-1", '{"token":"secret"}')),
])
def test_seller_state_rejects_unexpected_payloads(name, table, values):
    with sqlite3.connect(":memory:") as db:
        for item in sorted(SELLER_FILES[name]):
            db.execute(f"CREATE TABLE {item} ({_TABLE_SQL[item]})")
        placeholders = ",".join("?" for _ in values)
        db.execute(f"INSERT INTO {table} VALUES({placeholders})", values)
        data = db.serialize()
    with pytest.raises(runtime_backup.RuntimeBackupError, match="Хранилище продавца") as error:
        validate_seller_state(name, data)
    assert "secret" not in str(error.value)


def test_restore_refuses_link_in_destination_parent(tmp_path):
    actual = tmp_path / "outside"
    actual.mkdir()
    link = tmp_path / "linked"
    try:
        link.symlink_to(actual, target_is_directory=True)
    except NotImplementedError as exc:
        pytest.skip("Ссылки на каталоги недоступны: нет прав или поддержки")
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314 or exc.errno in (errno.EACCES, errno.EPERM, errno.ENOTSUP):
            pytest.skip("Ссылки на каталоги недоступны: нет прав или поддержки")
        raise
    archive = tmp_path / "synthetic.scbkp"
    archive.write_bytes(b"not an archive")
    with pytest.raises(runtime_backup.RuntimeBackupError, match="link or is not local"):
        runtime_backup.restore_backup(archive, link / "new-profile", "synthetic-backup-passphrase-32-characters")
    assert not (actual / "new-profile").exists()
