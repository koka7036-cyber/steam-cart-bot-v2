from __future__ import annotations

from pathlib import Path

from services.dotnet_runtime_diagnostics import прочитать_состояние_dotnet


def _каталог_runtime(root: Path) -> Path:
    каталог = root / "shared" / "Microsoft.NETCore.App"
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
    }


def test_не_раскрывает_путь_установки_dotnet(tmp_path: Path):
    root = _каталог_runtime(tmp_path / "секретный-путь")
    (root / "11.0.0").mkdir()

    result = прочитать_состояние_dotnet((tmp_path / "секретный-путь",))

    assert str(tmp_path) not in repr(result)
