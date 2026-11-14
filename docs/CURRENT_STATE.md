# CURRENT STATE — Steam Cart Bot v2

## Last updated
2026-11-15

## Current project direction
Universal Digital Marketplace / Trading Engine.
FunPay is the primary marketplace. Playerok must be preserved.

## Current phase
P0 — reliability and FunPay foundation.

## Current task
Context continuity setup.

## What is confirmed
- GitHub repository: koka7036-cyber/steam-cart-bot-v2
- Default branch: main.
- GitHub connector has write access to the repository.
- docs/ already exists.
- Historical checkpoint exists at docs/PROJECT_CHECKPOINT_2026-11-03.md.
- Project has extensive FunPay, order-safety, recovery and production-safety requirements.
- The stable architecture/technology direction is documented in PROJECT_CONTEXT.md.

## What was changed in this continuity setup
- Added/maintained PROJECT_CONTEXT.md as the stable project charter.
- Added/maintained CURRENT_STATE.md as the live handoff document.
- These files are intended to be updated automatically as project work progresses.

## Important limitation
This file does NOT claim that the current local working tree matches GitHub main.
Local state remains authoritative when it is available.
The 2026-11-03 checkpoint is historical and must not be treated as current test status.

## Last historical checkpoint
From docs/PROJECT_CHECKPOINT_2026-11-03.md:
- full pytest: 396 passed;
- compileall: PASS;
- git diff --check: PASS;
- local changes were uncommitted at that time.

Do not repeat these checks solely because they are recorded here.

## Current blockers
- Exact current local working-tree status is not available from this GitHub-only context.
- Exact current test status is therefore unknown unless a fresh check is run.

## Next concrete step
Continue with the next already-agreed P0 task from the project workflow, using the actual current implementation as the source of truth.
Do not redesign the architecture or repeat historical checks without a reason.

## Safety
- No real purchases/sales/delivery.
- No automatic withdrawals.
- No secret changes.
- /fp, /fp status, /fp_status remain read-only.
- Playerok remains protected.
