import json
from pathlib import Path
import subprocess
import sys


def test_offline_cli_validates_complete_snapshot(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts/inspect_gengine_catalog.py"
    source = tmp_path / "snapshot.json"
    source.write_text(json.dumps({"total": 0, "offset": 0, "limit": 100, "items": []}), encoding="utf-8")
    command = [sys.executable, str(script), str(source), "--currency", "RUB"]
    result = subprocess.run(command, capture_output=True, timeout=10)
    assert result.returncode == 0
    assert json.loads(result.stdout) == {"предложения": []}
    source.write_text('{"total":1,"total":0,"items":[]}', encoding="utf-8")
    assert subprocess.run(command, capture_output=True, timeout=10).returncode == 2
    source.write_text('{"total":1,"offset":0,"items":[]}', encoding="utf-8")
    assert subprocess.run(command, capture_output=True, timeout=10).returncode == 2
