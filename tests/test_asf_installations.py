import json
from types import SimpleNamespace

import pytest

from services.asf_installations import summarize_installations


def test_installations_match_processes_by_binary_and_deduplicate():
    first = r"C:\ASF\ArchiSteamFarm.exe"
    second = r"D:\ASF\ArchiSteamFarm.exe"
    result = summarize_installations(
        [{"файл": first, "версия": "7.0.1.0"}, {"файл": first.lower(), "версия": "7.0.1.0"},
         {"файл": second, "версия": "6.3.8.4"}],
        [first.lower()],
        complete=True,
    )
    assert [row["состояние"] for row in result["установки"]] == ["запущен", "остановлен"]
    assert [row["версия"] for row in result["установки"]] == ["7.0.1.0", "6.3.8.4"]


def test_installations_do_not_claim_stopped_when_process_path_is_hidden():
    result = summarize_installations(
        [{"файл": r"C:\ASF\ArchiSteamFarm.exe", "версия": None}], [None], complete=True,
    )
    assert result["проверено"] is False
    assert result["установки"][0]["состояние"] == "не определено"


def test_empty_installations_distinguish_complete_and_partial_search():
    assert summarize_installations([], [], complete=True) == {"проверено": True, "установки": []}
    assert summarize_installations([], [], complete=False) == {"проверено": False, "установки": []}


def test_installation_query_does_not_inherit_store_secrets(tmp_path, monkeypatch):
    import os
    import services.asf_installations as installations

    if os.name != "nt":
        pytest.skip("Windows PowerShell process query is Windows-only")
    binary = tmp_path / "ArchiSteamFarm.exe"
    binary.write_bytes(b"synthetic ASF executable marker")
    monkeypatch.setenv("PATH", r"C:\Windows\System32")
    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    monkeypatch.setenv("STEAM_CART_TEST_TOKEN", "private-store-token")
    monkeypatch.setenv("TG_BOT_TOKEN", "private-telegram-token")
    captured = {}

    def fake_run(_command, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(stdout=json.dumps({
            "files": [{"file": str(binary), "version": "7.0.1.0"}],
            "processes": [],
            "complete": True,
        }))

    monkeypatch.setattr(installations.subprocess, "run", fake_run)

    result = installations.read_asf_installations(str(tmp_path))

    assert result["проверено"] is True
    assert result["установки"][0]["версия"] == "7.0.1.0"
    environment = captured["env"]
    normalized_environment = {key.lower(): value for key, value in environment.items()}
    assert normalized_environment["path"] == r"C:\Windows\System32"
    assert normalized_environment["systemroot"] == r"C:\Windows"
    assert "steam_cart_test_token" not in normalized_environment
    assert "tg_bot_token" not in normalized_environment
    assert json.loads(normalized_environment["steam_cart_asf_files"]) == [str(binary)]

def test_installations_include_runtime_requirements_without_starting_asf(tmp_path, monkeypatch):
    import services.asf_installations as installations
    import services.dotnet_runtime_diagnostics as dotnet

    root = tmp_path / "asf"
    root.mkdir()
    (root / "ArchiSteamFarm.runtimeconfig.json").write_text(json.dumps({
        "runtimeOptions": {"frameworks": [
            {"name": "Microsoft.NETCore.App", "version": "11.0.0"},
            {"name": "Microsoft.AspNetCore.App", "version": "11.0.0"},
        ]}
    }), encoding="utf-8")
    monkeypatch.setattr(installations, "_read_asf_installations", lambda selected: {
        "проверено": True, "установки": [{"каталог": str(root), "версия": "7.0.1.0", "состояние": "остановлен"}]
    })
    monkeypatch.setattr(dotnet, "прочитать_состояние_dotnet", lambda: {
        "проверено": True, "версии": ["11.0.1"], "версии_aspnet": []
    })
    result = installations.read_asf_installations(str(root))
    requirements = result["установки"][0]["требования_dotnet"]
    assert requirements["состояние"] == "кандидаты не найдены"
    assert requirements["требования"][1]["среда"] == "Microsoft.AspNetCore.App"
    assert str(root) not in repr(requirements)


def test_empty_installations_do_not_inspect_dotnet(monkeypatch):
    import services.asf_installations as installations
    import services.dotnet_runtime_diagnostics as dotnet

    monkeypatch.setattr(installations, "_read_asf_installations", lambda selected: {
        "проверено": False, "установки": []
    })
    monkeypatch.setattr(dotnet, "прочитать_состояние_dotnet", lambda: pytest.fail("Лишняя проверка"))
    assert installations.read_asf_installations()["установки"] == []
