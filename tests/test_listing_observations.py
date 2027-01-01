from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import sqlite3

import pytest

import services.listing_observations as store
from listing_snapshots import ListingSnapshot, reconcile_listing_preview


@pytest.fixture
def project(tmp_path):
    (tmp_path / "listing_snapshots.py").touch()
    return tmp_path


def snapshot(platform="FunPay", identity="123", at=None, **changes):
    row = {"id": identity, "title": "Карты", "category": "10", "description": "Описание",
           "price": None, "currency": None, "quantity": None, **changes}
    return ListingSnapshot(platform, at or datetime.now(timezone.utc), False, (row,))


def test_observations_are_explicit_and_scoped(project):
    keys = (("FunPay", "123"), ("Playerok", "item-1"))
    assert store.load_listing_observations(project, keys) == {}
    assert not (project / "var").exists()
    first = snapshot()
    second = snapshot("Playerok", "item-1")
    assert store.save_listing_observations(project, first, ("123",)) == 1
    assert store.save_listing_observations(project, second, ("item-1",)) == 1
    assert store.save_listing_observations(project, first, ("123",)) == 0
    assert store.save_listing_observations(project, snapshot(at=first.captured_at - timedelta(seconds=1)), ("123",)) == 0
    loaded = store.load_listing_observations(project, keys[:1])
    assert set(loaded) == {keys[0]}
    assert loaded[keys[0]] == first
    assert set(store.load_listing_observations(project, keys)) == set(keys)


def test_reconcile_uses_newest_per_id_and_keeps_unknown_fields(project):
    now = datetime.now(timezone.utc)
    observed = snapshot(at=now - timedelta(minutes=1))
    store.save_listing_observations(project, observed, ("123",))
    observations = store.load_listing_observations(project, (("FunPay", "123"),))
    manual = ListingSnapshot("FunPay", now - timedelta(hours=1), True, ())
    row = {"platform": "FunPay", "binding": "123", "title": "Карты", "category": "10",
           "description": "Описание", "price": "20", "currency": "RUB", "lots": 1}
    preview = {"rows": [row, {**row, "binding": "456"}]}
    result = reconcile_listing_preview(preview, (manual,), now=now, observations=observations)
    check = result["rows"][0]["snapshot_check"]
    assert check["unverified"] == ["price", "currency", "quantity"]
    assert check["differences"] == []
    assert result["rows"][1]["snapshot_check"]["state"] == "лот отсутствует в полном снимке"
    newer_manual = ListingSnapshot("FunPay", now, True, ())
    result = reconcile_listing_preview(preview, (newer_manual,), now=now, observations=observations)
    assert result["rows"][0]["snapshot_check"]["state"] == "лот отсутствует в полном снимке"
    stale = reconcile_listing_preview(preview, (), now=now + timedelta(days=2), observations=observations)
    assert "устарел" in stale["rows"][0]["snapshot_check"]["state"]


def test_funpay_price_and_quantity_survive_storage_and_reconcile(project):
    observed = snapshot(price=Decimal("20.50"), currency="RUB", quantity=3)
    store.save_listing_observations(project, observed, ("123",))
    loaded = store.load_listing_observations(project, (("FunPay", "123"),))
    assert loaded[("FunPay", "123")] == observed
    row = {"platform": "FunPay", "binding": "123", "title": "Карты", "category": "10",
           "description": "Описание", "price": "20.50", "currency": "RUB", "lots": 3}
    check = reconcile_listing_preview({"rows": [row]}, (), observations=loaded)["rows"][0]["snapshot_check"]
    assert check["unverified"] == [] and check["differences"] == []
    with pytest.raises(ValueError):
        store.save_listing_observations(project, snapshot("Playerok", "item", price="20", currency="RUB"), ("item",))


def test_playerok_status_roundtrip_and_staleness(project):
    observed = snapshot("Playerok", "item-1", playerok_status="BLOCKED")
    store.save_listing_observations(project, observed, ("item-1",))
    loaded = store.load_listing_observations(project, (("Playerok", "item-1"),))
    assert loaded[("Playerok", "item-1")] == observed
    row = {"platform": "Playerok", "binding": "item-1", "title": "Карты", "category": "10",
           "description": "Описание", "price": "20", "currency": "RUB", "lots": 1}
    check = reconcile_listing_preview({"rows": [row]}, (), observations=loaded)["rows"][0]["snapshot_check"]
    assert check["playerok_status"] == "Заблокирован"
    assert "причину блокировки" in check["playerok_attention"]
    stale = reconcile_listing_preview({"rows": [row]}, (), observations=loaded,
                                      now=observed.captured_at + timedelta(days=2))
    assert "playerok_status" not in stale["rows"][0]["snapshot_check"]
    assert "playerok_attention" not in stale["rows"][0]["snapshot_check"]


@pytest.mark.parametrize("platform,status", [("Playerok", "UNKNOWN"), ("Playerok", None), ("FunPay", "APPROVED")])
def test_rejects_invalid_status_observations(project, platform, status):
    with pytest.raises(ValueError):
        store.save_listing_observations(project, snapshot(platform, "123", playerok_status=status), ("123",))


@pytest.mark.parametrize("changes", [{"price": "1"}, {"quantity": True}, {"quantity": -1}, {"currency": "RUB"},
                                     {"token": "secret"}, {"id": "456"}])
def test_rejects_unverified_fields_and_unbound_ids(project, changes):
    with pytest.raises(ValueError):
        store.save_listing_observations(project, snapshot(**changes), ("123",))
    assert not (project / "var").exists()


def test_rejects_future_complete_and_naive_snapshots(project):
    item = snapshot()
    for bad in (ListingSnapshot(item.platform, item.captured_at, True, item.listings),
                snapshot(at=datetime.now(timezone.utc) + timedelta(hours=1)),
                snapshot(at=datetime.now())):
        with pytest.raises(ValueError):
            store.save_listing_observations(project, bad, ("123",))
    assert not (project / "var").exists()


def test_capacity_failure_rolls_back_whole_batch(project, monkeypatch):
    monkeypatch.setattr(store, "_LIMIT", 1)
    store.save_listing_observations(project, snapshot(), ("123",))
    with pytest.raises(ValueError):
        store.save_listing_observations(project, snapshot(identity="456"), ("456",))
    assert set(store.load_listing_observations(project, (("FunPay", "123"), ("FunPay", "456")))) == {("FunPay", "123")}


def test_concurrent_updates_keep_newest(project):
    now = datetime.now(timezone.utc)
    samples = [snapshot(at=now - timedelta(seconds=i), title=str(i)) for i in range(8)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda item: store.save_listing_observations(project, item, ("123",)), samples))
    assert store.load_listing_observations(project, (("FunPay", "123"),))[("FunPay", "123")] == samples[0]


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("missing", [False, True])
def test_equal_timestamp_conflicts_invalidate_until_newer_observation(project, reverse, missing):
    at = datetime.now(timezone.utc)
    first = snapshot(at=at, title="Первый")
    second = (ListingSnapshot("FunPay", at, False, ()) if missing
              else snapshot(at=at, title="Второй"))
    samples = (second, first) if reverse else (first, second)
    key = ("FunPay", "123")
    assert store.save_listing_observations(project, samples[0], ("123",)) == 1
    store.save_listing_observations(project, samples[1], ("123",))
    invalid = ListingSnapshot("FunPay", at, False, ())
    assert store.load_listing_observations(project, (key,))[key] == invalid
    assert store.save_listing_observations(project, first, ("123",)) == 0
    assert store.save_listing_observations(project, snapshot(at=at - timedelta(seconds=1)), ("123",)) == 0
    assert store.load_listing_observations(project, (key,))[key] == invalid
    newer = snapshot(at=at + timedelta(seconds=1), title="Актуальный")
    assert store.save_listing_observations(project, newer, ("123",)) == 1
    assert store.load_listing_observations(project, (key,))[key] == newer


def test_equal_timestamp_identical_payload_is_idempotent_regardless_of_key_order(project):
    at = datetime.now(timezone.utc)
    fields = {"title": "Карты", "description": None}
    first = snapshot(at=at, localized={"ru": fields, "en": fields})
    second = snapshot(at=at, localized={"en": fields, "ru": fields})
    assert store.save_listing_observations(project, first, ("123",)) == 1
    assert store.save_listing_observations(project, second, ("123",)) == 0
    assert store.load_listing_observations(project, (("FunPay", "123"),))[("FunPay", "123")] == first


def test_equal_timestamp_equivalent_prices_do_not_invalidate(project):
    at = datetime.now(timezone.utc)
    first = snapshot(at=at, price=Decimal("20.0"), currency="RUB")
    second = snapshot(at=at, price=Decimal("20.00"), currency="RUB")
    assert store.save_listing_observations(project, first, ("123",)) == 1
    assert store.save_listing_observations(project, second, ("123",)) == 0
    assert store.load_listing_observations(project, (("FunPay", "123"),))[("FunPay", "123")] == first


def test_concurrent_equal_timestamp_conflicts_remain_invalid(project):
    at = datetime.now(timezone.utc)
    samples = [snapshot(at=at, title=str(i)) for i in range(8)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda item: store.save_listing_observations(project, item, ("123",)), samples))
    key = ("FunPay", "123")
    assert store.load_listing_observations(project, (key,))[key] == ListingSnapshot("FunPay", at, False, ())


def test_missing_playerok_result_invalidates_only_requested_bindings(project):
    now = datetime.now(timezone.utc)
    old = snapshot("Playerok", "item-1", at=now - timedelta(minutes=2))
    other = snapshot("Playerok", "item-2", at=now - timedelta(minutes=2))
    store.save_listing_observations(project, old, ("item-1",))
    store.save_listing_observations(project, other, ("item-2",))
    missing = ListingSnapshot("Playerok", now, False, ())
    assert store.save_listing_observations(project, missing, ("item-1",)) == 1
    assert store.save_listing_observations(project, old, ("item-1",)) == 0
    keys = (("Playerok", "item-1"), ("Playerok", "item-2"))
    observations = store.load_listing_observations(project, keys)
    assert observations[keys[0]] == missing
    assert observations[keys[1]] == other
    row = {"platform": "Playerok", "binding": "item-1", "title": "Карты", "category": "10",
           "description": "Описание", "price": "20", "currency": "RUB", "lots": 1}
    result = reconcile_listing_preview({"rows": [row]}, (), now=now, observations=observations)
    assert result["rows"][0]["snapshot_check"]["state"] == "лот не подтверждён при последней сверке"
    restored = snapshot("Playerok", "item-1", at=now + timedelta(seconds=1))
    assert store.save_listing_observations(project, restored, ("item-1",)) == 1
    assert store.load_listing_observations(project, keys)[keys[0]] == restored


def test_missing_results_require_valid_requested_ids(project):
    missing = ListingSnapshot("Playerok", datetime.now(timezone.utc), False, ())
    with pytest.raises(ValueError):
        store.save_listing_observations(project, missing, ("../invalid",))
    assert not (project / "var").exists()


def test_corrupt_database_is_not_replaced(project):
    folder = project / "var"
    folder.mkdir()
    path = folder / "listing-observations.sqlite3"
    path.write_bytes(b"not a database")
    with pytest.raises(sqlite3.DatabaseError):
        store.load_listing_observations(project, (("FunPay", "123"),))
    with pytest.raises(sqlite3.DatabaseError):
        store.save_listing_observations(project, snapshot(), ("123",))
    assert path.read_bytes() == b"not a database"


def test_dashboard_saves_only_after_explicit_read(project, monkeypatch):
    import json
    import threading
    import urllib.error
    import urllib.request
    import dashboard_demo

    original = dashboard_demo.создать_сервер
    missing = False

    def create_server(*args, **kwargs):
        reader = kwargs["поставщик_лотов_funpay"]
        kwargs["поставщик_лотов_funpay"] = lambda ids: (
            ListingSnapshot("FunPay", datetime.now(timezone.utc), False, ()) if missing else reader(ids)
        )
        kwargs["поставщик_снимков_лотов"] = lambda: ()
        kwargs["поставщик_наблюдений_лотов"] = lambda keys: store.load_listing_observations(project, keys)
        kwargs["сохранитель_наблюдений_лотов"] = lambda value, ids: store.save_listing_observations(project, value, ids)
        return original(*args, **kwargs)

    monkeypatch.setattr(dashboard_demo, "создать_сервер", create_server)
    server = dashboard_demo.создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/listings/preview"
    item = {"product_id": "DEMO-CARD-001", "platform": "FunPay", "category": "demo-fp",
            "source_category": "Steam", "units_per_lot": 1, "lots": 1, "language": "ru",
            "title": "{name}", "description": "{category} {delivery}"}

    def request(**flags):
        data = json.dumps({"items": [item], **flags}).encode()
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {dashboard_demo._ДЕМО_ТОКЕН}"}
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=3) as response:
            return json.load(response)

    try:
        assert request()["можно_сохранить_наблюдения"]
        request(read_funpay=True)
        assert not (project / "var").exists()
        with pytest.raises(urllib.error.HTTPError) as error:
            request(save_observations=True)
        assert error.value.code == 400
        result = request(read_funpay=True, save_observations=True)
        assert "Сохранено наблюдений в проекте: 1" in result["notice"]
        assert (project / "var" / "listing-observations.sqlite3").is_file()
        saved = request()["rows"][0]["snapshot_check"]
        assert saved["unverified"] == ["price", "currency", "quantity"]
        assert "снимок неполный" in saved["state"]
        missing = True
        request(read_funpay=True, save_observations=True)
        assert request()["rows"][0]["snapshot_check"]["state"] == "лот не подтверждён при последней сверке"
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
