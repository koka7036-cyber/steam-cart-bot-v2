# Read-only legacy migration preflight Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Добавить воспроизводимую проверку legacy FunPay ledger и Steam inventory cache без записи, импорта и разрешения runtime cutover.

**Architecture:** Чистый сервис принимает уже прочитанные структуры, проверяет ожидаемую JSON-форму и резервные инварианты и возвращает агрегированный отчёт. CLI читает только два явных файла, отклоняет symlink/слишком большие/невалидные источники и выводит отчёт без идентификаторов и полного пути.

**Tech Stack:** Python 3.12, стандартные `json`, `hashlib`, `argparse`, `pathlib`, pytest.

**Spec:** `docs/superpowers/specs/2026-12-01-legacy-migration-preflight-design.md`

## Global Constraints

- Все сообщения пользователю и документы — на русском.
- Не менять production/runtime, SQLite, заказы, резервы, цены, учёт склада, секреты или Steam-сессию.
- Не выводить IDs заказов/покупателей/assets, JSON payload или полный путь.
- Preflight не импортирует и всегда возвращает `миграция_разрешена: false`.
- Новые внутренние Python-идентификаторы — на русском; внешние JSON поля сохраняют исходные имена.

## Review Focus

- Повреждённый/неподдерживаемый JSON не должен пропустить миграцию: тест malformed schema.
- Неизвестное состояние заказа не должно считаться terminal: тест unknown status.
- Дубли asset ID между inventory/reservations/tombstones закрывают проверку: тест каждого конфликта.
- Чувствительные значения не появляются в отчёте/ошибке: тест sentinel ID and buyer text.
- Вход может измениться или быть недоступен: тест limits/symlink и проверка без записи.

---

### Task 1: Проверка структур и резервных инвариантов

**Files:**
- Create: `services/legacy_migration_audit.py`
- Test: `tests/test_legacy_migration_audit.py`

**Interfaces:** `проверить_структуры(заказы: object, инвентарь: object) -> ОтчётПредварительнойПроверки`; отчёт содержит `готово_к_импорту: bool` (для этой версии всегда `False`), агрегаты, fingerprint-метаданные добавляет файловый слой, и tuple русских `препятствия`.

- [x] Сначала добавить тесты для корректных агрегатов при закрытом gate, неизвестного статуса, невалидных и дублирующихся asset ID, конфликта reservations/tombstones, несходящегося `total_cards`, отсутствующей обёртки ledger и подмены пути между `lstat/open`.
- [x] Запустить `pytest tests/test_legacy_migration_audit.py -q` и проверить ожидаемый import/name failure.
- [x] Реализовать чистую валидацию wrapper `orders`, `consumed_asset_ids`, reservation `asset_ids` и inventory `games -> cards -> asset_ids`; не включать значения входных данных в ошибки.
- [x] Добавить тесты, подтверждающие отсутствие raw IDs/buyer text в `asdict` отчёта и `готово_к_импорту is False` даже при чистой структуре.
- [x] Запустить focused tests.

### Task 2: Ограниченное чтение файлов, CLI и документация

**Files:**
- Modify: `services/legacy_migration_audit.py`
- Create: `scripts/audit_legacy_migration.py`
- Test: `tests/test_legacy_migration_audit.py`
- Modify: `docs/RECOVERY.md`, `docs/ROADMAP.md`, `docs/TESTING.md`, `docs/CURRENT_STATE.md`, `docs/CHANGELOG.md`

**Interfaces:** CLI `python -m scripts.audit_legacy_migration --orders PATH --inventory PATH`; JSON only to stdout; exit `0` when sources were parsed (even if migration gate is blocked), `2` for source/argument errors. File reader enforces regular non-symlink file and 64 MiB maximum; report exposes source role, byte count and SHA-256, never path or filename.

- [x] Добавить тесты на JSON parsing, role+SHA report, symlink/size/malformed errors, отсутствие вывода sentinel values, неизменность входных байтов и подмену файла между проверкой и чтением.
- [x] Убедиться, что новые тесты красные до реализации CLI/file reader.
- [x] Реализовать чтение явных файлов из тех же байтов, для которых рассчитан SHA-256; не создавать каталоги и базы.
- [x] Добавить документацию о режиме только чтения, запрете импорта, incident/manual gate и условиях будущего миграционного этапа.
- [x] Запустить focused tests, полный `pytest -q`, compileall, repository checks, `git diff --check`.
- [ ] Зафиксировать изменения отдельным коммитом; push только в новую рабочую ветку, открыть Draft PR и дождаться CI.
