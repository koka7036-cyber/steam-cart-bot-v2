# Fake Supplier Harness Implementation Plan

> **Execution:** Native autonomous implementation under the user's Steam Cart Bot 3.0 authorization.

**Goal:** Add a test-only supplier fake that exercises catalog, idempotent order creation, timeout recovery and the durable LittleFox journal without network or financial activity.

**Architecture:** Keep the fake under `tests/fakes/`; reuse `ТоварПоставщика`, `ПланЗакупки`, response parsing and the SQLite journal contracts. The fake owns only synthetic catalog, stock and order state. Tests drive the journal/fake sequence across a simulated restart; no production runtime is connected.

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

- [ ] Write tests first for catalog lookup, accepted-order timeout/replay, changed-parameter conflict, finite stock, unlimited stock and journal recovery after reopening SQLite.
- [ ] Run the new tests and confirm they fail because the fake supplier module does not exist.
- [ ] Implement an in-memory fake with deterministic response data, exact idempotency binding, stock accounting, and a one-shot lost-response fault.
- [ ] Run the fake supplier tests, related supplier/journal tests and full regression suite.
- [ ] Check diff, document verified outcomes and limitations, commit, push a `codex/` branch and open a Draft PR stacked on PR #144.
