"""Минимальная отметка последнего теста для диагностики аварийного выхода pytest."""
import os
from pathlib import Path
import re


def safe_nodeid(nodeid):
    # Параметры могут содержать значения данных. Они не записываются.
    name = nodeid.split("[", 1)[0].replace("\\", "/")
    parts = name.split("::")
    if (len(name) <= 300 and len(parts) >= 2 and
            re.fullmatch(r"tests/(?:[A-Za-z0-9_]+/)*[A-Za-z0-9_]+\.py", parts[0]) and
            all(part.isidentifier() for part in parts[1:])):
        return name
    return None


def pytest_runtest_logstart(nodeid, location):
    destination = os.environ.get("SCB_PYTEST_PROGRESS")
    if destination:
        Path(destination).write_text(safe_nodeid(nodeid) or "неизвестный тест", encoding="utf-8")
