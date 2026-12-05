from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]


def _supports_minimum_action_major(uses, action, minimum_major):
    majors = []
    for reference in uses:
        match = re.fullmatch(rf"{re.escape(action)}@v(\d+)", reference)
        if match:
            majors.append(int(match.group(1)))
    return bool(majors) and all(major >= minimum_major for major in majors)


def test_action_major_contract_rejects_mixed_unsupported_versions():
    uses = ["actions/checkout@v4", "actions/checkout@v7"]

    assert not _supports_minimum_action_major(uses, "actions/checkout", 5)
    assert _supports_minimum_action_major(
        ["actions/checkout@v6", "actions/checkout@v7"],
        "actions/checkout",
        5,
    )


def test_workflows_use_supported_node_24_action_majors():
    workflows = ROOT / ".github" / "workflows"
    uses = [
        value
        for path in workflows.glob("*.yml")
        for value in re.findall(r"^\s*uses:\s*([^\s]+)", path.read_text(encoding="utf-8"), re.MULTILINE)
    ]

    minimums = {
        "actions/checkout": 5,
        "actions/setup-python": 6,
        "actions/upload-artifact": 6,
    }
    for action, minimum_major in minimums.items():
        assert _supports_minimum_action_major(uses, action, minimum_major), (
            f"Workflow must use only {action} v{minimum_major} or later"
        )
