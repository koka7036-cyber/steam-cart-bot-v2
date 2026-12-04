"""Pure helpers for the Telegram updater hand-off."""
from __future__ import annotations

import re

_UPDATE_STATUS = re.compile(r"(CURRENT|UPDATE_AVAILABLE):([0-9a-f]{40})")


def parse_update_status(output: str) -> tuple[str, str] | None:
    """Extract a verified updater state and full SHA from command output."""
    match = _UPDATE_STATUS.search(output or "")
    return match.groups() if match else None


def build_update_available_message(sha: str) -> str:
    """Build the safe confirmation text without exposing credentials."""
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("sha must be a full lowercase git SHA")
    return (
        "🆕 Доступно обновление бота.\n"
        "Новая версия main: " + sha[:12] + "\n\n"
        "Перед установкой файлы будут проверены и сохранены в резервную копию. "
        "После обновления бот перезапустится. Продолжить?"
    )
