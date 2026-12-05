# Dashboard settings execution ledger

- Base: `e5c9db22d45ad11b3d849ad9f6b9924410f2d674` (`origin/main`).
- Branch/worktree: `codex/dashboard-settings-readonly-2026-12-05`.
- Ruling: keep settings read-only and show only mode/source/safety flags — the requested dashboard is local, while edits to commerce configuration risk changing production behavior.
- RED: `test_settings_endpoint_requires_bearer_and_returns_allowlisted_snapshot` returned expected 404 before `/api/settings` existed.
- GREEN: Dashboard focused suite — 84 passed; additional invalid-mode test — 1 passed.
- Full suite: `py -3.12 -m pytest -q` — 2739 passed, 3 skipped in 171.30s.
- Browser review after the final test cleanup: 4 passed; desktop/mobile screenshots visually inspected at `C:\Users\Koka7\AppData\Local\Temp\steam-cart-dashboard-settings-review`.
- Final `git diff --check`: passed.
- No bot, ASF, credentials, local store files, marketplace, Steam, or purchase/delivery operations were used.
- Delivery record: commit and push completed, Draft PR #368 created, full CI checks passed on its current head.
