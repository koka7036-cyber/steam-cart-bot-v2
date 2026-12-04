# Marketplace Inbox Leases Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fencing token и конечная lease не позволяют устаревшему worker изменять claim после восстановления и повторной выдачи события.

**Architecture:** SQLite schema v5 хранит token и deadline текущего claim. `забрать_события` назначает уникальный token; event переносит token как runtime metadata без изменения равенства доменного события. Все состояния processing меняются только с актуальным токеном до срока lease; recovery переочередивает лишь просроченные claims.

**Tech Stack:** Python 3.12, SQLite, pytest.

**Spec:** `docs/superpowers/specs/2026-12-01-marketplace-inbox-leases-design.md`

## Global Constraints

- Русский язык для документации и сообщений.
- Сохранять legacy FunPay/Playerok ledger и имеющийся runtime.
- Не выполнять live trade/delivery или менять production данные.
- Держать каждое изменение fail-closed и идемпотентным.

## Review Focus

- Просроченный worker не ACK-ает event после reclaim: покрыть устаревший token.
- Два worker не получают один активный claim: сохранить concurrent claim test.
- Активный claim не возвращается recovery: проверять до и после expiry.
- Token нельзя повторно использовать после следующего claim: сравнить токены двух поколений.
- Lease продлевает только текущий действующий владелец: проверить wrong token и expiry.

---

### Task 1: Схема lease и контракты claim

**Files:** `services/trading_core.py`, `services/sqlite_trading_store.py`, `tests/test_sqlite_trading_store.py`

**Interfaces:** `SQLiteТорговоеХранилище(path, *, timeout=10.0, clock=time.time)`; `забрать_события(limit=10, *, источник=None, lease_seconds=60)`; event carries non-comparing `claim_token`; `продлить_аренду(source,event_id,claim_token,lease_seconds=60)`.

- [x] Написать тесты schema v5 migration, token issuance, lease renewal, active-vs-expired recovery and stale-token fence.
- [x] Запустить тесты и убедиться, что они падают из-за отсутствующего контракта/schema.
- [x] Реализовать миграцию v4→v5, часы, уникальные claim token и renewal с проверкой token/state/deadline.
- [x] Запустить SQLite tests и проверить, что прежние данные orders/reservations/inventory сохранены.

### Task 2: Fenced state transitions and consumer integration

**Files:** `services/sqlite_trading_store.py`, `services/playerok_inbox_consumer.py`, `tests/test_sqlite_trading_store.py`, `tests/test_playerok_inbox_consumer.py`

**Interfaces:** `завершить_событие`, `отправить_событие_на_проверку` и `отложить_событие` принимают обязательный `claim_token`; recovery обновляет только `lease_until <= clock()` и очищает ownership.

- [x] Написать tests, что без/с неправильным/просроченным token невозможно менять claim, правильный token работает, и old token не меняет уже повторно заявленное событие.
- [x] Запустить tests и подтвердить ожидаемое падение на отсутствующем аргументе/API.
- [x] Реализовать SQL fencing; передать `event.claim_token` во все Playerok consumer transition calls.
- [x] Запустить SQLite + Playerok consumer tests.

### Task 3: Документация и полный regression

**Files:** `docs/ARCHITECTURE.md`, `docs/CURRENT_STATE.md`, `docs/TESTING.md`, `docs/ROADMAP.md`, `docs/CHANGELOG.md`

- [x] Обновить описание recovery и multi-process ограничения.
- [x] Запустить полный regression под `.venv312`, coverage, pyflakes, compileall, `git diff --check`.
- [ ] Создать отдельные коммиты функциональности и CI evidence; push в текущую рабочую ветку и проверить Actions и Draft PR.
