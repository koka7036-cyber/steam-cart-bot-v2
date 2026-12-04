# План реализации durable marketplace inbox

> **Для исполнителей:** план реализуется в текущей сессии по уже выданному автономному разрешению; шаги используют чекбоксы.

**Цель:** надёжно принимать и восстанавливать нормализованные события площадок в SQLite без повторного эффекта.

**Архитектура:** SQLite v3 добавит журнал нормализованных событий с уникальностью source/event ID. Репозиторий выдаёт события только транзакционно; после restart обработка `processing` возвращается в `pending`, а повтор торговых эффектов блокируют резерв и delivery intent.

**Стек:** существующие Python 3.12, sqlite3, pytest; сторонние зависимости не добавлять.

**Спецификация:** `docs/superpowers/specs/2026-11-30-durable-marketplace-inbox-design.md`.

## Общие ограничения

- Без сетевых и торговых действий.
- Не хранить raw payload, секреты, cookies и персональные данные.
- Не подключать к live JSON-ledger или обработчикам FunPay/Playerok.
- Сохранять миграции транзакционными и fail-closed.

## Фокус проверки

- Один event ID в разных source не конфликтует — `test_event_identity_is_scoped_by_source`.
- Тот же event ID с изменённым типом/ключом не маскируется как harmless duplicate — `test_conflicting_duplicate_event_is_rejected`.
- Конкурентные consumers не получают один pending event одновременно — `test_concurrent_claims_do_not_return_same_event`.
- Незавершённый processing переживает restart — `test_interrupted_events_return_to_pending_after_restart`.
- Завершённый event не возвращается при replay — `test_processed_event_is_not_claimed_again`.

---

### Задача 1: SQLite durable inbox

**Файлы:** изменить `services/sqlite_trading_store.py`; тесты в `tests/test_sqlite_trading_store.py` и `tests/test_local_shop.py`; обновить `tests/fakes/local_shop.py`, `docs/ARCHITECTURE.md`, `docs/TESTING.md`, `docs/CURRENT_STATE.md`, `docs/ROADMAP.md`, `CHANGELOG.md`.

**Интерфейсы:** использовать `ТорговоеСобытие`; добавить `принять_событие(event) -> bool`, `забрать_события(limit=...) -> tuple[ТорговоеСобытие, ...]`, `завершить_событие(source, event_id) -> bool`, `отправить_событие_на_проверку(source, event_id) -> bool`, `отложить_событие(source, event_id) -> bool`, `восстановить_прерванные_события() -> int`.

- [x] Сначала добавить тесты: migration v2→v3; dedupe exact repeat; conflicting duplicate; source-scoped event IDs; FIFO claim/attempt increment; ack/manual review/requeue transition; restart recovery; concurrent claims.
- [x] Запустить целевые тесты и убедиться, что они падают из-за отсутствующего inbox.
- [x] Добавить таблицу и методы в SQLite store без сохранения raw payload.
- [x] Перевести fake marketplace очередь в local shop на durable inbox; проверить полный цикл повторного события и restart.
- [x] Запустить тесты store/local shop, полный pytest с coverage, pyflakes изменённых Python файлов, compileall и `git diff --check`.
- [x] Обновить русскую документацию фактическими результатами и ограничениями.
- [x] Создать отдельный commit, push в текущую рабочую ветку, обновить Draft PR и проверить GitHub Actions (run #1050 — все четыре jobs успешны).
