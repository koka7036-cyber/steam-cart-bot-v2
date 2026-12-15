"""Постоянный предохранитель исходящих предложений Steam."""
from __future__ import annotations

import os
from pathlib import Path

STOP_MARKER = ".automation-stop"
STOP_CONTENT = b"STOP\n"


def остановка_активна(каталог: str | Path) -> bool:
    """При недоступном каталоге или маркере запрещать отправку."""
    root = Path(каталог)
    try:
        if not root.is_dir():
            return True
        (root / STOP_MARKER).lstat()
    except FileNotFoundError:
        return not root.is_dir()
    except OSError:
        return True
    return True


def включить_аварийную_остановку(каталог: str | Path) -> None:
    """Создать защёлку. Существующий маркер никогда не перезаписывается."""
    root = Path(каталог)
    if not root.is_dir():
        raise OSError("Каталог магазина недоступен")
    try:
        descriptor = os.open(
            root / STOP_MARKER, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600,
        )
    except FileExistsError:
        return
    try:
        os.write(descriptor, STOP_CONTENT)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
