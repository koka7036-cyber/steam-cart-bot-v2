from __future__ import annotations

from pathlib import Path

from services.dotnet_runtime_diagnostics import прочитать_состояние_dotnet


def _каталог_runtime(root: Path, framework: str = "Microsoft.NETCore.App") -> Path:
    каталог = root / "shared" / framework
    каталог.mkdir(parents=True)
    return каталог


def test_находит_net_11_и_перечисляет_только_стабильные_версии(tmp_path: Path):
    x64 = _каталог_runtime(tmp_path / "x64")
    x86 = _каталог_runtime(tmp_path / "x86")
    (x64 / "11.0.0").mkdir()
    (x64 / "8.0.12").mkdir()
    (x64 / "11.0.0-preview.3").mkdir()
    (x64 / "not-a-runtime").mkdir()
    (x86 / "10.0.2").mkdir()

    result = прочитать_состояние_dotnet((tmp_path / "x64", tmp_path / "x86"))

    assert result == {
        "проверено": True,
        "версии": ["8.0.12", "10.0.2", "11.0.0"],
        "net_11_установлен": True,
        "версии_aspnet": [],
        "пара_11_найдена": False,
    }


def test_отсутствие_runtime_возвращает_пустой_проверенный_результат(tmp_path: Path):
    root = _каталог_runtime(tmp_path / "dotnet")
    (root / "11.1.0").mkdir()
    (root / "11.0").mkdir()

    result = прочитать_состояние_dotnet((tmp_path / "dotnet",))

    assert result == {
        "проверено": True,
        "версии": ["11.1.0"],
        "net_11_установлен": False,
        "версии_aspnet": [],
        "пара_11_найдена": False,
    }


def test_корни_dotnet_не_смешиваются_при_проверке_пары(tmp_path: Path):
    x64, x86 = tmp_path / "x64", tmp_path / "x86"
    (_каталог_runtime(x64) / "11.0.0").mkdir()
    (_каталог_runtime(x86, "Microsoft.AspNetCore.App") / "11.0.2").mkdir()
    assert прочитать_состояние_dotnet((x64, x86))["пара_11_найдена"] is False

    (_каталог_runtime(x64, "Microsoft.AspNetCore.App") / "11.0.1").mkdir()
    result = прочитать_состояние_dotnet((x64, x86))
    assert result["пара_11_найдена"] is True
    assert result["версии_aspnet"] == ["11.0.1", "11.0.2"]


def test_не_раскрывает_путь_установки_dotnet(tmp_path: Path):
    root = _каталог_runtime(tmp_path / "секретный-путь")
    (root / "11.0.0").mkdir()

    result = прочитать_состояние_dotnet((tmp_path / "секретный-путь",))

    assert str(tmp_path) not in repr(result)
