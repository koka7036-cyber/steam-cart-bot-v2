# Steam Account Routing Preview Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a read-only preview of the first Steam account that can satisfy an order from fresh owner-scoped inventory snapshots.

**Architecture:** Extend `SteamAccountReservationRouter` with a preview method that shares the current account validation and asset-selection rules. Keep reservation as a distinct final operation that consumes the preview result through the existing atomic adapter.

**Tech Stack:** Python, pytest, SQLite fake/local store.

**Spec:** `docs/superpowers/specs/2026-12-08-steam-account-routing-preview-design.md`

## Global Constraints

- No real Steam/ASF requests, Steam Trade Offers, order mutations, or production configuration changes.
- The preview uses only explicit `unit_id → product_id` mappings and checks the presence of a previously registered in-memory session without revalidation.
- Session liveness is unknown during preview; the atomic reservation boundary performs the live revalidation.
- Do not return or log cookies.
- The preview does not reserve stock and must be described as advisory.

## Review Focus

- Invalid or duplicate Steam IDs fail closed; test in `test_preview_rejects_duplicate_accounts_before_selection`.
- A cache owned by another account fails closed; test in `test_preview_rejects_mismatched_snapshot_owner`.
- Missing session records and missing/stale/future-dated snapshots cannot be selected; registered-session liveness is not checked by preview.
- Unrepresentably large integer timestamps are rejected safely; test in `test_preview_skips_unrepresentably_large_snapshot_timestamp`.
- Incomplete product mappings cannot satisfy an order; test in `test_preview_requires_exact_mapped_units`.
- Preview leaves the reservation adapter and SQLite stock untouched; test in `test_preview_does_not_reserve_or_mutate_store`.

---

### Task 1: Add a read-only route preview contract

**Files:**
- Modify: `services/steam_account_routing.py`
- Test: `tests/test_steam_account_routing.py`

**Interfaces:**
- Produce frozen dataclass `SteamAccountRoutePreview(steamid64: str, unit_ids: tuple[str, ...], required_units: int)`.
- Produce `SteamAccountReservationRouter.предпросмотреть_маршрут(заказ, порядок_аккаунтов, остатки_по_аккаунтам, продукт_по_unit_id) -> SteamAccountRoutePreview`.
- Preserve the existing `зарезервировать_наборы(...)` signature and exception behavior.

- [x] Add tests for first eligible account, invalid owner, stale/missing/future snapshots and explicit product mapping.
- [x] Prove preview does not call the registry validator or evict a registered session; the final reservation still revalidates at its operation boundary.
- [x] Add a test proving preview never calls the reservation adapter and leaves SQLite inventory/reservations unchanged.
- [x] Run the focused new tests and confirm they fail before implementation.
- [x] Implement the preview by extracting the existing candidate-selection logic; do not call the reservation adapter from it.
- [x] Refactor `зарезервировать_наборы` to call preview, then make exactly one existing atomic reservation call for the returned account/assets.
- [x] Run `py -3.12 -m pytest -q tests/test_steam_account_routing.py tests/test_steam_inventory_reservation_adapter.py tests/test_steam_session_registry.py` (**42 passed**), full `py -3.12 -m pytest -q` (**2971 passed, 12 skipped**) and `git diff --check`.

### Task 2: Record the verified contract

**Files:**
- Modify: `docs/ARCHITECTURE.md`
- Modify: `docs/SECURITY.md`
- Modify: `docs/CURRENT_STATE.md`
- Modify: `docs/ROADMAP.md`
- Modify: `docs/CHANGELOG.md`
- Modify: GitHub Issue #62 after the verified branch commit is pushed.

- [x] Document that preview is advisory and does not guarantee atomic reservation.
- [x] Record focused/full test results, remaining Dashboard product-mapping gap, and rollback steps.
- [ ] Run final `git diff --check`, commit the verified change, push a `codex/` branch and open/update a Draft PR.
