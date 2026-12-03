from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]


def test_workflows_use_supported_node_24_action_majors():
    workflows = ROOT / ".github" / "workflows"
    uses = [
        value
        for path in workflows.glob("*.yml")
        for value in re.findall(r"^\s*uses:\s*([^\s]+)", path.read_text(encoding="utf-8"), re.MULTILINE)
    ]

    assert "actions/checkout@v4" not in uses
    assert "actions/setup-python@v5" not in uses
    assert "actions/upload-artifact@v4" not in uses
    assert "actions/checkout@v5" in uses
    assert "actions/setup-python@v6" in uses
    assert "actions/upload-artifact@v6" in uses
