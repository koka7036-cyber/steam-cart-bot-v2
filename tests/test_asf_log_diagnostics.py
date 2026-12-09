import json
import os

import pytest

from services.asf_log_diagnostics import прочитать_сводку_журнала_asf


def test_type_load_failure_summary_is_allowlisted_and_does_not_return_log_text(tmp_path):
    raw_log = (
        "ASF V7.0.1.0; .NET 11.0.0\n"
        "InitPlugins()\n"
        "TypeLoadException: ASFEnhance failed to load\n"
        "Authorization=private-asf-password\n"
        "SteamID64=76561198000000001\n"
    )
    (tmp_path / "asf.log").write_text(raw_log, encoding="utf-8")

    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["состояние"] == "ошибка_загрузки_типов"
    assert result["этап"] == "Инициализация плагинов"
    assert result["ошибки"] == ["TypeLoadException"]
    assert result["плагины"] == ["ASFEnhance"]
    assert "private-asf-password" not in json.dumps(result, ensure_ascii=False)
    assert "76561198000000001" not in json.dumps(result, ensure_ascii=False)
    assert raw_log not in json.dumps(result, ensure_ascii=False)


def test_register_bots_marker_is_not_described_as_asf_running(tmp_path):
    (tmp_path / "asf.log").write_text("RegisterBots()\n", encoding="utf-8")

    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["состояние"] == "достигнута_регистрация_ботов"
    assert result["этап"] == "Регистрация ботов"
    assert "не подтверждает" in result["сводка"].lower()


def test_missing_log_returns_neutral_status_without_path(tmp_path):
    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["состояние"] == "журнал_не_найден"
    assert result["изменен"] is None
    assert str(tmp_path) not in json.dumps(result, ensure_ascii=False)


def test_log_larger_than_one_mib_is_not_read(tmp_path):
    log_path = tmp_path / "asf.log"
    log_path.write_bytes(b"x" * (1024 * 1024 + 1))

    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["состояние"] == "журнал_слишком_большой"
    assert result["изменен"] is None


def test_log_symlink_is_rejected(tmp_path):
    outside = tmp_path / "private.log"
    outside.write_text("TypeLoadException\n", encoding="utf-8")
    log_path = tmp_path / "asf.log"
    try:
        os.symlink(outside, log_path)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"Windows не разрешил создать тестовую символическую ссылку: {type(error).__name__}")

    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["состояние"] == "небезопасный_файл"
    assert "private.log" not in json.dumps(result, ensure_ascii=False)


def test_default_location_uses_appdata_without_logging_its_path(tmp_path, monkeypatch):
    log_dir = tmp_path / "botforge-panel" / "logs" / "asf"
    log_dir.mkdir(parents=True)
    (log_dir / "asf.log").write_text("RegisterBots()\n", encoding="utf-8")
    monkeypatch.setenv("APPDATA", str(tmp_path))

    result = прочитать_сводку_журнала_asf()

    assert result["состояние"] == "достигнута_регистрация_ботов"
    assert str(tmp_path) not in json.dumps(result, ensure_ascii=False)
