# Безопасные разделы настроек Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Добавить в Dashboard недостающие навигацию «Система», «Аналитика», «Настройки» и безопасную страницу состояния режима без изменения конфигурации.

**Architecture:** `создать_сервер` получает строго ограниченный режим запуска и отдаёт безопасную сводку через отдельный bearer-authenticated read-only endpoint. Demo и local launcher выбирают свой enum; интерфейс рендерит ответ обычным `textContent`.

**Tech Stack:** Python 3.12, `ThreadingHTTPServer`, встроенный HTML/JavaScript, pytest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-05-dashboard-settings-readonly-design.md`

## Global Constraints

- Web Dashboard привязан только к `127.0.0.1`.
- Любой API endpoint настроек требует Bearer-токен и не принимает токен в URL.
- Не раскрывать секреты и точные пути `C:\CardBot`.
- Не выполнять реальные продажи, закупки, Steam Trade Offers, выдачу или изменение цен/лотов.
- Автовыдача остаётся выключенной; runtime и ASF не запускаются.

## Review Focus

- Неавторизованный запрос и токен в URL получают отказ; проверяется тестом endpoint.
- Режим вне enum отклоняется до запуска сервера; проверяется параметризованным тестом конструктора.
- В DTO нет локального пути, токена или конфигурационных значений; проверяется literal allowlist тестом.
- Demo и local режимы показывают различные источники; проверяется через реальные server factory функции.
- Текст из ответа вставляется без HTML интерпретации; проверяется browser regression для настроек.

---

### Task 1: Показать безопасные системные настройки

**Files:**
- Modify: `web_dashboard.py`
- Modify: `dashboard_demo.py`, `dashboard_local.py`
- Modify: `tests/test_web_dashboard_status.py`, `tests/test_dashboard_demo.py`, `tests/test_dashboard_local.py`, при необходимости `tests/test_dashboard_browser.py`
- Modify: `docs/CURRENT_STATE.md`, `docs/ROADMAP.md`, `docs/CHANGELOG.md`
- Create: `docs/superpowers/specs/2026-12-05-dashboard-settings-readonly-design.md`
- Create: `docs/superpowers/plans/2026-12-05-dashboard-settings-readonly.md`

**Interface:**
- `создать_сервер(..., режим_панели="local_read_only")`; допускаются только `demo` и `local_read_only`.
- `GET /api/settings` возвращает `режим`, `источник`, `только_чтение`, `внешние_подключения`, `автовыдача`, `изменение_цен_и_лотов`.
- Demo сообщает источник «Синтетические данные»; local сообщает «Явно указанный локальный каталог» без выдачи пути.

- [x] **Step 1: Write a failing contract test** — endpoint авторизован, enum строгий, DTO состоит только из allowlist-полей, HTML содержит Система/Аналитика/Настройки и настройки видны в браузере.
- [x] **Step 2: Run the focused contract tests and verify the expected failure** — `py -3.12 -m pytest -q tests/test_web_dashboard_status.py tests/test_dashboard_demo.py tests/test_dashboard_local.py tests/test_dashboard_browser.py`.
- [x] **Step 3: Implement the read-only settings DTO and mode-specific launcher wiring** — без чтения секретов/конфигов, без записи и внешних запросов.
- [x] **Step 4: Run focused tests, then full regression** — целевые файлы выше и `py -3.12 -m pytest -q`; также `git diff --check`.
- [x] **Step 5: Update Russian status documents and review the complete diff** — описать режимы, API и ограничения; подтвердить отсутствие paths/secrets и mutation routes.
- [x] **Step 6: Commit and publish a Draft PR** — ветка опубликована; Python 3.11/3.12, browser, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли.
