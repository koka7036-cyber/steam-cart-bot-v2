"""Проверки локального запуска расписания цен без внешних операций."""
from decimal import Decimal
import json
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

from platform_pricing_preview import build_platform_pricing_preview
from pricing_scheduler import main, make_local_preview
from product_catalog import save_catalog
from product_model import Product
from services.pricing_schedule import PricingScheduleStore
from services.pricing_schedule_runner import run_due

QUERY = urlencode({"mode": "safe", "margin": "0.2", "supplier_fee": "0",
                   "max_change": "100", "funpay_fee": "0.1", "playerok_fee": "0.2",
                   "limit": "1", "product_id": "p1"})


@pytest.fixture
def setup(tmp_path):
    project, data = tmp_path / "project", tmp_path / "data"
    project.mkdir()
    data.mkdir()
    (project / "listing_snapshots.py").touch()
    item = Product("p1", "keys", "Ключ", "local", "src", Decimal("50"),
                   Decimal("100"), "RUB", 1, "key", "low")
    save_catalog(data / "products.json", [item])
    (data / "market_history.json").write_text(json.dumps({"entries": []}), encoding="utf-8")
    store = PricingScheduleStore(project)
    return project, data, store


def test_run_due_persists_once_after_restart(setup):
    project, data, store = setup
    record = store.save(None, QUERY, 60, 100, True, None)
    preview = make_local_preview(data, project)
    assert run_due(store, preview, now=99) is None
    result = run_due(store, preview, now=100)
    assert result == {"id": record["id"], "slot": 100, "status": "completed"}
    reopened = PricingScheduleStore(project)
    assert run_due(reopened, preview, now=100) is None
    run = reopened.get_run(record["id"], 100)
    assert len(run["preview"]["строки"]) == 2
    assert all(row["товар_id"] == "p1" for row in run["preview"]["строки"])
    assert reopened.list()[0]["next_due"] == 160
    assert (data / "products.json").is_file()


def test_calculation_failure_defers_without_leaking_details(setup):
    project, data, store = setup
    record = store.save(None, QUERY, 60, 100, True, None)

    def fail(_):
        raise RuntimeError("private diagnostic")

    assert run_due(store, fail, now=100) == {"id": record["id"], "slot": 100, "status": "retry"}
    assert store.history() == []
    assert run_due(store, fail, now=159) is None
    assert run_due(store, make_local_preview(data, project), now=160)["status"] == "completed"
    assert store.get_run(record["id"], 100) is not None
    assert store.list()[0]["last_error"] is None
    assert store.list()[0]["error_at"] is None


def test_wrong_product_and_invalid_response_are_deferred(setup):
    project, data, store = setup
    store.save(None, QUERY, 60, 100, True, None)
    assert run_due(store, lambda _: {}, now=100)["status"] == "retry"
    preview = make_local_preview(data, project)(QUERY)
    for row in preview["строки"]:
        row["товар_id"] = "other"
    assert run_due(store, lambda _: preview, now=160)["status"] == "retry"
    assert store.history() == []


def test_expired_claim_cannot_complete_after_another_worker(setup):
    project, data, store = setup
    store.save(None, QUERY, 60, 100, True, None)
    preview = make_local_preview(data, project)
    other = PricingScheduleStore(project)

    def competing_worker(query):
        assert other.claim(now=160) is not None
        return preview(query)

    assert run_due(store, competing_worker, now=100)["status"] == "conflict"
    assert store.history() == []


def test_cli_once_handles_idle_and_due_without_loop(setup, capsys, monkeypatch):
    # Оба запуска должны попадать в один интервал независимо от времени CI.
    monkeypatch.setattr("services.pricing_schedule.time", SimpleNamespace(time=lambda: 120))
    project, data, store = setup
    args = ["--project-dir", str(project), "--data-dir", str(data), "--once"]
    assert main(args) == 0
    assert capsys.readouterr().out == ""
    store.save(None, QUERY, 60, 1, True, None)
    assert main(args) == 0
    output = capsys.readouterr().out
    assert json.loads(output)["status"] == "completed"
    assert "Ключ" not in output
    assert main(args) == 0
    assert capsys.readouterr().out == ""


def test_cli_rejects_missing_catalog_without_touching_it(setup, capsys):
    project, data, store = setup
    (data / "products.json").unlink()
    store.save(None, QUERY, 60, 1, True, None)
    args = ["--project-dir", str(project), "--data-dir", str(data), "--once"]
    assert main(args) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "retry"
    assert not (data / "products.json").exists()


def test_worker_signals_are_separate_bounded_and_expire(setup):
    project, _, store = setup
    assert store.worker_status(now=100)["state"] == "unknown"
    assert not (project / "var").exists()
    store.worker_heartbeat("a" * 32, 10, now=100)
    store.worker_heartbeat("b" * 32, 10, now=101)
    assert PricingScheduleStore(project).worker_status(now=110) == {
        "state": "active", "fresh": 2, "last_seen": 101}
    store.worker_heartbeat("a" * 32, 10, stopped=True, now=111)
    assert store.worker_status(now=112)["fresh"] == 1
    assert store.worker_status(now=147)["state"] == "stale"
    store.worker_heartbeat("b" * 32, 10, stopped=True, now=148)
    assert store.worker_status(now=149)["state"] == "stopped"
    assert not (project / "var" / "pricing-schedule.sqlite3").exists()
    with pytest.raises(ValueError):
        store.worker_heartbeat("../invalid", 10)
    with pytest.raises(ValueError):
        store.worker_heartbeat("a" * 32, True)


def test_loop_reports_stop_and_once_does_not_claim_worker(setup, monkeypatch):
    project, data, store = setup
    args = ["--project-dir", str(project), "--data-dir", str(data)]
    assert main([*args, "--once"]) == 0
    assert store.worker_status()["state"] == "unknown"

    def interrupt(_):
        assert store.worker_status()["state"] == "active"
        raise KeyboardInterrupt

    monkeypatch.setattr("pricing_scheduler.time.sleep", interrupt)
    assert main([*args, "--loop", "--poll-seconds", "5"]) == 0
    assert store.worker_status()["state"] == "stopped"


def test_worker_rejects_linked_database(setup):
    project, _, store = setup
    store.worker_heartbeat("a" * 32, 10, now=100)
    database = project / "var" / "pricing-worker-health.sqlite3"
    try:
        (project / "linked.sqlite3").hardlink_to(database)
    except OSError:
        pytest.skip("Файловая система не поддерживает жёсткие ссылки")
    with pytest.raises(ValueError):
        store.worker_status(now=100)
    with pytest.raises(ValueError):
        store.worker_heartbeat("b" * 32, 10, now=101)
