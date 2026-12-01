# Fake Supplier Harness Implementation Plan

> **Execution:** Native autonomous implementation under the user's Steam Cart Bot 3.0 authorization.

**Goal:** Add a test-only supplier fake that exercises catalog, idempotent order creation, timeout recovery and the durable LittleFox journal without network or financial activity.

**Architecture:** Keep the fake and its test-only purchase flow under `tests/fakes/`; reuse `ТоварПоставщика`, `ПланЗакупки`, response parsing and the SQLite journal contracts. The fake owns only synthetic catalog, stock and order state; the flow guarantees journal-before-provider ordering and routes recovery to POST with the saved key/body or GET by saved ID. No production runtime is connected.

**Tech stack:** Python, pytest, existing dataclasses and temporary SQLite.

**Spec:** `docs/ROADMAP.md`, P3-02 and P11; `docs/SUPPLIER_SDK.md`.

## Global Constraints

- No HTTP calls, real purchases, balance changes, delivery, or runtime integration.
- Preserve Russian human-facing names and messages.
- Exact idempotency replay must return one synthetic provider order and consume stock once.
- Never log or persist synthetic delivery data in the operation journal.

## Review Focus

- Lost response after provider acceptance: replay same key/body returns same provider order.
- Same idempotency key with changed purchase parameters: reject without a second order or stock decrement.
- Insufficient finite stock: reject before order creation; unlimited stock remains unlimited.
- Restart recovery: journal issues POST with the exact saved body when provider order ID is unknown, then persists the recovered ID/status.
- Fake code and synthetic delivery data remain test-only and absent from the deployment manifest.

## Task 1: Fake supplier and recovery contract tests

**Files:** create `tests/fakes/supplier.py`, `tests/test_fake_supplier.py`; update `docs/TESTING.md`, `docs/SUPPLIER_SDK.md`, `docs/ROADMAP.md`, `docs/CURRENT_STATE.md`, `docs/CHANGELOG.md`.

- [x] Write tests first for catalog lookup, accepted-order timeout/replay, changed-parameter conflict, finite stock, unlimited stock, journal recovery by POST or known-ID GET, and processing-to-delivered recovery after reopening SQLite.
- [x] Run the new tests and confirm they fail because the fake supplier module does not exist.
- [x] Implement an in-memory fake with deterministic response data, exact idempotency binding, stock accounting, and one-shot API rejection/lost-response faults.
- [x] Implement a test-only flow that always registers before provider access, persists processing/recovery/terminal status, and resumes only from the saved journal instruction.
- [x] Allow the fake to advance a documented in-flight response to a terminal response, and verify GET recovery does not create another order.
- [x] Run the fake supplier tests and related supplier/journal tests (71 passed) and full regression suite (1,891 passed, 2 skipped).
- [ ] Check diff, document verified outcomes and limitations, commit, push a `codex/` branch and update the Draft PR stacked on PR #144.
