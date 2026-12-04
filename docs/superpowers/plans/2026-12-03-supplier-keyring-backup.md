# Supplier Vault keyring backup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an explicit encrypted archive and fake-tested restore path for existing Supplier Vault key versions.

**Architecture:** A pure module serializes and encrypts the immutable keyring using fixed Scrypt parameters and AES-256-GCM. A separate manual CLI reads the Windows source only for backup/restore, prompts for the passphrase invisibly, verifies archives, and restores only absent or byte-identical credential entries.

**Tech Stack:** Python 3.12, existing `cryptography` dependency, Windows Credential Manager backend, pytest fake services.

**Spec:** `docs/superpowers/specs/2026-12-03-supplier-keyring-backup-design.md` and `docs/adr/0003-encrypted-supplier-keyring-backup.md`.

## Global Constraints

- No real key is created, read, written, restored, or uploaded during development or tests.
- Runtime, bot, ASF, production data, purchases, prices and Steam actions remain untouched.
- Plaintext keys/password phrases must not be written to archive headers, logs, errors, argv, environment, repr or test artifacts.
- All boundaries are fail-closed; restore never overwrites a stored version.
- Keep user-facing documentation in Russian; keep Python identifiers compatible with existing conventions.

## Review Focus

- Tampered archive or wrong passphrase must return the same generic safe decryption error.
- Duplicate JSON properties, unknown fields, wrong version and KDF parameter tampering must be rejected before expensive derivation.
- Oversized input, invalid Base64, wrong key length and missing current version must not allocate unbounded memory or leak values.
- Backup must not overwrite an existing destination; failed writes must not leave a plaintext secret.
- Restore must compare all existing versions before any write, reject conflicts without partial changes, and safely retry after an interrupted write.

## File Map

- `services/supplier_keyring_backup.py`: strict encrypted archive encode/decode; no IO or credential access.
- `scripts/manage_supplier_vault_keyring_backup.py`: manual backup/verify/restore CLI with hidden passphrase input.
- `tests/test_supplier_keyring_backup.py`: crypto format, corruption, bounds, no plaintext, CLI and fake restore coverage.
- `docs/RECOVERY.md`, `docs/SECURITY.md`, `docs/SUPPLIER_SDK.md`, `docs/ROADMAP.md`, `docs/CURRENT_STATE.md`, `docs/CHANGELOG.md`, `docs/TESTING.md`: runbook and truthful stage status.
- `docs/adr/0003-encrypted-supplier-keyring-backup.md`: permanent design record.

## Tasks

### Task 1 — Define and test the encrypted archive contract

- [x] Write failing tests for round-trip with two fake versions, encrypted output containing no encoded fake key, wrong passphrase/tamper rejection, unknown/duplicate fields, unsupported KDF values, size limit and malformed payload.
- [x] Run only `py -3.12 -m pytest -q tests/test_supplier_keyring_backup.py`; confirm the new tests fail because the module/API is absent.
- [x] Implement fixed Scrypt `n=2^14,r=8,p=1`, random 16-byte salt, AES-256-GCM 12-byte nonce and versioned canonical JSON wrapper with a 1 MiB maximum.
- [x] Keep key ID set and current ID encrypted; reuse the strict existing keyring validator after decrypt.
- [x] Rerun the focused test and confirm it passes; run `py_compile`, `pyflakes` on the module/test and `git diff --check`.

### Task 2 — Add safe offline file operations and CLI

- [x] Write failing tests for hidden passphrase prompt, minimum/maximum length, backup exclusive-create/no-overwrite, verify output redaction, and fail-closed CLI errors.
- [x] Run the focused CLI tests and confirm RED before implementation.
- [x] Implement `--backup PATH`, `--verify PATH`, `--restore PATH`; never accept passphrases via argv/env; require matching hidden confirmation for backup.
- [x] Enforce file size before reading; write only encrypted bytes; use exclusive creation and remove a newly created partial ciphertext file if writing fails.
- [x] Test CLI using a fake backend and temporary paths; `--help` is the only direct script execution (no actual credential access).
- [x] Rerun focused tests, `py_compile`, `pyflakes`, `git diff --check`.

### Task 3 — Implement idempotent Windows restore and document recovery

- [x] Write failing fake-backend tests proving existing identical versions are preserved, any preexisting conflict prevents all writes, absent versions are restored, and retry after a simulated partial write is safe.
- [x] Run those focused tests and confirm RED.
- [x] Add restore preflight that compares every existing entry before the first write; add only missing versions through the no-overwrite helper; keep current/available IDs as operator-supplied nonsecret metadata.
- [x] Document that archive/passphrase are separate, ACLs inherit from the chosen folder, verification is not a production restore proof, and provider/runtime activation remains open.
- [x] Run supplier vault, backup and full regression profiles; deployment-manifest coverage is included in the full suite.

### Task 4 — Full verification and integration

- [x] Run the complete Python 3.12 suite (2536 passed, 2 skipped), `py_compile`, `pyflakes`, `git diff --check`, and `pip-audit` for both lock files; all passed.
- [x] Review the complete diff for secrets, unrelated edits and overstated docs; confirm no real Windows Credential Manager access occurred.
- [ ] Commit to a `codex/` branch, push, create a Draft PR into `codex/publish-local-changes-2026-11-30`, verify GitHub Actions, and keep `main` untouched.
- [ ] Merge to the integration branch only after all checks pass; update Issue #150 without closing it and verify post-merge CI.
