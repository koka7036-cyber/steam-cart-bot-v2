"""Проверяет ручной bounded-контракт Cloud Codex без runtime-доступа."""
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "cloud-codex.yml"

def verify(text: str) -> list[str]:
    errors = []
    if "workflow_dispatch:" not in text or "pull_request:" in text or "push:" in text:
        errors.append("workflow должен запускаться только вручную")
    if "contents: read" not in text:
        errors.append("нужны только contents: read")
    for forbidden in ("bot_heartbeat.json", "vouchers.json", "funpay_orders.json", "steam_session.json", ".env"):
        if forbidden in text:
            errors.append(f"запрещённый runtime-файл упомянут: {forbidden}")
    for marker in ("Do not access, print, search for, or modify credentials", "Do not make network calls except the configured model API", "--sandbox workspace-write", "proposed.patch"):
        if marker not in text:
            errors.append(f"отсутствует safety-marker: {marker}")
    return errors

def main() -> int:
    errors = verify(WORKFLOW.read_text(encoding="utf-8"))
    for error in errors:
        print(error)
    if not errors:
        print('{"ok": true, "cloud_codex_workflow": "manual-bounded-readonly"}')
    return int(bool(errors))

if __name__ == "__main__":
    raise SystemExit(main())
