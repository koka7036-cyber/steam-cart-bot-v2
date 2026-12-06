# Read-only список Steam/ASF профилей — Implementation Plan

> **For agentic workers:** использовать native implementation текущим агентом. Выполнять задачи последовательно, каждая с TDD-проверкой.

**Goal:** Показать в Dashboard настроенные Steam/ASF профили, не запуская ASF и не изменяя рабочую конфигурацию.

**Architecture:** Local mode читает `steam_accounts.json` из выбранного каталога через `services.steam_account_service.загрузить_аккаунты`; demo mode передаёт только синтетические записи. Авторизованный `GET /api/steam/accounts` отдаёт allowlist DTO, отдельная страница выводит его через `textContent` и помечает связь как непроверенную.

**Tech Stack:** Python 3.12+, стандартный `http.server`, существующий HTML/JavaScript и Playwright browser tests; новые зависимости не добавляются.

**Spec:** `docs/superpowers/specs/2026-12-06-dashboard-steam-account-list-design.md`

## Global Constraints

- Сохранить read-only режим; ASF IPC, Steam auth, runtime и сеть не использовать.
- Не менять `steam_accounts.json`, cookies, пароли, активный аккаунт, склад или Trade path.
- Demo показывает только синтетические идентификаторы.
- Любой пользовательский текст рендерить как текст, не HTML.
- API возвращает только имя профиля, отображаемое имя, SteamID64 и ASF bot name.

## Review Focus

- Неавторизованный запрос не вызывает provider и получает HTTP 401 — `test_steam_accounts_endpoint_requires_bearer`.
- Отсутствующий файл отличается от повреждённого и не выдаёт ошибку за пустой список — `test_local_steam_accounts_provider_distinguishes_missing_and_invalid_file`.
- Дополнительные поля с секретами не попадают в API response — `test_steam_accounts_endpoint_returns_allowlisted_fields_only`.
- Вредный display name остаётся текстом в demo browser — `test_demo_dashboard_steam_accounts_render_as_text`.
- UI прямо сообщает, что связь с Steam/ASF не проверена — `test_demo_dashboard_renders_steam_accounts_as_unverified`.

---

### Task 1: Контракт read-only API профилей

**Files:**
- Modify: `web_dashboard.py`
- Modify: `dashboard_local.py`
- Modify: `dashboard_demo.py`
- Test: `tests/test_web_dashboard_status.py`
- Test: `tests/test_dashboard_local.py`
- Test: `tests/test_dashboard_demo.py`

**Interfaces:**
- `создать_сервер(..., поставщик_аккаунтов_steam: Callable[[], dict[str, Any] | None] | None = None)`.
- Local provider returns sanitized loader config or `None` only when `steam_accounts.json` is absent.
- `GET /api/steam/accounts` returns `состояние`, `режим`, and a bounded list of four allowlisted strings per account.

- [x] Написать endpoint tests: Bearer required, no provider call on 401, no secret keys in response, query parameters rejected, safe 503 on provider error.
- [x] Запустить новые тесты и увидеть ожидаемый red.
- [x] Реализовать provider plumbing and serializer; distinguish absent local file from malformed file; cap at 100 accounts.
- [x] Запустить `tests/test_web_dashboard_status.py tests/test_dashboard_local.py tests/test_dashboard_demo.py`.

### Task 2: Страница «Профили Steam»

**Files:**
- Modify: `web_dashboard.py`
- Test: `tests/test_dashboard_browser.py`

**Interfaces:** consume `/api/steam/accounts`; no new mutation endpoint.

- [x] Add navigation and an independent `data-page="раздел-steam-аккаунты"` view with refresh action and empty/error/loading states.
- [x] Add browser tests for demo rows, unverified status, hostile text rendering, and responsive layout.
- [x] Run focused browser checks; no JavaScript errors or horizontal page overflow found.

### Task 3: Документация и доставка

**Files:**
- Modify: `docs/CURRENT_STATE.md`, `docs/ROADMAP.md`, `docs/CHANGELOG.md`, `docs/TESTING.md`.

- [x] Document exact tested behavior, demo/local data sources, unverified identity state, and rollback.
- [x] Run focused API/browser tests (**96 passed**), `py_compile`, and `git diff --check`.
- [x] Review the complete diff for accidental write paths, secrets, and ASF/Steam network calls.
- [x] Commit `59d2992`, push `codex/dashboard-steam-accounts`, create Draft PR #395; all CI checks for the code commit passed. Do not merge.
