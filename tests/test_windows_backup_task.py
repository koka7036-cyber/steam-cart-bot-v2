"""Проверка определения задачи без регистрации в Планировщике Windows."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


@pytest.mark.skipif(sys.platform != "win32" or not shutil.which("powershell.exe"), reason="Нужен Windows")
def test_backup_task_definition_includes_project_and_verification(tmp_path):
    project = tmp_path / "project with spaces"
    project.mkdir()
    (project / "listing_snapshots.py").touch()
    data = tmp_path / "store data"
    data.mkdir()
    output = tmp_path / "backup output"
    output.mkdir()
    proof = tmp_path / "recovery.proof"
    proof.touch()
    script = Path(__file__).resolve().parents[1] / "scripts" / "new_windows_backup_task.ps1"
    env = {**os.environ, "TEST_SCRIPT": str(script), "TEST_PROJECT": str(project),
           "TEST_DATA": str(data), "TEST_OUTPUT": str(output), "TEST_PROOF": str(proof), "TEST_PYTHON": sys.executable}
    command = ("[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
               "$ErrorActionPreference='Stop'; "
               "$task = & $env:TEST_SCRIPT -PythonPath $env:TEST_PYTHON -DataDirectory $env:TEST_DATA "
               "-ProjectDirectory $env:TEST_PROJECT -BackupDirectory $env:TEST_OUTPUT -RecoveryProof $env:TEST_PROOF; "
               "@{arguments=$task.Actions[0].Arguments; executable=$task.Actions[0].Execute; "
               "instances=$task.Settings.MultipleInstances} | ConvertTo-Json -Compress")
    result = subprocess.run([shutil.which("pwsh") or "powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                            env=env, capture_output=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr
    task = json.loads(result.stdout)
    assert str(project) in task["arguments"] and str(data) in task["arguments"]
    assert str(output) in task["arguments"] and "--verify-after-create" in task["arguments"]
    assert "--windows-credential" in task["arguments"] and "--offline-confirmed" in task["arguments"]
    assert "--recovery-proof" in task["arguments"] and str(proof) in task["arguments"]
    assert Path(task["executable"]) == Path(sys.executable)
    assert not list(output.iterdir())
