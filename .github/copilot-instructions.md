# Copilot repository instructions — Steam Cart Bot v2

## Project
Telegram bot for Steam card sales and order processing. Integrates Telegram, FunPay, Playerok, Steam inventory/trade flow, and Windows runtime scripts.

## Working rules
- Treat the existing working behavior as the baseline. Prefer targeted fixes over rewrites.
- Never expose, invent, or commit secrets, tokens, passwords, Steam sessions, FunPay configuration, Playerok credentials, runtime JSON, logs, backups, or local `C:\CardBot` data.
- Do not modify deployment/runtime data formats without a migration or explicit compatibility plan.
- Do not create a second bot instance or duplicate order/trade processing.
- Preserve idempotency and duplicate-delivery protections.
- For FunPay/Playerok/Steam workflows, unknown or ambiguous states must remain manual-review states; never guess.
- Do not weaken safety checks just to make tests pass.
- Keep Windows 11 / PowerShell / batch-script behavior compatible unless the task explicitly changes it.

## Validation
- Inspect the relevant existing tests before changing production code.
- Run the narrowest relevant tests first, then the full suite when practical.
- If a test or validation command fails, diagnose and fix the cause rather than hiding the failure.
- Review the final diff for accidental changes to secrets, runtime files, or unrelated modules.

## Git/PR safety
- Work on a branch and create a PR.
- Do not merge to `main`.
- Do not change GitHub Actions workflows unless the task explicitly requires it and the change is reviewed.
- Do not perform destructive filesystem or data operations.
- If a task conflicts with current project behavior or requires a product decision, stop and explain the decision needed.
