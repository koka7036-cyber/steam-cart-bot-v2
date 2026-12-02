# Legacy Migration Rehearsal Implementation Plan

> **Для исполнителя:** автономно выполнить этот план в рабочей ветке; каждый шаг является проверяемым и должен быть отмечен после выполнения.

**Цель:** выполнить миграционную репетицию FunPay JSON ledger и Steam inventory cache в удаляемой временной SQLite-копии, не переключая runtime.

**Архитектура:** безопасный bounded reader загружает только явно переданные источники и карту. Изолированный сервис валидирует явные связи, строит схему SQLite v9 в автоматически удаляемом временном каталоге, проверяет целостность и возвращает агрегированный отчёт с постоянным запретом production-переключения.

**Технологии:** Python 3.12, стандартные `sqlite3` и `tempfile`, существующий `SQLiteТорговоеХранилище`, pytest.

**Спецификация:** `docs/superpowers/specs/2026-12-02-legacy-migration-rehearsal-design.md`.

## Ограничения

- Использовать только явно заданные пути; не обнаруживать и не открывать production-файлы автоматически.
- Не изменять JSON, runtime, рабочую SQLite, цены, резервы, Steam-сессии, credentials и внешние сервисы.
- Не выводить идентификаторы источников или временный путь.
- Любой отчёт имеет `production_ready=false`; репетиция не разрешает cutover.
- Состояния, товары и количества задаются явной картой; эвристики по тексту запрещены.

## Область ревью

- Потерянная связь `asset_to_unit` — репетиция должна закрыться без создания части staging-базы.
- Неверный order/product/quantity mapping — входные файлы и рабочий runtime остаются неизменными.
- Tombstone без однозначного владельца — импорт не выдумывает связь.
- Неизвестный статус и mixed reservation state — операция блокируется до транзакции.
- Ошибка integrity/FK или исключение — временная SQLite удаляется и не попадает в отчёт как успех.

---

### Задача 1: Контракт и валидатор карты

**Файлы:**
- Create: `services/legacy_migration_rehearsal.py`
- Modify: `tests/test_legacy_migration_audit.py`

**Интерфейс:** `репетировать_миграцию(orders: object, inventory: object, migration_map: object) -> ОтчётРепетиции`.

- [ ] Написать тесты на полный явный mapping, отсутствующую связь, конфликт товара и quantity, неизвестный status, секреты в безопасном отчёте.
- [ ] Запустить новые тесты и проверить ожидаемое падение по отсутствующему интерфейсу.
- [ ] Реализовать нормализацию и проверку карт с кодами препятствий без исходных значений.
- [ ] Повторить целевой профиль и `git diff --check`.

### Задача 2: Временная SQLite staging-копия

**Файлы:**
- Modify: `services/legacy_migration_rehearsal.py`
- Modify: `tests/test_legacy_migration_audit.py`

- [ ] Добавить тесты успешного импорта mapped orders/units/reservations и cleanup временной базы после успеха/ошибки.
- [ ] Запустить тесты до реализации и проверить ожидаемое падение.
- [ ] Создать схему только в `TemporaryDirectory`, импортировать всё одной транзакцией, проверить counts и целостность.
- [ ] Проверить неизменность исходных файлов и `production_ready=false`.
- [ ] Повторить целевой профиль и `git diff --check`.

### Задача 3: CLI и русская документация

**Файлы:**
- Modify: `services/legacy_migration_audit.py`
- Modify: `scripts/audit_legacy_migration.py`
- Modify: `tests/test_legacy_migration_audit.py`
- Modify: `docs/RECOVERY.md`, `docs/ROADMAP.md`, `docs/CURRENT_STATE.md`, `docs/TESTING.md`, `docs/CHANGELOG.md`

**Команда:** `py -3.12 -m scripts.audit_legacy_migration --orders COPY --inventory COPY --migration-map COPY`.

- [ ] Добавить tests ошибок CLI, приватности JSON отчёта, неизменности входных байтов и запрета путей вывода.
- [ ] Проверить ожидаемое падение CLI-тестов до реализации.
- [ ] Встроить CLI поверх bounded reader; отчёт явно сообщает только результат репетиции и `production_ready=false`.
- [ ] Выполнить целевые тесты, полный `py -3.12 -m pytest -q`, compileall, pyflakes и `git diff --check`.
- [ ] Обновить русские документы с фактическими результатами, рисками, откатом и следующим gate.
- [ ] Создать локальный commit, отправить ветку, открыть Draft PR в интеграционную ветку и проверить GitHub Actions.
