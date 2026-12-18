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


def test_stable_asf_freegames_type_load_failure_is_summarized_safely(tmp_path):
    raw_log = (
        "2026-12-12 14:57:11|ArchiSteamFarm-17440|INFO|ASF|InitCore() "
        "ArchiSteamFarm V7.0.0.12 (win-x64; .NET 11.0.1) in [private-local-path]\n"
        "2026-12-12 14:57:11|ArchiSteamFarm-17440|INFO|ASF|InitPlugins()\n"
        "2026-12-12 14:57:11|ArchiSteamFarm-17440|ERROR|ASF|InitPlugins() "
        "Unable to load ASFFreeGames, Version=1.9.0.0, private-assembly-name\n"
        "System.Reflection.ReflectionTypeLoadException: Unable to load one or more types.\n"
        "System.TypeLoadException\n"
        "2026-12-12 14:57:21|ArchiSteamFarm-17440|ERROR|ASF|Exit() code 1\n"
    )
    (tmp_path / "asf.log").write_text(raw_log, encoding="utf-8")

    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["версия_asf"] == "7.0.0.12"
    assert result["состояние"] == "ошибка_загрузки_типов"
    assert result["этап"] == "Инициализация плагинов"
    assert result["ошибки"] == ["ReflectionTypeLoadException", "TypeLoadException"]
    assert result["плагины"] == ["ASFFreeGames"]
    assert "не подтверждает" in result["сводка"]
    assert "private-local-path" not in json.dumps(result, ensure_ascii=False)
    assert "private-assembly-name" not in json.dumps(result, ensure_ascii=False)


def test_asfenhance_old_v6_build_gets_cautious_asf_v7_compatibility_hint(tmp_path):
    raw_log = (
        "2026-12-04 13:13:31|ArchiSteamFarm-17440|INFO|ASF|InitCore() "
        "ArchiSteamFarm V7.0.1.0 (win-x64; .NET 11.0.0) in [private-path]\n"
        "2026-12-04 13:13:31|ArchiSteamFarm-17440|INFO|ASF|InitPlugins()\n"
        "System.Reflection.ReflectionTypeLoadException: ASFEnhance, Version=2.3.15.2, "
        "Culture=neutral, PublicKeyToken=private-token\n"
        "System.TypeLoadException: Could not load type from [private-assembly-path]\n"
    )
    (tmp_path / "asf.log").write_text(raw_log, encoding="utf-8")

    result = прочитать_сводку_журнала_asf(tmp_path)
    summary = result["сводка"]

    assert result["состояние"] == "ошибка_загрузки_типов"
    assert "ASFEnhance 2.3.15.2" in summary
    assert "ASF 6.3.0.2" in summary
    assert ".NET 10" in summary
    assert "не доказывает" in summary
    assert "ASFEnhance 3.0.0.6 успешно загрузился" in summary
    assert "проверка только загрузки одного плагина" in summary
    assert "Не заменяйте DLL автоматически" in summary
    serialized = json.dumps(result, ensure_ascii=False)
    assert "private-token" not in serialized
    assert "private-path" not in serialized
    assert "private-assembly-path" not in serialized


def test_freepackages_type_load_failure_is_allowlisted_without_exposing_log(tmp_path):
    raw_log = (
        "2026-12-12 15:38:08|ArchiSteamFarm-26704|INFO|ASF|InitCore() "
        "ArchiSteamFarm V7.0.0.12 (.NET 11.0.0) in [private-local-path]\n"
        "2026-12-12 15:38:23|ArchiSteamFarm-26704|INFO|ASF|InitPlugins()\n"
        "2026-12-12 15:38:23|ArchiSteamFarm-26704|ERROR|ASF|InitPlugins() "
        "Unable to load FreePackages, Version=1.7.2.4, private-assembly-name\n"
        "System.Reflection.ReflectionTypeLoadException: Unable to load types.\n"
        "2026-12-12 15:38:23|ArchiSteamFarm-26704|ERROR|ASF|Exit() private-token\n"
    )
    (tmp_path / "asf.log").write_text(raw_log, encoding="utf-8")

    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["версия_asf"] == "7.0.0.12"
    assert result["состояние"] == "ошибка_загрузки_типов"
    assert result["плагины"] == ["FreePackages"]
    serialized = json.dumps(result, ensure_ascii=False)
    assert "private-local-path" not in serialized
    assert "private-assembly-name" not in serialized
    assert "private-token" not in serialized
    assert raw_log not in serialized

def test_missing_asf_plugin_interface_is_described_without_log_details(tmp_path):
    (tmp_path / "asf.log").write_text(
        "InitPlugins()\n"
        "System.TypeLoadException: Could not load type "
        "'ArchiSteamFarm.Plugins.Interfaces.IBotCommand2' from assembly 'private-assembly'.\n",
        encoding="utf-8",
    )

    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["состояние"] == "интерфейс_ibotcommand2_недоступен"
    assert "IBotCommand2" in result["сводка"]
    assert "совместимость" in result["сводка"]
    assert "private-assembly" not in json.dumps(result, ensure_ascii=False)


def test_register_bots_marker_is_not_described_as_asf_running(tmp_path):
    (tmp_path / "asf.log").write_text("RegisterBots()\n", encoding="utf-8")

    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["состояние"] == "достигнута_регистрация_ботов"
    assert result["этап"] == "Регистрация ботов"
    assert "не подтверждает" in result["сводка"].lower()


def test_global_database_initialization_is_reported_as_last_log_stage_only(tmp_path):
    raw_log = (
        "2026-12-17 01:02:03|ArchiSteamFarm-17440|INFO|ASF|InitCore() "
        "ArchiSteamFarm V7.0.1.0 (.NET 11.0.0) in [private-path]\n"
        "2026-12-17 01:02:04|ArchiSteamFarm-17440|INFO|ASF|InitGlobalDatabaseAndServices() "
        "Initializing GlobalDatabase...\n"
        "Authorization=private-asf-password SteamID64=76561198000000001\n"
    )
    (tmp_path / "asf.log").write_text(raw_log, encoding="utf-8")

    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["состояние"] == "инициализация_глобальной_базы"
    assert result["версия_asf"] == "7.0.1.0"
    assert result["этап"] == "Инициализация базы ASF"
    assert "не доказывает" in result["сводка"]
    serialized = json.dumps(result, ensure_ascii=False)
    assert "private-path" not in serialized
    assert "private-asf-password" not in serialized
    assert "76561198000000001" not in serialized


def test_global_database_stage_is_not_reported_when_later_asf_stage_exists(tmp_path):
    (tmp_path / "asf.log").write_text(
        "InitCore() ArchiSteamFarm V7.0.1.0\n"
        "InitGlobalDatabaseAndServices() Initializing GlobalDatabase...\n"
        "InitPlugins()\n",
        encoding="utf-8",
    )

    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["состояние"] == "недостаточно_сведений"
    assert result["этап"] == "Не определён"


@pytest.mark.parametrize(("first", "last", "state", "errors", "plugins"), [
    ("RegisterBots()", "InitPlugins()\nTypeLoadException: ASFEnhance",
     "ошибка_загрузки_типов", ["TypeLoadException"], ["ASFEnhance"]),
    ("InitPlugins()\nTypeLoadException: ASFEnhance", "RegisterBots()",
     "достигнута_регистрация_ботов", [], []),
])
def test_log_summary_uses_latest_asf_startup(tmp_path, first, last, state, errors, plugins):
    log = (
        "2026-12-03 23:41:20|ArchiSteamFarm-11111|INFO|ASF|InitCore() ArchiSteamFarm V7.0.0.11\n"
        f"{first}\n"
        "2026-12-03 23:42:20|ArchiSteamFarm-22222|INFO|ASF|InitCore() ArchiSteamFarm V7.0.1.0\n"
        f"{last}\n"
    )
    (tmp_path / "asf.log").write_text(log, encoding="utf-8")

    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["состояние"] == state
    assert result["версия_asf"] == "7.0.1.0"
    assert result["ошибки"] == errors
    assert result["плагины"] == plugins


def test_missing_log_returns_neutral_status_without_path(tmp_path):
    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["состояние"] == "журнал_не_найден"
    assert result["изменен"] is None
    assert str(tmp_path) not in json.dumps(result, ensure_ascii=False)


def test_standalone_asf_log_txt_is_read_only_when_explicitly_selected(tmp_path):
    (tmp_path / "log.txt").write_text(
        "2026-12-18 09:13:00|ArchiSteamFarm-40824|INFO|ASF|InitCore() "
        "ArchiSteamFarm V7.0.1.0 (.NET 11.0.0) in [private-install-path]\n"
        "2026-12-18 09:13:15|ArchiSteamFarm-40824|INFO|ASF|InitGlobalDatabaseAndServices() "
        "Initializing GlobalDatabase...\n",
        encoding="utf-8",
    )

    result = прочитать_сводку_журнала_asf(tmp_path, имя_файла="log.txt")

    assert result["состояние"] == "инициализация_глобальной_базы"
    assert result["версия_asf"] == "7.0.1.0"
    assert "private-install-path" not in json.dumps(result, ensure_ascii=False)
    assert "GlobalDatabase" not in json.dumps(result, ensure_ascii=False)


def test_log_diagnostics_rejects_unlisted_filename(tmp_path):
    (tmp_path / "private.log").write_text("RegisterBots()", encoding="utf-8")

    result = прочитать_сводку_журнала_asf(tmp_path, имя_файла="private.log")

    assert result["состояние"] == "небезопасный_файл"
    assert str(tmp_path) not in json.dumps(result, ensure_ascii=False)


def test_dotnet_host_failure_after_prior_asf_startup_is_reported_without_paths(tmp_path):
    log = (
        "2026-12-03 23:41:20|ArchiSteamFarm-11111|INFO|ASF|InitCore() ArchiSteamFarm V7.0.0.11\n"
        "RegisterBots()\n"
        "You must install or update .NET to run this application.\n"
        "App: C:\\private-directory\\ArchiSteamFarm.exe\n"
        "Framework: 'Microsoft.NETCore.App', version '11.0.0' (x64)\n"
    )
    (tmp_path / "asf.log").write_text(log, encoding="utf-8")

    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["состояние"] == "dotnet_не_найден"
    assert result["версия_asf"] is None
    assert result["этап"] == "Запуск среды .NET"
    assert "private-directory" not in json.dumps(result, ensure_ascii=False)


def test_large_log_without_startup_marker_in_tail_is_inconclusive(tmp_path):
    log_path = tmp_path / "asf.log"
    log_path.write_bytes(b"x" * (1024 * 1024 + 1))

    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["состояние"] == "журнал_слишком_большой"
    assert result["изменен"] is None


@pytest.mark.parametrize("bytes_before_marker", [0, 3])
def test_large_log_reads_latest_startup_at_or_after_tail_boundary(
    tmp_path, monkeypatch, bytes_before_marker,
):
    import services.asf_log_diagnostics as diagnostics

    last_startup = (
        b"2026-12-03 23:42:20|ArchiSteamFarm-22222|INFO|ASF|InitCore() ArchiSteamFarm V7.0.1.0\n"
        b"InitPlugins()\nTypeLoadException: ASFEnhance\n"
    )
    separator = b"x\n" * 10
    (tmp_path / "asf.log").write_bytes(b"RegisterBots()\n" + separator + last_startup)
    monkeypatch.setattr(diagnostics, "_LIMIT_BYTES", len(last_startup) + bytes_before_marker)

    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["состояние"] == "ошибка_загрузки_типов"
    assert result["версия_asf"] == "7.0.1.0"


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


def test_parent_directory_symlink_is_rejected(tmp_path, monkeypatch):
    outside = tmp_path / "outside"
    external_log = outside / "logs" / "asf"
    external_log.mkdir(parents=True)
    (external_log / "asf.log").write_text("RegisterBots()\n", encoding="utf-8")
    appdata = tmp_path / "appdata"
    appdata.mkdir()
    try:
        os.symlink(outside, appdata / "botforge-panel", target_is_directory=True)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"Windows не разрешил создать тестовую ссылку каталога: {type(error).__name__}")
    monkeypatch.setenv("APPDATA", str(appdata))

    result = прочитать_сводку_журнала_asf()

    assert result["состояние"] == "небезопасный_файл"
    assert str(outside) not in json.dumps(result, ensure_ascii=False)


def test_file_replaced_by_symlink_between_check_and_open_is_rejected(tmp_path, monkeypatch):
    import services.asf_log_diagnostics as diagnostics

    log_path = tmp_path / "asf.log"
    replacement = tmp_path / "private.log"
    log_path.write_text("InitPlugins()\nTypeLoadException\n", encoding="utf-8")
    replacement.write_text("RegisterBots()\n", encoding="utf-8")
    real_open = os.open

    def replace_before_open(path, flags, *args, **kwargs):
        if os.fspath(path) == os.fspath(log_path):
            try:
                log_path.unlink()
                os.symlink(replacement, log_path)
            except (OSError, NotImplementedError) as error:
                pytest.skip(f"Windows не разрешил гонку со ссылкой: {type(error).__name__}")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(diagnostics.os, "open", replace_before_open)

    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["состояние"] == "небезопасный_файл"
    assert "private.log" not in json.dumps(result, ensure_ascii=False)


def test_file_changed_while_reading_returns_neutral_status(tmp_path, monkeypatch):
    import services.asf_log_diagnostics as diagnostics

    log_path = tmp_path / "asf.log"
    log_path.write_text("InitPlugins()\nTypeLoadException\n", encoding="utf-8")
    real_fdopen = os.fdopen

    class _ИзменяющийПоток:
        def __init__(self, stream):
            self._stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return self._stream.__exit__(*args)

        def fileno(self):
            return self._stream.fileno()

        def read(self, size=-1):
            raw = self._stream.read(size)
            log_path.write_text("RegisterBots()\n", encoding="utf-8")
            return raw

    monkeypatch.setattr(
        diagnostics.os, "fdopen",
        lambda descriptor, mode: _ИзменяющийПоток(real_fdopen(descriptor, mode)),
    )

    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["состояние"] == "журнал_недоступен"
    assert result["изменен"] is None


def test_missing_file_exception_during_plugin_initialization_is_not_called_type_load(tmp_path):
    (tmp_path / "asf.log").write_text(
        "InitPlugins()\nFileNotFoundException: missing plugin file\n", encoding="utf-8",
    )

    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["состояние"] == "ошибка_запуска"
    assert result["этап"] == "Не определён"
    assert result["ошибки"] == ["FileNotFoundException"]


def test_default_location_uses_appdata_without_logging_its_path(tmp_path, monkeypatch):
    log_dir = tmp_path / "botforge-panel" / "logs" / "asf"
    log_dir.mkdir(parents=True)
    (log_dir / "asf.log").write_text("RegisterBots()\n", encoding="utf-8")
    monkeypatch.setenv("APPDATA", str(tmp_path))

    result = прочитать_сводку_журнала_asf()

    assert result["состояние"] == "достигнута_регистрация_ботов"
    assert str(tmp_path) not in json.dumps(result, ensure_ascii=False)


def test_missing_botforge_directory_is_reported_as_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))

    result = прочитать_сводку_журнала_asf()

    assert result["состояние"] == "журнал_не_найден"


def test_unc_appdata_is_rejected_before_filesystem_access(monkeypatch):
    if os.name != "nt":
        pytest.skip("UNC-маршрут существует только в Windows")
    import services.asf_log_diagnostics as diagnostics

    monkeypatch.setenv("APPDATA", r"\\server\share\Roaming")
    calls = []

    def forbidden_lstat(_path):
        calls.append("lstat")
        raise AssertionError("сетевой путь не должен проверяться")

    monkeypatch.setattr(diagnostics.Path, "lstat", forbidden_lstat)

    result = прочитать_сводку_журнала_asf()

    assert result["состояние"] == "небезопасный_файл"
    assert calls == []


def test_no_follow_open_error_is_reported_as_unsafe(tmp_path, monkeypatch):
    import errno
    import services.asf_log_diagnostics as diagnostics

    (tmp_path / "asf.log").write_text("RegisterBots()\n", encoding="utf-8")

    def reject_open(*_args, **_kwargs):
        raise OSError(errno.ELOOP, "symbolic link refused")

    monkeypatch.setattr(diagnostics.os, "open", reject_open)

    result = прочитать_сводку_журнала_asf(tmp_path)

    assert result["состояние"] == "небезопасный_файл"
