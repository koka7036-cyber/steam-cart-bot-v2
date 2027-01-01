"""Создать отдельные закреплённые зависимости тестов Playerok без изменения lock-файлов."""
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def write_requirements(destination: Path):
    replacements = {
        "pydantic==2.14.4": "pydantic==2.12.5",
        "pydantic_core==2.50.5": "pydantic_core==2.41.5",
        "curl_cffi==0.17.1": "curl_cffi==0.14.0",
        "setuptools==84.2.1": "setuptools==82.0.0",
    }
    contents = {}
    for source in ("requirements-lock.txt", "requirements-desktop.lock.txt"):
        lines = (ROOT / source).read_text(encoding="utf-8").splitlines()
        contents[source] = lines
    found = {line for lines in contents.values() for line in lines if line in replacements}
    if found != set(replacements):
        raise ValueError("Закреплённые версии изменились. Проверьте совместимость SDK.")
    destination.mkdir(parents=True, exist_ok=False)
    for source, lines in contents.items():
        (destination / source).write_text("\n".join(replacements.get(line, line) for line in lines) + "\n",
                                          encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="Новая папка для файлов окружения SDK")
    write_requirements(parser.parse_args().destination)
