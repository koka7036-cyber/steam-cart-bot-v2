# CURRENT STATE — Steam Cart Bot v2

## Last updated
2026-11-15

## Current project direction
Universal Digital Marketplace / Trading Engine.
FunPay is the primary marketplace. Playerok must be preserved.

## Current phase
P0 — reliability and FunPay foundation.

## Current task
P0-FP-01 — audit /fp, /fp status, /fp_status read-only safety.

## Confirmed from GitHub main
- bot.py contains a /fp handler that accepts a key and writes golden_key into funpay_config.json.
- The same handler resets last_raise_ts and calls funpay_ping_and_raise(force_raise=True).
- funpay_ping_and_raise() can perform FunPay lot-raising network operations.
- The dashboard status handler is documented in code as read-only and only reads the last known state.
- Existing docs/CONNECT_FUNPAY_RU.md still describes /fp <golden_key> as the key-setting command.
- This conflicts with the current project safety decision that /fp, /fp status and /fp_status must be read-only and must not mutate the stored Golden Key or configuration.

## Important safety conclusion
The GitHub implementation currently visible on main does NOT yet satisfy the current project rule for /fp.
This is a confirmed repository fact, not a local-runtime verification.

## What has NOT been done
- No source-code change was made for this issue.
- No FunPay request was executed.
- No real purchase, sale or delivery was executed.
- No .env, credentials, Golden Key or runtime data was changed.
- Local working-tree state was not available, so GitHub main was NOT treated as a replacement for local code.

## Why source change is blocked for now
The project's source-of-truth rule says the actual local implementation is authoritative and local changes must not be overwritten by GitHub.
Current session has GitHub repository access but no access to the user's current local working tree.
Therefore the next source-code change must wait until the local state can be compared safely.

## Next concrete step
When local project access is available:
1. inspect git status and git diff;
2. compare local /fp implementation with the confirmed GitHub behavior;
3. make the smallest safe change so /fp, /fp status, /fp_status are read-only;
4. introduce a separate explicit configuration path for Golden Key only if the existing architecture requires it;
5. add/update only the relevant tests;
6. run the relevant test and git diff --check;
7. update this file with the real result.

## Context continuity
PROJECT_CONTEXT.md is the stable project charter.
This file is the live handoff and must be updated automatically after meaningful project work.

## Safety
- No real purchases/sales/delivery.
- No automatic withdrawals.
- No secret changes.
- /fp, /fp status, /fp_status must remain read-only.
- Playerok remains protected.