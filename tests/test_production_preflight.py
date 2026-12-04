import json
import socket
from pathlib import Path

import production_preflight


def _sample_runtime(data_dir: Path):
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "funpay_orders.json").write_text(
        json.dumps({"orders": {}, "refunds": {}}), encoding="utf-8"
    )
    (data_dir / ".funpay_orders.json.initialized").write_bytes(
        b"funpay-order-ledger-v1\n"
    )
    (data_dir / "vouchers.json").write_text(
        json.dumps({"admin_id": 42, "vouchers": {}}), encoding="utf-8"
    )
    (data_dir / ".vouchers.json.initialized").write_bytes(
        b"voucher-reservations-v1\n"
    )
    (data_dir / "inventory_cache.json").write_text(
        json.dumps({"games": {}, "total_cards": 0}), encoding="utf-8"
    )


def _project(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    for name in production_preflight.REQUIRED_RUNTIME_FILES:
        (root / name).write_text("placeholder", encoding="utf-8")


def _production_env():
    return {
        "CARD_BOT_MODE": "production",
        "TG_TOKEN": "telegram-secret-test",
        "TG_ADMIN_ID": "42",
        "STEAM_ID": "76561198000000000",
        "STEAM_LOGIN": "steam-login-test",
        "STEAM_PASSWORD": "steam-password-test",
        "PLAYEROK_TOKEN": "playerok-token-test",
        "PLAYEROK_ITEM_1_SET_ID": "item-1",
        "PLAYEROK_ITEM_5_SET_ID": "item-5",
    }


def _ready_runtime(runtime: Path):
    _sample_runtime(runtime)
    (runtime / ".steam-cart-bot.lock").write_bytes(b"\0")
    (runtime / "funpay_config.json").write_text(
        json.dumps({"golden_key": "funpay-secret-test"}), encoding="utf-8"
    )
    (runtime / "steam_session.json").write_text(
        json.dumps({"steamLoginSecure": "private-cookie"}), encoding="utf-8"
    )
    (runtime / "playerok_orders.json").write_text(
        json.dumps({"orders": {}}), encoding="utf-8"
    )
    (runtime / "bot_errors.log").write_text("", encoding="utf-8")


def _all_packages(_module):
    return object()


def test_preflight_validates_production_without_network_or_secret_disclosure(
    tmp_path, monkeypatch
):
    project = tmp_path / "project"
    runtime = tmp_path / "runtime"
    _project(project)
    _ready_runtime(runtime)
    before = {
        path.name: path.read_bytes()
        for path in runtime.iterdir()
        if path.is_file()
    }

    def forbidden_network(*_args, **_kwargs):
        raise AssertionError("Preflight attempted a network connection")

    monkeypatch.setattr(socket, "create_connection", forbidden_network)
    report = production_preflight.run_preflight(
        project,
        runtime,
        profile="production",
        environ=_production_env(),
        dependency_finder=_all_packages,
    )

    rendered = json.dumps(report, ensure_ascii=False)
    assert report["overall_status"] == "PASS"
    assert "telegram-secret-test" not in rendered
    assert "steam-password-test" not in rendered
    assert "playerok-token-test" not in rendered
    assert "funpay-secret-test" not in rendered
    assert "private-cookie" not in rendered
    assert {
        path.name: path.read_bytes()
        for path in runtime.iterdir()
        if path.is_file()
    } == before


def test_missing_invalid_settings_and_dependencies_fail_closed(tmp_path):
    project = tmp_path / "project"
    runtime = tmp_path / "runtime"
    _project(project)
    _ready_runtime(runtime)

    report = production_preflight.run_preflight(
        project,
        runtime,
        profile="production",
        environ={"CARD_BOT_MODE": "Production", "TG_TOKEN": "do-not-print"},
        dependency_finder=lambda _module: None,
    )

    assert report["overall_status"] == "FAIL"
    statuses = {check["check"]: check["status"] for check in report["checks"]}
    assert statuses["operation_mode"] == "FAIL"
    assert statuses["telegram_admin_configuration"] == "FAIL"
    assert statuses["required_environment"] == "FAIL"
    assert statuses["required_dependencies"] == "FAIL"
    assert "do-not-print" not in json.dumps(report)


def test_saved_admin_mismatch_is_a_failure_without_disclosing_ids(tmp_path):
    project = tmp_path / "project"
    runtime = tmp_path / "runtime"
    _project(project)
    _ready_runtime(runtime)

    report = production_preflight.run_preflight(
        project,
        runtime,
        profile="production",
        environ={**_production_env(), "TG_ADMIN_ID": "43"},
        dependency_finder=_all_packages,
    )

    alignment = next(
        item for item in report["checks"] if item["check"] == "saved_admin_alignment"
    )
    assert alignment["status"] == "FAIL"
    assert "42" not in alignment["observed"]


def test_missing_data_directory_and_project_files_are_reported(tmp_path):
    project = tmp_path / "partial-project"
    project.mkdir()
    report = production_preflight.run_preflight(
        project,
        tmp_path / "missing-runtime",
        profile="test",
        environ={"CARD_BOT_MODE": "test", "TG_ADMIN_ID": "42"},
        dependency_finder=_all_packages,
    )

    statuses = {check["check"]: check["status"] for check in report["checks"]}
    assert report["overall_status"] == "FAIL"
    assert statuses["runtime_files"] == "FAIL"
    assert statuses["runtime_directory"] == "FAIL"
    assert statuses["runtime_storage_diagnosis"] == "FAIL"


def test_unavailable_runtime_directory_is_reported_without_probe_writes(
    tmp_path, monkeypatch
):
    project = tmp_path / "project"
    runtime = tmp_path / "runtime"
    _project(project)
    _sample_runtime(runtime)
    monkeypatch.setattr(production_preflight.os, "access", lambda *_args: False)

    report = production_preflight.run_preflight(
        project,
        runtime,
        profile="test",
        environ={"CARD_BOT_MODE": "test", "TG_ADMIN_ID": "42"},
        dependency_finder=_all_packages,
    )

    statuses = {check["check"]: check["status"] for check in report["checks"]}
    assert statuses["runtime_directory"] == "FAIL"
    assert statuses["runtime_directory_writable"] == "FAIL"
    assert statuses["runtime_storage_diagnosis"] == "FAIL"


def test_missing_lock_skips_deep_storage_check_without_creating_files(tmp_path):
    project = tmp_path / "project"
    runtime = tmp_path / "runtime"
    _project(project)
    _sample_runtime(runtime)
    before = {path.name for path in runtime.iterdir()}

    report = production_preflight.run_preflight(
        project,
        runtime,
        profile="test",
        environ={"CARD_BOT_MODE": "test", "TG_ADMIN_ID": "42"},
        dependency_finder=_all_packages,
    )

    check = next(
        item for item in report["checks"]
        if item["check"] == "runtime_storage_diagnosis"
    )
    assert check["status"] == "WARN"
    assert {path.name for path in runtime.iterdir()} == before


def test_corrupt_storage_is_reported_without_exposing_order_data(tmp_path):
    project = tmp_path / "project"
    runtime = tmp_path / "runtime"
    _project(project)
    _ready_runtime(runtime)
    (runtime / "vouchers.json").write_text(
        '{"private-order-code":"BROKEN', encoding="utf-8"
    )

    report = production_preflight.run_preflight(
        project,
        runtime,
        profile="test",
        environ={"CARD_BOT_MODE": "test", "TG_ADMIN_ID": "42"},
        dependency_finder=_all_packages,
    )

    assert report["overall_status"] == "FAIL"
    assert "private-order-code" not in json.dumps(report)


def test_unresolved_delivery_is_warned_and_invalid_mode_fails(tmp_path):
    project = tmp_path / "project"
    runtime = tmp_path / "runtime"
    _project(project)
    _ready_runtime(runtime)
    (runtime / "funpay_orders.json").write_text(
        json.dumps({"orders": {"private-order-id": {"status": "uncertain"}}}),
        encoding="utf-8",
    )
    (runtime / "vouchers.json").write_text(
        json.dumps(
            {
                "admin_id": 42,
                "vouchers": {"private-voucher-code": {"delivery_state": "sending"}},
            }
        ),
        encoding="utf-8",
    )

    report = production_preflight.run_preflight(
        project,
        runtime,
        profile="test",
        environ={"CARD_BOT_MODE": "typo", "TG_ADMIN_ID": "42"},
        dependency_finder=_all_packages,
    )
    unresolved = next(
        item for item in report["checks"]
        if item["check"] == "unresolved_deliveries"
    )
    assert unresolved["status"] == "WARN"
    assert "2" in unresolved["observed"]
    assert "private-order-id" not in json.dumps(report)
    assert "private-voucher-code" not in json.dumps(report)
    assert next(
        item for item in report["checks"] if item["check"] == "operation_mode"
    )["status"] == "FAIL"


def test_unsupported_python_version_fails(tmp_path):
    project = tmp_path / "project"
    runtime = tmp_path / "runtime"
    _project(project)
    _ready_runtime(runtime)

    report = production_preflight.run_preflight(
        project,
        runtime,
        profile="test",
        environ={"CARD_BOT_MODE": "test", "TG_ADMIN_ID": "42"},
        dependency_finder=_all_packages,
        python_version=(3, 10),
    )

    assert next(
        item for item in report["checks"] if item["check"] == "python_version"
    )["status"] == "FAIL"
