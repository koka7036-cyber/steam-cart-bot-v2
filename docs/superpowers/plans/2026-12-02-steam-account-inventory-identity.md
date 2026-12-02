# Steam Account Inventory Identity Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give each Steam inventory unit a reversible, globally unique identity scoped to its owning Steam account.

**Architecture:** Add one pure Python value object/parser in `services/steam_asset_identity.py`. Store-facing unit IDs will include a fixed protocol prefix, SteamID64, and normalized asset ID; runtime Steam and SQLite integrations remain unchanged.

**Tech Stack:** Python 3.11+, pytest, standard library only.

**Spec:** `docs/superpowers/specs/2026-12-02-steam-account-scoped-inventory-identity.md`

## Global Constraints

- Keep Steam account/session secrets unchanged.
- Do not call live Steam or ASF APIs or create Trade Offers.
- Do not connect this identity helper to runtime delivery in this change.
- Keep the general SQLite schema unchanged.
- User-facing documentation and test descriptions remain in Russian.

## Review Focus

- The same asset ID from different accounts must never collide — tested with a pair of accounts.
- Unicode digits and malformed/oversized identifiers must not pass validation — parameterized negative tests.
- Leading zeroes must not create aliases for one asset — tested canonicalization and round-trip.
- Parsing must reject extra or altered identity segments — malformed-format tests.
- The helper must have no network, secret, or runtime side effects — pure unit tests and import review.

---

### Task 1: Account-scoped Steam inventory identity

**Files:**
- Create: `services/steam_asset_identity.py`
- Modify: `docs/ARCHITECTURE.md`
- Modify: `docs/CURRENT_STATE.md`
- Modify: `docs/CHANGELOG.md`
- Test: `tests/test_steam_asset_identity.py`

**Interfaces:**
- `сформировать_идентификатор_единицы(steamid64: str, asset_id: str | int) -> str`
- `разобрать_идентификатор_единицы(unit_id: str) -> SteamAssetReference`
- `SteamAssetReference(steamid64: str, asset_id: str)`

- [x] Write tests for two-account collision resistance, canonicalization, round-trip, and invalid input.
- [x] Run the focused tests and verify they fail for the missing module/contract (initial RED: 17 failures; direct-construction invariant then reproduced RED separately).
- [x] Implement the minimal pure helper with strict ASCII numeric validation and fixed version prefix.
- [x] Run focused Steam identity tests and related account/inventory/adapter tests (56 passed), full Python 3.12 suite (2,136 passed, 2 skipped), compile check, pyflakes, and `git diff --check`.
- [x] Document that runtime routing remains disconnected; record actual test results and risk.
- [x] Commit and push the feature branch; open Draft PR #215 against the integration branch; verify all CI checks pass.
