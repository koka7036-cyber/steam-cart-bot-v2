# GitHub Actions evidence — 2026-11-28

The workflow file is active and repository Actions are enabled. The latest push
run for `b1cab29d86b965bbec5af63396a8e7b4577cee1a` ended in failure before any
step executed:

- run: `46144409784`;
- workflow: `Python checks`;
- jobs had `runner_id=0`, an empty `runner_name`, and an empty `steps` array;
- repository Actions permissions: enabled, allowed actions: all;
- repository self-hosted runner count: `0`.

This is an external GitHub runner/account availability blocker, not a failed
repository test step. Local evidence remains green: `592 passed`, secret scan,
runtime-file scan, line-ending check, PowerShell parser/integrity checks, and
`git diff --check` pass.

The project must not claim GitHub CI readiness until a GitHub-hosted or
self-hosted runner executes the workflow and produces completed checks.
