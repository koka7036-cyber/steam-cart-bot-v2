"""Fail closed when a tracked text file appears to contain a credential."""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TELEGRAM_TOKEN = re.compile(r"(?i)(?:bot)?\d{6,12}:[a-z0-9_-]{20,}")
SECRET_ENV = ("TG_TOKEN", "STEAM_PASSWORD", "PLAYEROK_TOKEN", "PLAYEROK_API_KEY", "SUPPLIER_TOKEN")


def _read_utf8_text(path: Path) -> str | None:
    """Вернуть только текстовый UTF-8 файл; бинарные артефакты не декодировать с потерями."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def main() -> int:
    result = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True)
    paths = [value for value in result.stdout.decode("utf-8").split("\0") if value]
    findings: list[str] = []
    secrets = [os.getenv(name, "") for name in SECRET_ENV]
    secrets = [value for value in secrets if len(value) >= 8]
    for relative in paths:
        path = ROOT / relative
        try:
            if not path.is_file() or path.stat().st_size > 2_000_000:
                continue
        except OSError:
            continue
        text = _read_utf8_text(path)
        if text is None:
            continue
        if TELEGRAM_TOKEN.search(text) or any(secret in text for secret in secrets):
            findings.append(relative)
    print(json.dumps({"ok": not findings, "tracked_secret_files": findings}, ensure_ascii=False))
    return 0 if not findings else 1


if __name__ == "__main__":
    raise SystemExit(main())
