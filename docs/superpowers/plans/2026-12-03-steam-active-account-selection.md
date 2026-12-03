# Steam Active Account Selection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Keep Steam account configuration loading safe when the optional `active` field has an unhashable or otherwise non-string value.

**Architecture:** Validate the type of the selected account name before looking it up in the already validated account mapping. Preserve the existing first-valid-account fallback and keep loading read-only.

**Tech Stack:** Python 3.11+, pytest, standard library.

**Spec:** `docs/superpowers/specs/2026-12-03-steam-active-account-selection-design.md`

## Global Constraints

- Do not modify Steam sessions, credentials, ASF selection, runtime files, or external services.
- Keep user-facing text and documentation in Russian.
- Do not change the account configuration format.

## Review Focus

- JSON array/object as `active` must not raise `TypeError`; it must fall back to the first validated account.
- A valid string `active` must retain current precedence over fallback.
- The loader must not rewrite the configuration file.

---

### Task 1: Type-safe active account lookup

**Files:**
- Modify: `services/steam_account_service.py`
- Test: `tests/test_steam_accounts.py`
- Modify: `docs/CURRENT_STATE.md`, `docs/CHANGELOG.md`, `docs/ROADMAP.md`

**Interfaces:**
- Consumes: `загрузить_аккаунты(path: str | Path) -> dict[str, Any]`
- Produces: unchanged return contract; invalid `active` selects first valid account or `None` when none exist.

- [x] Add failing tests for array and object `active`, asserting fallback and no file writes.
- [x] Run those tests and confirm the current unhashable-key `TypeError`.
- [x] Guard dictionary membership with `isinstance(active, str)` and preserve fallback order.
- [x] Run the focused account tests, compile check, and `git diff --check`.
- [x] Update Russian state/changelog/roadmap with actual verification results.
- [x] Inspect diff, commit, push, update Draft PR #223, and verify CI.
