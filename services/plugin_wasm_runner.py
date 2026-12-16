"""Явный предпросмотр подписанного WebAssembly в отдельном процессе."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from services.plugin_wasm_worker import MAX_MODULE, MAX_RESULT


def run_plugin_preview(module: bytes, workspace: Path, *, event: bytes = b'{"type":"plugin.preview","payload":{}}') -> dict:
    if not isinstance(module, bytes) or not module.startswith(b"\x00asm") or len(module) > MAX_MODULE:
        raise ValueError("Для проверки требуется модуль WebAssembly размером до 1 МиБ.")
    workspace = Path(workspace)
    info = workspace.lstat()
    if not workspace.is_dir() or workspace.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError("Некорректная папка проверки.")
    if not isinstance(event, bytes) or len(event) > 8192:
        raise ValueError("Некорректное событие расширения.")
    with tempfile.TemporaryDirectory(prefix=".wasm-preview-", dir=workspace) as temp:
        folder = Path(temp)
        (folder / "request.json").write_text(json.dumps({
            "module": base64.b64encode(module).decode("ascii"),
            "event": base64.b64encode(event).decode("ascii"),
        }), encoding="utf-8")
        if getattr(sys, "frozen", False):
            command = [sys.executable, "--plugin-wasm-worker", str(folder)]
        else:
            command = [sys.executable, "-I", str(Path(__file__).with_name("plugin_wasm_worker.py")), str(folder)]
        allowed = {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "PATH", "LANG", "LC_ALL"}
        env = {key: value for key, value in os.environ.items() if key.upper() in allowed or key.startswith("_PYI_")}
        env.update({"TEMP": str(folder), "TMP": str(folder), "TMPDIR": str(folder)})
        try:
            completed = subprocess.run(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, timeout=20, check=False,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if completed.returncode != 0:
                raise ValueError("Процесс проверки завершился с ошибкой.")
            with (folder / "response.json").open("rb") as stream:
                raw = stream.read(MAX_RESULT * 6 + 1024)
            response = json.loads(raw)
        except (OSError, subprocess.TimeoutExpired, ValueError, RecursionError) as error:
            raise ValueError("Проверка модуля не завершена.") from error
        if not isinstance(response, dict) or response.get("ok") is not True or not isinstance(response.get("result"), dict):
            raise ValueError("Модуль отклонён или превысил ограничения выполнения.")
        return response["result"]
