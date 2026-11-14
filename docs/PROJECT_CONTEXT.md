# PROJECT CONTEXT — Steam Cart Bot v2

## Purpose

This repository is the technical base for a future Universal Digital Marketplace / Trading Engine. Steam Cards remain an important product direction, but the target is not limited to Steam Cards.

The system is intended to support:
- FunPay as the primary marketplace;
- Playerok as an existing integration that must be preserved;
- universal products/categories rather than Steam-specific hardcoding;
- inventory and stock management;
- procurement from external suppliers;
- acquisition of cheap lots from other FunPay sellers;
- profit calculation and margin protection;
- market scanning and price history;
- automatic pricing/dumping with safety limits;
- future plugins, analytics, AI assistance, and additional marketplaces.

## Fixed technology direction

- Python — primary programming language.
- SQLite — initial database.
- PostgreSQL — later, when scale requires it.
- FastAPI — API/backend layer.
- Telegram — administration/control interface.
- JSON/YAML/TOML — configuration where appropriate.
- PowerShell — Windows operational scripts.
- Bash/Docker — later Linux/VPS/container operations.
- Redis — only if a concrete requirement appears for queues/cache/locks/rate limiting/distributed workers.
- Frontend framework — not fixed until a real requirement appears.

Do not repeatedly reconsider this stack without a concrete technical reason.

## Architecture direction

Telegram Admin Dashboard
→ Application Core
→ marketplace/supplier adapters.

Application Core domains:
- Order Service
- Inventory Service
- Procurement Engine
- Pricing Engine
- Profit/Analytics Engine
- Risk/Safety Engine
- Plugin Runtime
- AI advisory layer

Adapters:
- FunPay
- Playerok
- external suppliers
- future marketplaces

## Procurement model

Two distinct procurement mechanisms must be supported:

1. External Supplier Procurement
   - compare eligible suppliers;
   - choose a suitable supplier based on more than raw price;
   - consider price, availability, delivery speed, success rate, stability, returns and risk;
   - calculate true acquisition cost and expected profit before purchase.

2. FunPay Market Acquisition
   - monitor selected FunPay category/product;
   - filter by product characteristics;
   - configurable target quantity;
   - configurable minimum/maximum purchase price;
   - seller limits and allow/deny lists;
   - buy only when all safety/profit rules pass;
   - stop at target stock/budget;
   - initially READ ONLY / DRY RUN / MANUAL CONFIRM;
   - real purchases require separate explicit authorization.

Example configuration must be generic, not hardcoded to Steam Cards:
category → product filter → target quantity → max purchase price → seller filters → budget → profit guard → acquisition action.

## Order safety

Expected order states:
NEW → PROCESSING → DELIVERED
or
PROCESSING → FAILED / CANCELLED.

Duplicate events, retries, restarts and timeouts must not cause duplicate delivery.

Before critical delivery:
- verify current order state;
- verify inventory/reservation;
- use idempotency protection.

After successful delivery:
- persist the successful state reliably.

If the actual external state is uncertain:
UNKNOWN → STOP → OPERATOR.

Never automatically deliver again merely because a local record says PROCESSING.

## Inventory / reservation

Target model:
inventory available → RESERVED → delivery → DELIVERED.

Reservations need concurrency protection and safe release on FAILED/CANCELLED, with TTL where appropriate.

Actual external state is more important than an assumed local state.

## Pricing / profit

True cost should account for:
- acquisition price;
- supplier/market fees;
- FunPay commission;
- currency conversion where applicable;
- reserves/other costs.

Pricing must have hard guards:
- minimum profitable price;
- configured floor/ceiling;
- anti-dumping protection;
- emergency stop.

AI may recommend; deterministic engines enforce safety rules.

## Plugins

Only trusted/verified/approved plugins should be considered for integration.

Plugin metadata should eventually include:
- name/version;
- author/source;
- hash;
- permissions;
- dependencies;
- risk level;
- supported project version;
- changelog.

Potential trust levels:
Trusted / Verified / Review Required / Blocked.

Never grant a plugin access to secrets or money-moving operations merely because it is convenient.

## FunPay priorities

FunPay is the main priority.

P0 focus:
- configuration;
- /fp;
- /fp status;
- /fp_status;
- Golden Key handling;
- order processing;
- duplicate protection;
- delivery states;
- restart recovery;
- logging;
- API errors.

Important rule:
- /fp, /fp status and /fp_status are read-only;
- they must not replace, clear or mutate the stored FunPay Golden Key;
- they must not change configuration.

FunPayBot and FunPayCardinal are references for ideas/architecture only. Do not copy closed implementations. Adapt safe ideas to this repository.

## Playerok

Playerok is preserved.

Do not rewrite, remove or degrade Playerok without a separate task.

When changing shared code, explicitly consider Playerok impact.

## Safety / production

Until separately authorized:
- no real FunPay purchases;
- no real sales;
- no real Steam card delivery;
- no Steam Trade Offers;
- no mass price/lot changes;
- no automatic product delivery;
- no financial operations;
- no automatic withdrawals.

Use READ ONLY / DRY RUN / MANUAL CONFIRM modes first.

Never expose secrets. If a secret appears, display only ***REDACTED***.

Do not modify .env, credentials, authentication, FunPay Golden Key, Steam/Playerok access or external-service secrets without explicit authorization.

## Change discipline

- Inspect factual implementation first.
- Identify the exact cause.
- Make the smallest safe change.
- Preserve working code.
- Do not overwrite local work with GitHub versions.
- No mass refactor for a small fix.
- No repeated checks when code/environment did not change.
- Relevant test first; then git diff --check.
- Full pytest only when justified by scope or requested.
- Never claim PASS when a check was not actually run.

Dangerous git commands are prohibited:
- git reset --hard
- git checkout -- .
- git clean -fd

Commit/push/merge/release/delete branch require explicit authorization, except that the user has separately authorized automatic commits/updates of the project-context files maintained for continuity. That authorization does not extend to source code or operational files.

## Working protocol

One task at a time.

Task IDs should be used for continuity, for example:
P0-01, P0-02, P1-01, etc.

Fixed decisions stay fixed unless a concrete technical reason requires reconsideration.

New ideas go to BACKLOG instead of interrupting the current task.

Separate:
- confirmed fact;
- assumption;
- test result;
- environment problem;
- future task.

At the end of meaningful work, update CURRENT_STATE.md automatically.

## Context continuity

PROJECT_CONTEXT.md is the stable project charter.

CURRENT_STATE.md is the live handoff:
- current phase/task;
- last completed work;
- checks actually run;
- current blockers;
- decisions made;
- files changed;
- next concrete step.

These context files are maintained automatically. They are not a substitute for local runtime state or git status.

## Source-of-truth priority

1. Actual local/project implementation when available.
2. Current repository state.
3. Project context and current-state documents.
4. Verified external documentation/research.
5. General model knowledge.

Do not infer a successful local change merely because a GitHub file exists.

## Current known baseline

The repository already contains historical project checkpoint documentation. The last explicitly recorded checkpoint in the repository is dated 2026-11-03 and reported 396 passing tests, compileall PASS and git diff --check PASS, with local uncommitted changes at that time.

That checkpoint is historical, not proof of the current local state.

