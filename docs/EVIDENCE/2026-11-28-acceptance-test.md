# Acceptance evidence — 2026-11-28

## Scope

One explicitly authorized FunPay/Steam test order only. No purchases, payments,
bulk delivery, price changes, or replenishment were performed.

## Evidence

- Repository/runtime revision: `994198c660b6ec6d115b3aeaa9bbfee890e33af1`.
- Updater command: `update_bot.ps1 -WaitForBot -Restart -ExpectedSha <full SHA>`.
- Updater result: `UPDATED:<full SHA>`; backup created under `backups/`.
- Heartbeat revision matched the SHA; watchdog last result was `0`.
- Order: `K4L4EEPP`, FunPay node `297865070`, one set.
- Steam offer `9513468937` was read in the authenticated sent-offers page and showed
  the accepted state.
- Ledger was reconciled through the equivalent of `/fpofferresolve ... accepted`:
  status `completed`, reservation cleared, terminal-order index written.
- Replay of the same input returned `duplicate` and retained the original offer ID.
- Verification command: `.venv\\Scripts\\python.exe -m pytest -q` → `592 passed`.
- Secret scan, Telegram-handler verification, `git diff --check`, and clean-worktree
  checks passed.

## Remaining limitations

This evidence proves one controlled end-to-end delivery only. It does not authorize
or prove readiness for unattended mass delivery, purchasing, replenishment, or price
automation.
