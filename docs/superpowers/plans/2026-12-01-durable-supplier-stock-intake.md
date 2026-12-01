# Долговечное зачисление товара поставщика — план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Атомарно и идемпотентно зачислять подтверждённые synthetic/normalized поступления в общее SQLite-ядро, включая безопасный повтор после перезапуска.

**Architecture:** Схема v7 хранит квитанцию и digest unit IDs внутри торгового SQLite store; новая операция в одной транзакции создаёт квитанцию, единицы и аудит. Fake-мост сохраняет отдельный purchase journal и при terminal delivered сверяет поставщика GET-ом, используя ключ закупки как ключ квитанции.

**Tech Stack:** Python 3.12, стандартный `sqlite3`, pytest, существующие fake adapters.

**Spec:** `docs/superpowers/specs/2026-12-01-durable-supplier-stock-intake-design.md`

## Global Constraints

- Не подключать fake-код, закупки или новый метод склада к runtime обработчикам.
- Не выполнять сетевые вызовы, реальные закупки, выдачу, платежи или Steam Trade Offers.
- Не хранить `delivery_data`, сырой ответ поставщика, секреты или дублирующий список unit IDs в квитанции.
- Не менять production JSON и не переключать источник истины.
- Сохранить русский язык человекочитаемых сообщений и текущие совместимые интерфейсы.

## Review Focus

- Повтор одинаковой операции после reopen не создаёт вторые свободные единицы — тест ядра и restart fake-магазина.
- Повтор ключа с другим SKU/набором единиц конфликтует без побочных записей — тест ядра.
- Повтор unit ID, уже принадлежащего складу, не оставляет частичную квитанцию — тест rollback.
- Параллельное поступление одного ключа зачисляет единицы один раз — concurrency test.
- Статус поставщика не `delivered` не меняет склад — integration test.

---

### Task 1: Durable receipt и атомарное зачисление в SQLite

**Files:**
- Modify: `services/sqlite_trading_store.py`
- Test: `tests/test_sqlite_trading_store.py`

**Interfaces:**
- Produces: `зачислить_поступление(ключ_поступления: str, товар_id: str, единицы: Iterable[str]) -> bool`.
- `True` означает новое зачисление; точный повтор receipt key/product/canonical unit set возвращает `False`; конфликт идентичности под тем же ключом или чужого unit ID поднимает `КонфликтРезервирования`.

- [x] Написать тесты: версия схемы 7 и сохранение существующих stock при миграции v6; новая квитанция добавляет все units; exact replay после reopen возвращает `False`; изменённый payload под тем же ключом блокируется; конфликт existing unit полностью откатывает новую квитанцию; два параллельных вызова с одним ключом создают единицы один раз; integrity check замечает отсутствие receipt table.
- [x] Запустить новые тесты и увидеть ожидаемый провал из-за версии схемы/отсутствующей операции.
- [x] Добавить transactional migration v6→v7, таблицу `supplier_stock_receipts` и включить её в проверку полноты схемы.
- [x] Добавить нормализацию/валидацию и атомарный метод с canonical SHA-256 digest, вставкой receipt, inventory units и audit.
- [x] Запустить тесты `tests/test_sqlite_trading_store.py` и соседние queue/core tests.
- [x] Обновить схему/миграции в `docs/ARCHITECTURE.md` и дорожной карте; зафиксировать тесты и rollback.
- [x] Commit: `Добавить атомарное зачисление поступлений в склад` (`8398b8b`). Дополнительное исправление по итогам ревью: integrity check проверяет наличие таблицы поступлений v7.

### Task 2: Crash-safe replay в fake-магазине

**Files:**
- Modify: `tests/fakes/supplier_shop.py`
- Modify: `tests/test_fake_supplier_shop.py`
- Modify: `docs/SUPPLIER_SDK.md`, `docs/TESTING.md`, `docs/CURRENT_STATE.md`, `CHANGELOG.md`

**Interfaces:**
- Consumes: `SQLiteТорговоеХранилище.зачислить_поступление(...)` из Task 1.
- Fake bridge применяет delivered response через durable receipt. Если purchase journal уже terminal delivered, он выполняет GET по сохранённому provider ID, повторно валидирует ответ сохранённым планом и повторяет receipt application.

- [x] Написать интеграционный тест: после receipt commit симулировать сбой, открыть purchase journal и trading store заново; новый bridge повторно GET-сверяет заказ; receipt предотвращает дубль; отложенный paid event вызывает одну fake-выдачу.
- [x] Запустить новый тест и подтвердить сбой из-за terminal journal recovery/текущей in-memory защиты.
- [x] Заменить marker в памяти на persisted stock receipt; для terminal delivered читать план и provider ID из journal и делать только fake GET.
- [x] Проверить processing/failed/refunded статусы не добавляют stock и delivery data не попадает в обе SQLite базы.
- [x] Запустить профильные тесты и полный набор с coverage; выполнить compileall, pyflakes и `git diff --check`.
- [x] Документировать фактические результаты, ограничения live-интеграции и безопасный откат.
- [x] Commit: `Проверить повтор зачисления поставщика после перезапуска` (`632b05b`).

## Завершение

- [x] Весь suite green: 1 918 passed, 2 skipped; coverage 90% при CI floor 75%.
- [x] `git status` чистый, diff без whitespace errors после итогового commit.
- [x] Запушить рабочую ветку и обновить открытый Draft PR #146; `main` не менялся.
- [x] GitHub Actions для SHA `d11c7d1366d03142be4945708703196c7ca7dcc2`: run `46597701200` успешно прошёл все четыре job, включая regression на Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke и аудит зависимостей.

## Результат отдельного саморевью

- Обнаружено: integrity check не замечал удаление `supplier_stock_receipts`. Исправлено: тест `test_integrity_check_detects_missing_supplier_receipt_table` сначала упал, затем прошёл после проверки наличия таблицы; профиль — 123 passed, полный suite — 1 918 passed, 2 skipped.
- Проверка выполнена автором: независимый субагент для ревью не использовался.

