from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
INTEGRATION_BRANCH = "codex/publish-local-changes-2026-11-30"


def _job_block(workflow: str, job_name: str) -> str:
    match = re.search(
        rf"(?ms)^  {re.escape(job_name)}:\n(.*?)(?=^  [A-Za-z0-9_-]+:|\Z)",
        workflow,
    )
    assert match, f"Не найден job {job_name}"
    return match.group(1)


def test_python_checks_skip_duplicate_pr_run_for_integration_head():
    workflow = (ROOT / ".github/workflows/python-checks.yml").read_text(encoding="utf-8")
    for job_name in ("tests", "powershell-syntax", "playerok-sdk-smoke"):
        condition = next(
            (
                line.strip()
                for line in _job_block(workflow, job_name).splitlines()
                if line.strip().startswith("if:")
            ),
            "",
        )
        assert condition == (
            "if: github.event_name != 'pull_request' || "
            f"github.head_ref != '{INTEGRATION_BRANCH}'"
        )


def test_codeql_skips_duplicate_pr_run_for_integration_head():
    workflow = (ROOT / ".github/workflows/codeql.yml").read_text(encoding="utf-8")
    condition = next(
        (
            line.strip()
            for line in _job_block(workflow, "analyze").splitlines()
            if line.strip().startswith("if:")
        ),
        "",
    )
    assert condition == (
        "if: github.event_name != 'pull_request' || "
        f"github.head_ref != '{INTEGRATION_BRANCH}'"
    )
