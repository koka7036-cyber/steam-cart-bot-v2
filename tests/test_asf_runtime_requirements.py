"""Синтетические проверки требований среды ASF."""
import json

import pytest

from services.asf_runtime_requirements import оценить_требования_dotnet, прочитать_требования_dotnet


def config(policy=None):
    options = {"frameworks": [
        {"name": "Microsoft.NETCore.App", "version": "11.0.0"},
        {"name": "Microsoft.AspNetCore.App", "version": "11.0.0"},
    ]}
    if policy is not None:
        options["rollForward"] = policy
    return {"runtimeOptions": options}


def runtimes(core=None, asp=None):
    return {"проверено": True, "версии": core or [], "версии_aspnet": asp or []}


def test_net11_core_alone_does_not_confirm_aspnet():
    result = оценить_требования_dotnet(config(), runtimes(["11.0.2"], ["10.0.9"]))
    assert result["состояние"] == "кандидаты не найдены"
    assert result["требования"][0]["кандидаты"] == ["11.0.2"]
    assert result["требования"][1]["кандидаты"] == []


@pytest.mark.parametrize(("policy", "installed", "expected"), [
    ("Disable", "11.0.1", False), ("Disable", "11.0.0", True),
    ("LatestPatch", "11.1.0", False), ("LatestPatch", "11.0.2", True),
    ("Minor", "11.1.0", True), ("Minor", "12.0.0", False),
    ("Major", "12.0.0", True), ("LatestMajor", "12.0.0", True),
    ("LatestMinor", "10.9.9", False),
])
def test_roll_forward_candidates(policy, installed, expected):
    result = оценить_требования_dotnet(config(policy), runtimes([installed], [installed]))
    assert bool(result["требования"][0]["кандидаты"]) is expected


@pytest.mark.parametrize("data", [
    None, {}, {"runtimeOptions": {"includedFrameworks": []}},
    config("Unknown"), {"runtimeOptions": {"framework": {"name": "Unknown", "version": "11.0.0"}}},
    {"runtimeOptions": {"framework": {"name": "Microsoft.NETCore.App", "version": "11.0.0-preview.1"}}},
    {"runtimeOptions": {"framework": {"name": "Microsoft.NETCore.App", "version": "11.0.0"},
                        "frameworks": []}},
])
def test_unknown_requirements_are_not_guessed(data):
    assert оценить_требования_dotnet(data, runtimes())["состояние"] == "не определено"


def test_read_only_fixed_file_and_invalid_content(tmp_path):
    path = tmp_path / "ArchiSteamFarm.runtimeconfig.json"
    path.write_text(json.dumps(config()), encoding="utf-8")
    before = path.read_bytes()
    result = прочитать_требования_dotnet(tmp_path, runtimes(["11.0.1"], ["11.0.1"]))
    assert result["состояние"] == "кандидаты найдены"
    assert str(tmp_path) not in repr(result)
    assert path.read_bytes() == before
    path.write_bytes(b"{" * 65537)
    assert прочитать_требования_dotnet(tmp_path, runtimes())["состояние"] == "не определено"
    path.write_bytes(b"invalid")
    assert прочитать_требования_dotnet(tmp_path, runtimes())["состояние"] == "не определено"


def test_missing_file_and_relative_path_are_unknown(tmp_path):
    assert прочитать_требования_dotnet(tmp_path, runtimes())["состояние"] == "не определено"
    assert прочитать_требования_dotnet(".", runtimes())["состояние"] == "не определено"
